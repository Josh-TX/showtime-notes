"""On-disk layout for a show's songs.

backend/data/
  show.json                        - song order (ids) + show-level settings
  songs/{id}/meta.json              - Song model (name, status, free/timeline notes, duration)
  songs/{id}/recording.pcm          - raw take, mono int16 little-endian at CAPTURE_SR, appended live; deleted once processed
  songs/{id}/preview.mp3            - low-bitrate mono preview of the take, for playing a recorded (unprocessed) song
  songs/{id}/loudness.json          - {"peaks": [...]} coarse loudness trace (LIVE_PEAKS_PER_SECOND) of a recorded song
  songs/{id}/original.mp3           - full mix, transcoded post-processing
  songs/{id}/vocals.mp3
  songs/{id}/novocals.mp3
  songs/{id}/peaks.json             - {"vocals": [...], "novocals": [...]} waveform peaks, one value per pixel-ish step
  songs/{id}/beats.json             - {"beats": [...], "downbeats": [...]} seconds
  songs/{id}/chroma.npy             - precomputed reference chroma features (float32, (n_frames, FEATURE_DIM)), for sync
"""
import json

import numpy as np

from .config import SHOW_FILE, SONGS_DIR
from .models import Song


def song_dir(song_id: str, create: bool = False):
    d = SONGS_DIR / song_id
    if create:
        d.mkdir(parents=True, exist_ok=True)
    return d


def meta_path(song_id: str):
    return song_dir(song_id) / "meta.json"


def audio_path(song_id: str, stem: str):
    return song_dir(song_id) / f"{stem}.mp3"


def recording_pcm_path(song_id: str):
    return song_dir(song_id) / "recording.pcm"


def preview_path(song_id: str):
    return song_dir(song_id) / "preview.mp3"


def loudness_path(song_id: str):
    return song_dir(song_id) / "loudness.json"


def save_loudness(song_id: str, peaks: list[float]) -> None:
    loudness_path(song_id).write_text(json.dumps({"peaks": [round(p, 3) for p in peaks]}))


def load_loudness(song_id: str) -> list[float]:
    p = loudness_path(song_id)
    return json.loads(p.read_text())["peaks"] if p.exists() else []


def read_pcm(song_id: str, start_sample: int = 0, count: int = -1) -> np.ndarray:
    """A range of a song's recording.pcm as mono int16; reads only that range."""
    return np.fromfile(recording_pcm_path(song_id), dtype="<i2", offset=start_sample * 2, count=count)


def peaks_path(song_id: str):
    return song_dir(song_id) / "peaks.json"


def beats_path(song_id: str):
    return song_dir(song_id) / "beats.json"


def chroma_path(song_id: str):
    return song_dir(song_id) / "chroma.npy"


def save_song_meta(song: Song) -> None:
    meta_path(song.id).write_text(song.model_dump_json())


def load_song_meta(song_id: str) -> Song:
    return Song.model_validate_json(meta_path(song_id).read_text())


def delete_song(song_id: str) -> None:
    import shutil

    d = song_dir(song_id)
    if d.exists():
        shutil.rmtree(d)


def copy_song_files(src_id: str, dst_id: str) -> None:
    import shutil

    shutil.copytree(song_dir(src_id), song_dir(dst_id))


def save_peaks(song_id: str, vocals: list[float], novocals: list[float]) -> None:
    peaks_path(song_id).write_text(json.dumps({"vocals": vocals, "novocals": novocals}))


def load_peaks(song_id: str) -> dict:
    p = peaks_path(song_id)
    return json.loads(p.read_text()) if p.exists() else {"vocals": [], "novocals": []}


def save_beats(song_id: str, beats: list[float], downbeats: list[float]) -> None:
    beats_path(song_id).write_text(json.dumps({"beats": beats, "downbeats": downbeats}))


def load_beats(song_id: str) -> dict:
    p = beats_path(song_id)
    return json.loads(p.read_text()) if p.exists() else {"beats": [], "downbeats": []}


def save_chroma(song_id: str, features: np.ndarray) -> None:
    np.save(chroma_path(song_id), features)


def load_chroma(song_id: str) -> np.ndarray:
    return np.load(chroma_path(song_id))


def save_show(
    song_order: list[str], acquire_start_range_seconds: float, input_gain_db: float, favorites: list[list[dict]]
) -> None:
    SHOW_FILE.write_text(json.dumps({
        "songOrder": song_order,
        "acquireStartRangeSeconds": acquire_start_range_seconds,
        "inputGainDb": input_gain_db,
        "favorites": favorites,
    }))


def load_show() -> dict:
    if not SHOW_FILE.exists():
        return {"songOrder": [], "acquireStartRangeSeconds": 20.0, "inputGainDb": 0.0, "favorites": []}
    return json.loads(SHOW_FILE.read_text())
