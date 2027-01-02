"""Read owner-approved camera batches from the private footage repository."""
import base64
import hashlib
import json
import re
import tempfile
from pathlib import Path

from . import creators, scene_store
from .scene_store_github import GitHubReleases


def blob(client, sha):
    if not isinstance(client, GitHubReleases) or not re.fullmatch("[0-9a-f]{40}", sha):
        raise ValueError("Invalid private blob")
    obj = client._json("GET", f"/repos/{client.repo}/git/blobs/{sha}")
    data = base64.b64decode(obj["content"])
    if obj["sha"] != sha or len(data) > 3_000_000:
        raise ValueError("Invalid part")
    return data


class CameraJob(dict):
    """Only instantiated from a private manifest, never from public input."""


def jobs(client, sha):
    manifest = json.loads(blob(client, sha))
    client._camera_index_cache = {}
    items = manifest.get("items", [])
    if "selection_review" in manifest:
        items.append({"selection_review": manifest["selection_review"]})
    if "archive_review" in manifest:
        items.append({"archive_review": manifest["archive_review"]})
    if not 1 <= len(items) <= 50:
        raise ValueError("Invalid batch")
    return [CameraJob(item) for item in items]


def restore(client, item, path):
    if not 1 <= len(item["parts"]) <= 500:
        raise ValueError("Invalid part count")
    checksum = hashlib.sha256()
    with path.open("xb") as out:
        for part in item["parts"]:
            data = blob(client, part)
            checksum.update(data)
            out.write(data)
    if checksum.hexdigest() != item["sha256"] or path.stat().st_size != int(item["size"]):
        raise ValueError("Camera file integrity check failed")


def import_camera(item, client, bucket):
    from .scene_import import run, validate_media, validate_rights

    if isinstance(item, CameraJob) and "selection_review" in item:
        return review_selection(item["selection_review"], client, bucket)
    if isinstance(item, CameraJob) and "archive_review" in item:
        return review_archive(item["archive_review"], client, bucket)
    validate_rights(item)
    if not ((item["theme"] == "ballet_dance" and item["rights"] == "own-recording")
            or licensed_archive(item)):
        raise ValueError("Unexpected camera collection")
    if item.get("verify_only") is True:
        return verify(item, client, bucket, {})
    key = scene_store.PREFIX + "inbox/" + item["sha256"] + ".mov"
    with tempfile.TemporaryDirectory() as td:
        path = Path(td) / "camera.mov"
        restore(client, item, path)
        validate_media(path)
        # Keep the complete original alongside the silent editorial cuts.
        try:
            existing = client.get_object(Bucket=bucket, Key=key)["Body"].read()
        except FileNotFoundError:
            client.upload_file(str(path), bucket, key, ExtraArgs={"ContentType": "video/quicktime"})
            existing = client.get_object(Bucket=bucket, Key=key)["Body"].read()
        if hashlib.sha256(existing).hexdigest() != item["sha256"]:
            raise ValueError("Archive verification failed")
        del existing
        job = {k: v for k, v in item.items() if k not in ("parts", "creator")}
        given = dict(item.get("creator") or {}, id=item["id"])
        from . import social_ui
        told = item.get("app_recording") is True
        seen = social_ui.study(path, (item.get("creator") or {}).get("creator_platform") or "" if told else "",
                               overlay_zones(item), item.get("small_cut_ok") is True
                               ) if told or social_ui.phone_screen(path) else None
        if seen and not told and not seen["app"] and social_ui.finished(path)["clean"]:
            seen = None         # as narrow as a phone, but nothing of an app in it
        if seen:
            # a recording with the app around the film: find the clean picture and read whose post it is
            given = creators.merge(given, seen["creator"])
            if seen["refused"]:
                if seen["refused"] == "mark in the film":
                    given["clean_original_needed"] = True
                creators.remember(client, item["sha256"], given)
                return {"accepted": 0, "refused: " + seen["refused"]: 1}
            job["app_surface"] = {k: seen[k] for k in ("app", "areas", "rows")}
        if len(given) > 1:      # before the scenes: a refusal must be known when they arrive
            creators.remember(client, item["sha256"], given)
        stats = run(CameraJob(job), client, bucket, local_file=path)
        if item.get("collection_check") is True:
            return stats
        return verify(item, client, bucket, stats)


def verify(item, client, bucket, stats):
    index = scene_store.catalog(client, bucket)
    ids = {cid for cid, e in index.items() if e.get("shared_ballet")
           and e.get("source_hash") == item["sha256"]}
    if not ids:
        print("No matching cuts:", json.dumps(stats), flush=True)
        raise RuntimeError("No matching cuts")
    scene_store.runtime.cache_clear()
    for director, theme in ROUTES:
        data = {}
        scene_store.hydrate(data, director, theme, set(index) - ids,
                            set(), set(), 12)
        if not ids.intersection(data.get("clips", {})):
            raise RuntimeError("Private scene unavailable")
    stats["accepted"] = len(ids)
    stats["verified_directors"] = len(ROUTES)
    return stats


ROUTES = {(name, "ballet_dance") for name in (
    "sport", "woodkid", "dexter_navy", "anthony_mandler"
)} | {("visual_sampling", "archive_remix"), ("diamond_visuals", "grace_grit")}


def montage_windows(duration, windows=None):
    """Preserve intentional edits in pre-cut owner montages, including quick inserts."""
    if windows:
        if len(windows) > 40:
            raise ValueError("Too many edit points")
        for start, length in windows:
            if not (0 <= start and 3 <= length <= 12 and start + length <= duration):
                raise ValueError("Invalid edit points")
            yield start, length
        return
    count = max(1, round(duration / 6))
    for i in range(count):
        yield round(i * duration / count, 3), round(duration / count, 3)


def review_selection(rows, client, bucket):
    """Apply private editorial titles and check real candidate selection for each source."""
    from . import library, theme_gate

    titles = {row["sha256"]: row["title"] for row in rows}
    if not titles or len(titles) != len(rows) or any(
        not re.fullmatch("[a-f0-9]{64}", key) or not 1 <= len(title) <= 120
        for key, title in titles.items()
    ):
        raise ValueError("Invalid source list")
    body = json.dumps({"clips": {}, "selection_titles": titles}).encode()
    key = scene_store.PREFIX + "index/titles-" + hashlib.sha256(body).hexdigest() + ".json"
    try:
        existing = scene_store.read_json(client, bucket, key)
    except FileNotFoundError:
        client.put_object(Bucket=bucket, Key=key, Body=body, ContentType="application/json")
    else:
        if existing.get("selection_titles") != titles:
            raise ValueError("Title manifest mismatch")

    scene_store.runtime.cache_clear()
    _, _, index = scene_store.runtime()
    ids = {sha: {cid for cid, e in index.items() if e.get("shared_ballet")
                 and e.get("source_hash") == sha and e.get("title") == titles[sha]}
           for sha in titles}
    original = theme_gate.TOPIC
    failures = []
    try:
        for director, theme in sorted(ROUTES):
            theme_gate.TOPIC = theme_gate.topic_rule(director, theme)
            data = {}
            for group in ids.values():
                if group:
                    scene_store.hydrate(data, director, theme, set(index) - group,
                                        set(), set(), 1)
            candidates = library.candidates(data, director=director, theme=theme,
                                             exclude=set(), limit=len(index) + 1)
            selected = {video.id for video in candidates}
            missing = [i for i, group in enumerate(ids.values(), 1) if not group & selected]
            if missing:
                failures.append((director, missing))
    finally:
        theme_gate.TOPIC = original
    return {"accepted": 0 if failures else len(ids), "cuts": sum(map(len, ids.values())),
            "verified_directors": len(ROUTES) - len(failures), "unavailable": failures}


# Licensed, owner-reviewed compilations are separate from the ballet collection.
ARCHIVE_THEMES = {"hiphop_archive", "basketball_archive"}
# Owner, 22 Dec: dance clips of other creators, used with permission, are recorded as
# "licensed" with their evidence instead of as the owner's own recording.
# The same delivery brought friends, New York, tennis and athletics: each scene is offered
# only to the directors and themes named here, and their own topic rules still apply.
THEME_ROUTES = {
    "friendship": (("anthony_mandler", "friendship"), ("dexter_navy", "rooftop_friends")),
    "new_york": (("dexter_navy", "new_york"), ("dexter_navy", "street_culture")),
    "tennis": (("woodkid", "tennis"),),
    "athletics": (("woodkid", "athletics"),),
    # owner delivery of 23 Dec
    "los_angeles": (("dexter_navy", "los_angeles"),),
    "classic_hollywood": (("anthony_mandler", "classic_hollywood"), ("dexter_navy", "los_angeles")),
    "running": (("sport", "running"), ("anthony_mandler", "running")),
    "classic_cars": (("woodkid", "classic_cars"), ("anthony_mandler", "road_trip")),
    "night_driving": (("dexter_navy", "night_driving"), ("woodkid", "classic_cars")),
    "american_football": (("sport", "american_football"), ("anthony_mandler", "american_football")),
    "summer_holidays": (("anthony_mandler", "summer_holidays"), ("anthony_mandler", "road_trip")),
    "london_paris": (("dexter_navy", "london_paris"),),
    "road_trip": (("anthony_mandler", "road_trip"),),
    "cosmic_lab": (("visual_sampling", "cosmic_lab"),),
    # every other rotating theme, so that a later delivery needs no code change
    # parties and crowds without a visible DJ are no music machines; clips of a DJ at the decks
    # are delivered as music_machines and reach both directors
    "nightlife_dj": (("dexter_navy", "nightlife_dj"),),
    "music_machines": (("visual_sampling", "music_machines"), ("dexter_navy", "nightlife_dj")),
    "studio": (("dexter_navy", "studio"),),
    "tokyo": (("dexter_navy", "tokyo"),),
    "rooftop_friends": (("dexter_navy", "rooftop_friends"),),
    "photography": (("dexter_navy", "photography"),),
    "skate_bmx": (("dexter_navy", "skate_bmx"), ("diamond_visuals", "street_sports")),
    "surfing": (("anthony_mandler", "surf_culture"), ("anthony_mandler", "surf_friends"),
                ("dexter_navy", "surfing")),
    "motorsport": (("woodkid", "motorsport"), ("dexter_navy", "motorsport"),
                   ("anthony_mandler", "vintage_motorsport")),
    "boxing": (("woodkid", "boxing"), ("anthony_mandler", "boxing_history")),
    "swimming": (("woodkid", "swimming"),),
    "equestrian": (("woodkid", "equestrian"),),
    "monuments": (("woodkid", "monuments"),),
    "ocean": (("woodkid", "ocean"),),
    "mountains_volcano": (("woodkid", "mountains_volcano"),),
    "elegance": (("woodkid", "elegance"),),
    "soccer": (("sport", "soccer"),),
    "baseball": (("anthony_mandler", "baseball"),),
    "ranch_rodeo": (("anthony_mandler", "ranch_rodeo"),),
    "family_archives": (("anthony_mandler", "family_archives"),
                        ("anthony_mandler", "family_homecoming")),
    "kindness": (("anthony_mandler", "kindness"),),
    "road_trip_friends": (("anthony_mandler", "road_trip_friends"),),
    "mechanical_orchestra": (("visual_sampling", "mechanical_orchestra"),),
    "archive_remix": (("visual_sampling", "archive_remix"),),
    "infinite_motion": (("visual_sampling", "infinite_motion"),),
}
LICENSED_THEMES = ARCHIVE_THEMES | {"ballet_dance"} | set(THEME_ROUTES)
ARCHIVE_DIRECTORS = {"sport", "woodkid", "diamond_visuals", "dexter_navy", "anthony_mandler", "visual_sampling"}


def licensed_archive(item):
    return (isinstance(item, CameraJob)
            and item.get("theme") in LICENSED_THEMES
            and item.get("director") in ARCHIVE_DIRECTORS
            and item.get("rights") == "licensed"
            and item.get("owner_reviewed") is True
            and item.get("download_authorized") is True
            and item.get("consent") is True)


def overlay_zones(item):
    """Zones (x0, y0, x1, y1 as shares of the picture) with an app button or caption that the
    reviewed crop must leave out by zooming."""
    zones = item.get("avoid") or []
    if len(zones) > 5 or any(
        len(z) != 4 or not all(type(v) in (int, float) and 0 <= v <= 1 for v in z)
        or z[0] >= z[2] or z[1] >= z[3] for z in zones
    ):
        raise ValueError("Invalid overlay zone")
    return [tuple(z) for z in zones]


def archive_routes(theme):
    if theme in THEME_ROUTES:
        return sorted(THEME_ROUTES[theme])
    routes = {(name, theme) for name in ARCHIVE_DIRECTORS if name != "diamond_visuals"}
    if theme == "hiphop_archive":
        routes |= {("dexter_navy", "street_culture"), ("diamond_visuals", "grace_grit")}
    elif theme == "basketball_archive":
        routes |= {("sport", "basketball"), ("anthony_mandler", "basketball_history"),
                   ("diamond_visuals", "street_sports")}
    else:
        raise ValueError("Unexpected camera collection")
    return sorted(routes)


def review_archive(rows, client, bucket):
    """Check actual library candidate selection for every licensed source and route."""
    from . import library, theme_gate
    if not rows or len({r["sha256"] for r in rows}) != len(rows):
        raise ValueError("Invalid source list")
    scene_store.runtime.cache_clear()
    _, _, index = scene_store.runtime()
    ids = {r["sha256"]: {cid for cid, e in index.items()
                         if e.get("source_hash") == r["sha256"]
                         and e.get("title") == r["title"]
                         and e.get("shared_archive_routes")} for r in rows}
    original = theme_gate.TOPIC
    failures = []
    passed = set(ARCHIVE_DIRECTORS)
    try:
        by_route = {}
        for row in rows:
            for route in archive_routes(row["theme"]):
                by_route.setdefault(route, []).append(row)
        for (director, theme), group in sorted(by_route.items()):
            theme_gate.TOPIC = theme_gate.topic_rule(director, theme)
            data = {}
            for row in group:
                group_ids = ids[row["sha256"]]
                if group_ids:
                    scene_store.hydrate(data, director, theme, set(index) - group_ids,
                                        set(), set(), 1)
            candidates = library.candidates(data, director=director, theme=theme,
                                             exclude=set(), limit=len(index) + 1)
            selected = {video.id for video in candidates}
            missing = [row["id"] for row in group if not ids[row["sha256"]] & selected]
            if missing:
                failures.append((director, theme, missing))
                passed.discard(director)
    finally:
        theme_gate.TOPIC = original
    return {"accepted": 0 if failures else len(rows), "cuts": sum(map(len, ids.values())),
            "verified_directors": len(passed), "unavailable": failures}
