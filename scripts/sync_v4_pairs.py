"""Sync V4, phase 5: the same production with V4 off and on, measured on the finished MP4.

    python scripts/sync_v4_pairs.py fetch  WORK [--real 12]   clips of the private archive (needs its access)
    python scripts/sync_v4_pairs.py render WORK [--jobs 3] [--only pair|director,…] [--songs DIR]
    python scripts/sync_v4_pairs.py report WORK               table (Markdown) + WORK/report.json
    python scripts/sync_v4_pairs.py join   DIR [--real 12]    one report from several report-*.json; names what is missing
    python scripts/sync_v4_pairs.py blind  WORK               WORK/blind: both versions as A and B, the key apart
    python scripts/sync_v4_pairs.py page   DIR                DIR/index.html: compare A and B, copy the answer
    python scripts/sync_v4_pairs.py votes  DIR --answer "01A 02B 03="    the answer against the key
    python scripts/sync_v4_pairs.py sheet  DIR --only 02-00-B,…          DIR/sheet.jpg: the cover beside stills of both versions
    python scripts/sync_v4_pairs.py mail   DIR --only 02-00-B,…          each new version to the owner, with the sheet (private)

--real N: the first N of 30 fixed pairs (five per director) with the owner's own songs, never the same song twice
(with fewer songs than pairs it stops: a repeated song is no independent vote), and other clips when a theme comes
back. Runs on GitHub (.github/workflows/sync-v4-pairs.yml), because the songs are only loaded there.
--ep instead of --real: the nine Reels of BLUR CLUB (three chapters, variants A, B, C), each with its own song part.
--again DIR (with --ep, then `render --modes on`): the Reels of an earlier comparison once more, from exactly the same
clips, to compare a new look. DIR holds the files of its private release; its V4 half becomes "off", today's version is
"on", and the report says whether the cut stayed the same.

One pair per director through carlecool.main (preview, offline, no mail, no publication): the same
permitted private clips, song and song part; only CARLECOOL_SYNC_V4 differs. Three of the six songs
have a break and a drop at KNOWN times. The songs are synthetic unless --songs names a folder with
<director>.mp3|wav (the owner's own); their events are then unknown and the drop is not judged.

Both versions are measured by the same instruments. The first two are the ones V4 itself plans with, so they show
whether V4 does what it plans, not whether that is right; `ears` and `v3_eye` are the check against that:
  cuts      found in the picture against accents heard in the delivered audio (validation.py)
  planned   movements the edit put on the music (off: only those), found by sync_plan.measure
  visible   EVERY clear movement in the file, planned or not, against the heard accents
  ears      every planned cut against the onsets of three common detectors neither version plans with
  v3_eye    the planned movements found by the detector V3 is judged with in production
  drop      the cut nearest to the known drop (BLUR CLUB: the drop the song analysis found, not one set by ear)
  impulses  what the clips offered, what was planned, dropped, measured, not measurable and left unused
What cannot be measured is listed and never counted as a hit. Videos stay in WORK or go to the private
repository: nothing from the private archive goes into the public repository or an artifact.
"""
import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "scripts")]
POOL = 16
PAIRS = {   # director: (theme, song); breaks and builds in bars, see structure_sweep.song
    "dexter_navy": ("streetball", dict(bpm=96, bars=14, breaks=[(4, 2)])),
    "woodkid": ("boxing", dict(bpm=84, bars=12, groove="sparse")),
    "anthony_mandler": ("california_skate", dict(bpm=100, bars=14)),
    "diamond_visuals": ("grace_grit", dict(bpm=124, bars=17, groove="four", breaks=[(5, 2)], builds=[(6, 1)])),
    "sport": ("basketball", dict(bpm=110, bars=15, breaks=[(4, 2)])),
    "visual_sampling": ("archive_remix", dict(bpm=104, bars=14)),
}
GOALS = {"cut_80": .90, "motion_80": .80, "median_ms": 45, "coverage": .80, "drift_ms": 1000 / 24}
REAL = {    # five themes per director, each with enough clips in the private archive
    "sport": ("running", "basketball", "american_football", "running", "basketball"),
    "woodkid": ("ballet_dance", "boxing", "motorsport", "ocean", "tennis"),
    "dexter_navy": ("streetball", "nightlife_dj", "skate_bmx", "motorsport", "street_culture"),
    "anthony_mandler": ("california_skate", "road_trip", "baseball", "vintage_motorsport", "running"),
    "visual_sampling": ("archive_remix", "infinite_motion", "music_machines", "archive_remix", "infinite_motion"),
    "diamond_visuals": ("grace_grit", "street_sports", "grace_grit", "street_sports", "grace_grit"),
}


EP_DROPS = {"00": (55.79, 73.92), "0x": (33.85, 47.47, 101.93, 105.36), "ff": (59.68, 73.31, 92.79)}
EP_WORLDS = {"ballet": 16, "dance": 8, "club": 8, "light": 4}    # clips on offer, twice what one Reel looks at


def ep_pairs() -> dict:
    """{"01-00-A": {"director", "theme", "turn", "number", "chapter", "variant", "track"}}: the nine Reels of the EP."""
    from carlecool import blur_club
    out = {}
    for code, chapter in blur_club.settings()["chapters"].items():
        for turn, variant in enumerate("ABC"):
            out[f"{len(out) + 1:02d}-{code}-{variant}"] = {
                "director": "diamond_visuals", "theme": blur_club.THEME, "number": len(out) + 1, "turn": turn,
                "chapter": code, "variant": variant, "track": str(chapter["track_id"]), "drops": list(EP_DROPS[code])}
    return out


def ep_clips(clips: dict, pair: dict, records: dict) -> list[str]:
    """Scenes for one Reel of the EP: those that fit its chapter, long ones for a long Reel, films in turn, and other
    ones for each variant."""
    from carlecool import blur_club
    reel, out = blur_club.use(pair["track"], pair["variant"]), []
    try:
        for world, size in EP_WORLDS.items():
            mine = {c: e for c, e in clips.items() if blur_club.group(e) == world}
            if reel["form"] == "long":
                mine = {c: e for c, e in mine.items() if float(e.get("seconds") or 0) >= blur_club.LONG_TAKE_S} or mine
            fits = blur_club.suited(mine, records, reel["scenes"], 3 * size)
            rounds: dict = {}
            order = []
            for c in sorted(fits, key=lambda c: (-float((clips[c].get("dna") or {}).get("quality") or 0), c)):
                film = blur_club.film(clips[c])
                rounds[film] = rounds.get(film, 0) + 1
                order.append((rounds[film], len(order), c))
            order = [c for _, _, c in sorted(order)]
            part = order[pair["turn"] * size:(pair["turn"] + 1) * size]
            out += (part + [c for c in order if c not in part])[:size]
    finally:
        blur_club.reset()
    return out


def real_pairs(count: int) -> dict:
    """{"01-sport": {"director", "theme", "turn", "number"}}: round by round, one pair per director."""
    out = {}
    for turn in range(5):
        for director, names in REAL.items():
            number = len(out) + 1
            if number <= count:
                out[f"{number:02d}-{director}"] = {"director": director, "theme": names[turn], "number": number,
                                                   "turn": names[:turn].count(names[turn])}
    return out


def pairs_of(work: Path) -> dict:
    """{pair: (director, theme)}: the real pairs of this folder, else the six synthetic ones."""
    path = work / "pairs.json"
    if path.is_file():
        return {n: (p["director"], p["theme"]) for n, p in json.loads(path.read_text()).items()}
    return {d: (d, theme) for d, (theme, _) in PAIRS.items()}


def wanted(names, only: str) -> list[str]:
    chosen = {x for x in only.split(",") if x}      # "02-woodkid", "sport", "0x" (a chapter)
    return [n for n in names if not chosen or chosen & {n, n.split("-", 1)[-1], *n.split("-")[1:2]}]


def permitted(clips: dict, director: str, theme: str, turn: int = 0) -> list[str]:
    """The same consent and theme rules as scene_store.hydrate; best quality first, films in turn.
    turn: the next clips of the same order, for a theme that comes back (from the start when they run out)."""
    from carlecool import grace_grit
    from carlecool.scene_store import source_of
    fits = [c for c, e in clips.items() if e.get("private_scene") is True and e.get("consent") is True
            and e.get("source") == "upload" and (
                (e["director"], e["theme"]) == (director, theme) or [director, theme] in e.get("shared_archive_routes", ())
                or (theme == grace_grit.THEME and director in grace_grit.DIRECTORS and grace_grit.group(e)))]
    fits.sort(key=lambda c: (-float((clips[c].get("dna") or {}).get("quality") or 0), c))
    groups = sorted({str(grace_grit.group(clips[c])) for c in fits}) if theme == grace_grit.THEME else ["all"]
    out = []
    for g in groups:      # GRACE & GRIT needs both groups, 70 / 30
        rest = [c for c in fits if g == "all" or str(grace_grit.group(clips[c])) == g]
        rounds: dict = {}
        order = []
        for c in rest:
            film = source_of(clips[c]) or c
            rounds[film] = rounds.get(film, 0) + 1
            order.append((rounds[film], len(order), c))
        size = POOL if g == "all" else 12
        order = [c for _, _, c in sorted(order)]
        part = order[turn * size:(turn + 1) * size]
        out += part if len(part) == size else (part + [c for c in order if c not in part])[:size]
    return out


def _one_token():
    """A session that asks SoundCloud for its token once: production needs the same small quota."""
    import requests

    class Once(requests.Session):
        token = None

        def post(self, *args, **kw):
            self.token = self.token or super().post(*args, **kw)
            return self.token
    return Once()


def load_songs(work: Path, pairs: dict, total: int) -> None:
    """The owner's songs, one per pair: the song pool first, then his newest uploads. No title is printed."""
    from carlecool import songpool
    from carlecool.audio import locate_original
    from carlecool.config import Settings
    from carlecool.soundcloud import fetch_tracks
    once = _one_token()
    (work / "songs").mkdir(parents=True, exist_ok=True)
    if all("chapter" in pair for pair in pairs.values()):
        from carlecool import blur_club
        tracks = {str(t.id): t for t in fetch_tracks(Settings(), once, blur_club.song_pool())}
        for name, pair in pairs.items():      # the song of its chapter and no other
            found = Path(locate_original(tracks[pair["track"]], work / "songs" / f"{name}.mp3"))
            if found != work / "songs" / f"{name}.mp3":
                shutil.copy(found, work / "songs" / f"{name}{found.suffix}")
            pair["song"] = pair["track"]
        return
    tracks = {t.id: t for t in [*fetch_tracks(Settings(), once, songpool.load()), *fetch_tracks(Settings(), once)]}
    ids = list(tracks)
    for name, pair in pairs.items():
        # its own song; without a usable file the next one that belongs to no other pair (the jobs do not see each other)
        for i in range(pair["number"] - 1, len(ids), total):
            try:
                found = Path(locate_original(tracks[ids[i]], work / "songs" / f"{name}.mp3"))
            except Exception as exc:
                print(f"{name}: song {i + 1} not available ({type(exc).__name__})")
                continue
            if found != work / "songs" / f"{name}.mp3":
                shutil.copy(found, work / "songs" / f"{name}{found.suffix}")
            pair.update(song=i + 1, track=str(ids[i]))      # the place in the list changes with every upload, the id does not
            break
        else:
            raise RuntimeError(f"{name}: no song of its own among {len(ids)} for {total} pairs")
    print(f"{len(ids)} songs, used: " + ", ".join(f"{n} song {p['song']}" for n, p in pairs.items()))


def earlier(folder: Path, work: Path, pairs: dict) -> dict:
    """{pair: its clips} of an earlier comparison; its V4 half is laid into WORK as the "off" half."""
    key = {k["pair"]: (n, k["blind_key"]) for p in folder.glob("key-*.json") for n, k in json.loads(p.read_text()).items()}
    chosen: dict = {}
    for path in folder.glob("*/pool.json"):
        chosen.update({n: c for n, c in json.loads(path.read_text())["chosen"].items() if n in pairs})
    for name in pairs:
        if name not in key or name not in chosen:
            raise SystemExit(f"{name}: not in the earlier comparison")
        number, letters = key[name]
        logs = next(folder.glob(f"*/{name}_on"))
        half = work / f"{name}_off"
        half.mkdir(parents=True, exist_ok=True)
        shutil.copy(folder / f"{number}-{next(x for x, v in letters.items() if v == 'new')}.mp4", half / "reel.mp4")
        for file in ("meta.json", "log.txt"):
            shutil.copy(logs / file, half / file)
    return chosen


def same_cut(old: dict, new: dict) -> bool:
    """The same clips, moments and cut times in both versions."""
    def plan(meta):
        ids = meta.get("video_ids") or []
        return [(ids[s["source_index"]], *(round(float(s.get(k) or 0), 2) for k in ("source_offset", "duration"))) for s in meta["edit_plan"]]
    return plan(old) == plan(new) and [round(t, 2) for t in old["cut_times"]] == [round(t, 2) for t in new["cut_times"]]


def fetch(work: Path, real: int = 0, only: str = "", first: int = 1, ep: bool = False, again: Path | None = None) -> None:
    from carlecool import scene_store
    if real or ep:
        pairs = ep_pairs() if ep else real_pairs(real)
        pairs = {n: pairs[n] for n in wanted(pairs, only) if pairs[n]["number"] >= first}
        work.mkdir(parents=True, exist_ok=True)
        load_songs(work, pairs, real)
        (work / "pairs.json").write_text(json.dumps(pairs, indent=1))
    else:
        pairs = {d: {"director": d, "theme": theme, "turn": 0} for d, (theme, _) in PAIRS.items()}
    client, bucket, clips = scene_store.runtime()
    (work / "clips").mkdir(parents=True, exist_ok=True)
    records = scene_store.motion()
    if again:
        chosen = earlier(again, work, pairs)
        gone = {c for part in chosen.values() for c in part if (clips.get(c) or {}).get("consent") is not True}
        if gone:        # taken back since then: never used again, and another clip would be another film
            raise SystemExit(f"{len(gone)} clips of the earlier comparison are no longer released")
    else:
        chosen = {n: ep_clips(clips, p, records) if "chapter" in p else permitted(clips, p["director"], p["theme"], p["turn"])
                  for n, p in pairs.items()}
    ids = sorted(set().union(*chosen.values()))

    def get(cid):
        target = work / "clips" / f"{cid}.mp4"
        if not target.exists():
            part = target.with_suffix(".part")
            client.download_file(bucket, scene_store.PREFIX + f"clips/{cid}.mp4", str(part))
            if hashlib.sha256(part.read_bytes()).hexdigest() != clips[cid]["sha256"]:
                raise ValueError("Private clip integrity check failed")
            part.replace(target)
    with ThreadPoolExecutor(6) as pool:
        list(pool.map(get, ids))
    (work / "pool.json").write_text(json.dumps({"chosen": chosen, "clips": {c: clips[c] for c in ids},
                                                "records": {c: records[c] for c in ids if c in records}}))
    print({d: len(c) for d, c in chosen.items()}, f"{len(ids)} clips")


def child(work: Path, name: str) -> None:
    """One production whose private archive is exactly the fixed pool of this pair."""
    from carlecool import clip_motion, main, scene_store
    pool = json.loads((work / "pool.json").read_text())
    clips = {c: pool["clips"][c] for c in pool["chosen"][name]}

    class Store:
        def download_file(self, bucket, key, target):
            shutil.copy(work / "clips" / key.rsplit("/", 1)[-1], target)
    records = {c: r for c, r in pool["records"].items() if c in clips}
    clip_motion.register(records.values())
    scene_store.runtime = lambda: (Store(), "local", clips)
    scene_store.motion = lambda: records
    # the offline switch (kept: it also blocks every mail) expects the small test size at the final
    # check; these masters have the production size and are checked against it
    from carlecool import quality_gate
    inspect = quality_gate.inspect_reel

    def full_size(*args, **kw):
        os.environ.pop("CARLECOOL_OFFLINE_SMOKE")
        try:
            return inspect(*args, **kw)
        finally:
            os.environ["CARLECOOL_OFFLINE_SMOKE"] = "1"
    quality_gate.inspect_reel = full_size
    # a Reel of the EP that misses a must-have is never delivered; here it is measured all the same, and the report says so
    quality_gate.refuse = lambda items: None
    # one draw for both halves of a pair: colour world, experiment and format come from this run key
    import hashlib
    import secrets
    secrets.token_hex = lambda n=8: hashlib.sha256(("pair " + name).encode()).hexdigest()[:2 * n]
    main.process(False)


def render(job) -> str:
    work, name, mode, songs = job
    director, theme = pairs_of(work)[name]
    pair = json.loads((work / "pairs.json").read_text())[name] if (work / "pairs.json").is_file() else {}
    song = pair["track"] if "chapter" in pair else "1000"      # BLUR CLUB knows its chapter by the song
    out = work / f"{name}_{mode}"
    shutil.rmtree(out, ignore_errors=True)
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        for folder in ("assets/audio", "assets/stock", "data"):
            (root / folder).mkdir(parents=True)
        source = work / f"{name}.wav"
        if songs:
            source = next(p for p in (songs / f"{name}{s}" for s in (".mp3", ".wav", ".flac", ".m4a")) if p.is_file())
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(source), "-vn", "-c:a", "libmp3lame", "-b:a", "256k",
                        str(root / f"assets/audio/{song}.mp3")], check=True)
        (root / "assets/stock/manifest.json").write_text(json.dumps({"clips": []}))
        (root / "data/tracks.json").write_text(json.dumps([{
            "id": song, "title": "TEST AUDIO", "permalink_url": "https://soundcloud.com/carlecool",
            "created_at": "2026-11-15T00:00:00Z", "genre": "Electronic"}]))
        (root / "data/state.json").write_text(json.dumps({"published": [], "pending": None}))
        (root / "data/preview-history.json").write_text(json.dumps({"version": 1, "previews": []}))
        env = {k: v for k, v in os.environ.items() if not k.startswith(("GITHUB_", "GH_", "FOOTAGE_", "CARLECOOL_"))}
        env.update(CARLECOOL_OFFLINE_SMOKE="1", CARLECOOL_WIKIMEDIA="off", CARLECOOL_PEERTUBE="off",
                   CARLECOOL_OPENVERSE="off", CARLECOOL_ARCHIVES="off", CARLECOOL_SEMANTIC="off",
                   CARLECOOL_MATERIAL_CHECK="off", CARLECOOL_PRIVATE_SCENES="on", CARLECOOL_STYLE=director,
                   CARLECOOL_THEME=theme, CARLECOOL_TREND_VARIANT="off",
                   CARLECOOL_PIPELINE="cinematic",      # as every scheduled Reel (daily-reel.yml): it plans the cuts
                   CARLECOOL_TITLE_CARD="off", REEL_SECONDS="20", CARLECOOL_LENGTH="long", REEL_WIDTH="1080",
                   REEL_HEIGHT="1920",
                   COVERR_API_KEY="", PIXABAY_API_KEY="", SOUNDCLOUD_CLIENT_ID="", SOUNDCLOUD_CLIENT_SECRET="",
                   PUBLISH_ENABLED="false", CARLECOOL_SYNC_V4=mode, PYTHONPATH=str(ROOT), PYTHONHASHSEED="0",
                   # two productions that start together must not share librosa's compiled code: written by both
                   # at once it made every later one end without a word (run 52088601513, 6 of 12 pairs)
                   NUMBA_CACHE_DIR=str(root / "numba"), PYTHONFAULTHANDLER="1", PYTHONUNBUFFERED="1")
        if "chapter" in pair:
            env["CARLECOOL_VARIANT"] = pair["variant"]
        if not songs:
            env["CARLECOOL_EXCERPT"] = "start"  # their events are known from the start; a real song: as in production
        done = subprocess.run([sys.executable, str(Path(__file__).resolve()), "child", str(work), "--only", name],
                              cwd=root, env=env, capture_output=True, text=True)
        out.mkdir(parents=True)
        (out / "log.txt").write_text(done.stdout + "\n" + done.stderr)
        if done.returncode:
            return f"{name} {mode}: FAILED (exit {done.returncode}), see log.txt"
        shutil.copy(root / f"output/carlecool_{song}.mp4", out / "reel.mp4")
        shutil.copy(root / "output/reel_metadata.json", out / "meta.json")
    return f"{name} {mode}: ok"


def ears(video: Path, cuts: list, duration: float, count: int) -> dict:
    """{ear: [cuts within 80 ms, what chance alone would reach]} with onsets of common detectors that neither version
    plans with; each gives its `count` strongest, as many as V4's ear hears, so that none wins by hearing more."""
    import librosa
    import numpy as np
    from scipy.signal import find_peaks
    rate, hop = 22050, 128
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(video), "-ac", "1", "-ar", str(rate), "-f", "f32le", "-"],
                         capture_output=True, check=True).stdout
    y = np.frombuffer(raw, np.float32)
    percussive = librosa.decompose.hpss(librosa.stft(y, n_fft=1024, hop_length=hop))[1]
    level = np.log(librosa.feature.rms(y=y, frame_length=512, hop_length=hop)[0] + 1e-4)
    curves = {"flux": librosa.onset.onset_strength(y=y, sr=rate, hop_length=hop),
              "percussive": librosa.onset.onset_strength(S=librosa.amplitude_to_db(np.abs(percussive)), sr=rate, hop_length=hop),
              "energy": np.maximum(0, np.diff(level, prepend=level[0]))}
    out = {}
    for name, curve in curves.items():
        peaks = find_peaks(curve, distance=int(.12 * rate / hop))[0]
        onsets = peaks[np.argsort(-curve[peaks])][:count] * hop / rate

        def near(times):
            return np.array([np.min(np.abs(onsets - t)) if len(onsets) else 9.0 for t in times]) <= .08
        out[name] = [int(near(cuts).sum()), round(float(near(np.arange(0, duration, .005)).mean()), 3)]
    return out


def measure(folder: Path, truth: list, records: dict) -> dict:
    from carlecool import clip_motion, sync_plan, validation
    try:
        from carlecool.reel_check import measure_sync  # its place once render.py is split up (docs/architecture.md)
    except ImportError:
        from carlecool.render import measure_sync
    meta = json.loads((folder / "meta.json").read_text())
    video, v = folder / "reel.mp4", meta["v3"]["validation"]
    facts, cuts = meta.get("reel_facts") or {}, meta["cut_times"]
    # Both halves with the same eye and the same ear: while rendering, V3 is judged by a coarser ear than V4
    # (validation.measure, dense), which is no comparison. Cuts off the beat on purpose count for both.
    # It is the ear V4 plans with. `ears` below asks others.
    accents = validation.band_accents(validation.decode_audio(video))
    heard = [t for t, _ in accents]
    same = validation.measure(video, fps=24, planned_cuts=cuts, music_events=[], motion=None, planned_holds=[],
                              planned_length=float(meta["duration"]), audible=accents, dense=True)
    planned = sync_plan.measure(video, meta.get("sync_points") or [], cuts) or {}
    errors = [round(e, 1) for e in validation.errors_to_plan(planned.get("found_s") or [], planned.get("planned_s") or [], heard)]
    frames, times = clip_motion.decode(video)
    times = times - times[0]
    fresh = clip_motion.fresh_frames(frames, between=True)
    mid, speed, error, _ = clip_motion.motion(frames[fresh], times[fresh])
    edges = [c - 0.5 / 24 for c in cuts]
    seen = [i["t"] for i in clip_motion.impulses(mid, clip_motion.smooth(mid, speed, edges), edges, error)
            if i["strength"] >= sync_plan.MIN_STRENGTH]
    off = [min((abs(t - a) for a in heard), default=9.0) for t in seen]
    start = float(facts.get("excerpt_start") or 0.0)
    drops = [t - start for k, t in truth if k == "drop" and 0.5 < t - start < meta["duration"] - 0.5]
    found = same.get("cuts_found_s") or []
    ids = meta.get("video_ids") or []
    used = sorted({ids[s["source_index"]] for s in meta["edit_plan"] if s["source_index"] < len(ids)})
    points = [float(p) for p in meta.get("sync_points") or []]
    ep = dict(facts.get("ep") or {})
    if ep:      # did its carrying effect really show in the picture?
        ep["shown"] = [e.get("verified") for e in ((meta["v3"].get("sampling") or {}).get("effects") or ())]
    unused = [o for t, o in zip(seen, off) if min((abs(t - p) for p in points), default=9.0) > .08]
    # how much of the Reel lies within 80 ms of a heard accent: what chance alone would reach
    grid = [k / 1000 for k in range(0, int(meta["duration"] * 1000), 5)]
    chance = sum(any(abs(t - a) <= .08 for a in heard) for t in grid) / len(grid)
    return {"duration": round(meta["duration"], 2), "excerpt_start": start, "shots": len(cuts) + 1,
            "clips": used,
            "cut_80": same.get("cut_sync_within_80ms"), "cut_median_ms": same.get("cut_sync_median_abs_ms"),
            "cut_coverage": same.get("cut_measurement_coverage"),
            "cuts": len(cuts), "ears": ears(video, cuts, float(meta["duration"]), len(heard)),
            "planned": len(points), "planned_measured": len(errors), "planned_errors_ms": errors,
            "v3_eye": _v3_eye(measure_sync(video, points, 24, cuts)),
            "impulses": {
                "offered": sum(i["strength"] >= sync_plan.MIN_STRENGTH for c in used
                               for i in (records.get(c) or {}).get("impulses") or ()),
                "planned": len(points), "dropped": (facts.get("sync") or {}).get("motion_dropped") or {},
                "measured": len(errors), "not_measurable": len(points) - len(errors),
                "unused": len(unused), "unused_on_accent": sum(o <= .08 for o in unused)},
            "drift_ms": v.get("audio_drift_ms"), "audio_offset_ms": v.get("audio_offset_vs_plan_ms"),
            "visible": len(seen), "visible_80": sum(o <= .08 for o in off), "chance": round(chance, 3),
            # no visible change at the drop (two similar pictures): not measured, never the next cut instead
            "drop_error_ms": [round((near - d) * 1000) for d in drops
                              if (near := min(found, key=lambda c: abs(c - d), default=9e9)) and abs(near - d) <= .12],
            "drop_planned_ms": [round((min(cuts, key=lambda c: abs(c - d)) - d) * 1000) for d in drops],
            "drops": len(drops), "ep": ep, "coherence": meta.get("coherence"),
            "must": None if not meta.get("must_haves") else {i["item"]: i["ok"] for i in meta["must_haves"]},
            "must_missed": [f"{i['item']}: {i['detail']}" for i in meta.get("must_haves") or () if not i["ok"]],
            "repair": meta.get("gate_repair"), "true_peak": (v.get("audio") or {}).get("true_peak_dbfs"),
            "lufs": (v.get("audio") or {}).get("integrated_lufs"), "loop_old_ms": v.get("loop_audio_error_ms"),
            "twice": v.get("twice"),
            "violations": (v.get("verdict") or {}).get("violations"), "unmeasured": (v.get("verdict") or {}).get("unmeasured")}


def _v3_eye(check: dict | None) -> list[int]:
    """[movements found, of these within 80 ms]"""
    found = (check or {}).get("errors_ms") or []
    return [len(found), sum(abs(e) <= 80 for e in found)]


def report(work: Path, known: bool = True) -> dict:
    import statistics
    import structure_sweep
    rows, missing, records = {}, {}, json.loads((work / "pool.json").read_text())["records"]
    info = json.loads((work / "pairs.json").read_text()) if (work / "pairs.json").is_file() else {}
    for d, (director, theme) in pairs_of(work).items():
        without = [m for m in ("off", "on") if not (work / f"{d}_{m}/meta.json").is_file()]
        if without:
            missing[d] = without
        else:
            truth = structure_sweep.song(**PAIRS[director][1])[1] if known else [
                ("drop", t) for t in info.get(d, {}).get("drops") or ()]
            rows[d] = {"theme": theme, **{m: measure(work / f"{d}_{m}", truth, records) for m in ("off", "on")}}
            both = [set(rows[d][m].pop("clips")) for m in ("off", "on")]  # no clip names in the report
            rows[d]["clips"] = {"off": len(both[0]), "on": len(both[1]), "shared": len(both[0] & both[1])}
            rows[d]["same_cut"] = same_cut(*(json.loads((work / f"{d}_{m}/meta.json").read_text()) for m in ("off", "on")))
    result = {"pairs": rows, "missing": missing, **summary(rows)}
    (work / "report.json").write_text(json.dumps(result, indent=1))
    table(result)
    return result


def summary(rows: dict) -> dict:
    """All pairs together, and how many Reels reach each goal on their own."""
    import statistics

    def total(m):
        r = [x[m] for x in rows.values()]
        errors = [abs(e) for x in r for e in x["planned_errors_ms"]]
        planned = sum(x["planned"] for x in r)
        rated = [x for x in r if x["cut_80"] is not None]
        covered = [x["cut_coverage"] for x in r if x["cut_coverage"] is not None]
        drift = [max(abs(x["drift_ms"]), abs(x["audio_offset_ms"] or 0.0)) for x in r if x["drift_ms"] is not None]
        cuts = sum(x["cuts"] for x in r)
        goals = [{"cuts": (x["cut_80"] or 0) >= GOALS["cut_80"], "cut_coverage": (x["cut_coverage"] or 0) >= GOALS["coverage"],
                  "movements": bool(x["planned_errors_ms"]) and
                  sum(abs(e) <= 80 for e in x["planned_errors_ms"]) >= GOALS["motion_80"] * x["planned"],
                  "drift": x["drift_ms"] is not None and
                  max(abs(x["drift_ms"]), abs(x["audio_offset_ms"] or 0.0)) <= GOALS["drift_ms"]} for x in r]
        return {"reels": len(r), "cut_80": round(statistics.mean(x["cut_80"] for x in rated), 3) if rated else None,
                "cut_median_ms": round(statistics.median(x["cut_median_ms"] for x in rated), 1) if rated else None,
                "cut_coverage": round(statistics.mean(covered), 3) if covered else None,
                "planned": planned, "measured": len(errors),
                "coverage": round(len(errors) / planned, 3) if planned else None,
                "motion_80": round(sum(e <= 80 for e in errors) / len(errors), 3) if errors else None,
                "median_ms": statistics.median(errors) if errors else None,
                "without_movement": sum(not x["planned"] for x in r),
                "drift_max_ms": max(drift) if drift else None, "drift_unmeasured": len(r) - len(drift),
                "impulses": {k: sum(x["impulses"][k] for x in r) for k in
                             ("offered", "planned", "measured", "not_measurable", "unused", "unused_on_accent")},
                "dropped": sum(sum(x["impulses"]["dropped"].values()) for x in r),
                "visible": sum(x["visible"] for x in r), "visible_80": sum(x["visible_80"] for x in r),
                "visible_chance": round(sum(x["chance"] * x["visible"] for x in r) / max(1, sum(x["visible"] for x in r)), 3),
                "cuts": cuts,       # {ear: [cuts within 80 ms, expected by chance]}
                "ears": {e: [sum(x["ears"][e][0] for x in r), round(sum(x["ears"][e][1] * x["cuts"] for x in r), 1)]
                         for e in (r[0]["ears"] if r else ())},
                "v3_eye": [sum(x["v3_eye"][k] for x in r) for k in (0, 1)],
                "drop_error_ms": [e for x in r for e in x["drop_error_ms"]],
                "must": {k: sum(bool(x["must"][k]) for x in r if x.get("must")) for k in ("text", "sound", "cuts", "loop")}
                | {"all": sum(all(x["must"].values()) for x in r if x.get("must")), "reels": sum(bool(x.get("must")) for x in r)},
                "reached": {**{k: sum(g[k] for g in goals) for k in ("cuts", "cut_coverage", "movements", "drift")},
                            "all": sum(all(g.values()) for g in goals)}}
    return {"off": total("off"), "on": total("on"), "goals": GOALS}


def join(folder: Path, real: int = 0, first: int = 1, ep: bool = False) -> dict:
    """One report from the reports of several jobs (report-*.json). A job that died left no report: its pairs are
    known from the plan (real, first) and are named too."""
    rows, missing = {}, {}
    for path in sorted(folder.glob("report-*.json")):
        part = json.loads(path.read_text())
        rows.update(part["pairs"])
        missing.update(part.get("missing") or {})
    if not rows:
        raise SystemExit("No report to join")
    missing.update({n: ["off", "on"] for n, p in (ep_pairs() if ep else real_pairs(real)).items() if p["number"] >= first and n not in rows and n not in missing})
    result = {"pairs": dict(sorted(rows.items())), "missing": dict(sorted(missing.items())), **summary(rows)}
    (folder / "report.json").write_text(json.dumps(result, indent=1))
    table(result)
    return result


def table(result: dict) -> None:
    import statistics

    def pct(x):
        return "–" if x is None else f"{100 * x:.0f} %"
    print("| Pair | Shots | Cuts ±80 ms | Coverage of the cuts | Movements planned → measured | of these ±80 ms | Median "
          "| visible movements on an accent | Drop |")
    print("|---|---|---|---|---|---|---|---|---|")
    rows = result["pairs"]
    for d, x in [*rows.items(), ("**all**", {m: result[m] for m in ("off", "on")})]:
        def both(f):
            return f"{f(x['off'])} → {f(x['on'])}"

        def hits(r):
            e = r.get("planned_errors_ms")
            return pct(r["motion_80"]) if e is None else pct(sum(abs(v) <= 80 for v in e) / len(e)) if e else "–"

        def med(r):
            e = r.get("planned_errors_ms")
            m = r["median_ms"] if e is None else statistics.median(abs(v) for v in e) if e else None
            return "–" if m is None else f"{m:.0f} ms"

        def drop(r):
            return ", ".join(f"{e:+d} ms" for e in r["drop_error_ms"]) or ("not measurable" if r.get("drops") else "–")
        print(f"| {d} | {both(lambda r: r.get('shots', ''))} | {both(lambda r: pct(r['cut_80']))} | "
              + both(lambda r: pct(r["cut_coverage"])) + " | "
              + both(lambda r: f"{r['planned']}/{r.get('planned_measured', r.get('measured'))}")
              + f" | {both(hits)} | {both(med)} | " + both(lambda r: f"{r['visible_80']}/{r['visible']}")
              + f" | {both(drop)} |")
    print("\n| Every planned cut within 80 ms, heard by another ear | off | on |\n|---|---|---|")
    for e in result["on"]["ears"]:
        print(f"| {e} | " + " | ".join(f"{result[m]['ears'][e][0]} of {result[m]['cuts']} (chance {result[m]['ears'][e][1]:.0f})"
                                       for m in ("off", "on")) + " |")
    print("| planned movements found by V3's eye, of these ±80 ms | "
          + " | ".join(f"{result[m]['v3_eye'][0]} of {result[m]['planned']}, {result[m]['v3_eye'][1]}" for m in ("off", "on")) + " |\n")
    if result["on"].get("must", {}).get("reels"):
        print("| Must-haves of the EP (V4 on) | text | sound | cuts | loop | true peak | LUFS | old loop measure | movements |")
        print("|---|---|---|---|---|---|---|---|---|")
        for d, x in rows.items():
            r = x["on"]
            print(f"| {d} | " + " | ".join("yes" if r["must"][k] else "**no**" for k in ("text", "sound", "cuts", "loop"))
                  + f" | {r['true_peak']} | {r['lufs']} | {r['loop_old_ms']} ms | {r['visible_80']}/{r['visible']} |")
        print()
        for d, x in rows.items():
            for m in ("off", "on"):
                if x[m].get("must_missed") or x[m].get("repair"):
                    print(f"{d} {m}: missed {x[m]['must_missed']}; repair {x[m]['repair']}")
        print()
    for d, without in (result.get("missing") or {}).items():
        print(f"{d}: NOT PRODUCED ({', '.join(without)}), not part of any number above")
    for d, x in rows.items():
        if x["on"].get("ep"):
            print(f"{d}: carrying effect {x['on']['ep'].get('carry') or 'none planned'}; seen in the picture: "
                  f"off {x['off']['ep']['shown']}, on {x['on']['ep']['shown']}")
        same = x["off"]["excerpt_start"] == x["on"]["excerpt_start"] and x["off"]["duration"] == x["on"]["duration"]
        print(f"{d}: same song part and length: {same}; same cut: {x.get('same_cut')}; shared clips {x['clips']['shared']} of {x['clips']['off']}/"
              f"{x['clips']['on']}; not passed off {x['off']['violations']} on {x['on']['violations']};"
              f" not measured on {x['on']['unmeasured']}")
    print(json.dumps({m: result[m] for m in ("off", "on")}, indent=1))


# ---- the owner's comparison: which version is which stays apart from the videos
def blind(work: Path) -> dict:
    import secrets
    out = work / "blind"
    out.mkdir(exist_ok=True)
    info = json.loads((work / "pairs.json").read_text()) if (work / "pairs.json").is_file() else {}
    key = {}
    for k, name in enumerate(pairs_of(work), 1):
        if not all((work / f"{name}_{m}/reel.mp4").is_file() for m in ("off", "on")):
            continue
        number = f"{info.get(name, {}).get('number', k):02d}"
        order = ["off", "on"] if secrets.randbelow(2) else ["on", "off"]
        for letter, mode in zip("AB", order):
            subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(work / f"{name}_{mode}/reel.mp4"), "-map", "0:v:0",
                            "-map", "0:a:0", "-c", "copy", "-map_metadata", "-1", "-movflags", "+faststart",
                            str(out / f"{number}-{letter}.mp4")], check=True)
        key[number] = {"pair": name, "song": info.get(name, {}).get("song", name),
                       "blind_key": {letter: {"off": "old", "on": "new"}[mode] for letter, mode in zip("AB", order)}}
    if key:
        (out / f"key-{'-'.join(key)}.json").write_text(json.dumps(key, indent=1))
    print(f"{len(key)} pairs prepared for the comparison")
    return key


def halves(folder: Path, only: str) -> dict:
    """{pair: {"old": (video, meta), "new": (video, meta)}} of a finished comparison that lies in `folder` (the files of
    its release, the logs unpacked below it). The new version is the V4 half, the old one the half it was compared with."""
    out = {}
    for path in sorted(folder.glob("key-*.json")):
        for number, entry in json.loads(path.read_text()).items():
            if entry["pair"] in only.split(","):
                out[entry["pair"]] = {v: (folder / f"{number}-{letter}.mp4", json.loads(next(folder.glob(
                    f"*/{entry['pair']}_{'on' if v == 'new' else 'off'}/meta.json")).read_text()))
                    for letter, v in entry["blind_key"].items()}
    missing = set(filter(None, only.split(","))) - set(out)
    if missing or not out:
        raise SystemExit(f"Not in this comparison: {', '.join(sorted(missing)) or 'no pair named'}")
    return dict(sorted(out.items()))


def sheet(folder: Path, only: str, stills: int = 7) -> Path:
    """The cover with its palette, and for each Reel the same moments before and after."""
    from io import BytesIO
    from PIL import Image, ImageDraw

    from carlecool import blur_club, hooktext
    doc = blur_club.settings()
    reels, w, h, gap = halves(folder, only), 216, 384, 12
    left, line = 620, h + 34
    page = Image.new("RGB", (left + stills * (w + gap) + gap, 2 * len(reels) * line + 40), "#101014")
    draw, font, small = ImageDraw.Draw(page), hooktext._font(26), hooktext._font(18)
    with Image.open(ROOT / doc["look"]["cover"]["file"]) as cover:
        page.paste(cover.convert("RGB").resize((left - 2 * gap, left - 2 * gap), Image.LANCZOS), (gap, 40))
    y = left + 40
    for part in ("background", "light", "typography", "urban"):
        for name, colour in doc["look"]["palette"][part].items():
            draw.rectangle((gap, y, gap + 70, y + 34), fill=colour)
            draw.text((gap + 84, y + 6), f"{name.replace('_', ' ')}  {colour}", font=small, fill="#dddddd")
            y += 42
        y += 14
    for row, (name, both) in enumerate(reels.items()):
        chapter = doc["chapters"][name.split("-")[1]]
        for k, version in enumerate(("old", "new")):
            video, meta = both[version]
            top = (2 * row + k) * line + 6
            draw.text((left, top), f"[{name.split('-')[1]}] {name[-1]}  {chapter['palette']['name']}  ·  "
                      + ("vorher" if version == "old" else "nachher, Palette vom Cover"), font=font, fill="#ffffff")
            t, middles = 0.0, []
            for shot in both["new"][1]["edit_plan"]:
                middles.append(t + float(shot["duration"]) / 2)
                t += float(shot["duration"])
            grid = [middles[round(i * (len(middles) - 1) / max(1, stills - 1))] for i in range(stills)] if len(middles) >= stills \
                else [t * (i + 0.5) / stills for i in range(stills)]
            for i, at in enumerate(grid):
                still = subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{at:.3f}", "-i", str(video), "-frames:v", "1", "-vf",
                                        f"scale={w}:{h}:flags=lanczos", "-f", "image2pipe", "-c:v", "png", "-"],
                                       capture_output=True, check=True).stdout
                page.paste(Image.open(BytesIO(still)), (left + i * (w + gap), top + 32))
    page.save(folder / "sheet.jpg", quality=88)
    print(f"{len(reels)} Reels in {folder / 'sheet.jpg'}")
    return folder / "sheet.jpg"


def mail(folder: Path, only: str) -> int:
    """The new version of each Reel to the owner's own address, one mail per Reel with the sheet in it. No approval
    button and no issue: nothing can be published from here."""
    import smtplib
    from email.message import EmailMessage

    from carlecool import blur_club
    from carlecool.review import MAX_ATTACHMENT_BYTES, make_full_hd_copy
    sender, recipient = (os.getenv(k, "").strip() for k in ("GMAIL_ADDRESS", "REVIEW_EMAIL"))
    password = os.getenv("GMAIL_APP_PASSWORD", "").replace(" ", "")
    if not all((sender, recipient, password)):
        raise SystemExit("The mail access is not set up")
    picture, reels, out = sheet(folder, only).read_bytes(), halves(folder, only), []
    for name, both in reels.items():
        video, meta = both["new"]
        code, variant = name.split("-")[1:]
        chapter = blur_club.settings()["chapters"][code]
        if video.stat().st_size > MAX_ATTACHMENT_BYTES:
            video = make_full_hd_copy(video, folder / f"mail-{name}.mp4")
        if video is None:
            raise SystemExit(f"{name}: too large for a mail")
        must = [i for i in meta.get("must_haves") or ()]
        text = "\n".join([
            f"BLUR CLUB [{code}] {chapter['name']}, Variante {variant}: {chapter['palette']['name']}",
            "Farben am Originalcover gemessen, Signature Look B mit 45 %.",
            "Schnitt und Ausgangsmaterial wie im vorhandenen Demo: " + ("ja" if same_cut(both["old"][1], meta) else
                                                                      "Schnittzeiten gleich, einzelne Ausschnitte nicht"
                                                                      if both["old"][1]["cut_times"] == meta["cut_times"] else "nein"),
            "Pflichtpunkte: " + ", ".join(f"{ {'text': 'keine Schrift', 'sound': 'Ton', 'cuts': 'Schnitte', 'loop': 'Loop'}.get(i['item'], i['item'])} "
                                          + ("erfüllt" if i["ok"] else "NICHT erfüllt") for i in must),
            "", "Die Übersicht zeigt das Cover und dieselben Momente vorher und nachher. Private Vorschau zur Bewertung; nichts ist",
            "veröffentlicht, und aus dieser Mail lässt sich nichts veröffentlichen."])
        msg = EmailMessage()
        msg["From"], msg["To"] = sender, recipient
        msg["Subject"] = f"FARBVERGLEICH | BLUR CLUB [{code}] {variant} | {chapter['palette']['name']} | Palette vom Cover"
        msg.set_content(text)
        body = text.replace("&", "&amp;").replace("<", "&lt;").replace("\n", "<br>")
        msg.add_alternative(f'<p style="font:16px/1.5 sans-serif">{body}</p><img src="cid:sheet" style="width:100%">', subtype="html")
        msg.get_payload()[-1].add_related(picture, maintype="image", subtype="jpeg", cid="<sheet>")
        msg.add_attachment(video.read_bytes(), maintype="video", subtype="mp4", filename=f"BLUR-CLUB-{code}-{variant}.mp4")
        out.append(msg)
    with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=60) as smtp:
        smtp.login(sender, password)
        for msg in out:
            if smtp.send_message(msg):
                raise SystemExit("The mail server refused the owner's address")
    print(f"{len(out)} private mails sent")
    return len(out)


PAGE = """<!DOCTYPE html><html lang="de"><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<title>Vergleich A / B</title><style>
body{font:16px/1.5 system-ui,sans-serif;margin:0 auto;max-width:900px;padding:16px;background:#111;color:#eee}
section{margin:0 0 48px}.two{display:grid;grid-template-columns:1fr 1fr;gap:12px}video{width:100%;background:#000}
button{font:inherit;padding:12px;border:1px solid #555;background:#222;color:#eee;border-radius:8px;cursor:pointer}
.pick{display:grid;grid-template-columns:1fr 1fr 1fr;gap:12px;margin-top:12px}button.on{background:#2f7d4f;border-color:#2f7d4f}
#bar{position:sticky;bottom:0;background:#111;padding:12px 0;border-top:1px solid #333}output{user-select:all}
</style><h1>Welches Reel würdest du eher veröffentlichen?</h1>
<p>Pro Paar gleicher Song, gleiche Stelle, gleiche Clips zur Auswahl. Welche Fassung neu ist, steht hier nirgends.
Am besten mit Ton und jedes ganz ansehen.</p><main></main><div id="bar"><button id="copy">Ergebnis kopieren</button>
<output></output></div><script>
const pairs=__PAIRS__,key="ab-"+pairs.join(""),votes=JSON.parse(localStorage.getItem(key)||"{}"),main=document.querySelector("main");
const show=()=>{document.querySelector("output").value=pairs.filter(p=>votes[p]).map(p=>p+votes[p]).join(" ");
document.querySelectorAll("[data-p]").forEach(b=>b.classList.toggle("on",votes[b.dataset.p]===b.dataset.v))};
for(const p of pairs){const s=document.createElement("section");s.innerHTML=`<h2>Paar ${p}</h2><div class="two">`+["A","B"].map(v=>
`<div><h3>${v}</h3><video controls playsinline preload="metadata" src="${p}-${v}.mp4"></video></div>`).join("")+`</div><div class="pick">`+
[["A","A ist besser"],["=","kein Unterschied"],["B","B ist besser"]].map(([v,t])=>`<button data-p="${p}" data-v="${v}">${t}</button>`).join("")+`</div>`;
main.append(s)}
document.addEventListener("play",e=>document.querySelectorAll("video").forEach(v=>v!==e.target&&v.pause()),true);
main.addEventListener("click",e=>{const b=e.target.closest("[data-p]");if(b){votes[b.dataset.p]=b.dataset.v;localStorage.setItem(key,JSON.stringify(votes));show()}});
document.querySelector("#copy").onclick=()=>navigator.clipboard.writeText(document.querySelector("output").value);show();
</script></html>
"""


def page(folder: Path) -> Path:
    numbers = sorted(p.name[:2] for p in folder.glob("[0-9][0-9]-A.mp4") if (folder / f"{p.name[:2]}-B.mp4").is_file())
    (folder / "index.html").write_text(PAGE.replace("__PAIRS__", json.dumps(numbers)), encoding="utf-8")
    print(f"{len(numbers)} pairs in {folder / 'index.html'}")
    return folder / "index.html"


def votes(folder: Path, answer: str) -> dict:
    """The owner's answer ("01A 02B 03=") against the key; ties and missing pairs are said, never guessed."""
    from carlecool.blind_evaluation import summarize
    key = {n: k for p in sorted(folder.glob("key-*.json")) for n, k in json.loads(p.read_text()).items()}
    given = {a[:2]: a[2:] for a in answer.split()}
    if len(given) < len(answer.split()):
        raise ValueError("The answer names a pair twice")
    if set(given) - set(key) or not set(given.values()) <= {"A", "B", "="}:
        raise ValueError("The answer names a pair without a key, or something other than A, B or =")
    out = summarize([{"track_id": str(key[n]["song"]), "blind_key": key[n]["blind_key"],
                      "choice": "tie" if v == "=" else v} for n, v in sorted(given.items())])
    out["not_answered"] = sorted(set(key) - set(given))
    print(json.dumps(out, indent=1))
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("step", choices=["fetch", "render", "report", "child", "join", "blind", "page", "votes", "sheet", "mail"])
    ap.add_argument("work", type=Path)
    ap.add_argument("--jobs", type=int, default=3)
    ap.add_argument("--only", default="")
    ap.add_argument("--modes", default="off,on")
    ap.add_argument("--songs", type=Path)
    ap.add_argument("--real", type=int, default=0, choices=range(0, 31), metavar="0-30")
    ap.add_argument("--first", type=int, default=1)
    ap.add_argument("--ep", action="store_true", help="the nine Reels of BLUR CLUB")
    ap.add_argument("--again", type=Path, help="files of an earlier comparison (with --ep)")
    ap.add_argument("--answer", default="")
    a = ap.parse_args()
    work = a.work.resolve()
    if a.step == "fetch":
        from carlecool import project
        project.comparison(a.ep)        # comparison Reels are productions too
        fetch(work, a.real, a.only, a.first, a.ep, a.again.resolve() if a.again and a.ep else None)
    elif a.step == "join":
        if join(work, a.real, a.first, a.ep)["missing"]:
            raise SystemExit("Not every pair of this comparison was made")
    elif a.step == "blind":
        blind(work)
    elif a.step == "page":
        page(work)
    elif a.step == "votes":
        votes(work, a.answer)
    elif a.step == "sheet":
        sheet(work, a.only)
    elif a.step == "mail":
        mail(work, a.only)
    elif a.step == "child":
        child(work, a.only)
    elif a.step == "render":
        names = wanted(pairs_of(work), a.only)
        if (work / "pairs.json").is_file():
            a.songs = work / "songs"
        if not a.songs:
            import wave
            import numpy as np
            import structure_sweep
            for d in names:
                y = structure_sweep.song(**PAIRS[d][1])[0]
                with wave.open(str(work / f"{d}.wav"), "wb") as w:
                    w.setnchannels(1), w.setsampwidth(2), w.setframerate(structure_sweep.SR)
                    w.writeframes((y * 30000).astype(np.int16).tobytes())
        with ThreadPoolExecutor(a.jobs) as pool:
            lines = []
            for line in pool.map(render, [(work, d, m, a.songs) for d in names for m in a.modes.split(",")]):
                lines.append(line)
                print(line, flush=True)
        if any("FAILED" in line for line in lines):
            raise SystemExit("Not every production of this comparison was made")
    else:
        report(work, known=not (a.songs or (work / "pairs.json").is_file()))


if __name__ == "__main__":
    main()
