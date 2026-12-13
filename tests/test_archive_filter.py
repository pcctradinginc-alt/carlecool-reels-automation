"""Owner, 10 Dec: archive clips without unrest, police or military technology (#285), and the
homecoming reunion searched in every archive (\"alle\"), not only DVIDS."""
import json
from pathlib import Path
from types import SimpleNamespace

from carlecool import stylegate


def clip(title, source="nara"):
    return SimpleNamespace(id="x1", source=source, title=title, tags=())


def test_riots_and_military_technology_are_rejected_from_archives():
    assert stylegate.archive_unwanted(clip("Mississippi riots")) == "riots"
    assert stylegate.archive_unwanted(clip("{Airborne Radar Testing, 3 of 3]")) == "radar"
    assert stylegate.archive_unwanted(clip("Police patrol downtown", "europeana")) == "police"
    assert stylegate.blocked_words(clip("Mississippi riots")) == "riots"


def test_homecoming_and_stock_clips_stay_allowed():
    assert stylegate.archive_unwanted(clip("Soldiers return home to their families")) is None
    assert stylegate.archive_unwanted(clip("Navy ship homecoming at the pier", "dvids")) is None
    assert stylegate.archive_unwanted(clip("Downtown, Huntington Beach, ~1974", "prelinger")) is None
    assert stylegate.archive_unwanted(clip("police car at night", "pixabay")) is None  # stock: not this rule


def test_reunion_searches_every_archive():
    lana = json.loads(Path("directors/lana.json").read_text(encoding="utf-8"))
    reunion = lana["themes"]["california"]["reunion"]  # owner, 11 Dec: Summer Vibes
    assert "homecoming" in reunion["archive_queries"] and reunion["dvids_queries"]
    main = Path("carlecool/main.py").read_text(encoding="utf-8")
    assert "human_archive_words[:2] + list(_terms.source_queries(" in main   # NARA and Europeana
    assert "human_archive_words[:1] + list(_terms.source_queries(" in main   # Wikimedia
    assert "archive_unwanted(v)" in main


def test_nara_searches_reunion_words_first(tmp_path, monkeypatch):
    from carlecool import nara
    asked = []

    class FakeSearcher:
        def __init__(self, budget, session=None, allow=()):
            self.budget, self.used = 3, 0

        def search(self, query, *a, **k):
            asked.append(query)
            self.used += 1
            return []

    monkeypatch.setattr(nara, "api_key", lambda: "k")
    monkeypatch.setattr(nara, "run_budget", lambda: 3)
    monkeypatch.setattr(nara, "Searcher", FakeSearcher)
    nara.fetch_nara("lana", set(), tmp_path, run_key="r", max_clips=1,
                    queries=["boston", "yale", "seashore", "harvard"], priority=["homecoming", "welcome home"])
    assert list(dict.fromkeys(asked))[:2] == ["homecoming", "welcome home"]
    main = Path("carlecool/main.py").read_text(encoding="utf-8")
    assert "priority=human_archive_words[:3]" in main
