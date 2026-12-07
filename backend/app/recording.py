"""Recording lifecycle: start (seeded with rolling-buffer audio from a client-chosen wall-clock time) -> audio streams to
disk -> stop-and-save (the song becomes `recorded`; optionally queued for processing) or stop-and-discard (thrown
away immediately). Managed by any client - not tied to a particular websocket connection, so it survives a client
disconnecting mid-take.

A recorded song's raw audio stays on disk (recording.pcm) until it's processed; takes over PROCESS_MAX_SECONDS are
never processed, only copied into songs (copy_into_songs) which each get processed. All Demucs/beat_this work goes
through one serial queue so a batch of copied songs can't run many Demucs jobs at once."""
import asyncio
import logging
import shutil
import uuid

import numpy as np

from . import processing, storage, ws_manager
from .audio_buffer import RecordingWriter
from .config import (
    CAPTURE_SR, DATA_DIR, MAX_GAP_PAD_SECONDS, MIN_FREE_DISK_BYTES, PROCESS_MAX_SECONDS, RECORDING_MAX_SECONDS,
)
from .models import Song, SongStatus, TimelineNote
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


async def cancel_queued(song_id: str) -> None:
    """Takes a queued song out of the queue: a copied song (only ever a pending job) is deleted, anything else goes back
    to `recorded`."""
    song = state.songs[song_id]
    if song.status != SongStatus.QUEUED:
        raise ValueError("only queued songs can be cancelled")
    if song_id in state.process_queue:
        state.process_queue.remove(song_id)
    if song.source_song_id is not None:
        await _delete_pending_copied_song(song_id)
        return
    song.status = SongStatus.RECORDED
    await state.save_and_broadcast_song(song)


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


def _load_pcm(song: Song) -> np.ndarray:
    if song.source_song_id is None:
        return storage.read_pcm(song.id)
    start = int(round((song.source_start_seconds or 0.0) * CAPTURE_SR))
    return storage.read_pcm(song.source_song_id, start, int(round((song.duration_seconds or 0.0) * CAPTURE_SR)))


async def _report_progress(song_id: str, progress: float, message: str) -> None:
    song = state.songs.get(song_id)
    if song is None:
        return
    song.processing_progress = progress
    song.processing_message = message
    await state.broadcast_song(song_id)


async def _run_processing(song_id: str) -> None:
    loop = asyncio.get_event_loop()
    song = state.songs[song_id]
    song.status = SongStatus.PROCESSING
    song.processing_progress = 0.0
    song.processing_message = "reading audio"
    await state.save_and_broadcast_song(song)

    def on_progress(progress: float, message: str) -> None:
        asyncio.run_coroutine_threadsafe(_report_progress(song_id, progress, message), loop)

    try:
        pcm = await asyncio.to_thread(_load_pcm, song)
        duration = await asyncio.to_thread(processing.process_recording, song_id, pcm, on_progress)
    except Exception as e:
        log.exception("processing %s failed", song_id)
        song = state.songs.get(song_id)
        if song is None:
            return
        if song.source_song_id is not None:
            await _delete_pending_copied_song(song_id)  # a copied song was only a job; the source still has the audio
            return
        song.status = SongStatus.RECORDED
        song.processing_progress = None
        song.processing_message = None
        song.processing_error = f"processing failed: {e}"
        await state.save_and_broadcast_song(song)
        return
    song = state.songs.get(song_id)
    if song is None:  # deleted while processing
        storage.delete_song(song_id)
        return
    song.status = SongStatus.READY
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
            timeline_notes=[
                TimelineNote(**{**n.model_dump(), "id": uuid.uuid4().hex[:12], "time_seconds": n.time_seconds - start})
                for n in source.timeline_notes
                if start <= n.time_seconds <= end
            ],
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


def has_pending_copied_songs(source_id: str) -> bool:
    return any(
        s.source_song_id == source_id and s.status in (SongStatus.QUEUED, SongStatus.PROCESSING)
        for s in state.songs.values()
    )


async def start_trim(song_id: str, trim_start_seconds: float, trim_end_seconds: float) -> Song:
    song = state.songs[song_id]
    song.status = SongStatus.PROCESSING
    song.processing_progress = 0.0
    song.processing_message = "reading audio"
    song.processing_error = None
    await state.save_and_broadcast_song(song)
    asyncio.create_task(_run_trim(song_id, trim_start_seconds, trim_end_seconds))
    return song


async def _run_trim(song_id: str, trim_start_seconds: float, trim_end_seconds: float) -> None:
    loop = asyncio.get_event_loop()

    def on_progress(progress: float, message: str) -> None:
        asyncio.run_coroutine_threadsafe(_report_progress(song_id, progress, message), loop)

    song = state.songs[song_id]
    try:
        duration, start = await asyncio.to_thread(
            processing.trim_song, song_id, trim_start_seconds, trim_end_seconds, on_progress
        )
    except Exception as e:
        # files are only swapped in on success, so the song is untouched; report why and make it usable again
        song.status = SongStatus.READY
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
    song.status = SongStatus.READY
    song.duration_seconds = duration
    song.processing_progress = None
    song.processing_message = None
    song.processing_error = None
    await state.save_and_broadcast_song(song)
