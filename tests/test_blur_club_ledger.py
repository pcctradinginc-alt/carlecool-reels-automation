"""BLUR CLUB: a world that fell behind over the last Reels gets more room in the next one (owner, 31 Dec: ballet dominates)."""
import json
from pathlib import Path

import pytest

from carlecool import blur_club, history

SONGS = {c["track_id"]: code for code, c in blur_club.settings()["chapters"].items()}
TRACK = {code: song for song, code in SONGS.items()}
GROUPS = {0: "ballet", 1: "ballet", 2: "dance", 3: "dance", 4: "club"}


@pytest.fixture(autouse=True)
def fresh(monkeypatch):
    monkeypatch.delenv("CARLECOOL_FOOTAGE", raising=False)
    yield
    blur_club.reset()


def shown(code="0x", kind="daily", **worlds):
    return {"theme": "blur_club", "kind": kind, "chapter": code, "variant": "A",
            "worlds": {**dict.fromkeys(blur_club.GROUPS, 0.0), **worlds}}


def test_without_a_memory_every_chapter_comes_as_it_is_written():
    for code, song in TRACK.items():
        chapter = blur_club.settings()["chapters"][code]
        for past in ([], [{"theme": "blur_club", "kind": "daily", "chapter": code, "variant": "A"}]):       # not measured yet
            reel = blur_club.use(song, "", past)
            assert reel["shares"] == pytest.approx(chapter["shares"]) and reel["opens"] is None
            assert blur_club.openers(GROUPS, []) == {0, 1, 2, 3}


def test_a_reel_without_ballet_is_made_up_for():
    reel = blur_club.use(TRACK["0x"], "", [shown(dance=1.0)])
    aim, want = reel["shares"], blur_club.settings()["chapters"]["0x"]["shares"]
    assert sum(aim.values()) == pytest.approx(1) and aim["dance"] < 0.2
    # who was furthest behind gets the most: the missing club scenes do not take the room of the missing ballet
    assert aim["ballet"] - want["ballet"] > 0.1 > 2 * (aim["club"] - want["club"]) - 0.05 and aim["ballet"] > 2 * aim["club"]
    assert reel["opens"] == "ballet" and blur_club.openers(GROUPS, []) == {0, 1}
    assert blur_club.openers(GROUPS, [], {0, 1}) == {2, 3}                     # no ballet left: a dancing body all the same
    assert reel["shares"]["light"] == 0                                       # a world the chapter does without stays out
    more = blur_club.use(TRACK["0x"], "", [shown(dance=1.0)] * 9)
    assert more["shares"] == pytest.approx(reel["shares"])                     # one Reel never makes up for all of it


def test_too_much_ballet_gives_the_street_its_turn():
    reel = blur_club.use(TRACK["ff"], "", [shown("ff", ballet=1.0)] * 2)
    assert reel["opens"] == "dance" and reel["shares"]["ballet"] < 0.65 and reel["shares"]["dance"] > 0.15
    assert min(v for v in reel["shares"].values()) > 0                         # no chapter loses a world of its own


def test_only_reels_that_came_for_approval_count_and_only_the_last_nine():
    assert not any(blur_club.behind([shown(kind="test", dance=1.0), shown(kind="revision", dance=1.0),
                                     dict(shown(dance=1.0), theme="grace_grit")]).values())
    exact = shown("0x", **blur_club.settings()["chapters"]["0x"]["shares"])
    assert blur_club.behind([shown(dance=1.0)] + [exact] * 8)["ballet"] == pytest.approx(0.45)
    assert blur_club.behind([shown(dance=1.0)] + [exact] * 9)["ballet"] == pytest.approx(0)


def test_a_named_variant_and_a_trial_with_chosen_recordings_stay_as_they_are(monkeypatch):
    past = [shown(dance=1.0)] * 3
    reel = blur_club.use(TRACK["0x"], "B", past)
    assert reel["opens"] is None and reel["shares"]["ballet"] == pytest.approx(0.45)
    monkeypatch.setenv("CARLECOOL_FOOTAGE", "CEC-HIP-061:063")
    reel = blur_club.use(TRACK["0x"], "", past)
    monkeypatch.setattr(blur_club, "group", lambda entry: "dance")
    from carlecool import library, scene_store
    monkeypatch.setattr(scene_store, "runtime", lambda: (None, "x", {f"s{n}": {"id": f"s{n}", "seconds": 9.0} for n in range(6)}))
    monkeypatch.setattr(scene_store, "hydrate", lambda *a, **k: None)
    monkeypatch.setattr(library, "candidates", lambda *a, **k: [])
    with pytest.raises(ValueError, match="usable dance"):
        blur_club.pool({"clips": {}}, 14, set(), set(), set(), {}, {})
    assert blur_club.REEL["shares"]["dance"] == 1.0 and blur_club.REEL["opens"] is None


def test_over_many_reels_ballet_leads_and_both_worlds_open():
    """The clip that opens fills 40 % of each Reel here, the others follow the aim: with street dance opening every time
    ballet stays far under its share; with the memory it comes back to it."""
    past, opened = [], []
    for n in range(18):
        code = ("0x", "ff", "00")[n % 3]
        reel = blur_club.use(TRACK[code], "", past, str(n))
        first = reel["opens"] or "dance"
        opened.append(first)
        past.append(shown(code, **{g: 0.6 * v + 0.4 * (g == first) for g, v in reel["shares"].items()}))
    mean = {g: sum(p["worlds"][g] for p in past) / len(past) for g in blur_club.GROUPS}
    assert mean["ballet"] == pytest.approx(0.6, abs=0.05) and mean["ballet"] > mean["dance"]
    assert {"ballet", "dance"} == set(opened)


def test_the_history_remembers_what_a_reel_showed(monkeypatch):
    monkeypatch.setenv("CARLECOOL_ACTIVE_PROJECT", "blur_club")
    sent = {}

    class Reply:
        content = b"{}"
        def __init__(self, data=None): self.data = data or {}
        def raise_for_status(self): pass
        def json(self): return self.data

    class Session:
        def request(self, method, url, json=None, **_):
            if method == "PUT":
                sent.update(json)
                return Reply()
            import base64
            return Reply({"sha": "1", "encoding": "base64", "content": base64.b64encode(b'{"version": 1, "previews": []}').decode()})
    meta = {"track_id": TRACK["0x"], "sha256": "a" * 64, "video_ids": ["scene-1"],
            "reel_facts": {"director": "diamond_visuals", "theme": "blur_club", "ep": {"chapter": "0x", "variant": "A"}},
            "blur_club_mix": {"ballet_share": 0.2612, "dance_share": 0.5, "club_share": 0.2388, "light_share": 0.0, "other_seconds": 0.0, "ok": True}}
    assert history.record_preview_delivery(meta, run_id=5, token="t", repo="o/r", session=Session())
    import base64
    entry = json.loads(base64.b64decode(sent["content"]))["previews"][0]
    assert entry["worlds"] == {"ballet": 0.261, "dance": 0.5, "club": 0.239, "light": 0.0}
    assert blur_club.behind([entry])["ballet"] == pytest.approx(0.189)


def test_the_guide_is_written_down():
    text = Path("docs/blur-club.md").read_text(encoding="utf-8")
    assert blur_club.LEDGER == 9 and "letzten neun Vorschläge" in text and "`worlds`" in text
