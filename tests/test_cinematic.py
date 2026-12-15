

def test_bar_grid_follows_tracked_beats_past_last_downbeat_10_dec():
    from carlecool.cinematic import plan_cuts_from_beats
    # tempo slows from 0.5 s to 0.55 s per beat after 8 s; downbeats only detected up to 4 s
    beats = [i * 0.5 for i in range(17)] + [8 + i * 0.55 for i in range(1, 22)]
    downs = [0.0, 2.0, 4.0]
    out = plan_cuts_from_beats(20.0, beats, downs, [0.6] * len(beats), pace="medium")
    t, cuts = 0.0, []
    for d in out[:-1]:
        t += d
        cuts.append(t)  # V3: cuts sit on the beat (CUT_LEAD_FRAMES = 0)
    for c in cuts:
        assert min(abs(c - b) for b in beats) < 0.03, (c, cuts)
