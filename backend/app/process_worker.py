"""Subprocess entry point for processing.process_recording, so a cancel can kill Demucs/beat_this mid-run (a thread
can't be interrupted). Progress goes to the parent as `@@PROGRESS <json>` lines on stdout (Demucs prints its own
noise there too, so anything without the prefix is ignored); the result is `@@DONE <duration>` or `@@ERROR <msg>`.

Usage: python -m app.process_worker <song_id> <pcm_song_id> <start_sample> <sample_count>"""
import json
import sys

from . import processing, storage


def _emit(tag: str, payload: str) -> None:
    sys.stdout.write(f"@@{tag} {payload}\n")
    sys.stdout.flush()


def main() -> int:
    song_id, pcm_song_id, start, count = sys.argv[1], sys.argv[2], int(sys.argv[3]), int(sys.argv[4])
    try:
        pcm = storage.read_pcm(pcm_song_id, start, count)
        duration = processing.process_recording(
            song_id, pcm, lambda p, m: _emit("PROGRESS", json.dumps([p, m])), processing.work_dir_for(song_id)
        )
    except Exception as e:  # noqa: BLE001 - reported to the parent
        _emit("ERROR", str(e).replace("\n", " "))
        return 1
    _emit("DONE", repr(duration))
    return 0


if __name__ == "__main__":
    sys.exit(main())
