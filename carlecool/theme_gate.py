"""Theme membership as a hard precondition for every clip (audit, 13 Dec).

Run 49080509183 ("sportsday:motorsport mix") opened on "Horses in the mountains" and
tagged #surfing #equestrian: the sports gate only asked "any sport?", the coherence cut
then dropped three Formula racing clips because they did not look like the horses.

Rules:
- A focus Reel ("sportsday:motorsport mix", "sportsday:Ayrton Senna") uses ONLY clips
  whose own title names the focus sport (or one of its legends). No other sport, no
  general montage, no visual-similarity override.
- A sports theme without focus keeps the general rule: the title names a sport.
- Other themes are unchanged here (their scene check covers every clip).
- Too little focus material fails the Reel (owner, 13 Dec: "Ein Motorsportvideo darf
  bei Materialmangel auch ausfallen") — never a Reel of another sport.
The gate runs before the download, before the edit and again on the rendered sources.
"""
from __future__ import annotations

from . import themes

# Words that name a different subject even when a focus word is present
# ("horse racing on a race track", "cycling race").
CONFLICTS = {
    "motorsport": ("horse", "jockey", "equestrian", "racehorse", "bicycle", "cycling", "cyclist", "peloton",
                   "boat", "rowing", "paddl", "kayak", "canoe", "marathon", "runner", "skate", "surf", "ski ",
                   "skiing", "dog", "greyhound", "camel", "pigeon", "toy", "slot car", "video game", "gaming"),
}
# Title words that name the focus sport beyond the search keys in themes.SPORTS.
EXTRA = {
    "motorsport": ("race car", "racecar", "racing car", "motor race", "motor racing", "auto racing", "autorace",
                   "automobile race", "speedway", "rally", "nascar", "indy", "indycar", "formula", "grand prix",
                   "kart", "pit lane", "pitlane", "paddock", "race driver", "racing driver", "le mans",
                   "touring car", "drag race", "dragster", "autodromo", "circuit de", "monza", "silverstone",
                   "nurburgring", "nürburgring", "interlagos", "zandvoort"),
    # owner, 13 Dec: boxing / gym focus Reels failed — clips like "Wrapping hand with a
    # bandage" or "heavy bag" were dropped because the title lacked the word "boxing"
    "boxing": ("boxer", "boxers", "punch", "punches", "punching", "heavy bag", "punching bag", "sparring",
               "hand wrap", "hand wraps", "wrapping hand", "bandage", "boxing glove", "gloves",
               "shadowbox", "shadowboxing", "jab", "uppercut", "ring ropes", "kickboxing"),
    "gym": ("workout", "fitness", "dumbbell", "dumbbells", "barbell", "kettlebell", "squat", "squats",
            "deadlift", "pull up", "pull ups", "push up", "push ups", "weights", "weightlifting",
            "exercise", "calisthenics", "sit ups", "crossfit", "gym"),
    "running": ("runner", "runners", "running", "jogging", "jogger", "sprint", "sprinter", "sprinting",
                "marathon", "racetrack", "track and field", "stadium track"),
}


def _norm(text: str) -> str:
    return " " + " ".join("".join(c if c.isalnum() else " " for c in (text or "").lower()).split()) + " "


def focus_family() -> tuple[str | None, str | None]:
    """(sport family in themes.SPORTS, legends group) of the current focus; (None, None) = no focus."""
    f = themes.focus().lower()
    if not f:
        return None, None
    family, _people = themes.focus_plan()
    group = themes.legend_sport(f) or next((g for w, (_fam, g) in themes.FOCUS_ALIASES.items() if w in f), None)
    if not family and not group:
        alias = {"schumacher": "motorsport", "senna": "motorsport", "jordan": "basketball", "magic": "basketball"}
        group = alias.get(f)
        family = group if group in themes.SPORTS else None
    return family, group


def focus_label() -> str:
    family, group = focus_family()
    return family or group or themes.focus()


def focus_keys() -> tuple[str, ...]:
    family, group = focus_family()
    keys = list(themes.SPORTS.get(family or "", ()))
    keys += list(EXTRA.get(family or "", ()))
    if not keys and group:
        keys = list(themes.focus_search_words()) + [group]
    if group:
        names = themes.legends().get(group, [])
        keys += names
        keys += [n.split()[-1] for n in names if len(n.split()[-1]) > 4]  # "Senna", "Schumacher"
    return tuple(dict.fromkeys(k.lower() for k in keys if k))


def active() -> bool:
    """A sports theme (men allowed) or a focus Reel — the gate decides membership."""
    from . import stylegate as people_gate
    return bool(themes.focus()) or bool(people_gate.PEOPLE_ALL)


def reason(title: str, query: str = "") -> str | None:
    """Why a clip is NOT part of the theme; None = it belongs. Title first, the search
    query only for untitled clips (a loose stock search proves nothing)."""
    text = title if (title or "").strip() else query
    if themes.focus():
        keys = focus_keys()
        if not keys:
            return None  # unknown focus word: fall back to the general sports rule below
        t = _norm(text)
        family, _group = focus_family()
        hit = next((k for k in keys if f" {_norm(k).strip()}" in t), None)
        if not hit:
            return f"not {focus_label()}"
        clash = next((c for c in CONFLICTS.get(family or "", ()) if f" {c}" in t), None)
        if clash:
            return f"{clash.strip()} — not {focus_label()}"
        return None
    from . import stylegate as people_gate
    if people_gate.PEOPLE_ALL and not themes.sports_title_ok(title, query or ""):
        return "no sport in title"
    return None


def clip_reason(video) -> str | None:
    return reason(getattr(video, "title", "") or "", getattr(video, "query", "") or "")


def scene_prompts(default):
    """In a focus Reel the semantic scene check asks for the focus sport, not for the
    theme's general sports (sportsday prompts name tennis and baseball, which made the
    check reject a Formula racing driver in run 49080509183)."""
    if not themes.focus():
        return default
    words = list(themes.focus_search_words())[:10]
    return tuple(f"a film still of {w}" for w in words) or default


def violations(videos) -> list[str]:
    """Clips in the final edit that do not belong to the theme (must be empty)."""
    return [f"{getattr(v, 'id', '?')} ({r})" for v in videos for r in [clip_reason(v)] if r]
