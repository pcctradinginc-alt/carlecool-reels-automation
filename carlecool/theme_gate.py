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

Creative Director System V2 (13 Dec 2026): theme membership is binding for EVERY theme of a
v2 director, not only for sports. Each theme names its topics (data/topic-vocabulary.json):
- "require": "title" — the clip's own title must name one of the theme's topics
  (sports themes: a loose stock search proves nothing);
- "require": "title_or_query" — the title, or for an untitled clip the search query it came
  from, must name one of the topics (the CLIP scene check then looks at the pictures);
- "exclusive" groups — a title that names a topic of such a group (another sport, an animal)
  that the theme does not include is off-theme, whatever it also names ("horse racing on a
  race track" is never motorsport).
No score can admit an off-theme clip; the check covers stock, library, archives, Commons,
Openverse, Pixabay, Coverr, signature and celebrity clips, the opening and closing shot,
the final edit and the caption hashtags.
"""
from __future__ import annotations

import re

from . import themes

# Words that name a different subject even when a focus word is present
# ("horse racing on a race track", "cycling race").
CONFLICTS = {
    "motorsport": ("horse", "jockey", "equestrian", "racehorse", "bicycle", "cycling", "cyclist", "peloton",
                   "boat", "rowing", "paddl", "kayak", "canoe", "marathon", "runner", "skate", "surf", "ski ",
                   "skiing", "dog", "greyhound", "camel", "pigeon", "toy", "slot car", "video game", "gaming",
                   # archive titles (Europeana / Beeld en Geluid are mostly Dutch, also German, French)
                   "paard", "renpaard", "rennpferd", "draverij", "harddraverij", "pferd", "cheval", "hippique", "cavall", "caball",
                   "wielren", "wielerwedstrijd", "fiets", "radrenn", "radfahr", "radsport", "cyclis", "ciclis",
                   "roei", "zeil", "segel", "schaats", "hond", "hund", "windhond"),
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


# Archive titles in other languages (owner's runs 13 Dec: "BEP VAN KLAVEREN ONTTROONT
# CHRISTOFORIDES - BOKSEN" and "Bokswedstrijd Holland-Duitsland" were dropped as "not boxing").
# Word beginnings: " boks" matches "boksen", "bokser", "bokswedstrijd".
FOREIGN = {
    "motorsport": ("autorace", "autoraces", "autoren", "motorrace", "motorren", "rennwagen", "renwagen",
                   "raceauto", "racewagen", "rennstrecke", "racebaan", "rallye", "formule 1", "formule een",
                   "formel 1", "großer preis", "grosser preis", "gran premio", "grand prix", "course automobile",
                   "courses automobiles", "automobilismo", "corsa automobil", "carrera de coches"),
    "boxing": ("boks", "boxkampf", "boxen", "boxer", "la boxe", "de boxe", "boxeur", "boxeo", "boxeador",
               "pugil", "faustkampf", "vuistvecht"),
    "gym": ("bodybuild", "krachtsport", "krachttrain", "krafttrain", "kraftsport", "gewichthef", "gewichtheb",
            "halters", "halterofil", "musculation", "culturis", "sollevamento pesi", "fitnessstudio"),
    "running": ("hardlo", "hardloop", "läufer", "langlauf", "marathonlauf", "atletiek", "leichtathlet",
                "athlétisme", "atletica", "atletismo", "course à pied", "veldloop", "crosscountry"),
    "soccer": ("voetbal", "fußball", "fussball", "calcio", "fútbol", "futbol"),
    "basketball": ("basketbal", "basquet", "pallacanestro"),
    "baseball": ("honkbal",),
    "racket": ("tennis", "tenis"),
}


# ------------------------------------------------------------------ v2 topics
TOPIC: dict | None = None  # {"director", "theme", "topics", "require", "exclusive", "forbid"} while a v2 Reel runs


def _vocabulary() -> dict:
    from .direction import VOCABULARY
    import json
    try:
        return json.loads(VOCABULARY.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"groups": {}, "topics": {}}


def topic_rule(director: str | None, theme: str | None) -> dict | None:
    """The membership rule of a v2 theme (None for legacy directors and unknown themes)."""
    from . import directors
    info = ((directors.get(director) or {}).get("themes") or {}).get(theme or "")
    if not info or not info.get("topics") or not (directors.get(director) or {}).get("v2"):
        return None
    vocab = _vocabulary()
    mine = list(info["topics"])
    forbid = []
    for group in info.get("exclusive") or ():
        forbid += [t for t in vocab.get("groups", {}).get(group, ()) if t not in mine]
    terms = {t: list(vocab.get("topics", {}).get(t, ())) for t in mine + forbid}
    return {"director": director, "theme": theme, "topics": mine, "require": info.get("require", "title"),
            "exclusive": list(info.get("exclusive") or ()), "forbid": forbid, "terms": terms,
            "welcome": [t for t in info.get("welcome") or () if t in mine],      # ... even where the title names a forbidden one
            "era": info.get("era"), "people_theme": any(t in ("hollywood", "photography") for t in mine)}


# Owner, 14 Dec ("Einschübe wie US-Flagge und Range Rover sind doch gewünscht"): the
# signature inserts of a Reel are wanted outside the theme; every theme check skips them
SIGNATURE_IDS: set[str] = set()


def use_topic(director: str | None, theme: str | None) -> dict | None:
    global TOPIC
    TOPIC = topic_rule(director, theme)
    SIGNATURE_IDS.clear()
    return TOPIC


def mark_signature(video_id) -> None:
    SIGNATURE_IDS.add(str(video_id))


def _topic_hit(text: str, topic_names, terms) -> str | None:
    t = _norm(text)
    for name in topic_names:
        for key in terms.get(name, ()):
            if _has(t, key):
                return name
    return None


# Audit 13 Dec (F05): a title that names one of these scenes contradicts every v2 theme unless
# the theme itself is about it; such a clip is never admitted by its search query alone.
SCENE_CLASH = ("office", "business", "businessman", "businesswoman", "meeting", "conference",
               "presentation", "laptop", "computer", "desk", "corporate", "coworking", "call center",
               "advertisement", "product shot", "logo", "abstract", "background", "texture",
               "animation", "3d render", "cgi", "green screen", "infographic", "slideshow")
# Audit 13 Dec (F06): a vintage theme (Mandler's history / archive themes) admits no clip whose
# title marks it as recent footage; years count from 1990 on.
MODERN = ("modern", "drone", "aerial drone", "4k", "8k", "uhd", "gopro", "smartphone", "selfie",
          "tiktok", "instagram", "electric car", "tesla", "formula e", "esports", "vr headset", "led screen")
_RECENT_YEAR = re.compile(r"\b(199\d|20\d\d)s?\b")
# A famous person in the title (celebrity footage, premieres) is never the subject of a v2 theme
# except the Hollywood / photography themes; identity itself cannot be verified from pixels.
CELEBRITY = ("celebrity", "celebrities", "famous", "red carpet", "premiere", "paparazzi", "influencer",
             "movie star", "pop star", "superstar", "award show", "autograph")
_GENERIC = {"video", "clip", "footage", "stock", "film", "untitled", "scene", "shot", "hd", "4k",
            "the", "a", "an", "of", "and", "in", "on", "with"}


def informative_title(title: str) -> bool:
    """A title that says something about the picture (not empty, not 'Video 12345')."""
    words = [w for w in _norm(title).split() if not w.isdigit() and w not in _GENERIC and len(w) > 1]
    return len(words) >= 2


def query_only(title: str, query: str = "", rule: dict | None = None) -> bool:
    """Admitted only through its search query: the pictures must then prove the theme (CLIP,
    strict scene check in main._check_theme_and_coherence; unscorable = out)."""
    rule = rule or TOPIC
    if not rule or rule.get("require") != "title_or_query":
        return False
    return (_topic_hit(title or "", rule["topics"], rule["terms"]) is None
            and _topic_hit(query or "", rule["topics"], rule["terms"]) is not None)


def topic_reason(title: str, query: str = "", rule: dict | None = None) -> str | None:
    """Why a clip is NOT part of the v2 theme; None = it belongs."""
    rule = rule or TOPIC
    if not rule:
        return None
    clash = _topic_hit(title or "", rule["forbid"], rule["terms"])
    if clash and not _topic_hit(title or "", rule.get("welcome", ()), rule["terms"]):
        return f"{clash} — not {rule['theme']}"
    t = _norm(title)
    if rule.get("era") == "vintage":
        modern = next((w for w in MODERN if _has(t, w)), None) or (
            _RECENT_YEAR.search(title or "") and _RECENT_YEAR.search(title or "").group(0))
        if modern:
            return f"{modern} — recent footage in the vintage theme {rule['theme']}"
    if not rule.get("people_theme"):
        celeb = next((w for w in CELEBRITY if _has(t, w)), None)
        if celeb:
            return f"{celeb} — celebrity footage is not {rule['theme']}"
    if _topic_hit(title or "", rule["topics"], rule["terms"]):
        return None
    if rule["require"] == "title_or_query":
        # the search query admits a clip whose title is silent about the topic (the CLIP scene
        # check then judges its pictures); a query of an excluded topic never does
        clash_q = _topic_hit(query or "", rule["forbid"], rule["terms"])
        if clash_q:
            return f"{clash_q} — not {rule['theme']}"
        if _topic_hit(query or "", rule["topics"], rule["terms"]):
            # audit 13 Dec (F05): the query alone is weak evidence — the title must at least
            # describe a picture, and must not name a scene that contradicts the theme
            if not informative_title(title):
                return f"not {rule['theme']} (title says nothing about the picture)"
            own = {k for name in rule["topics"] for k in rule["terms"].get(name, ())}
            scene = next((w for w in SCENE_CLASH if _has(_norm(title), w)
                          and not any(_has(_norm(k), w) for k in own)), None)
            if scene:
                return f"{scene} — not {rule['theme']} (title contradicts the search)"
            return None
        return f"not {rule['theme']} (neither title nor search names {', '.join(rule['topics'][:3])})"
    return f"not {rule['theme']} (title names none of {', '.join(rule['topics'][:3])})"


def topic_strength(title: str, query: str = "", rule: dict | None = None) -> float | None:
    """Narrative strength of the membership: own title 1.0, search query 0.6, none 0.0."""
    rule = rule or TOPIC
    if not rule:
        return None
    if _topic_hit(title or "", rule["topics"], rule["terms"]):
        return 1.0
    if _topic_hit(query or "", rule["topics"], rule["terms"]):
        return 0.6
    return 0.0


def hashtag_conflicts(tags) -> list[str]:
    """Caption hashtags that name a topic the v2 theme excludes (#equestrian on motorsport)."""
    if not TOPIC:
        return []
    return [t for t in tags if _topic_hit(str(t).lstrip("#").replace("_", " "), TOPIC["forbid"], TOPIC["terms"])]


def _norm(text: str) -> str:
    return " " + " ".join("".join(c if c.isalnum() else " " for c in (text or "").lower()).split()) + " "


def _has(text: str, key: str) -> bool:
    """Word beginning in the normalised title; keys of up to 3 letters only as a whole word
    ("box" must not match "Boxes of apples", "f1" not "f150")."""
    k = _norm(key).strip()
    return f" {k} " in text if len(k) <= 3 else f" {k}" in text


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
    keys += list(FOREIGN.get(family or "", ()))
    if not keys and group:
        keys = list(themes.focus_search_words()) + [group]
    if group:
        names = themes.legends().get(group, [])
        keys += names
        keys += [n.split()[-1] for n in names if len(n.split()[-1]) > 4]  # "Senna", "Schumacher"
    return tuple(dict.fromkeys(k.lower() for k in keys if k))


def active() -> bool:
    """A v2 theme, a sports theme (men allowed) or a focus Reel — the gate decides membership."""
    from . import stylegate as people_gate
    return bool(TOPIC) or bool(themes.focus()) or bool(people_gate.PEOPLE_ALL)


def reason(title: str, query: str = "") -> str | None:
    """Why a clip is NOT part of the theme; None = it belongs. Title first, the search
    query only for untitled clips (a loose stock search proves nothing)."""
    text = title if (title or "").strip() else query
    if TOPIC:  # Creative Director System V2: binding membership for every theme
        why = topic_reason(title, query)
        if why:
            return why
    if themes.focus():
        keys = focus_keys()
        if not keys:
            return None  # unknown focus word: fall back to the general sports rule below
        t = _norm(text)
        family, _group = focus_family()
        hit = next((k for k in keys if _has(t, k)), None)
        if not hit:
            return f"not {focus_label()}"
        clash = next((c for c in CONFLICTS.get(family or "", ()) if f" {c}" in t), None)
        if clash:
            return f"{clash.strip()} — not {focus_label()}"
        return None
    from . import stylegate as people_gate
    if people_gate.PEOPLE_ALL and not TOPIC and not themes.sports_title_ok(title, query or ""):
        return "no sport in title"
    return None


def clip_reason(video) -> str | None:
    if str(getattr(video, "id", "")) in SIGNATURE_IDS:
        return None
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


def edit_issues(selected, details: dict, left_out=frozenset()) -> list[str]:
    """Theme findings for the visual critic (audit, 13 Dec: the critic scored the horse
    opening of a motorsport Reel 88.7 % "without issues" — it never knew the theme)."""
    if not active() or not isinstance(details, dict):
        return []
    used_idx = details.get("used_sources") or [i for i in range(len(selected)) if i not in left_out]
    used = [selected[i] for i in used_idx if 0 <= i < len(selected)]
    issues = [f"off-theme clip in the edit: {x}" for x in violations(used)]
    plan = details.get("edit_plan") or []
    first = plan[0].get("source_index") if plan and isinstance(plan[0], dict) else None
    if isinstance(first, int) and 0 <= first < len(selected):
        why = clip_reason(selected[first])
        if why:
            issues.insert(0, f"opening clip off theme: {getattr(selected[first], 'id', '?')} ({why})")
    return issues


def judge(verdict: dict, issues: list[str]) -> dict:
    """An off-theme edit can never look good to the critic: issues first, score at most 0.3."""
    if issues and isinstance(verdict, dict):
        verdict["theme_issues"] = list(issues)
        verdict["issues"] = list(issues) + [i for i in verdict.get("issues") or [] if i not in issues]
        verdict["score"] = min(float(verdict.get("score") or 0), 0.3)
    return verdict
