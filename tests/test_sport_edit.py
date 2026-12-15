from carlecool.cinematic import Shot
from carlecool.sport_edit import align_action, choose_session, reference_report
from carlecool.video import Video


def test_documented_session_is_preferred_and_respects_exclusions():
    archive = [Video(str(i), "wikimedia", page_url="https://commons.wikimedia.org/wiki/File:Game")
               for i in range(6)]
    owned = [Video(str(i), "owned", sport_session="baseball-game")
             for i in range(6, 12)]
    videos = archive + owned
    dna = [None] * len(videos)
    key, clips = choose_session(videos, dna, {7})
    assert key == "session:baseball-game"
    assert clips == {6, 8, 9, 10, 11}
    assert choose_session(videos, dna, {7, 8}, required=key) == (None, set())


def test_motion_alignment_keeps_shot_bounds_and_ignores_distant_peak():
    timeline = [1] * 36
    timeline[11] = 9  # 1.917 s into the source (look.impulse_time(11))
    timeline[29] = 20  # a different part of the source
    shot, accent = align_action(Shot(2, 1.5, 1.2), 8, 8.5, [8.5], timeline, 6)
    assert shot == Shot(2, 1.417, 1.2)
    assert accent == 8.5
    assert align_action(Shot(2, 1.5, 1.2), 8, 9.2, [], timeline, 6) is None


def test_reference_report_exposes_missing_reaction():
    report = reference_report({"dissolves": 0, "payoff": {"clip": 0}}, "session:baseball-game")
    assert "running-urban-race" in report["references"]
    assert report["references"]["21-baseball"]["action_payoff"]
    assert not report["references"]["21-baseball"]["reaction"]


def test_focused_sports_score_reference_roles(monkeypatch):
    from carlecool import storytelling

    prompts_seen = []

    def score(dna, clip, prompts):
        prompts_seen.append(prompts)
        return [0.8, 0.9]

    monkeypatch.setattr(storytelling, "emotion_scores", score)
    for family, phrase in [("running", "full stride"), ("motorsport", "side by side")]:
        result = storytelling.sport_shot_scores([{}, {}], None, {1}, family=family)
        assert any(phrase in prompt for prompt in prompts_seen[-2])
        assert result["climax"] == [0.8, None]


def test_sport_words_use_beats_and_leave_room_for_last_word():
    from carlecool.hooktext import word_cues

    beats = [0, .5, 1, 1.5, 2, 2.5]
    cues = word_cues("breathe. settle. go.", beats, 2)
    assert cues == [("breathe.", 0, 1), ("settle.", 1, 2), ("go.", 2, 2.6)]
    assert not word_cues("breathe. settle. go.", [], 2)
    assert not word_cues("one more lap", beats, 2)


def test_second_accent_when_hook_would_run_out_of_footage():
    timeline = [1] * 12
    timeline[3] = 9  # impulse at look.impulse_time(3) = 0.583 s
    aligned = align_action(Shot(0, 0, 1.5), 3, 4, [3.5], timeline, 1.6)
    assert aligned == (Shot(0, 0.083, 1.5), 3.5)


def test_new_sports_footage_is_discoverable_by_focus():
    from carlecool import themes, video

    families = {"rain-track-bw": "running", "ridge-dusk": "running", "park-night": "gym"}
    clips = [v for v in video.fallback_videos(set()) if v.sport_session in families]
    assert len(clips) == 7
    for clip in clips:
        assert themes.sport_of(clip.title) == families[clip.sport_session]
        assert themes.sports_title_ok(clip.title, "")


def test_running_sessions_stay_separate_and_honor_kept_clips():
    from carlecool.sport_edit import running_world

    wet = Video("a", "owned", sport_session="rain-track-bw")
    ridge = Video("b", "owned", sport_session="ridge-dusk")
    other = Video("c", "pexels")
    pool = [wet, ridge, other]
    assert running_world(pool, "42", {"a"}, set()) == [ridge, other]
    assert running_world(pool, "42", {"a"}, {"a"}) == [wet, other]
