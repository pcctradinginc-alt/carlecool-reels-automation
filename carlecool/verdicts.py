"""Owner verdicts from the review mail's reject form (signed link → worker → `/reject …`).

    data/owner-verdicts.json: {"verdicts": [{"issue": 82, "verdict": "rejected",
                                             "reasons": ["picture_and_sound"], "at": "…"}]}

Audit, 13 Dec: until then every rejection was stored as "worse_than_previous" with the
newest earlier review issue as "previous", and calibration gave that earlier Reel extra
weight as "better". The form asks WHY a Reel is rejected (sync, footage, song part …), not
whether the last one was better, so a rejection is now just "rejected" and points at no
other Reel. Old rows were migrated (verdict "rejected", "previous" dropped); a legacy
"worse_than_previous" row is still read as a plain rejection.
"""
from __future__ import annotations

from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import sys

PATH = Path("data/owner-verdicts.json")
VERDICTS = ("rejected",)
LEGACY_REJECTED = ("worse_than_previous",)  # audit, 13 Dec: read as a plain rejection


def is_rejection(row: dict) -> bool:
    return row.get("verdict") in VERDICTS + LEGACY_REJECTED
REASONS = {"sync": "picture_and_sound", "footage": "footage_or_theme", "coherence": "coherence",
           "theme": "off_theme", "opening": "opening", "emotion": "emotion", "reference": "reference",
           "repetition": "repetition", "fast": "too_fast", "slow": "too_slow",
           "songpart": "song_part",  # audit, 13 Dec: the song part did not fit
           # Creative Director System V2 (owner brief, 13 Dec 2026): reasons about the director
           "dsong": "director_song", "dtheme": "director_theme", "lowemotion": "too_little_emotion",
           "lowdynamics": "too_little_dynamics", "artificial": "too_artificial", "effects": "too_many_effects",
           "variety": "too_little_variety", "nostory": "no_story", "imagery": "wrong_imagery",
           "colour": "wrong_colour", "ending": "weak_ending", "climax": "missing_climax",
           "other": "other"}  # owner, 14 Dec: a reason is now required; "other" when none fits
SCENES = re.compile(r"^scenes=([0-9]{1,2}(?:,[0-9]{1,2}){0,9})$")


def parse_scenes(command: str) -> list[int]:
    """Scene marks of the reject form ("… scenes=2,5"): footage_sources indexes."""
    last = command.split(" ")[-1]
    m = SCENES.match(last)
    return sorted({int(n) for n in m.group(1).split(",")}) if m else []


def parse_rejection(command: str) -> list[str]:
    parts = command.split(" ")
    if len(parts) > 1 and SCENES.match(parts[-1]):
        parts = parts[:-1]  # optional scene marks (parse_scenes)
    codes = parts[1:]
    if (parts[0] != "/reject" or any(c not in REASONS for c in codes)
            or {"fast", "slow"}.issubset(codes) or len(codes) > len(REASONS)):
        raise ValueError("Invalid rejection")
    return list(dict.fromkeys(REASONS[c] for c in codes))


def avoid_excerpt(track_id, rows: list[dict] | None = None) -> str | None:
    """Song part of the newest "Songstelle passt nicht" verdict on this song (audit, 13 Dec)."""
    rows = load().get("verdicts", []) if rows is None else rows
    mine = [r for r in rows if str(r.get("track_id") or "") == str(track_id) and r.get("excerpt")
            and "song_part" in reason_set(r)]
    return max(mine, key=lambda r: str(r.get("at") or ""))["excerpt"] if mine else None


def reason_set(row: dict) -> set[str]:
    return set(row.get("reasons") or [row.get("reason")]) - {None}


def feedback(theme: str | None, director: str | None = None, rows: list[dict] | None = None) -> dict:
    """Bounded adjustments. A review counts once per signal, at most 3 per signal.

    V1 (no director): the last 8 verdicts of this world / theme.
    Creative Director System V2: the last 8 verdicts of THIS director only (another
    director's rejections never change it); theme-bound reasons (off theme, imagery) count
    only from the same theme. Each reason acts on its own lever:
      coherence / off_theme / wrong_imagery → coherence + reference weight of the storyboard
      footage → clip quality weight · opening / weak_opening → opening weight
      emotion / too_little_emotion / missing_climax → payoff (moment) weight
      repetition / too_little_variety → fresh clips weight · no_story → arc weight
      weak_ending → ending weight · sync → cuts closer to the beats
      too_fast / too_slow / too_little_dynamics → cut density
      too_many_effects / too_artificial → fewer special transitions (effects_cut)
      wrong_colour / too_artificial → weaker colour tint (tint_factor)
    director_song / director_theme act on the song / theme choice (avoided_for)."""
    rows = load().get("verdicts", []) if rows is None else rows
    if director:
        mine = [r for r in rows if r.get("director") == director][-8:]
        signals = [reason_set(r) if r.get("theme") == theme else reason_set(r) - THEME_BOUND for r in mine]
    else:
        if not theme:
            return {}
        signals = [reason_set(r) for r in [r for r in rows if r.get("theme") == theme][-8:]]

    def count(*keys):
        return min(3, sum(bool(s.intersection(keys)) for s in signals))
    weights = {"coherence": count("coherence", "off_theme", "wrong_imagery"), "quality": count("footage_or_theme"),
               "opening": count("opening", "weak_opening"),
               "moment": count("emotion", "too_little_emotion", "missing_climax", "no_story"),
               "fresh": count("repetition", "too_little_variety"), "variety": count("too_little_variety"),
               "reference": count("reference", "off_theme", "wrong_imagery")}
    out = {"boost": {k: 1 + .12 * v for k, v in weights.items() if v},
           "sync": count("picture_and_sound"),
           "pace_factor": 1 + .07 * (count("too_fast") - count("too_slow") - count("too_little_dynamics"))}
    if director:
        out.update(effects_cut=count("too_many_effects", "too_artificial"),
                   tint_factor=round(1 - .2 * count("wrong_colour", "too_artificial"), 2),
                   story=count("no_story"), weak_ending=count("weak_ending"),
                   signals=len(signals))
    return out


THEME_BOUND = {"off_theme", "wrong_imagery", "footage_or_theme"}


def avoided_for(director: str, kind: str, rows: list[dict] | None = None, last: int = 20) -> set[str]:
    """Songs ("song") or themes ("theme") the owner rejected as not fitting THIS director
    ("Song passt nicht zum Regisseur" / "Thema passt nicht zum Regisseur")."""
    rows = load().get("verdicts", []) if rows is None else rows
    reason = {"song": "director_song", "theme": "director_theme"}[kind]
    field = {"song": "track_id", "theme": "theme"}[kind]
    # verdicts on the EP say nothing about the other themes and must not push theirs out of the window
    mine = [r for r in rows if r.get("director") == director and r.get("theme") != "blur_club"][-last:]
    return {str(r[field]) for r in mine if r.get(field) and reason in reason_set(r)}


def _contents_bytes(item, **kw):  # >1 MB files (review.contents_bytes); defined before any __main__ use
    from .review import contents_bytes
    return contents_bytes(item, **kw)


def load(path: Path = PATH) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {"verdicts": []}
    except (OSError, ValueError):
        return {"verdicts": []}


def add(data: dict, issue: int, verdict: str = "rejected") -> dict:
    if verdict not in VERDICTS:
        raise ValueError("unknown verdict")
    items = [v for v in data.get("verdicts") or [] if v.get("issue") != issue]
    items.append({"issue": int(issue), "verdict": verdict,
                  "at": datetime.now(timezone.utc).isoformat(timespec="seconds")})
    return dict(data, version=1, verdicts=sorted(items, key=lambda v: v["issue"]))


PLATFORMS = {"/publish tiktok": "tiktok", "/publish instagram": "instagram", "/publish both": "both",
             "/publish": "instagram", "/approve": "instagram"}


def add_choice(data: dict, issue: int, payload: dict, platform: str) -> dict | None:
    """Owner, 28 Nov: which variant of a pair was published where = feedback "with or
    without trend". Only for Reels of a trend pair; None otherwise."""
    facts = payload.get("reel_facts") or {}
    variant = facts.get("trend_variant") or payload.get("trend_variant")
    if variant not in ("A", "B"):
        return None
    choices = [c for c in data.get("trend_choices") or []
               if not (c.get("issue") == issue and c.get("platform") == platform)]
    choices.append({"issue": int(issue), "run": payload.get("run_id"), "variant": variant,
                    "with_trend": variant == "B", "trend": facts.get("trend_pair") or facts.get("trend_id"),
                    "platform": platform, "director": facts.get("director"), "theme": facts.get("theme"),
                    "at": datetime.now(timezone.utc).isoformat(timespec="seconds")})
    return dict(data, version=1, trend_choices=choices)


def trend_preference(data: dict) -> dict:
    """{"with": n, "without": n} over all published pair choices."""
    out = {"with": 0, "without": 0}
    for c in data.get("trend_choices") or []:
        out["with" if c.get("with_trend") else "without"] += 1
    return out


def merge_files(remote: dict, local: dict) -> dict:
    """owner-verdicts.json of two runs: verdicts by issue and trend choices by (issue,
    platform) from both sides; the local (newer) entry wins on the same key."""
    verdicts = {v.get("issue"): v for v in (remote or {}).get("verdicts") or []}
    verdicts.update({v.get("issue"): v for v in (local or {}).get("verdicts") or []})
    choices = {(c.get("issue"), c.get("platform")): c for c in (remote or {}).get("trend_choices") or []}
    choices.update({(c.get("issue"), c.get("platform")): c for c in (local or {}).get("trend_choices") or []})
    return dict(remote or {}, version=1, verdicts=sorted(verdicts.values(), key=lambda v: v.get("issue") or 0),
                trend_choices=list(choices.values()))


def _issue_payload(issue: int) -> dict:
    from .review import decode_issue_data, github_request
    try:
        return decode_issue_data(github_request("GET", f"issues/{int(issue)}")["body"]) or {}
    except Exception:
        return {}


def _load_main() -> dict:
    from .review import github_request
    import base64
    try:
        item = github_request("GET", f"contents/{PATH.as_posix()}?ref=main")
        return json.loads(_contents_bytes(item).decode("utf-8"))
    except Exception:
        return load()


def main(argv: list[str]) -> int:
    """`python -m carlecool.verdicts reject <issue> "<command>"` (approve-reel workflow, reject job;
    `worse <issue>` is the old spelling) and
    `python -m carlecool.verdicts choice <issue> "<publish command>"` (publish job)."""
    from .performance import commit_json
    if len(argv) == 4 and argv[1] == "choice" and argv[2].isdigit():
        issue = int(argv[2])
        platform = PLATFORMS.get(argv[3].strip())
        if platform is None:
            print("unknown publish command; no choice recorded")
            return 0
        data = add_choice(_load_main(), issue, _issue_payload(issue), platform)
        if data is None:
            print(f"#{issue} is not part of a trend pair; nothing to record")
            return 0
        PATH.parent.mkdir(parents=True, exist_ok=True)
        PATH.write_text(json.dumps(data, indent=1) + "\n", encoding="utf-8")
        last = data["trend_choices"][-1]
        if os.getenv("GITHUB_ACTIONS") == "true":
            commit_json(PATH, f"verdicts: #{issue} variant {last['variant']} on {platform} [skip ci]",
                        merge_remote=merge_files)
        print(f"Choice recorded: #{issue} variant {last['variant']} "
              f"({'with' if last['with_trend'] else 'without'} trend) on {platform}; "
              f"so far {trend_preference(data)}")
        return 0
    if len(argv) not in (3, 4) or not argv[2].isdigit():
        return 2
    if argv[1] == "reject" and len(argv) == 4:
        command = argv[3]
    elif argv[1] == "worse":
        command = "/reject" + (" " + argv[3] if len(argv) == 4 else "")
    else:
        return 2
    reasons = parse_rejection(command)
    scenes = parse_scenes(command)
    issue = int(argv[2])
    payload = _issue_payload(issue)
    facts = payload.get("reel_facts") or {}
    data = add(_load_main(), issue, "rejected")
    row = next(v for v in data["verdicts"] if v["issue"] == issue)
    if reasons:
        row.update(reason=reasons[0], reasons=reasons)
    if facts.get("trend_variant"):
        row["variant"] = facts["trend_variant"]
    if facts.get("theme"):
        row["theme"] = facts["theme"]
    if facts.get("director"):  # V2: feedback per director and director version
        row.update(director=facts["director"], director_version=facts.get("director_version"),
                   slot=facts.get("slot"), production=facts.get("production"))
    if reasons or scenes:  # audit, 13 Dec: which song part and which scenes the verdict is about
        sources = payload.get("footage_sources") or []
        row.update(track_id=str(payload.get("track_id") or ""), excerpt=facts.get("excerpt"))
        if scenes:
            row.update(scenes=scenes, scene_clips=[str(sources[n]["id"]) for n in scenes
                                                   if n < len(sources) and sources[n].get("id")])

    def merge(remote, local):
        others = [v for v in remote.get("verdicts", []) if v["issue"] != issue]
        return dict(remote, version=1, verdicts=sorted(others + [row], key=lambda v: v["issue"]))

    PATH.parent.mkdir(parents=True, exist_ok=True)
    PATH.write_text(json.dumps(data, indent=1) + "\n", encoding="utf-8")
    if os.getenv("GITHUB_ACTIONS") == "true":
        commit_json(PATH, f"verdicts: #{issue} rejected [skip ci]", merge_remote=merge)
    print(f"Verdict recorded: #{issue} rejected ({', '.join(reasons) or 'no reason given'})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))

