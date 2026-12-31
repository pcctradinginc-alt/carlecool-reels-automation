"""Caption copy per style world: search line, occasional question, niche hashtags.

* First line stays "🎧 carl e cool - <title>" (song identity on every platform).
* A search line with words people type into TikTok/Instagram search
  ("instrumental beat for late night drives").
* Every third Reel (deterministic per run) a short question that invites comments.
* 3–4 rotating niche hashtags per world + #carlecool (instead of broad tags).
English, because the audience is international. The licence credits (Coverr,
Prelinger, Wikimedia …) are added by main.caption_for and stay complete.
The chosen variant is returned so performance learning can compare variants.
"""
from __future__ import annotations

import hashlib
import os

SEARCH_LINES = {
    "lana": ("instrumental beat for late night drives", "dreamy instrumental for summer nights",
             "nostalgic beat for road trips", "melancholic instrumental for golden hour",
             "lofi americana beat for long drives"),
    "rubin": ("calm instrumental to focus", "minimal beat for late night studio sessions",
              "slow instrumental for quiet evenings", "warm analog beat to think to",
              "ambient instrumental for rainy days"),
    "night": ("instrumental for late night city drives", "night beat for empty streets",
              "neon night instrumental"),
}
QUESTIONS = ("Where would you play this?", "Turntable or MPC?", "Late night drive or early morning?",
             "Which city does this sound like?", "Vinyl or tape?", "What should the next one sound like?")
HASHTAGS = {
    "lana": ("#beatmaker", "#instrumental", "#producerlife", "#lofibeats", "#americana",
             "#nightdrive", "#vinyl"),
    "rubin": ("#instrumental", "#beatmaker", "#ambientmusic", "#producer", "#minimalmusic",
              "#analogsynth", "#studiolife"),
}
QUESTION_EVERY = 3
TAGS_PER_POST = 4


def _pick(options, key: str):
    return options[int.from_bytes(hashlib.sha256(key.encode()).digest()[:2], "big") % len(options)]


# Owner, 12 Dec: hashtags follow the actual video; #carlecool always comes first.
# keyword in theme / focus / clip titles -> hashtag
TOPIC_TAGS = (
    (("formula", "motorsport", "race car", "racing", "grand prix", "f1"), "#motorsport"),
    (("boxing", "boxer", "jab", "knockout"), "#boxing"),
    (("tennis", "racket", "badminton"), "#tennis"),
    (("baseball", "pitcher", "batter", "ballpark"), "#baseball"),
    (("basketball", "dribble", "hoop", "streetball"), "#basketball"),
    (("american football", "quarterback", "touchdown"), "#americanfootball"),
    (("soccer", "football", "penalty", "goalkeeper"), "#football"),
    (("running", "runner", "sprint", "marathon", "jogging"), "#running"),
    (("gym", "workout", "fitness", "weights"), "#gymvibes"),
    (("surf", "swim", "rowing", "sail", "wakeboard"), "#surfing"),
    (("golf", "golfer"), "#golf"),
    (("skate", "skateboard", "skater"), "#skateboarding"),
    (("horse", "riding", "polo", "equestrian"), "#equestrian"),
    (("homecoming", "reunion", "soldier", "dvids"), "#homecoming"),
    (("night", "neon", "city lights"), "#nightdrive"),
    (("beach", "summer", "hamptons"), "#summervibes"),
    (("archive", "1960s", "1970s", "vintage", "home movie", "prelinger"), "#vintagefilm"),
    (("ballet", "ballerina"), "#ballet"),
    (("dance", "dancer"), "#dance"),
    (("track and field", "athletics", "hurdle", "long jump", "high jump"), "#trackandfield"),
    (("slow motion", "slowmo"), "#slowmotion"),
)
CONTENT_TAGS = 3


def content_tags(texts) -> list[str]:
    """Hashtags for what the Reel actually shows, most frequent topic first."""
    blob = [str(t or "").lower() for t in texts]
    hits = []
    for words, tag in TOPIC_TAGS:
        n = sum(1 for t in blob for w in words if w in t)
        if n:
            hits.append((n, tag))
    hits.sort(key=lambda x: -x[0])
    return [tag for _, tag in hits[:CONTENT_TAGS]]


# Owner, 20 Dec: "Hashtags besser an den Inhalt anpassen und sehen, welche am besten
# funktionieren." 102 posts showed no difference between tags: they were never varied on
# purpose. Every Reel now draws one of two hashtag sets (50/50, by run):
#   control: up to 3 topic tags from theme and clip titles, filled with music tags (as before)
#   content: up to 3 tags from what the clips show (scene archive catalogue + topics),
#            then ONE music tag; at least TAGS_MIN tags in all.
# Hashtags do not change the video, so this runs next to the one-factor edit experiments.
HASHTAG_ARMS = ("control", "content")
TAGS_MIN = 3
# scene archive catalogue motif (scene_vision.MOTIFS without article) -> hashtag
SCENE_TAGS = (
    (("ballerina on pointe",), "#ballet"),
    (("solo dancer", "dancers in a duet", "group of dancers", "leap in the air", "fast spin",
      "dance studio with mirrors"), "#dance"),
    (("runner",), "#running"),
    (("athlete",), "#athlete"),
    (("black and white footage",), "#blackandwhite"),
    (("warm golden light",), "#goldenhour"),
    (("silhouette against the light",), "#silhouette"),
    (("city street",), "#citylife"),
)


def scene_tags(keywords) -> list[str]:
    """Hashtags for the catalogue motifs of the used clips, most frequent first."""
    counts: dict[str, int] = {}
    for k in keywords:
        k = str(k or "").lower()
        for motifs, tag in SCENE_TAGS:
            if k in motifs:
                counts[tag] = counts.get(tag, 0) + 1
    return [t for t, _ in sorted(counts.items(), key=lambda x: -x[1])]


def hashtag_arm(run_key: str) -> str:
    """The hashtag set of this Reel; CARLECOOL_HASHTAG_ARM forces one (manual runs)."""
    forced = os.getenv("CARLECOOL_HASHTAG_ARM", "").strip().lower()
    if forced in HASHTAG_ARMS:
        return forced
    return HASHTAG_ARMS[hashlib.sha256(f"{run_key}|hashtag_arm".encode()).digest()[0] % 2]


def variant(style: str | None, variant_name: str | None, run_key: str, topics=(),
            scene_keywords=(), arm: str = "control") -> dict:
    world = style if style in HASHTAGS else "lana"
    lines = SEARCH_LINES["night"] if variant_name == "night" else SEARCH_LINES[world]
    pool = list(HASHTAGS[world])
    start = int.from_bytes(hashlib.sha256(f"{run_key}|tags".encode()).digest()[:2], "big") % len(pool)
    if arm == "content":
        own = list(dict.fromkeys(scene_tags(scene_keywords) + content_tags(topics)))[:CONTENT_TAGS]
        music = max(1, TAGS_MIN - len(own))
    else:
        own = content_tags(topics)
        music = max(1, TAGS_PER_POST - len(own))
    rest = [t for t in pool[start:] + pool[:start] if t not in own
            and (t != "#nightdrive" or variant_name == "night")]  # only for night Reels
    tags = own + rest[:music]
    ask = int.from_bytes(hashlib.sha256(f"{run_key}|ask".encode()).digest()[:1], "big") % QUESTION_EVERY == 0
    return {"world": world, "search_line": _pick(lines, f"{run_key}|line"),
            "question": _pick(QUESTIONS, f"{run_key}|q") if ask else "",
            "hashtags": ["#carlecool", *tags], "arm": arm, "content_tags": own}


SPOTIFY_LINE = "🟢 on Spotify"  # owner, 30 Nov: "nur das grüne Symbol, on Spotify, artist - songname"


SOUNDCLOUD_LINE = "🟠 on SoundCloud"


def _short_url(url: str) -> str:
    """Readable song link without scheme, tracking query or trailing slash."""
    u = str(url or "").split("?", 1)[0].split("#", 1)[0].rstrip("/")
    for p in ("https://", "http://", "www.", "m."):
        u = u[len(p):] if u.startswith(p) else u
    return u if u.startswith("soundcloud.com/") else ""


def links() -> dict:
    """Owner's public streaming links (data/links.json)."""
    import json
    from pathlib import Path
    try:
        return json.loads(Path("data/links.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def own_handle() -> str:
    """The artist's own account name (the same on Instagram and TikTok)."""
    return str(links().get("handle") or "")


def head(song_label: str, chosen: dict, soundcloud_url: str = "") -> str:
    if chosen.get("chapter_title"):     # BLUR CLUB (owner, 31 Dec)
        text = f"{chosen['chapter_title']}\n{chosen['claim']}\n\n🎧 Music by @{own_handle()}\n"
        return text + (f"{SOUNDCLOUD_LINE}: {_short_url(soundcloud_url)}\n" if _short_url(soundcloud_url) else "")
    if links().get("spotify_artist"):
        # owner, 29 Nov: links in TikTok / Instagram captions are not clickable, so no URL.
        # Owner, 30 Nov: one line "🟢 on Spotify: artist - song" (replaces the 🎧 line,
        # so the song name is not shown twice).
        text = f"{SPOTIFY_LINE}: {song_label}\n"
        if _short_url(soundcloud_url):
            # owner, 21 Dec: the song's SoundCloud link right below the Spotify line
            text += f"{SOUNDCLOUD_LINE}: {_short_url(soundcloud_url)}\n"
    else:
        text = f"🎧 {song_label}\n"
    text += f"{chosen['search_line']}\n"
    if chosen.get("question"):
        text += chosen["question"] + "\n"
    return text


def tail(chosen: dict) -> str:
    tags = [t for t in chosen["hashtags"] if t.lower() != "#carlecool"]
    return " ".join(["#carlecool", *tags])
