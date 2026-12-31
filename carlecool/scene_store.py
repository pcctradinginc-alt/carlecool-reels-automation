"""Private scene catalogue. Only the renderer hydrates files, outside footage-cache."""

import hashlib
import json
import math
import os
import re
import tempfile
from functools import lru_cache
from pathlib import Path

from . import creators, licences

PREFIX = "scene-import/v1/"
ID = re.compile(r"scene-[0-9a-f]{32}")
MAX_BYTES = 480_000_000
# 23 Dec: only about 20 scenes are downloaded per selection. Sorted by quality alone, every run
# got the same ones. All of them passed the gates and most differ by less than 0.15 in quality,
# so chance may move a scene by that much: good scenes stay ahead, the choice changes.
VARIETY = 0.15


# Owner, 22 Dec: Anthony Mandler took over these themes of the former director The Blaze. The
# scenes keep their catalogue entry (immutable) and serve the same theme of the new director.
INHERITED = {("the_blaze", theme, "anthony_mandler") for theme in (
    "family_homecoming", "kindness", "friendship", "surf_friends", "road_trip_friends", "running")}


def backend():
    """"github" (private repo releases, free) when CARLECOOL_SCENE_STORE=github, else "s3"."""
    return "github" if os.getenv("CARLECOOL_SCENE_STORE", "").strip().lower() == "github" else "s3"


def configured():
    """Private storage set up AND switched on by the owner (CARLECOOL_PRIVATE_SCENES=on)."""
    if os.getenv("CARLECOOL_PRIVATE_SCENES") != "on":
        return False
    if backend() == "github":
        return bool(os.getenv("FOOTAGE_REPO") and os.getenv("FOOTAGE_TOKEN"))
    return bool(os.getenv("STOCK_S3_BUCKET"))


def store():
    if not configured():
        raise RuntimeError(
            "Set FOOTAGE_REPO + FOOTAGE_TOKEN (CARLECOOL_SCENE_STORE=github) or STOCK_S3_BUCKET, "
            "and confirm private storage with CARLECOOL_PRIVATE_SCENES=on"
        )
    if backend() == "github":
        from .scene_store_github import from_env

        return from_env()
    import boto3

    bucket = os.environ["STOCK_S3_BUCKET"]
    from botocore.config import Config

    return boto3.client(
        "s3",
        endpoint_url=os.getenv("S3_ENDPOINT_URL") or None,
        config=Config(connect_timeout=5, read_timeout=35, retries={"max_attempts": 2}),
    ), bucket


def read_json(client, bucket, key):
    body = client.get_object(Bucket=bucket, Key=key)["Body"]
    try:
        return json.loads(body.read(16 * 1024 * 1024))
    finally:
        body.close()


def catalog(client, bucket):
    from . import scene_bundle      # one file instead of one request per batch, when it is there
    clips = {}
    titles = {}
    listed = [obj for obj in scene_bundle.listing(client, bucket, "index/") if obj["Key"].endswith(".json")]
    # Index batches are immutable and content-addressed. Reuse reads
    # only within this client, while still listing newly added batches.
    cache = getattr(client, "_camera_index_cache", None)
    known = {} if cache is None else cache
    new = [obj for obj in listed if obj["Key"] not in known]
    known.update(zip([obj["Key"] for obj in new], scene_bundle.read_all(client, bucket, new)))
    for obj in listed:      # in the order of the listing: a later batch wins, as ever
        batch = known[obj["Key"]]
        clips.update({k: dict(v) for k, v in batch["clips"].items()})
        titles.update(batch.get("selection_titles", {}))
    for entry in clips.values():
        title = titles.get(entry.get("source_hash"))
        if title and entry.get("shared_ballet") and entry.get("consent") is True:
            entry["title"] = title
        licences.with_author(entry)
    return clips


@lru_cache(maxsize=1)
def runtime():
    client, bucket = store()
    warn_expiry(getattr(client, "expires", None))
    return client, bucket, creators.attach(catalog(client, bucket), client)


EXPIRY_DAYS = 14


def warn_expiry(end, now=None) -> None:
    """Tell the owner in the review mail before the archive's token ends. 25 Dec: it ended silently, and
    ten runs were made without a single scene of the owner."""
    if end is None:
        return
    from datetime import datetime, timezone
    from .health import note
    days = (end - (now or datetime.now(timezone.utc))).total_seconds() / 86400
    if days <= EXPIRY_DAYS:
        note("Privates Archiv", f"Zugangstoken FOOTAGE_TOKEN endet am {end:%d.%m.%Y}. Bitte vorher ein neues anlegen "
             "(docs/scene-import.md), sonst fehlt danach dein Material")


def report_failure(exc: BaseException) -> None:
    """The owner's own material is missing in this Reel: never only a line in the log."""
    from .health import note
    from .scene_store_github import AccessDenied
    why = ("Zugangstoken FOOTAGE_TOKEN abgelaufen oder ungültig, bitte neu anlegen (docs/scene-import.md)"
           if isinstance(exc, AccessDenied) else f"nicht lesbar ({type(exc).__name__})")
    note("Privates Archiv", f"dein Material fehlt in diesem Reel: {why}", "error")


@lru_cache(maxsize=1)
def motion():
    """{clip id: movement record} of the catalogue (Sync V4, clip_motion.py); {} when unreadable:
    the clips are then measured in the run instead."""
    from . import clip_motion
    client, bucket, clips = runtime()
    try:
        records = clip_motion.load_all(client, bucket, clips)
    except Exception as exc:  # noqa: BLE001 - never echo storage details
        print("::warning::Movement data not readable:", type(exc).__name__)
        return {}
    clip_motion.register(records.values())
    print(f"Movement data: {len(records)} of {len(clips)} private scenes")
    return records


@lru_cache(maxsize=1)
def scratch():
    return tempfile.TemporaryDirectory(prefix="private-scenes-")


def local(cid):
    if not ID.fullmatch(cid):
        raise ValueError("Invalid scene id")
    return Path(scratch().name) / (cid + ".mp4")


def source_of(entry):
    """Original film of a private scene; None for every other clip. All scenes of one import
    carry the same search word, so variety is counted by film, not by search word."""
    if entry.get("private_scene") is True or entry.get("shared_ballet"):
        return entry.get("source_hash") or None
    return None


def draw(cid):
    """0..1 per scene, fixed within one run and different in the next one."""
    run = os.getenv("GITHUB_RUN_ID", "local")
    return int.from_bytes(hashlib.sha256(f"{run}|scene|{cid}".encode()).digest()[:4], "big") / 2**32


def rotate_sources(matches, used_at, prefer, locked):
    """Offer one cut per approved source first, oldest use first within each priority."""
    last = {}
    for cid, entry in matches:
        source = source_of(entry)
        if source:
            last[source] = max(last.get(source, ""), used_at.get(cid) or "")
    ranks = {}
    seen = set()
    for cid, entry in matches:
        source = source_of(entry)
        if source:
            ranks[cid] = (cid not in prefer, cid in locked, source in seen, last[source])
            seen.add(source)
    slots = iter(sorted((pair for pair in matches if pair[0] in ranks),
                        key=lambda pair: ranks[pair[0]]))
    return [next(slots) if cid in ranks else (cid, entry) for cid, entry in matches]


# 24 Dec, real songs: with 40 % hits three of six Reels had no movement to put on the music, although half
# of the archive (1014 of 2089 scenes) has a clear one
HIT_SHARE, CALM_SHARE = 0.70, 0.20


def beat_mix(ids, n: int, records, keep=frozenset()) -> list[str]:
    """Sync V4: the first `n` ids, with enough clips that have a clear movement (accents) and
    enough calm or flowing ones (breaks), as far as the list offers them.

    The order is the caller's (preference, quality, source rotation): the last clip of a kind that
    is in surplus makes room for the next one of the missing kind. `keep` always stays. Clips
    without a movement record are never counted as either kind."""
    ids = list(ids)
    chosen, rest = ids[:n], ids[n:]

    from .sync_plan import MIN_STRENGTH

    def kind(cid):
        record = records.get(cid) or {}
        fit, impulses = record.get("fit"), record.get("impulses")
        # as the planner judges it: a movement too weak for the finished picture is no hit
        clear = fit == "hit" if impulses is None else any(i["strength"] >= MIN_STRENGTH for i in impulses)
        return "hit" if clear else "calm" if fit in ("flow", "hold") else None
    need = {"hit": math.ceil(HIT_SHARE * len(chosen)), "calm": math.ceil(CALM_SHARE * len(chosen))}
    for wanted in ("hit", "calm"):
        for new in [c for c in rest if kind(c) == wanted]:
            have = {k: sum(kind(c) == k for c in chosen) for k in need}
            if have[wanted] >= need[wanted]:
                break
            spare = [c for c in chosen if c not in keep and kind(c) != wanted
                     and (kind(c) is None or have[kind(c)] > need[kind(c)])]
            if not spare:
                break
            chosen.remove(spare[-1])
            chosen.append(new)
    order = {c: i for i, c in enumerate(ids)}
    return sorted(chosen, key=order.get)


def hydrate_ids(data, ids):
    """Make exactly these approved scenes available (same consent and SHA-256 checks)."""
    client, bucket, clips = runtime()
    for cid in ids:
        e = clips.get(cid)
        if not e or not ID.fullmatch(cid) or e.get("private_scene") is not True or e.get("consent") is not True:
            raise ValueError("Scene not approved in the private catalogue")
        fetch(client, bucket, cid, e)
        data.setdefault("clips", {}).setdefault(cid, dict(e))


def fetch(client, bucket, cid, e):
    path = local(cid)
    if path.exists():
        return path
    tmp = path.with_suffix(".part")
    client.download_file(bucket, PREFIX + "clips/" + cid + ".mp4", str(tmp))
    if (
        tmp.stat().st_size > MAX_BYTES
        or hashlib.sha256(tmp.read_bytes()).hexdigest() != e["sha256"]
    ):
        tmp.unlink()
        raise ValueError("Private clip integrity check failed")
    tmp.replace(path)
    return path


def hydrate(data, director, theme, exclude, prefer, locked, limit, used_at=None, plan=None):
    """Bound downloads per selection. Keep the existing theme, history and quality gates.

    With a `plan` the selection's own gates (library.refused) run on the catalogue BEFORE the
    download: otherwise the few downloads go to clips the director refuses right after
    (run 51050192783: 356 ballet scenes, 225 suitable, 5 left of 14 downloaded)."""
    if not limit or not director or not theme:
        return
    from .camera_batch import ROUTES, archive_routes, ARCHIVE_THEMES
    from . import mixes
    mix = mixes.of(theme)
    client, bucket, clips = runtime()
    matches = [
        (cid, e)
        for cid, e in clips.items()
        if ID.fullmatch(cid)
        and e.get("private_scene") is True
        and (cid not in exclude or cid in prefer)
        and e.get("consent") is True
        and (e.get("creator_name") or not licences.needs_author(e))     # CC BY without a known author: not usable
        and (((e["director"] == director or (e["director"], e["theme"], director) in INHERITED)
              and e["theme"] == theme)
             or (e.get("shared_ballet") is True and e["theme"] == "ballet_dance"
                 and (director, theme) in ROUTES)
             or [director, theme] in e.get("shared_archive_routes", ())
             or (mix is not None and director in mix.DIRECTORS and mix.group(e))
             # Existing owner-approved archives predate the new director; use only the
             # explicitly shared, consented archive groups, not arbitrary upload entries.
             or (director == "diamond_visuals" and e.get("theme") in ARCHIVE_THEMES
                 and ["visual_sampling", e["theme"]] in e.get("shared_archive_routes", ())
                 and (director, theme) in archive_routes(e["theme"])))
        and e["source"] == "upload"
    ]
    if plan:
        from . import library
        fits = [(cid, e) for cid, e in matches if not library.refused(dict(e, id=cid), director, theme, plan)]
        print(f"Private scenes: {len(fits)} of {len(matches)} pass the director's gates")
        matches = fits
    matches.sort(
        key=lambda pair: (
            pair[0] not in prefer,
            pair[0] in locked,
            -(pair[1]["dna"]["quality"] + VARIETY * draw(pair[0])),
            pair[0],
        )
    )
    matches = rotate_sources(matches, used_at or {}, prefer, locked)
    from . import sync_v4
    count = min(24, limit * 2)
    if sync_v4.enabled():
        records = motion()   # also registers the stored movement records for the renderer
        by_id = dict(matches)
        # clips outside the first `count` may only be ones that are not locked
        pool = [cid for n, (cid, _) in enumerate(matches) if n < count or cid not in locked]
        matches = [(cid, by_id[cid]) for cid in beat_mix(pool, count, records, set(prefer))]
        fits = [(records.get(cid) or {}).get("fit", "not measured") for cid, _ in matches]
        print("Private scenes by movement: " + ", ".join(f"{f} {fits.count(f)}" for f in sorted(set(fits))))
    for cid, e in matches[:count]:
        fetch(client, bucket, cid, e)
        data.setdefault("clips", {}).setdefault(cid, dict(e))
