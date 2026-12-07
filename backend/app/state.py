"""The server-side source of truth: show/song order, song metadata/notes, sync status, listener/client info.
Clients only hold local UI state (selected song, scroll position) - everything here is shared and broadcast on
change."""
from . import storage, ws_manager
from .aligner import LiveAligner
from .audio_buffer import RecordingWriter, RollingBuffer
from .config import PROCESS_MAX_SECONDS, RECORDING_MAX_SECONDS
from .models import ClientInfo, FavoriteNote, ListenerInfo, ServerSettings, Song, SongStatus, SongSummary, ShowInfo, SyncState

FAVORITE_COLUMNS = 3


class ServerState:
    def __init__(self) -> None:
        show = storage.load_show()
        self.song_order: list[str] = show["songOrder"]
        self.acquire_start_range_seconds: float = show["acquireStartRangeSeconds"]
        self.input_gain_db: float = show.get("inputGainDb", 0.0)

        self.favorites: list[list[FavoriteNote]] = [[] for _ in range(FAVORITE_COLUMNS)]
        for column, saved in zip(self.favorites, show.get("favorites", [])):
            column.extend(FavoriteNote.model_validate(f) for f in saved)

        self.songs: dict[str, Song] = {}
        for song_id in list(self.song_order):
            try:
                song = storage.load_song_meta(song_id)
            except FileNotFoundError:
                self.song_order.remove(song_id)
                continue
            if song.status == SongStatus.RECORDING:
                # the in-progress audio buffer was in-memory only and didn't survive the restart
                self.song_order.remove(song_id)
                storage.delete_song(song_id)
                continue
            if song.status in (SongStatus.QUEUED, SongStatus.PROCESSING):
                # the queue is in-memory: a song with its own audio goes back to recorded; a copied song was only a job
                if song.source_song_id is not None:
                    storage.delete_song(song_id)
                    self.song_order.remove(song_id)
                    continue
                if storage.recording_pcm_path(song_id).exists():
                    song.status = SongStatus.RECORDED
                    song.cancellable_processing = False
                    song.processing_progress = None
                    song.processing_message = None
            if song.status == SongStatus.SYNCING:
                # SyncState isn't persisted, so no song can actually be syncing after a restart
                song.status = SongStatus.READY
            self.songs[song_id] = song
        self.persist_show()

        self.rolling_buffer = RollingBuffer()
        self.recording: RecordingWriter | None = None
        self.process_queue: list[str] = []  # song ids waiting for the processing worker, FIFO
        self.recording_song_id: str | None = None

        self.listener_device_name: str | None = None
        self.sync = SyncState()
        self.live_aligner: LiveAligner | None = None
        self.chroma_stream = None  # ChromaStream | None; created fresh per sync target
        self.chroma_resampler = None  # StreamResampler | None; ditto

    # -- persistence --
    def persist_show(self) -> None:
        storage.save_show(
            self.song_order,
            self.acquire_start_range_seconds,
            self.input_gain_db,
            [[f.model_dump() for f in column] for column in self.favorites],
        )

    # -- read helpers --
    def to_show_info(self) -> ShowInfo:
        return ShowInfo(
            songs=[
                SongSummary(
                    id=s.id, name=s.name, status=s.status, duration_seconds=s.duration_seconds,
                    cancellable_processing=s.cancellable_processing,
                )
                for s in (self.songs[sid] for sid in self.song_order)
            ],
            listener=ListenerInfo(device_name=self.listener_device_name),
            sync=self.sync,
            clients=[ClientInfo(device_name=n) for n in ws_manager.manager.device_names()],
            favorites=self.favorites,
            settings=ServerSettings(
                acquire_start_range_seconds=self.acquire_start_range_seconds,
                process_max_seconds=PROCESS_MAX_SECONDS,
                recording_max_seconds=RECORDING_MAX_SECONDS,
                input_gain_db=self.input_gain_db,
            ),
        )

    # -- mutation + broadcast --
    async def broadcast_show(self) -> None:
        await ws_manager.manager.broadcast("show_update", self.to_show_info().model_dump(by_alias=True))

    async def broadcast_song(self, song_id: str) -> None:
        song = self.songs[song_id]
        await ws_manager.manager.broadcast("song_update", song.model_dump(by_alias=True))

    async def save_and_broadcast_song(self, song: Song) -> None:
        self.songs[song.id] = song
        storage.save_song_meta(song)
        await self.broadcast_song(song.id)


state = ServerState()
