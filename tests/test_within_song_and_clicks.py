"""Audit, 13 Dec: comparisons within the same song; counted song links."""
import hashlib
import hmac
from datetime import datetime, timezone

from carlecool import clicks, within_song


def _row(track, level, rel, platform="tiktok", **facts):
    return {"track_id": track, "platform": platform, "relative": rel, "parts": {"watch": rel / 4},
            "facts": dict({"length_bucket": level}, **facts)}


def test_each_song_is_its_own_control():
    rows = []
    for i in range(6):  # song i is popular or not, but short always beats long by 50 % within it
        base = 0.3 + i
        rows += [_row(f"s{i}", "short", base * 1.5), _row(f"s{i}", "long", base)]
    rows.append(_row("s9", "short", 99))  # a song with only one side contributes nothing
    res = within_song.compare(rows, "length_bucket")
    assert res["short"]["songs"] == 6 and res["short"]["lift"] == 0.5
    assert res["short"]["same_direction"] == "6/6" and res["short"]["recommend"] == "more"
    assert res["short"]["clean_pairs"] == 6
    assert res["long"]["recommend"] == "less"


def test_too_few_songs_or_mixed_direction_gives_no_recommendation():
    rows = [r for i in range(4) for r in (_row(f"s{i}", "short", 2), _row(f"s{i}", "long", 1))]
    assert within_song.compare(rows, "length_bucket")["short"]["recommend"] is None
    mixed = [r for i in range(8) for r in (_row(f"s{i}", "short", 2 if i % 2 else 1), _row(f"s{i}", "long", 1.5))]
    assert within_song.compare(mixed, "length_bucket")["short"]["recommend"] is None


def test_platforms_stay_separate():
    rows = [_row("s1", "short", 2), _row("s1", "long", 1), _row("s1", "short", 1, "instagram")]
    rep = within_song.report(rows)
    assert rep["tiktok"]["relative"]["length_bucket"]["short"]["songs"] == 1
    assert "length_bucket" not in rep["instagram"]["relative"]


class _Resp:
    def __init__(self, rows): self.rows = rows
    def raise_for_status(self): pass
    def json(self): return {"rows": self.rows}


class _Session:
    def __init__(self): self.urls = []
    def get(self, url, timeout):
        self.urls.append(url)
        return _Resp([{"day": "2026-12-12", "platform": "tt", "track": "", "clicks": 3},
                      {"day": "2026-12-12", "platform": "ig", "track": "77", "clicks": 1},
                      {"day": "bad", "platform": "tt", "clicks": 9}])


def test_fetch_signs_a_short_lived_read_request_and_merges():
    secret = "s" * 40
    s = _Session()
    rows = clicks.fetch("https://w.example", secret, session=s, now=1000)
    mac = hmac.new(secret.encode(), b"go-stats/1600", hashlib.sha256).hexdigest()
    assert s.urls == [f"https://w.example/go-stats/1600/{mac}"]
    data = clicks.merge({}, rows)
    assert data["days"] == {"2026-12-12": {"tiktok": {"all": 3}, "instagram": {"77": 1}}}
    assert clicks.fetch("", secret, session=s) == [] and clicks.fetch("https://w.example", "short", session=s) == []


def test_music_interest_per_1000_views():
    data = {"days": {"2026-12-12": {"tiktok": {"all": 3}}, "2026-10-01": {"tiktok": {"all": 50}}}}
    perf = {"posts": {"a": {"at": "2026-12-11T10:00:00", "checkpoints": {"d2": {"platforms": {"tiktok": {"views": 600}}}}},
                      "b": {"at": "2026-12-10T10:00:00", "checkpoints": {"d2": {"valid": False, "platforms": {"tiktok": {"views": 9999}}}}}}}
    out = clicks.music_interest(data, perf, datetime(2026, 12, 13, tzinfo=timezone.utc))
    assert out["tiktok"]["7d"] == {"clicks": 3, "views": 600, "per_1000_views": 5.0}
    assert out["instagram"]["7d"]["per_1000_views"] is None
    assert "TikTok 3, 5.0/1.000 Views" in clicks.summary(out)
