"""Owner's master search list (6 Dec): merged into the themes, rule-checked, mixed lanes."""
import json
from pathlib import Path

from carlecool import search_terms, stylegate, themes
from carlecool.video import Video

DOC = json.loads(Path("data/search-taxonomy.json").read_text(encoding="utf-8"))


def test_every_section_maps_to_an_existing_theme():
    for row in DOC["motifs"]:
        assert row["theme"] is None or row["theme"] in themes.THEMES[row["world"]], row["section"]
    for row in DOC["archive"]:
        assert all(t in themes.THEMES[row["world"]] for t in row["themes"]), row["section"]
    assert set(DOC["weights"]) == {"theme", "emotion", "archive", "broll", "experimental"}


def test_owner_rules_drop_forbidden_terms():
    for term, why in (("couple holding hands", "couple"), ("children running", "child"),
                      ("cigarette smoke", "smoking"), ("cowboy boots", "women"), ("jfk sailing", "person"),
                      ("tokyo alley", "world"), ("ferrari testarossa", "ferrari"), ("vintage coca cola sign", "brand")):
        assert search_terms.rejected(term), term
    assert search_terms.rejected("navy homecoming", "warm") is None
    assert search_terms.rejected("navy homecoming", "club")
    assert search_terms.rejected("wooden sailboat") is None


def test_merged_theme_words_stay_searchable():
    for key in ("lana", "night"):
        for name, info in themes.THEMES[key].items():
            for w in info["words"]:
                assert len(w.split()) <= 2 and stylegate.blocked_words(Video("x", "coverr", title=w)) is None, (name, w)
            for p in list(info.get("phrases") or ()) + list(info.get("archive_words") or ()):
                assert search_terms.rejected(p, name) is None or p in _director_terms(key, name), (name, p)
    assert "mountain creek" in themes.THEMES["lana"]["yosemite"]["words"]
    assert "air cooled porsche" in themes.THEMES["night"]["drive"]["phrases"]
    assert "military homecoming" in themes.THEMES["lana"]["warm"]["archive_words"]


def _director_terms(key, name):
    d = json.loads(Path(f"directors/{key}.json").read_text(encoding="utf-8"))["themes"].get(name, {})
    return set(d.get("archive_words") or ()) | set(d.get("words") or ())


def test_lanes_follow_the_owner_weights():
    assert search_terms.lane_counts(7) == {"theme": 3, "emotion": 2, "broll": 1, "experimental": 1}
    assert search_terms.lane_counts(3)["theme"] >= 2
    w = themes.words("lana", None, "dynasty", "run-a", 7, theme_only=True)
    info = themes.THEMES["lana"]["dynasty"]
    assert len(w) == 7 and len(set(w)) == 7
    assert sum(x in info["words"] for x in w) >= 3
    emotion = search_terms.pool("emotion", "lana")
    assert sum(x in emotion for x in w) >= 1


def test_night_emotion_terms_carry_a_night_cue_and_mix_can_be_switched_off(monkeypatch):
    assert all(any(c in t for c in search_terms.NIGHT_WORDS) for t in search_terms.pool("emotion", "night"))
    monkeypatch.setenv("CARLECOOL_SEARCH_MIX", "off")
    w = themes.words("lana", "night", "drive", "run-b", 7, theme_only=True)
    assert all(x in themes.THEMES["night"]["drive"]["words"] for x in w)


def test_persons_are_kept_but_not_searched():
    assert DOC["persons"]["enabled"] is False and DOC["persons"]["sections"]["Kennedy-Familie"]
    all_terms = [t for k in ("lana", "night") for i in themes.THEMES[k].values()
                 for t in list(i["words"]) + list(i.get("phrases") or ()) + list(i.get("archive_words") or ())]
    assert not any("kennedy" in t or "grace kelly" in t for t in all_terms)
