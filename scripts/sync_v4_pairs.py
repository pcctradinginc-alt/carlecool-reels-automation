"""Sync V4, phase 5: the same production with V4 off and on, measured on the finished MP4.

    python scripts/sync_v4_pairs.py fetch  WORK          clips of the private archive (needs its access)
    python scripts/sync_v4_pairs.py render WORK [--jobs 3] [--only director,…] [--songs DIR]
    python scripts/sync_v4_pairs.py report WORK          table (Markdown) + WORK/report.json

One pair per director through carlecool.main (preview, offline, no mail, no publication): the same
permitted private clips, song and song part; only CARLECOOL_SYNC_V4 differs. Three of the six songs
have a break and a drop at KNOWN times. The songs are synthetic unless --songs names a folder with
<director>.mp3|wav (the owner's own); their events are then unknown and the drop is not judged.

Both versions are measured by the same instruments:
  cuts      found in the picture against accents heard in the delivered audio (validation.py)
  planned   movements the edit put on the music (off: only those), found by sync_plan.measure
  visible   EVERY clear movement in the file, planned or not, against the heard accents
  drop      the cut nearest to the known drop
What cannot be measured is listed and never counted as a hit. Videos stay in WORK: nothing from
the private archive goes into the public repository or an artifact.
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
GOALS = {"cut_80": .90, "motion_80": .80, "median_ms": 45, "coverage": .80}


def permitted(clips: dict, director: str, theme: str) -> list[str]:
    """The same consent and theme rules as scene_store.hydrate; best quality first, films in turn."""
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
        out += [c for _, _, c in sorted(order)][:POOL if g == "all" else 12]
    return out


def fetch(work: Path) -> None:
    from carlecool import scene_store
    client, bucket, clips = scene_store.runtime()
    (work / "clips").mkdir(parents=True, exist_ok=True)
    chosen = {d: permitted(clips, d, theme) for d, (theme, _) in PAIRS.items()}
    ids = sorted(set().union(*chosen.values()))
    records = scene_store.motion()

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


def child(work: Path, director: str) -> None:
    """One production whose private archive is exactly the fixed pool of this pair."""
    from carlecool import clip_motion, main, scene_store
    pool = json.loads((work / "pool.json").read_text())
    clips = {c: pool["clips"][c] for c in pool["chosen"][director]}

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
    # one draw for both halves of a pair: colour world, experiment and format come from this run key
    import hashlib
    import secrets
    secrets.token_hex = lambda n=8: hashlib.sha256(("pair " + director).encode()).hexdigest()[:2 * n]
    main.process(False)


def render(job) -> str:
    work, director, mode, songs = job
    theme, spec = PAIRS[director]
    out = work / f"{director}_{mode}"
    shutil.rmtree(out, ignore_errors=True)
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        for folder in ("assets/audio", "assets/stock", "data"):
            (root / folder).mkdir(parents=True)
        source = work / f"{director}.wav"
        if songs:
            source = next(p for p in (songs / f"{director}{s}" for s in (".mp3", ".wav")) if p.is_file())
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(source), "-vn", "-c:a", "libmp3lame", "-b:a", "256k",
                        str(root / "assets/audio/1000.mp3")], check=True)
        (root / "assets/stock/manifest.json").write_text(json.dumps({"clips": []}))
        (root / "data/tracks.json").write_text(json.dumps([{
            "id": "1000", "title": "TEST AUDIO", "permalink_url": "https://soundcloud.com/carlecool",
            "created_at": "2026-11-15T00:00:00Z", "genre": "Electronic"}]))
        (root / "data/state.json").write_text(json.dumps({"published": [], "pending": None}))
        (root / "data/preview-history.json").write_text(json.dumps({"version": 1, "previews": []}))
        env = {k: v for k, v in os.environ.items() if not k.startswith(("GITHUB_", "GH_", "FOOTAGE_", "CARLECOOL_"))}
        env.update(CARLECOOL_OFFLINE_SMOKE="1", CARLECOOL_WIKIMEDIA="off", CARLECOOL_PEERTUBE="off",
                   CARLECOOL_OPENVERSE="off", CARLECOOL_ARCHIVES="off", CARLECOOL_SEMANTIC="off",
                   CARLECOOL_MATERIAL_CHECK="off", CARLECOOL_PRIVATE_SCENES="on", CARLECOOL_STYLE=director,
                   CARLECOOL_THEME=theme, CARLECOOL_EXCERPT="start", CARLECOOL_TREND_VARIANT="off",
                   CARLECOOL_TITLE_CARD="off", REEL_SECONDS="20", CARLECOOL_LENGTH="long", REEL_WIDTH="1080",
                   REEL_HEIGHT="1920",
                   COVERR_API_KEY="", PIXABAY_API_KEY="", SOUNDCLOUD_CLIENT_ID="", SOUNDCLOUD_CLIENT_SECRET="",
                   PUBLISH_ENABLED="false", CARLECOOL_SYNC_V4=mode, PYTHONPATH=str(ROOT), PYTHONHASHSEED="0")
        done = subprocess.run([sys.executable, str(Path(__file__).resolve()), "child", str(work), "--only", director],
                              cwd=root, env=env, capture_output=True, text=True)
        out.mkdir(parents=True)
        (out / "log.txt").write_text(done.stdout + "\n" + done.stderr)
        if done.returncode:
            return f"{director} {mode}: FAILED, see log.txt"
        shutil.copy(root / "output/carlecool_1000.mp4", out / "reel.mp4")
        shutil.copy(root / "output/reel_metadata.json", out / "meta.json")
    return f"{director} {mode}: ok"


def measure(folder: Path, truth: list) -> dict:
    from carlecool import clip_motion, sync_plan, validation
    meta = json.loads((folder / "meta.json").read_text())
    video, v = folder / "reel.mp4", meta["v3"]["validation"]
    facts, cuts = meta.get("reel_facts") or {}, meta["cut_times"]
    heard = [t for t, _ in validation.transients(validation.decode_audio(video))]
    planned = sync_plan.measure(video, meta.get("sync_points") or [], cuts) or {}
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
    found = v.get("cuts_found_s") or []
    ids = meta.get("video_ids") or []
    # how much of the Reel lies within 80 ms of a heard accent: what chance alone would reach
    grid = [k / 1000 for k in range(0, int(meta["duration"] * 1000), 5)]
    chance = sum(any(abs(t - a) <= .08 for a in heard) for t in grid) / len(grid)
    return {"duration": round(meta["duration"], 2), "excerpt_start": start, "shots": len(cuts) + 1,
            "clips": sorted({ids[s["source_index"]] for s in meta["edit_plan"] if s["source_index"] < len(ids)}),
            "cut_80": v.get("cut_sync_within_80ms"), "cut_median_ms": v.get("cut_sync_median_abs_ms"),
            "cut_coverage": v.get("cut_measurement_coverage"),
            "planned": len(meta.get("sync_points") or []), "planned_measured": planned.get("points", 0),
            "planned_errors_ms": planned.get("errors_ms", []),
            "visible": len(seen), "visible_80": sum(o <= .08 for o in off), "chance": round(chance, 3),
            # no visible change at the drop (two similar pictures): not measured, never the next cut instead
            "drop_error_ms": [round((near - d) * 1000) for d in drops
                              if (near := min(found, key=lambda c: abs(c - d), default=9e9)) and abs(near - d) <= .12],
            "drop_planned_ms": [round((min(cuts, key=lambda c: abs(c - d)) - d) * 1000) for d in drops],
            "drops": len(drops), "coherence": meta.get("coherence"),
            "violations": (v.get("verdict") or {}).get("violations"), "unmeasured": (v.get("verdict") or {}).get("unmeasured")}


def report(work: Path, known: bool = True) -> dict:
    import statistics
    import structure_sweep
    rows = {}
    for d, (theme, spec) in PAIRS.items():
        if all((work / f"{d}_{m}/meta.json").is_file() for m in ("off", "on")):
            truth = structure_sweep.song(**spec)[1] if known else []
            rows[d] = {"theme": theme, **{m: measure(work / f"{d}_{m}", truth) for m in ("off", "on")}}

    def total(m):
        r = [x[m] for x in rows.values()]
        errors = [abs(e) for x in r for e in x["planned_errors_ms"]]
        planned = sum(x["planned"] for x in r)
        rated = [x for x in r if x["cut_80"] is not None]
        return {"cut_80": round(statistics.mean(x["cut_80"] for x in rated), 3) if rated else None,
                "planned": planned, "measured": len(errors),
                "coverage": round(len(errors) / planned, 3) if planned else None,
                "motion_80": round(sum(e <= 80 for e in errors) / len(errors), 3) if errors else None,
                "median_ms": statistics.median(errors) if errors else None,
                "visible": sum(x["visible"] for x in r), "visible_80": sum(x["visible_80"] for x in r),
                "drop_error_ms": [e for x in r for e in x["drop_error_ms"]]}
    result = {"pairs": rows, "off": total("off"), "on": total("on"), "goals": GOALS}
    (work / "report.json").write_text(json.dumps(result, indent=1))

    def pct(x):
        return "–" if x is None else f"{100 * x:.0f} %"
    print("| Director | Shots | Cuts ±80 ms | Movements planned → measured | of these ±80 ms | Median | visible movements on an accent | Drop |")
    print("|---|---|---|---|---|---|---|---|")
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
              + both(lambda r: f"{r['planned']}/{r.get('planned_measured', r.get('measured'))}")
              + f" | {both(hits)} | {both(med)} | " + both(lambda r: f"{r['visible_80']}/{r['visible']}")
              + f" | {both(drop)} |")
    for d, x in rows.items():
        same = x["off"]["excerpt_start"] == x["on"]["excerpt_start"] and x["off"]["duration"] == x["on"]["duration"]
        print(f"{d}: same song part and length: {same}; shared clips {len(set(x['off']['clips']) & set(x['on']['clips']))}"
              f" of {len(x['off']['clips'])}/{len(x['on']['clips'])}; not passed off {x['off']['violations']} on {x['on']['violations']};"
              f" not measured on {x['on']['unmeasured']}")
    return result


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("step", choices=["fetch", "render", "report", "child"])
    ap.add_argument("work", type=Path)
    ap.add_argument("--jobs", type=int, default=3)
    ap.add_argument("--only", default="")
    ap.add_argument("--modes", default="off,on")
    ap.add_argument("--songs", type=Path)
    a = ap.parse_args()
    work = a.work.resolve()
    if a.step == "fetch":
        fetch(work)
    elif a.step == "child":
        child(work, a.only)
    elif a.step == "render":
        names = [d for d in PAIRS if not a.only or d in a.only.split(",")]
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
            for line in pool.map(render, [(work, d, m, a.songs) for d in names for m in a.modes.split(",")]):
                print(line, flush=True)
    else:
        report(work, known=not a.songs)


if __name__ == "__main__":
    main()
