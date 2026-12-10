import uuid

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse, JSONResponse
from pydantic import Field

from . import processing, recording, storage, sync_service
from .audio_buffer import LIVE_PEAKS_PER_SECOND
from .config import PROCESS_MAX_SECONDS, RECORDING_VIEW_SECONDS
from .models import AcquireMode, ApiModel, FavoriteNote, HiddenVocalRange, NoteColor, Song, SongStatus, TimelineNote
from .state import state

router = APIRouter(prefix="/api")

INPUT_GAIN_MIN_DB = -12.0
INPUT_GAIN_MAX_DB = 24.0


def _song_or_404(song_id: str) -> Song:
    song = state.songs.get(song_id)
    if song is None:
        raise HTTPException(404, "no such song")
    return song


# -- general / song info --

@router.get("/state")
async def get_state():
    return state.to_show_info().model_dump(by_alias=True)


@router.get("/songs/{song_id}")
async def get_song(song_id: str):
    return _song_or_404(song_id).model_dump(by_alias=True)


@router.get("/songs/{song_id}/waveform")
async def get_waveform(song_id: str):
    song = _song_or_404(song_id)
    if song.status == SongStatus.RECORDED:
        # no vocals/novocals split or beats yet; just the coarse loudness trace saved when the take stopped
        return JSONResponse(
            {"peaks": {"vocals": [], "novocals": []}, "beats": [], "downbeats": [], "loudness": storage.load_loudness(song_id)},
            headers={"Cache-Control": "no-cache"},
        )
    peaks = storage.load_peaks(song_id)
    beats = storage.load_beats(song_id)
    # no-cache: a trimmed song's peaks/beats change under the same URL
    return JSONResponse(
        {"peaks": peaks, "beats": beats["beats"], "downbeats": beats["downbeats"]},
        headers={"Cache-Control": "no-cache"},
    )


@router.get("/songs/{song_id}/recording-peaks")
async def get_recording_peaks(song_id: str):
    _song_or_404(song_id)
    if state.recording is None or state.recording_song_id != song_id:
        return {"offset": 0, "peaks": []}
    offset, peaks = state.recording.peaks_tail(RECORDING_VIEW_SECONDS)
    return {"offset": offset, "peaks": peaks}


@router.get("/songs/{song_id}/audio/{stem}")
async def get_audio(song_id: str, stem: str):
    song = _song_or_404(song_id)
    if stem not in ("original", "vocals", "novocals"):
        raise HTTPException(404, "no such audio stem")
    if song.status == SongStatus.RECORDED:
        # an unprocessed take only has the low-bitrate preview, which stands in for every stem
        path = storage.preview_path(song_id)
    else:
        path = storage.audio_path(song_id, stem)
    if not path.exists():
        raise HTTPException(404, "audio not available yet")
    # no-cache: revalidate each time so a trimmed song's new audio isn't served from a stale browser cache
    return FileResponse(path, media_type="audio/mpeg", headers={"Cache-Control": "no-cache"})


# -- song mutation --

class RenameBody(ApiModel):
    name: str


@router.post("/songs/{song_id}/rename")
async def rename_song(song_id: str, body: RenameBody):
    song = _song_or_404(song_id)
    song.name = body.name
    await state.save_and_broadcast_song(song)
    return song.model_dump(by_alias=True)


class DuplicateBody(ApiModel):
    name: str


@router.post("/songs/{song_id}/duplicate")
async def duplicate_song(song_id: str, body: DuplicateBody):
    song = _song_or_404(song_id)
    if song.status not in (SongStatus.READY, SongStatus.SYNCING):
        raise HTTPException(409, "only ready or syncing songs can be duplicated")
    name = body.name.strip()
    if not name:
        raise HTTPException(400, "name must not be empty")
    new_id = uuid.uuid4().hex[:12]
    storage.copy_song_files(song_id, new_id)
    copy = song.model_copy(
        deep=True,
        update={
            "id": new_id,
            "name": name,
            "status": SongStatus.READY,
            "timeline_notes": [n.model_copy(update={"id": uuid.uuid4().hex[:12]}) for n in song.timeline_notes],
        },
    )
    state.song_order.insert(state.song_order.index(song_id) + 1, new_id)
    await state.save_and_broadcast_song(copy)
    state.persist_show()
    await state.broadcast_show()
    return copy.model_dump(by_alias=True)


class TrimBody(ApiModel):
    start_seconds: float  # keep from here...
    end_seconds: float  # ...to here (seconds from the start of the song)


@router.post("/songs/{song_id}/trim")
async def trim_song(song_id: str, body: TrimBody):
    song = _song_or_404(song_id)
    if song.status not in (SongStatus.READY, SongStatus.RECORDED):
        raise HTTPException(409, "only ready or recorded songs can be trimmed (stop syncing first)")
    if recording.has_pending_copied_songs(song_id):
        raise HTTPException(409, "cannot trim a take while songs copied from it are queued or processing")
    total = song.duration_seconds or 0.0
    if body.start_seconds < 0 or body.end_seconds > total + 0.001:
        raise HTTPException(400, "range is outside the song")
    end = min(body.end_seconds, total)
    if body.start_seconds == 0 and end >= total - 0.001:
        raise HTTPException(400, "nothing to trim")
    if end - body.start_seconds < processing.MIN_TRIMMED_SECONDS:
        raise HTTPException(400, f"trimmed song must be at least {processing.MIN_TRIMMED_SECONDS:g} seconds")
    song = await recording.start_trim(song_id, body.start_seconds, end)
    return song.model_dump(by_alias=True)


@router.post("/songs/{song_id}/process")
async def process_song(song_id: str):
    song = _song_or_404(song_id)
    if song.status != SongStatus.RECORDED:
        raise HTTPException(409, "only recorded songs can be processed")
    if (song.duration_seconds or 0.0) > PROCESS_MAX_SECONDS:
        raise HTTPException(409, f"songs over {PROCESS_MAX_SECONDS / 60:g} minutes can only be copied into songs")
    song = await recording.enqueue(song_id)
    return song.model_dump(by_alias=True)


@router.post("/songs/{song_id}/cancel-processing")
async def cancel_processing(song_id: str):
    _song_or_404(song_id)
    try:
        await recording.cancel_processing(song_id)
    except ValueError as e:
        raise HTTPException(409, str(e))
    return {"ok": True}


class CopyIntoSongsRange(ApiModel):
    name: str = ""
    start_seconds: float
    end_seconds: float


class CopyIntoSongsBody(ApiModel):
    ranges: list[CopyIntoSongsRange]


@router.post("/songs/{song_id}/copy-into-songs")
async def copy_into_songs(song_id: str, body: CopyIntoSongsBody):
    """Cut ranges of a recorded song into new songs (each queued for processing), or of a ready song (sliced directly)."""
    song = _song_or_404(song_id)
    if song.status not in (SongStatus.RECORDED, SongStatus.READY):
        raise HTTPException(409, "only recorded or ready songs can be copied into songs (stop syncing first)")
    ready = song.status == SongStatus.READY
    if not body.ranges:
        raise HTTPException(400, "no ranges")
    total = song.duration_seconds or 0.0
    for r in body.ranges:
        length = r.end_seconds - r.start_seconds
        if r.start_seconds < 0 or r.end_seconds > total + 0.001:
            raise HTTPException(400, "range is outside the song")
        if length < processing.MIN_TRIMMED_SECONDS:
            raise HTTPException(400, f"each song must be at least {processing.MIN_TRIMMED_SECONDS:g} seconds")
        if not ready and length > PROCESS_MAX_SECONDS:
            raise HTTPException(400, f"each song must be at most {PROCESS_MAX_SECONDS / 60:g} minutes")
    copy = recording.copy_ready_into_songs if ready else recording.copy_into_songs
    new_songs = await copy(song_id, [(r.name, r.start_seconds, min(r.end_seconds, total)) for r in body.ranges])
    return [c.model_dump(by_alias=True) for c in new_songs]


class HiddenVocalRangesBody(ApiModel):
    ranges: list[HiddenVocalRange]


@router.put("/songs/{song_id}/hidden-vocal-ranges")
async def set_hidden_vocal_ranges(song_id: str, body: HiddenVocalRangesBody):
    """Replaces the song's hidden vocal ranges (visual only). Ready songs only; end is clamped to the song length."""
    song = _song_or_404(song_id)
    if song.status != SongStatus.READY:
        raise HTTPException(409, "only ready songs can have hidden vocal ranges (stop syncing first)")
    total = song.duration_seconds or 0.0
    ranges = []
    for r in body.ranges:
        end = min(r.end_seconds, total)
        if r.start_seconds < 0 or end <= r.start_seconds:
            raise HTTPException(400, "each range needs 0 <= start < end within the song")
        ranges.append(HiddenVocalRange(start_seconds=r.start_seconds, end_seconds=end))
    song.hidden_vocal_ranges = ranges
    await state.save_and_broadcast_song(song)
    return song.model_dump(by_alias=True)


@router.delete("/songs/{song_id}")
async def delete_song(song_id: str):
    song = _song_or_404(song_id)
    if song_id == state.recording_song_id:
        raise HTTPException(409, "cannot delete a song that is currently recording")
    if recording.has_pending_copied_songs(song_id):
        raise HTTPException(409, "cannot delete a song while songs copied from it are queued or processing")
    if song.status == SongStatus.PROCESSING:
        if not song.cancellable_processing:
            raise HTTPException(409, "cannot delete a song while it is being trimmed")
        try:
            await recording.cancel_processing(song_id)  # kills the worker, then the delete below proceeds
        except ValueError as e:
            raise HTTPException(409, str(e))
    if song_id in state.process_queue:
        state.process_queue.remove(song_id)
    state.songs.pop(song_id, None)
    if song_id in state.song_order:
        state.song_order.remove(song_id)
    if state.sync.target_song_id == song_id:
        await sync_service.stop_sync()
    storage.delete_song(song_id)
    state.persist_show()
    await state.broadcast_show()
    return {"ok": True}


class ReorderBody(ApiModel):
    song_ids: list[str]


@router.post("/songs/reorder")
async def reorder_songs(body: ReorderBody):
    if set(body.song_ids) != set(state.song_order):
        raise HTTPException(400, "songIds must be a permutation of the current song order")
    state.song_order = body.song_ids
    state.persist_show()
    await state.broadcast_show()
    return {"ok": True}


class FreeNotesBody(ApiModel):
    text: str


@router.put("/songs/{song_id}/free-notes")
async def set_free_notes(song_id: str, body: FreeNotesBody):
    song = _song_or_404(song_id)
    song.free_notes = body.text
    await state.save_and_broadcast_song(song)
    return song.model_dump(by_alias=True)


MAX_NOTE_TEXT_LENGTH = 200


def _clean_note_text(text: str) -> str:
    text = text.strip()
    if len(text) > MAX_NOTE_TEXT_LENGTH:
        raise HTTPException(400, f"note text must be at most {MAX_NOTE_TEXT_LENGTH} characters")
    return text


class TimelineNoteBody(ApiModel):
    time_seconds: float
    y: float
    text: str
    color: NoteColor


@router.post("/songs/{song_id}/timeline-notes")
async def add_timeline_note(song_id: str, body: TimelineNoteBody):
    song = _song_or_404(song_id)
    text = _clean_note_text(body.text)
    note = TimelineNote(
        id=uuid.uuid4().hex[:12],
        time_seconds=max(0.0, body.time_seconds),
        y=max(0.0, body.y),
        text=text,
        color=body.color,
    )
    song.timeline_notes.append(note)
    await state.save_and_broadcast_song(song)
    return note.model_dump(by_alias=True)


class UpdateTimelineNoteBody(ApiModel):
    time_seconds: float | None = None
    y: float | None = None
    text: str | None = None
    color: NoteColor | None = None


@router.put("/songs/{song_id}/timeline-notes/{note_id}")
async def update_timeline_note(song_id: str, note_id: str, body: UpdateTimelineNoteBody):
    song = _song_or_404(song_id)
    note = next((n for n in song.timeline_notes if n.id == note_id), None)
    if note is None:
        raise HTTPException(404, "no such timeline note")
    if body.time_seconds is not None:
        note.time_seconds = max(0.0, body.time_seconds)
    if body.y is not None:
        note.y = max(0.0, body.y)
    if body.text is not None:
        note.text = _clean_note_text(body.text)
    if body.color is not None:
        note.color = body.color
    await state.save_and_broadcast_song(song)
    return note.model_dump(by_alias=True)


@router.delete("/songs/{song_id}/timeline-notes/{note_id}")
async def delete_timeline_note(song_id: str, note_id: str):
    song = _song_or_404(song_id)
    song.timeline_notes = [n for n in song.timeline_notes if n.id != note_id]
    await state.save_and_broadcast_song(song)
    return {"ok": True}


# -- favorites (shared by all clients; fixed columns, each an ordered list) --


def _favorite_column(column: int) -> list[FavoriteNote]:
    if not 0 <= column < len(state.favorites):
        raise HTTPException(400, f"column must be 0-{len(state.favorites) - 1}")
    return state.favorites[column]


def _find_favorite(favorite_id: str) -> tuple[list[FavoriteNote], FavoriteNote]:
    for column in state.favorites:
        for fav in column:
            if fav.id == favorite_id:
                return column, fav
    raise HTTPException(404, "no such favorite")


async def _favorites_changed() -> None:
    state.persist_show()
    await state.broadcast_show()


class AddFavoriteBody(ApiModel):
    column: int
    index: int
    text: str
    color: NoteColor


@router.post("/favorites")
async def add_favorite(body: AddFavoriteBody):
    column = _favorite_column(body.column)
    fav = FavoriteNote(id=uuid.uuid4().hex[:12], text=_clean_note_text(body.text), color=body.color)
    column.insert(max(0, body.index), fav)
    await _favorites_changed()
    return fav.model_dump(by_alias=True)


class MoveFavoriteBody(ApiModel):
    column: int
    index: int  # position within the destination column once the favorite has been removed from its old spot


@router.put("/favorites/{favorite_id}/move")
async def move_favorite(favorite_id: str, body: MoveFavoriteBody):
    dest = _favorite_column(body.column)
    source, fav = _find_favorite(favorite_id)
    source.remove(fav)
    dest.insert(max(0, body.index), fav)
    await _favorites_changed()
    return {"ok": True}


class UpdateFavoriteBody(ApiModel):
    text: str | None = None
    color: NoteColor | None = None


@router.put("/favorites/{favorite_id}")
async def update_favorite(favorite_id: str, body: UpdateFavoriteBody):
    _, fav = _find_favorite(favorite_id)
    if body.text is not None:
        fav.text = _clean_note_text(body.text)
    if body.color is not None:
        fav.color = body.color
    await _favorites_changed()
    return fav.model_dump(by_alias=True)


@router.delete("/favorites/{favorite_id}")
async def delete_favorite(favorite_id: str):
    column, fav = _find_favorite(favorite_id)
    column.remove(fav)
    await _favorites_changed()
    return {"ok": True}


# -- recording --

class StartRecordingBody(ApiModel):
    name: str | None = None
    click_ts_ms: float
    offset_seconds: float = 0.0


@router.get("/recording/preview")
async def recording_preview():
    """The rolling buffer's recent loudness, for the new-recording modal."""
    buf = state.rolling_buffer
    return {
        "endTsMs": buf.end_ts_ms,
        "endPeakIndex": buf.end_peak_index,
        "peaksPerSecond": LIVE_PEAKS_PER_SECOND,
        "peaks": buf.peaks(),
    }


@router.post("/recording/start")
async def start_recording(body: StartRecordingBody):
    try:
        start_ts_ms = body.click_ts_ms - max(0.0, body.offset_seconds) * 1000.0
        song = await recording.start_recording(body.name, start_ts_ms)
    except ValueError as e:
        raise HTTPException(409, str(e))
    return song.model_dump(by_alias=True)


class StopAndSaveBody(ApiModel):
    name: str = ""
    auto_process: bool = True  # ignored for takes too long to process


@router.post("/recording/stop-and-save")
async def stop_and_save_recording(body: StopAndSaveBody):
    try:
        song = await recording.stop_and_save(body.name, body.auto_process)
    except ValueError as e:
        raise HTTPException(409, str(e))
    return song.model_dump(by_alias=True)


@router.post("/recording/stop-and-discard")
async def stop_and_discard_recording():
    try:
        await recording.stop_and_discard()
    except ValueError as e:
        raise HTTPException(409, str(e))
    return {"ok": True}


# -- sync --

class StartSyncBody(ApiModel):
    song_id: str
    mode: AcquireMode
    viewport_lo_seconds: float | None = None
    viewport_hi_seconds: float | None = None


@router.post("/sync/start")
async def start_sync(body: StartSyncBody):
    try:
        await sync_service.start_sync(body.song_id, body.mode, body.viewport_lo_seconds, body.viewport_hi_seconds)
    except ValueError as e:
        raise HTTPException(400, str(e))
    return state.to_show_info().model_dump(by_alias=True)


@router.post("/sync/stop")
async def stop_sync():
    await sync_service.stop_sync()
    return state.to_show_info().model_dump(by_alias=True)


class SettingsPatch(ApiModel):
    acquire_start_range_seconds: float | None = None
    input_gain_db: float | None = Field(default=None, ge=INPUT_GAIN_MIN_DB, le=INPUT_GAIN_MAX_DB)


@router.put("/settings")
async def update_settings(body: SettingsPatch):
    if body.acquire_start_range_seconds is not None:
        state.acquire_start_range_seconds = body.acquire_start_range_seconds
    if body.input_gain_db is not None:
        state.input_gain_db = body.input_gain_db
    state.persist_show()
    await state.broadcast_show()
    return {"ok": True}
