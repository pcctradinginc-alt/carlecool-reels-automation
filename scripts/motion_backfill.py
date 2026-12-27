"""Measure the movement of the private scenes and store it next to the archive (Sync V4, phase 3).

python scripts/motion_backfill.py --limit 50            dry run: counts what is missing, writes nothing
python scripts/motion_backfill.py --limit 50 --apply    measure and store
python scripts/motion_backfill.py --limit 0 --apply     everything that is missing

Clips are read only: nothing is cut, encoded or changed. Records are stored in batches, so a run
that stops can simply be started again; clips with a record for their SHA-256 are skipped. The
order goes round the themes, so a small run is a fair sample. The log has counts only.
"""
import argparse
import hashlib
import json
import os
import sys
import tempfile
import time
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from carlecool import clip_motion, scene_bundle, scene_store  # noqa: E402

BATCH = 50


def missing(clips: dict, records: dict) -> list[str]:
    """Approved scenes without a record, one theme after the other."""
    themes = defaultdict(list)
    for cid in sorted(clips, key=lambda c: hashlib.sha256(c.encode()).digest()):
        e = clips[cid]
        if scene_store.ID.fullmatch(cid) and e.get("private_scene") is True and e.get("consent") is True \
                and cid not in records:
            themes[str(e.get("theme"))].append(cid)
    out = []
    while any(themes.values()):
        out += [themes[t].pop(0) for t in sorted(themes) if themes[t]]
    return out


def measure_one(client, bucket, cid, entry, folder: Path):
    path = folder / (cid + ".mp4")
    try:
        client.download_file(bucket, scene_store.PREFIX + "clips/" + cid + ".mp4", str(path))
        if clip_motion.file_sha(path) != entry["sha256"]:
            raise ValueError("Private clip integrity check failed")
        began = time.monotonic()
        record = clip_motion.measure(path)
        return record, time.monotonic() - began, None
    except Exception as exc:  # noqa: BLE001 - names and links stay out of the log
        return None, 0.0, type(exc).__name__
    finally:
        path.unlink(missing_ok=True)


def summary(records: list[dict]) -> dict:
    n = max(1, len(records))
    return {"clips": len(records), "fit": dict(Counter(r["fit"] for r in records)),
            "with_clear_impulse": round(sum(bool(r["impulses"]) for r in records) / n, 3),
            "impulses": sum(len(r["impulses"]) for r in records),
            "with_internal_cut": round(sum(bool(r["cuts"]) for r in records) / n, 3),
            "slow_motion_possible": round(sum(r["slowmo"] >= 1.5 for r in records) / n, 3)}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=50, help="clips in this run, 0 = all missing")
    ap.add_argument("--apply", action="store_true", help="measure and store (default: dry run)")
    ap.add_argument("--minutes", type=float, default=150, help="stop starting new batches after this time")
    ap.add_argument("--workers", type=int, default=min(4, os.cpu_count() or 1))
    args = ap.parse_args(argv)
    if args.limit < 0:
        ap.error("--limit must be 0 or more")
    began = time.monotonic()
    client, bucket = scene_store.store()
    clips = scene_store.catalog(client, bucket)
    records = clip_motion.load_all(client, bucket, clips)
    todo = missing(clips, records)
    picked = todo[:args.limit] if args.limit else todo
    print(f"{len(clips)} scenes, {len(records)} with movement data, {len(todo)} missing, {len(picked)} in this run")
    if not args.apply:
        print("Dry run: nothing measured, nothing written")
        return 0
    done, failed, seconds = [], Counter(), 0.0
    if hasattr(client, "locate"):  # fill the asset lists once, before the threads
        for tag in {client.locate(f"{scene_store.PREFIX}clips/{c}.mp4")[0] for c in picked}:
            client._list(tag)
    with tempfile.TemporaryDirectory() as td, ThreadPoolExecutor(args.workers) as pool:
        for k in range(0, len(picked), BATCH):
            if time.monotonic() - began > args.minutes * 60:
                print("Time budget reached: start again to go on")
                break
            batch = {}
            ids = picked[k:k + BATCH]
            for cid, (record, took, why) in zip(ids, pool.map(
                    lambda c: measure_one(client, bucket, c, clips[c], Path(td)), ids)):
                if record is None:
                    failed[why] += 1
                    continue
                batch[cid] = record
                seconds += took
            clip_motion.put_batch(client, bucket, batch)
            done += batch.values()
            print(f"{len(done)} stored, {sum(failed.values())} failed, {time.monotonic() - began:.0f} s", flush=True)
    scene_bundle.refresh_after_import()
    result = {**summary(done), "failed": dict(failed), "minutes": round((time.monotonic() - began) / 60, 1),
              "measuring_s_per_clip": round(seconds / max(1, len(done)), 2),
              "still_missing": len(todo) - len(done)}
    print(json.dumps(result))
    if os.getenv("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as fh:
            print("```json\n" + json.dumps(result, indent=1) + "\n```", file=fh)
    return int(bool(failed) and not done)


if __name__ == "__main__":
    sys.exit(main())
