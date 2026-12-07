import os
from pathlib import Path

DATA_DIR = Path(os.environ.get("SHOWTIME_DATA") or Path(__file__).resolve().parent.parent / "data")
SONGS_DIR = DATA_DIR / "songs"
SHOW_FILE = DATA_DIR / "show.json"

# -- listener -> server audio transport --
CAPTURE_SR = 48000
CAPTURE_CHUNK_SAMPLES = 960  # 20ms @ 48kHz
CAPTURE_CHUNK_BYTES = CAPTURE_CHUNK_SAMPLES * 2  # int16
AUDIO_HEADER_FORMAT = "<II"  # seq: uint32, timestamp: uint32
AUDIO_HEADER_BYTES = 8

# -- rolling buffer --
ROLLING_BUFFER_SECONDS = 61.0  # recording can start up to 60s back; extra second absorbs click latency

# -- recording --
# Takes stream to disk (songs/{id}/recording.pcm), so length is bounded by disk, not RAM; this is a safety stop.
RECORDING_MAX_SECONDS = 4 * 60 * 60
# Demucs holds the whole take in RAM, so only takes up to this long can be processed; longer ones are only for cutting.
PROCESS_MAX_SECONDS = 30 * 60
RECORDING_VIEW_SECONDS = 10 * 60  # clients only draw (and late joiners only fetch) this much of a live take
MIN_FREE_DISK_BYTES = 2 * 1024**3  # warn when a recording starts with less than this free
# only dropped chunks (seq gaps) up to this long are zero-padded; a bigger jump is treated as a stream restart
MAX_GAP_PAD_SECONDS = 60.0

# -- persisted audio --
# libsndfile has no direct bitrate setting; for CBR mono this level yields 96 kbps (0 = max bitrate, <1)
STORAGE_MP3_COMPRESSION_LEVEL = 0.78
# the original mix is also the source for re-trimming and chroma, so it gets 128 kbps (0.65 -> 128 kbps)
ORIGINAL_MP3_COMPRESSION_LEVEL = 0.65

# in-progress takes get a lightweight mono preview so the browser can play/scrub a take far too long to decode
# (~64 kbps; same scale as above)
PREVIEW_MP3_COMPRESSION_LEVEL = 0.87

SONGS_DIR.mkdir(parents=True, exist_ok=True)
