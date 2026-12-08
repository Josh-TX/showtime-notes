"""Recording -> song processing pipeline: WAV wrap -> Demucs (vocals/no-vocals) + beat_this (beats/downbeats) ->
waveform peaks -> MP3 encode for storage -> reference chroma for sync. Runs off the event loop thread (all of
this is blocking CPU/GPU work); progress is reported back via callback so the caller can broadcast it.

Demucs and beat_this both read WAV natively (torchaudio/soundfile), and the final WAVs are encoded to MP3 via
soundfile's bundled libsndfile for compact, browser-compatible storage/playback - no ffmpeg or system deps.
"""
import json
import wave
from pathlib import Path
from typing import Callable

import numpy as np
import soundfile as sf

from . import chroma, storage
from .config import (
    CAPTURE_SR, DATA_DIR, ORIGINAL_MP3_COMPRESSION_LEVEL, PREVIEW_MP3_COMPRESSION_LEVEL, STORAGE_MP3_COMPRESSION_LEVEL,
)

PEAKS_PER_SECOND = 30
MIN_TRIMMED_SECONDS = 10.0
NORMALIZE_PERCENTILE = 98
# Normalization gain ramps (linearly in dB) with the percentile RMS level: at/below NO_SCALE_BELOW_DB no scaling,
# so quiet stems (e.g. demucs bleed on instrumental songs) stay flat; at/above FULL_SCALE_ABOVE_DB full scaling so
# the percentile reaches 1.0.
NO_SCALE_BELOW_DB = -50.0
FULL_SCALE_ABOVE_DB = -35.0
# The louder stem (by percentile level) always uses its own gain. The quieter stem is "caught up" to the louder
# one's gain as the gap grows, so a stem with only trace bleed isn't blown up to look like real content:
# gap <= CATCHUP_START_DB: own gain; gap >= CATCHUP_FULL_DB: the louder stem's gain; linear (in dB) between.
CATCHUP_START_DB = 6.0
CATCHUP_FULL_DB = 18.0

ProgressCB = Callable[[float, str], None]  # (fraction done, what's happening next)


def _write_wav(path: Path, pcm_int16: np.ndarray, sample_rate: int) -> None:
    with wave.open(str(path), "wb") as f:
        f.setnchannels(1)
        f.setsampwidth(2)
        f.setframerate(sample_rate)
        f.writeframes(pcm_int16.tobytes())


def _load_wav_mono_float(path: Path) -> tuple[np.ndarray, int]:
    import torchaudio

    tensor, sr = torchaudio.load(str(path))
    mono = tensor.mean(dim=0).numpy().astype(np.float32)
    return mono, sr


def _separate_vocals(wav_path: Path, out_dir: Path) -> tuple[Path, Path]:
    import demucs.separate

    demucs.separate.main(["--two-stems", "vocals", "-n", "htdemucs", "-o", str(out_dir), str(wav_path)])
    stem_dir = out_dir / "htdemucs" / wav_path.stem
    return stem_dir / "vocals.wav", stem_dir / "no_vocals.wav"


def _detect_beats(wav_path: Path) -> tuple[list[float], list[float]]:
    import torch
    from beat_this.inference import File2Beats

    device = "cuda" if torch.cuda.is_available() else "cpu"
    f2b = File2Beats(checkpoint_path="final0", device=device)
    beats, downbeats = f2b(str(wav_path))
    return [float(b) for b in beats], [float(d) for d in downbeats]


def _rms(mono: np.ndarray, sr: int) -> np.ndarray:
    bucket = max(1, int(sr / PEAKS_PER_SECOND))
    n_buckets = max(1, len(mono) // bucket)
    trimmed = mono[: n_buckets * bucket].reshape(n_buckets, bucket)
    return np.sqrt(np.mean(np.square(trimmed), axis=1))


def _percentile_db(rms: np.ndarray) -> float | None:
    percentile = float(np.percentile(rms, NORMALIZE_PERCENTILE))
    return 20.0 * np.log10(percentile) if percentile > 0 else None


def _own_gain_db(level_db: float | None) -> float:
    if level_db is None:
        return 0.0
    ramp = (level_db - NO_SCALE_BELOW_DB) / (FULL_SCALE_ABOVE_DB - NO_SCALE_BELOW_DB)
    return min(max(ramp, 0.0), 1.0) * -level_db


def _apply_gain(rms: np.ndarray, gain_db: float) -> list[float]:
    scaled = np.clip(rms * 10.0 ** (gain_db / 20.0), 0.0, 1.0)
    return [round(float(v), 4) for v in scaled]


def _peaks_pair(
    vocals_rms: np.ndarray, novocals_rms: np.ndarray
) -> tuple[list[float], list[float]]:
    """Waveform peaks for both stems; the quieter stem's gain is pulled toward the louder stem's (see CATCHUP_*)."""
    levels = [_percentile_db(vocals_rms), _percentile_db(novocals_rms)]
    own = [_own_gain_db(level) for level in levels]
    if levels[0] is None or levels[1] is None:
        gains = own
    else:
        loud, quiet = (0, 1) if levels[0] >= levels[1] else (1, 0)
        gap = levels[loud] - levels[quiet]
        w = min(max((gap - CATCHUP_START_DB) / (CATCHUP_FULL_DB - CATCHUP_START_DB), 0.0), 1.0)
        gains = list(own)
        gains[quiet] = (1.0 - w) * own[quiet] + w * own[loud]
    return _apply_gain(vocals_rms, gains[0]), _apply_gain(novocals_rms, gains[1])


def _write_mp3(mono: np.ndarray, sr: int, dst_mp3: Path, compression_level: float) -> None:
    with sf.SoundFile(
        str(dst_mp3), "w", samplerate=sr, channels=1, format="MP3", subtype="MPEG_LAYER_III",
        bitrate_mode="CONSTANT", compression_level=compression_level,
    ) as f:
        f.write(mono)


def _encode_mp3(src_wav: Path, dst_mp3: Path, compression_level: float = STORAGE_MP3_COMPRESSION_LEVEL) -> None:
    data, sr = sf.read(str(src_wav), dtype="float32", always_2d=True)
    _write_mp3(data.mean(axis=1), sr, dst_mp3, compression_level)


def work_dir_for(song_id: str) -> Path:
    # under DATA_DIR rather than /tmp, which may be RAM-backed
    return DATA_DIR / f".processing-{song_id}"


def process_recording(song_id: str, pcm_int16: np.ndarray, on_progress: ProgressCB, work_dir: Path) -> float:
    """Blocking; runs in the killable worker subprocess (process_worker). `work_dir` is scratch space the caller
    creates and removes (a killed run can't clean up after itself). Returns the song's duration in seconds. Raises
    on failure (caller handles/broadcasts the error)."""
    tmp_dir = work_dir
    original_wav = tmp_dir / "original.wav"
    _write_wav(original_wav, pcm_int16, CAPTURE_SR)
    duration_seconds = len(pcm_int16) / CAPTURE_SR
    on_progress(0.05, "detecting beats")

    beats, downbeats = _detect_beats(original_wav)
    on_progress(0.1, "splitting vocals and novocals")

    vocals_wav, novocals_wav = _separate_vocals(original_wav, tmp_dir / "separated")
    on_progress(0.75, "computing waveforms")

    vocals_mono, vocals_sr = _load_wav_mono_float(vocals_wav)
    novocals_mono, novocals_sr = _load_wav_mono_float(novocals_wav)
    storage.save_peaks(song_id, *_peaks_pair(_rms(vocals_mono, vocals_sr), _rms(novocals_mono, novocals_sr)))
    storage.save_beats(song_id, beats, downbeats)
    on_progress(0.8, "computing chroma")

    original_mono, original_sr = _load_wav_mono_float(original_wav)
    resampled = _resample(original_mono, original_sr, chroma.SR)
    storage.save_chroma(song_id, chroma.compute_chroma(resampled))
    on_progress(0.85, "compressing audio")

    _encode_mp3(original_wav, storage.audio_path(song_id, "original"), ORIGINAL_MP3_COMPRESSION_LEVEL)
    _encode_mp3(vocals_wav, storage.audio_path(song_id, "vocals"))
    _encode_mp3(novocals_wav, storage.audio_path(song_id, "novocals"))
    on_progress(1.0, "done")

    return duration_seconds


def delete_outputs(song_id: str) -> None:
    """Removes whatever a cancelled/failed process_recording managed to write into the song dir."""
    for path in (
        storage.peaks_path(song_id), storage.beats_path(song_id), storage.chroma_path(song_id),
        *(storage.audio_path(song_id, stem) for stem in ("original", "vocals", "novocals")),
    ):
        path.unlink(missing_ok=True)


def _resample(mono: np.ndarray, src_sr: int, dst_sr: int) -> np.ndarray:
    if src_sr == dst_sr:
        return mono
    duration = len(mono) / src_sr
    n_dst = int(round(duration * dst_sr))
    src_x = np.linspace(0.0, duration, num=len(mono), endpoint=False)
    dst_x = np.linspace(0.0, duration, num=n_dst, endpoint=False)
    return np.interp(dst_x, src_x, mono).astype(np.float32)


def _slice_song(
    src_id: str, out_dir: Path, start_seconds: float, end_seconds: float, on_progress: ProgressCB
) -> tuple[float, float]:
    """Blocking. Writes the [start, end) range of a ready song's stems (as mp3s), peaks, shifted beats and chroma into
    out_dir, recomputing peaks and chroma from the sliced audio. No demucs/beat_this. Returns (new duration, actual
    start) in seconds, the cut being sample-exact on the original mix. Raises ValueError for an invalid range."""
    on_progress(0.05, "reading audio")
    stems = {}
    for stem in ("original", "vocals", "novocals"):
        data, sr = sf.read(str(storage.audio_path(src_id, stem)), dtype="float32", always_2d=True)
        stems[stem] = (data.mean(axis=1), sr)

    orig_sr = stems["original"][1]
    total = len(stems["original"][0])
    start_idx = max(0, int(round(start_seconds * orig_sr)))
    end_idx = min(total, int(round(end_seconds * orig_sr)))
    if (end_idx - start_idx) / orig_sr < MIN_TRIMMED_SECONDS:
        raise ValueError(f"song must be at least {MIN_TRIMMED_SECONDS:g} seconds")
    actual_start, actual_end = start_idx / orig_sr, end_idx / orig_sr

    sliced = {}
    for i, (stem, (mono, sr)) in enumerate(stems.items()):
        on_progress(0.15 + 0.15 * i, f"encoding {stem}")
        piece = mono[int(round(actual_start * sr)) : int(round(actual_end * sr))]
        sliced[stem] = (piece, sr)
        level = ORIGINAL_MP3_COMPRESSION_LEVEL if stem == "original" else STORAGE_MP3_COMPRESSION_LEVEL
        _write_mp3(piece, sr, out_dir / f"{stem}.mp3", level)

    on_progress(0.7, "computing waveforms")
    vocals, vocals_sr = sliced["vocals"]
    novocals, novocals_sr = sliced["novocals"]
    peaks = _peaks_pair(_rms(vocals, vocals_sr), _rms(novocals, novocals_sr))

    on_progress(0.85, "computing chroma")
    original, _ = sliced["original"]
    features = chroma.compute_chroma(_resample(original, orig_sr, chroma.SR))

    old_beats = storage.load_beats(src_id)
    beats = {
        key: [round(t - actual_start, 6) for t in old_beats[key] if actual_start <= t < actual_end]
        for key in ("beats", "downbeats")
    }

    (out_dir / "peaks.json").write_text(json.dumps({"vocals": peaks[0], "novocals": peaks[1]}))
    (out_dir / "beats.json").write_text(json.dumps(beats))
    np.save(out_dir / "chroma.npy", features)
    return (end_idx - start_idx) / orig_sr, actual_start


def trim_song(song_id: str, start_seconds: float, end_seconds: float, on_progress: ProgressCB) -> tuple[float, float]:
    """Blocking. Keeps only [start_seconds, end_seconds) of a ready song's stored audio (see _slice_song). Everything
    is written to a temp dir and swapped in only once all of it succeeded. Returns (new duration, actual start)."""
    import os
    import shutil

    tmp_dir = storage.song_dir(song_id) / ".trim-tmp"
    shutil.rmtree(tmp_dir, ignore_errors=True)
    tmp_dir.mkdir()
    try:
        duration, actual_start = _slice_song(song_id, tmp_dir, start_seconds, end_seconds, on_progress)
        on_progress(0.95, "saving")
        for f in tmp_dir.iterdir():
            os.replace(f, storage.song_dir(song_id) / f.name)
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)
    on_progress(1.0, "done")
    return duration, actual_start


def copy_song_range(
    src_id: str, dst_id: str, start_seconds: float, end_seconds: float, on_progress: ProgressCB
) -> tuple[float, float]:
    """Blocking. Writes [start, end) of ready song src_id into the (new) song dst_id's directory. Returns (duration,
    actual start) in seconds."""
    duration, actual_start = _slice_song(src_id, storage.song_dir(dst_id), start_seconds, end_seconds, on_progress)
    on_progress(1.0, "done")
    return duration, actual_start


def trim_recording(song_id: str, start_seconds: float, end_seconds: float) -> tuple[float, float, list[float]]:
    """Blocking. Keeps only [start, end) of a recorded take's raw PCM and rebuilds its preview.mp3 and loudness trace.
    Files are replaced only after all are built. Returns (new duration, actual start, loudness peaks)."""
    import os

    from .audio_buffer import level_from_samples, LIVE_PEAKS_PER_SECOND

    pcm = storage.read_pcm(song_id)
    start_idx = max(0, int(round(start_seconds * CAPTURE_SR)))
    end_idx = min(len(pcm), int(round(end_seconds * CAPTURE_SR)))
    if (end_idx - start_idx) / CAPTURE_SR < MIN_TRIMMED_SECONDS:
        raise ValueError(f"song must be at least {MIN_TRIMMED_SECONDS:g} seconds")
    piece = pcm[start_idx:end_idx]

    d = storage.song_dir(song_id)
    pcm_tmp, preview_tmp = d / "recording.pcm.tmp", d / "preview.tmp.mp3"
    try:
        piece.astype("<i2", copy=False).tofile(pcm_tmp)
        _write_mp3(piece.astype(np.float32) / 32768.0, CAPTURE_SR, preview_tmp, PREVIEW_MP3_COMPRESSION_LEVEL)
        win = int(CAPTURE_SR / LIVE_PEAKS_PER_SECOND)
        n = len(piece) // win
        peaks = [level_from_samples(w) for w in piece[: n * win].reshape(n, win)]
        os.replace(preview_tmp, storage.preview_path(song_id))
        os.replace(pcm_tmp, storage.recording_pcm_path(song_id))
    finally:
        pcm_tmp.unlink(missing_ok=True)
        preview_tmp.unlink(missing_ok=True)
    return len(piece) / CAPTURE_SR, start_idx / CAPTURE_SR, peaks
