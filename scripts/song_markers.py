"""Add every song of the current song pool to data/song-markers.json (values stay empty).

python scripts/song_markers.py            pool from SoundCloud (needs the API access of the workflow)
python scripts/song_markers.py ID=TITLE … songs named by hand
Filled-in values are never changed.
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from carlecool import song_markers, songpool  # noqa: E402


def main(args):
    if args:
        songs = dict(a.split("=", 1) for a in args)
    else:
        from carlecool.config import Settings
        from carlecool.soundcloud import fetch_tracks
        songs = {str(t.id): t.title for t in fetch_tracks(Settings(), pool=songpool.load())}
    path = song_markers.PATH
    old = json.loads(path.read_text(encoding="utf-8")) if path.exists() else None
    data = song_markers.template(songs, old)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"{len(songs)} songs of the pool, {len(data['songs'])} in the file")


if __name__ == "__main__":
    main(sys.argv[1:])
