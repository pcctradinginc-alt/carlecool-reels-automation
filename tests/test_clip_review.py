"""Clip list with replace links in the review mail (owner, 6 Dec)."""
import hashlib
import hmac
import json

import pytest

from carlecool import clip_review

META = {
    "sha256": "a" * 64,
    "footage_sources": [
        {"id": "c1", "title": "Pool at dusk", "provider": "coverr", "used": True},
        {"id": "c2", "title": "Unused", "provider": "pexels", "used": False},
        {"id": "nara-1", "title": "Convertible 1962", "provider": "nara", "used": True},
    ],
    "edit_plan": [
        {"source_index": 2, "source_offset": 0, "duration": 2.0},
        {"source_index": 0, "source_offset": 1, "duration": 1.5},
        {"source_index": 2, "source_offset": 3, "duration": 1.0},
    ],
}


def test_shots_follow_the_edit_and_skip_unused():
    items = clip_review.shots(META)
    assert [i["n"] for i in items] == [2, 0]
    assert items[0]["at"] == 0.8 and items[1]["at"] == 2.75


def test_replace_links_are_signed_like_approval_links():
    secret = "s" * 40
    links = clip_review.replace_links("https://github.com/o/r/issues/15", META, 990, clip_review.shots(META),
                                      base_url="https://approve.example.workers.dev", secret=secret, now=1_800_000_000)
    assert set(links) == {0, 2}
    path = links[2].split("workers.dev/")[1]
    payload, mac = path.rsplit("/", 1)
    assert payload.startswith("review/15/990/" + "a" * 64 + "/replace-2/")
    assert mac == hmac.new(secret.encode(), payload.encode(), hashlib.sha256).hexdigest()


def test_mail_sections_escape_and_number():
    items = clip_review.shots(dict(META, footage_sources=[dict(META["footage_sources"][0], title="<b>x</b>"),
                                                          *META["footage_sources"][1:]]))
    html = clip_review.html_section(items, {0: "https://x/review/1"}, {0: "clip0@c"})
    assert "&lt;b&gt;x&lt;/b&gt;" in html and "cid:clip0@c" in html and "Ersetzen" in html
    text = clip_review.text_section(items, {})
    assert text.splitlines()[1].startswith("1. Convertible 1962")


def test_parse_replace():
    assert clip_review.parse_replace("/revise replace 2,0", META) == ["nara-1", "c1"]
    for bad in ("/revise replace", "/revise replace 9", "/revise replace 1;rm", "/revise replace 1 2"):
        with pytest.raises(ValueError):
            clip_review.parse_replace(bad, META)


def test_prepare_replacement_blocks_and_keeps(tmp_path, monkeypatch):
    from carlecool import revise, stylegate
    path = tmp_path / "blocked.json"
    path.write_text(json.dumps({"note": "n", "clips": {}}))
    monkeypatch.setattr(revise, "BLOCKED_PATH", path)
    for var in ("CARLECOOL_PREFER_CLIPS", "CARLECOOL_REPLACED_CLIPS", "CARLECOOL_DIRECTORS", "CARLECOOL_THEME", "CARLECOOL_TRENDS"):
        monkeypatch.setenv(var, "")  # restored (removed) after the test
    old = dict(META, reel_facts={"director": "lana", "theme": "dynasty", "trend_variant": "B"})
    target = revise.prepare_replacement(old, ["nara-1"], 202)
    assert "nara-1" in json.loads(path.read_text())["clips"]
    import os
    assert os.environ["CARLECOOL_PREFER_CLIPS"] == "c1" and os.environ["CARLECOOL_REPLACED_CLIPS"] == "nara-1"
    assert os.environ["CARLECOOL_DIRECTORS"] == "lana" and os.environ["CARLECOOL_THEME"] == "dynasty"
    assert target.as_posix().endswith("variant_b/reel_metadata.json")
    stylegate._BLOCKED_CLIPS = None


def test_review_mail_contains_clip_list():
    from carlecool.review import review_html, review_plain_text
    meta = dict(META, title="t", duration=15, caption="c")
    items = clip_review.shots(meta)
    html = review_html("", meta, clip_html=clip_review.html_section(items, {}, {}))
    assert "BILDER IM VIDEO" in html
    assert "BILDER IM VIDEO" in review_plain_text("", meta, clip_text=clip_review.text_section(items, {}))


def test_kept_scenes_come_before_the_ones_shown_longest_ago():
    """2 Jan: one scene of an EP Reel was to go. The other six had been shown the day before, so they came last in line
    and none of them was in the new version."""
    from carlecool.scene_store import rotate_sources
    shown = {f"c{n}": f"2026-12-{n:02d}" for n in range(1, 30)}
    matches = [(cid, {"source_hash": cid, "private_scene": True}) for cid in shown]
    order = [cid for cid, _ in rotate_sources(matches, shown, {"c28", "c29"}, ())]
    assert order[:4] == ["c28", "c29", "c1", "c2"]


@pytest.mark.parametrize("module", ["blur_club", "grace_grit"])
def test_a_mix_hands_the_kept_scenes_on(module):
    """Themes that mix two or more worlds choose their scenes themselves."""
    import importlib
    import inspect
    source = inspect.getsource(importlib.import_module(f"carlecool.{module}").pool)
    first = source.index("library.candidates(")
    assert "prefer=prefer" in source[first:source.index(")\n", first + 200)]


def _gap(monkeypatch, there, kept, gone, worlds, refuse=()):
    """→ scenes left after the gap is filled; `there`: scenes that passed every check, in their order."""
    from carlecool import blur_club, reel_delivery, scene_store
    monkeypatch.setenv("CARLECOOL_PREFER_CLIPS", ",".join(kept))
    monkeypatch.setenv("CARLECOOL_REPLACED_CLIPS", ",".join(gone))
    monkeypatch.setattr(scene_store, "runtime", lambda: (None, None, {c: {"world": w} for c, w in worlds.items()}))
    monkeypatch.setattr(blur_club, "group", lambda entry: entry.get("world"))
    out = set()

    def leave_out(clips):
        if clips & set(refuse):
            return "too few clips"
        out.update(clips)
        return ""
    reel_delivery._only_the_gap(dict(enumerate(there)), leave_out)
    return [c for i, c in enumerate(there) if i not in out]


def test_only_the_replaced_scene_is_new(monkeypatch):
    worlds = {"b1": "ballet", "b2": "ballet", "d1": "dance", "gone": "ballet", "n-club": "club", "n-dance": "dance",
              "n-ballet": "ballet", "n-ballet2": "ballet"}
    there = ["b1", "b2", "d1", "n-club", "n-dance", "n-ballet", "n-ballet2"]
    assert _gap(monkeypatch, there, ["b1", "b2", "d1"], ["gone"], worlds) == ["b1", "b2", "d1", "n-ballet"]      # same world
    # a kept scene that did not pass its checks this time leaves a gap of its own
    assert _gap(monkeypatch, there[1:], ["b1", "b2", "d1"], ["gone"], worlds) == ["b2", "d1", "n-ballet", "n-ballet2"]
    # no scene of that world: any other fills the gap; a world that would get too thin keeps what it has
    assert _gap(monkeypatch, there[:5], ["b1", "b2", "d1"], ["gone"], worlds) == ["b1", "b2", "d1", "n-club"]
    assert _gap(monkeypatch, there, ["b1", "b2", "d1"], ["gone"], worlds, refuse=[3]) == ["b1", "b2", "d1", "n-club", "n-ballet"]
    assert _gap(monkeypatch, there, [], [], worlds) == there                                                    # a normal Reel
