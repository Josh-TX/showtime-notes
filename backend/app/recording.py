"""Recording lifecycle: start (seeded with rolling-buffer audio from a client-chosen wall-clock time) -> audio streams to
disk -> stop-and-save (the song becomes `recorded`; optionally queued for processing) or stop-and-discard (thrown
away immediately). Managed by any client - not tied to a particular websocket connection, so it survives a client
disconnecting mid-take.

A recorded song's raw audio stays on disk (recording.pcm) until it's processed; takes over PROCESS_MAX_SECONDS are
never processed, only copied into songs (copy_into_songs) which each get processed. All Demucs/beat_this work goes
through one serial queue so a batch of copied songs can't run many Demucs jobs at once."""
import asyncio
import ctypes
import json
import logging
import os
import shutil
import signal
import sys
import uuid
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from . import processing, storage, ws_manager
from .audio_buffer import RecordingWriter
from .config import (
    CAPTURE_SR, DATA_DIR, MAX_GAP_PAD_SECONDS, MIN_FREE_DISK_BYTES, PROCESS_MAX_SECONDS, RECORDING_MAX_SECONDS,
)
from .models import HiddenVocalRange, Song, SongStatus, TimelineNote
from .state import state

log = logging.getLogger(__name__)


def is_recording() -> bool:
    return state.recording is not None


async def start_recording(name: str | None = None, start_ts_ms: float | None = None) -> Song:
    if state.recording is not None:
        raise ValueError("a recording is already in progress")
    song = Song(
        id=uuid.uuid4().hex[:12],
        name=(name or "").strip(),
        status=SongStatus.RECORDING,
    )
    storage.song_dir(song.id, create=True)
    free = shutil.disk_usage(DATA_DIR).free
    if free < MIN_FREE_DISK_BYTES:
        song.processing_error = f"Low disk space: {free / 1024**3:.1f} GB free"
    state.recording = RecordingWriter(song.id)
    if start_ts_ms is not None:
        state.recording.push(state.rolling_buffer.snapshot_from(start_ts_ms))
    state.recording_song_id = song.id
    state.songs[song.id] = song
    state.song_order.append(song.id)
    storage.save_song_meta(song)
    state.persist_show()
    await state.broadcast_show()
    return song


async def push_audio(samples, seq: int | None = None) -> None:
    """Called from the listener audio-ingestion route for every chunk while a recording is active. A gap in the
    listener's chunk sequence is zero-padded so the take's sample count keeps matching wall-clock time."""
    rec = state.recording
    if rec is None or state.recording_song_id is None:
        return
    if seq is not None:
        last, rec.last_seq = rec.last_seq, seq
        gap = seq - last - 1 if last is not None else 0
        if 0 < gap and gap * len(samples) <= MAX_GAP_PAD_SECONDS * CAPTURE_SR:
            samples = np.concatenate([np.zeros(gap * len(samples), dtype=np.int16), samples])
    song_id = state.recording_song_id
    try:
        new_peaks = rec.push(samples)
    except OSError as e:
        log.exception("recording write failed")
        await _finalize(None, False, error=f"Recording stopped: disk write failed ({e})")
        return
    if new_peaks:
        await ws_manager.manager.broadcast("recording_peaks", {"songId": song_id, "peaks": new_peaks})
    if rec.duration_seconds >= RECORDING_MAX_SECONDS:
        await _finalize(None, False, error="Recording stopped: maximum length reached")


async def stop_and_discard() -> None:
    if state.recording is None or state.recording_song_id is None:
        raise ValueError("no recording in progress")
    song_id = state.recording_song_id
    rec = state.recording
    state.recording = None
    state.recording_song_id = None
    await asyncio.to_thread(rec.close)
    state.songs.pop(song_id, None)
    if song_id in state.song_order:
        state.song_order.remove(song_id)
    storage.delete_song(song_id)
    state.persist_show()
    await state.broadcast_show()


async def stop_and_save(name: str, auto_process: bool) -> Song:
    if state.recording is None or state.recording_song_id is None:
        raise ValueError("no recording in progress")
    return await _finalize(name, auto_process)


async def _finalize(name: str | None, auto_process: bool, error: str | None = None) -> Song:
    """Closes the take and leaves the song `recorded`, then queues it if asked (and short enough to process)."""
    rec = state.recording
    song_id = state.recording_song_id
    assert rec is not None and song_id is not None
    state.recording = None
    state.recording_song_id = None
    await asyncio.to_thread(rec.close)
    await asyncio.to_thread(storage.save_loudness, song_id, rec.peaks)
    song = state.songs[song_id]
    if name is not None:
        song.name = name.strip()
    song.status = SongStatus.RECORDED
    song.duration_seconds = rec.duration_seconds
    song.processing_error = error
    await state.save_and_broadcast_song(song)
    if auto_process and rec.duration_seconds <= PROCESS_MAX_SECONDS:
        await enqueue(song_id)
    return state.songs[song_id]


# -- processing queue --

_worker_task: asyncio.Task | None = None


async def enqueue(song_id: str) -> Song:
    song = state.songs[song_id]
    song.status = SongStatus.QUEUED
    song.processing_progress = None
    song.processing_message = None
    song.processing_error = None
    state.process_queue.append(song_id)
    await state.save_and_broadcast_song(song)
    global _worker_task
    if _worker_task is None or _worker_task.done():
        _worker_task = asyncio.create_task(_worker())
    return song


async def cancel_processing(song_id: str) -> None:
    """Cancels a queued song (out of the queue) or the song whose worker subprocess is running (killed mid-run). Either
    way a copied song (only ever a pending job) is deleted, anything else goes back to `recorded`."""
    song = state.songs[song_id]
    if song.status == SongStatus.PROCESSING:
        job = _running
        if job is None or job.song_id != song_id:
            raise ValueError("this song can't be cancelled")  # e.g. a trim
        await _kill_running(job)
        return
    if song.status != SongStatus.QUEUED:
        raise ValueError("only queued or processing songs can be cancelled")
    if song_id in state.process_queue:
        state.process_queue.remove(song_id)
    if song.source_song_id is not None:
        await _delete_pending_copied_song(song_id)
        return
    song.status = SongStatus.RECORDED
    await state.save_and_broadcast_song(song)


@dataclass
class _Job:
    song_id: str
    proc: asyncio.subprocess.Process | None = None
    cancelled: bool = False
    finished: asyncio.Event = field(default_factory=asyncio.Event)


_running: _Job | None = None  # the song currently being processed by the worker subprocess


def _signal_kill(job: _Job) -> None:
    job.cancelled = True
    _signal_kill_quietly(job)


def _signal_kill_quietly(job: _Job) -> None:
    if job.proc is not None and job.proc.returncode is None:
        try:
            os.killpg(job.proc.pid, signal.SIGKILL)  # whole group: the worker may have spawned children
        except ProcessLookupError:
            pass


async def _kill_running(job: _Job) -> None:
    """Kills the worker and waits until _run_processing has finished cleaning up."""
    _signal_kill(job)
    await job.finished.wait()


def _die_with_parent() -> None:
    """Runs in the child before exec: kill it if the server dies, so no orphaned Demucs keeps the GPU busy."""
    ctypes.CDLL("libc.so.6", use_errno=True).prctl(1, signal.SIGKILL)  # PR_SET_PDEATHSIG


async def _delete_pending_copied_song(song_id: str) -> None:
    state.songs.pop(song_id, None)
    if song_id in state.song_order:
        state.song_order.remove(song_id)
    storage.delete_song(song_id)
    state.persist_show()
    await state.broadcast_show()


async def _worker() -> None:
    while state.process_queue:
        song_id = state.process_queue.pop(0)
        song = state.songs.get(song_id)
        if song is None or song.status != SongStatus.QUEUED:
            continue
        await _run_processing(song_id)


def _worker_args(song: Song) -> list[str]:
    if song.source_song_id is None:
        return [song.id, song.id, "0", "-1"]
    start = int(round((song.source_start_seconds or 0.0) * CAPTURE_SR))
    return [song.id, song.source_song_id, str(start), str(int(round((song.duration_seconds or 0.0) * CAPTURE_SR)))]


async def _report_progress(song_id: str, progress: float, message: str) -> None:
    song = state.songs.get(song_id)
    if song is None:
        return
    song.processing_progress = progress
    song.processing_message = message
    await state.broadcast_song(song_id)


async def _run_worker(job: _Job, song: Song) -> float:
    """Runs process_worker as a killable subprocess; relays its progress. Returns the duration, raises on failure."""
    work_dir = processing.work_dir_for(song.id)
    shutil.rmtree(work_dir, ignore_errors=True)
    work_dir.mkdir(parents=True)
    try:
        job.proc = await asyncio.create_subprocess_exec(
            sys.executable, "-m", "app.process_worker", *_worker_args(song),
            stdout=asyncio.subprocess.PIPE, limit=2**24, cwd=Path(__file__).parent.parent,
            start_new_session=True, preexec_fn=_die_with_parent,
        )
        if job.cancelled:  # cancel arrived while the subprocess was starting
            _signal_kill(job)
        duration: float | None = None
        error = ""
        assert job.proc.stdout is not None
        async for raw in job.proc.stdout:
            line = raw.decode(errors="replace").rstrip()
            if line.startswith("@@PROGRESS "):
                progress, message = json.loads(line[len("@@PROGRESS "):])
                await _report_progress(song.id, progress, message)
            elif line.startswith("@@DONE "):
                duration = float(line[len("@@DONE "):])
            elif line.startswith("@@ERROR "):
                error = line[len("@@ERROR "):]
        code = await job.proc.wait()
        if job.cancelled:
            raise asyncio.CancelledError
        if duration is None:
            raise RuntimeError(error or f"worker exited with code {code}")
        return duration
    finally:
        _signal_kill_quietly(job)
        shutil.rmtree(work_dir, ignore_errors=True)


async def _run_processing(song_id: str) -> None:
    global _running
    song = state.songs[song_id]
    job = _running = _Job(song_id)  # before the first await, so a cancel can always find it
    song.status = SongStatus.PROCESSING
    song.cancellable_processing = True
    song.processing_progress = 0.0
    song.processing_message = "reading audio"
    try:
        await state.save_and_broadcast_song(song)
        duration = await _run_worker(job, song)
    except asyncio.CancelledError:
        if not job.cancelled:
            raise
        await _finish_failed(song_id, None)  # cancelled: no error message
        return
    except Exception as e:
        log.exception("processing %s failed", song_id)
        await _finish_failed(song_id, f"processing failed: {e}")
        return
    finally:
        _running = None
        job.finished.set()
    song = state.songs.get(song_id)
    if song is None:  # deleted while processing
        storage.delete_song(song_id)
        return
    song.status = SongStatus.READY
    song.cancellable_processing = False
    song.duration_seconds = duration
    song.processing_progress = None
    song.processing_message = None
    song.processing_error = None
    song.source_song_id = None
    song.source_start_seconds = None
    # the raw take and its preview are only needed until processing; the MP3s replace them
    storage.recording_pcm_path(song_id).unlink(missing_ok=True)
    storage.preview_path(song_id).unlink(missing_ok=True)
    storage.loudness_path(song_id).unlink(missing_ok=True)
    await state.save_and_broadcast_song(song)


async def _finish_failed(song_id: str, error: str | None) -> None:
    """A cancelled (error None) or failed run: drop partial outputs; a copied song was only a job, so it goes away
    (the source still has the audio); anything else returns to `recorded`."""
    song = state.songs.get(song_id)
    if song is None:
        return
    processing.delete_outputs(song_id)
    if song.source_song_id is not None:
        await _delete_pending_copied_song(song_id)
        return
    song.status = SongStatus.RECORDED
    song.cancellable_processing = False
    song.processing_progress = None
    song.processing_message = None
    song.processing_error = error
    await state.save_and_broadcast_song(song)


async def copy_into_songs(source_id: str, ranges: list[tuple[str, float, float]]) -> list[Song]:
    """Makes one queued song per (name, start, end) range of a recorded song, appended to the show in order. Timeline
    notes inside a range come along, shifted to the new song's time. Each copied song reads its audio straight from the
    source's recording.pcm (so the source can't be deleted while a copied song is pending)."""
    source = state.songs[source_id]
    songs: list[Song] = []
    for name, start, end in ranges:
        song = Song(
            id=uuid.uuid4().hex[:12],
            name=name.strip(),
            status=SongStatus.QUEUED,
            duration_seconds=end - start,
            timeline_notes=_notes_in_range(source, start, end),
            source_song_id=source_id,
            source_start_seconds=start,
        )
        storage.song_dir(song.id, create=True)
        storage.save_song_meta(song)
        state.songs[song.id] = song
        state.song_order.append(song.id)
        songs.append(song)
    state.persist_show()
    await state.broadcast_show()
    for song in songs:
        await enqueue(song.id)
    return songs


def _notes_in_range(source: Song, start: float, end: float) -> list[TimelineNote]:
    return [
        TimelineNote(**{**n.model_dump(), "id": uuid.uuid4().hex[:12], "time_seconds": n.time_seconds - start})
        for n in source.timeline_notes
        if start <= n.time_seconds <= end
    ]


def _hidden_ranges_in_range(source: Song, start: float, end: float) -> list[HiddenVocalRange]:
    """Hidden vocal ranges clipped to [start, end] and shifted to the new song's time."""
    out = []
    for r in source.hidden_vocal_ranges:
        lo, hi = max(r.start_seconds, start), min(r.end_seconds, end)
        if hi > lo:
            out.append(HiddenVocalRange(start_seconds=lo - start, end_seconds=hi - start))
    return out


_ready_copy_sources: dict[str, int] = {}  # ready source id -> slices still being written from it


def has_pending_copied_songs(source_id: str) -> bool:
    return _ready_copy_sources.get(source_id, 0) > 0 or any(
        s.source_song_id == source_id and s.status in (SongStatus.QUEUED, SongStatus.PROCESSING)
        for s in state.songs.values()
    )


async def copy_ready_into_songs(source_id: str, ranges: list[tuple[str, float, float]]) -> list[Song]:
    """Makes one song per (name, start, end) range of a ready song by slicing its stems/beats (no Demucs). The source is
    untouched. Each new song is appended to the show as `processing` (not cancellable) and becomes `ready` when its
    slice is written; the slices run one after another in the background."""
    source = state.songs[source_id]
    songs: list[Song] = []
    for name, start, end in ranges:
        song = Song(
            id=uuid.uuid4().hex[:12],
            name=name.strip(),
            status=SongStatus.PROCESSING,
            duration_seconds=end - start,
            timeline_notes=_notes_in_range(source, start, end),
            hidden_vocal_ranges=_hidden_ranges_in_range(source, start, end),
            processing_progress=0.0,
            processing_message="waiting",
        )
        storage.song_dir(song.id, create=True)
        storage.save_song_meta(song)
        state.songs[song.id] = song
        state.song_order.append(song.id)
        songs.append(song)
    state.persist_show()
    await state.broadcast_show()
    _ready_copy_sources[source_id] = _ready_copy_sources.get(source_id, 0) + len(songs)
    asyncio.create_task(_run_ready_copies(source_id, [(s.id, r[1], r[2]) for s, r in zip(songs, ranges)]))
    return songs


async def _run_ready_copies(source_id: str, jobs: list[tuple[str, float, float]]) -> None:
    loop = asyncio.get_event_loop()
    for song_id, start, end in jobs:
        try:
            await _run_ready_copy(loop, source_id, song_id, start, end)
        finally:
            _ready_copy_sources[source_id] -= 1
            if _ready_copy_sources[source_id] <= 0:
                del _ready_copy_sources[source_id]


async def _run_ready_copy(loop, source_id: str, song_id: str, start: float, end: float) -> None:
    song = state.songs.get(song_id)
    if song is None:
        return

    def on_progress(progress: float, message: str, song_id: str = song_id) -> None:
        asyncio.run_coroutine_threadsafe(_report_progress(song_id, progress, message), loop)

    try:
        duration, _ = await asyncio.to_thread(processing.copy_song_range, source_id, song_id, start, end, on_progress)
    except Exception as e:
        log.exception("copying %s into %s failed", source_id, song_id)
        # nothing usable was made; drop the half-built song
        await _delete_pending_copied_song(song_id)
        return
    song = state.songs.get(song_id)
    if song is None:  # deleted meanwhile
        storage.delete_song(song_id)
        return
    song.status = SongStatus.READY
    song.duration_seconds = duration
    song.processing_progress = None
    song.processing_message = None
    song.processing_error = None
    await state.save_and_broadcast_song(song)


async def start_trim(song_id: str, start_seconds: float, end_seconds: float) -> Song:
    song = state.songs[song_id]
    was = song.status
    song.status = SongStatus.PROCESSING
    song.processing_progress = 0.0
    song.processing_message = "reading audio"
    song.processing_error = None
    await state.save_and_broadcast_song(song)
    asyncio.create_task(_run_trim(song_id, start_seconds, end_seconds, was))
    return song


async def _run_trim(song_id: str, start_seconds: float, end_seconds: float, was: SongStatus) -> None:
    """Trims a ready song (stems) or a recorded take (raw PCM); `was` is the status to return to."""
    loop = asyncio.get_event_loop()

    def on_progress(progress: float, message: str) -> None:
        asyncio.run_coroutine_threadsafe(_report_progress(song_id, progress, message), loop)

    song = state.songs[song_id]
    try:
        if was == SongStatus.RECORDED:
            duration, start, peaks = await asyncio.to_thread(processing.trim_recording, song_id, start_seconds, end_seconds)
            await asyncio.to_thread(storage.save_loudness, song_id, peaks)
        else:
            duration, start = await asyncio.to_thread(
                processing.trim_song, song_id, start_seconds, end_seconds, on_progress
            )
    except Exception as e:
        # files are only swapped in on success, so the song is untouched; report why and make it usable again
        song.status = was
        song.processing_progress = None
        song.processing_message = None
        song.processing_error = f"trim failed: {e}"
        await state.save_and_broadcast_song(song)
        return
    song.timeline_notes = [
        n.model_copy(update={"time_seconds": n.time_seconds - start})
        for n in song.timeline_notes
        if start <= n.time_seconds <= start + duration
    ]
    song.hidden_vocal_ranges = _hidden_ranges_in_range(song, start, start + duration)
    song.status = was
    song.duration_seconds = duration
    song.processing_progress = None
    song.processing_message = None
    song.processing_error = None
    await state.save_and_broadcast_song(song)
