"""Audio buffers for the listener's live PCM stream. Both operate on mono int16 samples at
config.CAPTURE_SR; the rolling buffer stays in memory, while a recording streams straight to disk."""
import time

import numpy as np
import soundfile as sf

from . import storage
from .config import CAPTURE_SR, PREVIEW_MP3_COMPRESSION_LEVEL, ROLLING_BUFFER_SECONDS

LIVE_PEAKS_PER_SECOND = 50
_PEAK_WINDOW_SAMPLES = int(CAPTURE_SR / LIVE_PEAKS_PER_SECOND)

FLOOR_DB = -65.0
CEIL_DB = -5.0


def level_from_samples(samples_int16: np.ndarray) -> float:
    """Normalize a chunk of mono int16 samples to a 0-1 loudness level (same dB scale used for the navbar meter)."""
    rms = float(np.sqrt(np.mean(np.square(samples_int16.astype(np.float32))))) / 32768.0
    db = 20.0 * np.log10(rms) if rms > 0 else FLOOR_DB
    return max(0.0, min(1.0, (db - FLOOR_DB) / (CEIL_DB - FLOOR_DB)))


class RollingBuffer:
    """Always-on ring of the most recent live audio (ROLLING_BUFFER_SECONDS): recording pre-roll. Never grows past
    its cap. Tracks the wall-clock time (ms) the newest sample arrived so callers can address audio by wall clock."""

    def __init__(self, seconds: float = ROLLING_BUFFER_SECONDS) -> None:
        self._capacity = int(seconds * CAPTURE_SR)
        self._buf = np.zeros(0, dtype=np.int16)
        self._end_ts_ms = 0.0
        self._total_samples = 0

    def push(self, samples: np.ndarray) -> None:
        self._buf = np.concatenate([self._buf, samples])
        if len(self._buf) > self._capacity:
            self._buf = self._buf[-self._capacity :]
        self._end_ts_ms = time.time() * 1000.0
        self._total_samples += len(samples)

    @property
    def end_ts_ms(self) -> float:
        return self._end_ts_ms

    @property
    def end_peak_index(self) -> int:
        """Absolute index of the newest peaks() window, so clients can line up windows across messages."""
        return self._total_samples // _PEAK_WINDOW_SAMPLES

    def snapshot(self) -> np.ndarray:
        return self._buf.copy()

    def snapshot_from(self, start_ts_ms: float) -> np.ndarray:
        """Audio from the given wall-clock time to the newest sample; clamped to what's buffered."""
        n = len(self._buf)
        back = int(round((self._end_ts_ms - start_ts_ms) / 1000.0 * CAPTURE_SR))
        return self._buf[n - max(0, min(n, back)) :].copy()

    def peaks(self, newest_samples: int | None = None) -> list[float]:
        """Loudness levels (0-1) of consecutive 1/LIVE_PEAKS_PER_SECOND windows, aligned so the last window ends at
        end_ts_ms. With newest_samples, only the windows covering that many of the newest samples."""
        limit = len(self._buf) if newest_samples is None else min(len(self._buf), newest_samples)
        n = max(limit, 0) // _PEAK_WINDOW_SAMPLES
        if n == 0:
            return []
        tail = self._buf[len(self._buf) - n * _PEAK_WINDOW_SAMPLES :]
        return [level_from_samples(w) for w in tail.reshape(n, _PEAK_WINDOW_SAMPLES)]


class RecordingWriter:
    """A single in-progress take, streamed to disk as it arrives so memory stays flat however long the show runs:
    raw int16 PCM appended to recording.pcm (the source for cutting/processing) and a low-bitrate mono preview.mp3
    (so a take too long to decode in the browser can still be played and scrubbed).

    Also keeps the coarse live-amplitude peaks trace (one value per 1/LIVE_PEAKS_PER_SECOND) for clients to render a
    live waveform, since the real vocals/novocals split can only be computed offline; it's saved at stop.
    Lives only on disk + here - a server crash mid-recording is accepted as an acceptable loss."""

    def __init__(self, song_id: str) -> None:
        self._pcm = open(storage.recording_pcm_path(song_id), "wb")
        self._preview = sf.SoundFile(
            str(storage.preview_path(song_id)), "w", samplerate=CAPTURE_SR, channels=1, format="MP3",
            subtype="MPEG_LAYER_III", bitrate_mode="CONSTANT", compression_level=PREVIEW_MP3_COMPRESSION_LEVEL,
        )
        self._samples = 0
        self._peaks: list[float] = []
        self._peak_leftover = np.zeros(0, dtype=np.int16)
        self.last_seq: int | None = None  # of the newest listener chunk, to detect dropped chunks

    def push(self, samples: np.ndarray) -> list[float]:
        """Appends samples; returns the newly completed peaks. Raises OSError if the disk write fails."""
        self._pcm.write(samples.astype("<i2", copy=False).tobytes())
        self._preview.write(samples)
        self._samples += len(samples)

        self._peak_leftover = np.concatenate([self._peak_leftover, samples])
        n = len(self._peak_leftover) // _PEAK_WINDOW_SAMPLES
        if n == 0:
            return []
        windows = self._peak_leftover[: n * _PEAK_WINDOW_SAMPLES].reshape(n, _PEAK_WINDOW_SAMPLES)
        self._peak_leftover = self._peak_leftover[n * _PEAK_WINDOW_SAMPLES :]
        new_peaks = [level_from_samples(w) for w in windows]
        self._peaks.extend(new_peaks)
        return new_peaks

    def close(self) -> None:
        for f in (self._preview, self._pcm):
            try:
                f.close()
            except Exception:
                pass

    @property
    def duration_seconds(self) -> float:
        return self._samples / CAPTURE_SR

    @property
    def peaks(self) -> list[float]:
        return self._peaks

    def peaks_tail(self, max_seconds: float) -> tuple[int, list[float]]:
        """(index of the first returned peak, the newest peaks covering up to max_seconds)."""
        start = max(0, len(self._peaks) - int(max_seconds * LIVE_PEAKS_PER_SECOND))
        return start, self._peaks[start:]
