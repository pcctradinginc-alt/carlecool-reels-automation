import numpy as np

from carlecool.cinematic import Shot, plan_cuts_from_beats
from carlecool.look import TIMELINE_FPS, most_active


def _grid(bpm, seconds=21.0):
    p = 60 / bpm
    beats = [i * p for i in range(int(seconds / p))]
    energy = [0.5 + 0.5 * ((i // 8) % 2) for i in range(len(beats))]
    return beats, beats[::4], energy


def test_action_mode_cuts_faster_on_wild_song():
    beats, bars, energy = _grid(124)
    calm = plan_cuts_from_beats(21.0, beats, bars, energy, pace="slow", sections=True, kicks=beats)
    wild = plan_cuts_from_beats(21.0, beats, bars, energy, pace="slow", sections=True, kicks=beats, action=True)
    assert len(wild) > len(calm)
    assert max(wild) < max(calm)
    assert abs(sum(wild) - 21.0) < 1e-6
    # every inner cut sits on a beat (minus the one-frame lead)
    t = 0.0
    for d in wild[:-1]:
        t += d
        assert min(abs(t + __import__('carlecool.cinematic', fromlist=['x']).CUT_LEAD_FRAMES / 24 - b) for b in beats) < 0.02  # V3: no cut lead


def test_most_active_picks_moving_window_without_overlap():
    tl = np.ones(60)
    tl[30:42] = 20.0  # the action sits at 5–7 s of a 10 s clip
    shots = [Shot(1, 0.0, 1.0), Shot(0, 0.0, 2.0), Shot(1, 0.0, 1.0), Shot(0, 0.0, 2.0)]
    out = most_active(shots, {0: tl}, [10.0, 10.0], locked={0, 3})
    assert abs(out[1].source_offset - 5.0) < 0.2
    assert out[3] == shots[3]


def test_focus_reel_commons_words_stay_in_sport(monkeypatch):
    from carlecool import themes
    monkeypatch.setenv("CARLECOOL_FOCUS", "Ayrton Senna")
    words = themes.focus_search_words("x")
    assert words and not any(w in " ".join(words) for w in ("baseball", "boxing", "boxer"))
    monkeypatch.delenv("CARLECOOL_FOCUS")
    assert themes.focus_search_words("x") == []


def test_downbeat_gap_is_filled_from_tracked_beats():
    beats, bars, energy = _grid(136)
    holey = [b for b in bars if not 8.0 < b < 12.5]
    iv = plan_cuts_from_beats(21.0, beats, holey, energy, pace="slow", sections=True, kicks=beats, action=True)
    assert max(iv) < 3.0


def test_gap_without_tracked_beats_is_divided_into_bars():
    beats, bars, energy = _grid(136)
    keep = [i for i, b in enumerate(beats) if not 3.6 < b < 6.8]
    b2 = [beats[i] for i in keep]
    e2 = [energy[i] for i in keep]
    holey = [b for b in bars if not 3.6 < b < 6.8]
    iv = plan_cuts_from_beats(21.0, b2, holey, e2, pace="slow", sections=True, kicks=b2, action=True)
    assert max(iv) < 2.7
