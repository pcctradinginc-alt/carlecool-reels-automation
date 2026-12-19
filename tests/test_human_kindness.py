from carlecool import human_moments, storytelling


def test_kindness_search_is_bounded_and_rotates():
    pairs = [human_moments.kindness_queries(str(i)) for i in range(24)]
    assert all(len(set(pair)) == 2 for pair in pairs)
    assert len(set(pairs)) > 1


def test_kindness_scores_require_visible_action_and_respect_exclusions(monkeypatch):
    def scores(dna, model, prompts):
        if prompts == human_moments.KINDNESS_PROMPTS:
            return [0.35, 0.22, None, 0.4]
        return [0.25, 0.24, 0.20, 0.2]

    monkeypatch.setattr(storytelling, "emotion_scores", scores)
    assert human_moments.kindness_scores([{}] * 4, None, {3}) == [0.1, None, None, None]


def test_kindness_stock_is_reserved_and_requires_both_permissions(tmp_path, monkeypatch):
    import json
    from carlecool.video import fallback_videos

    monkeypatch.chdir(tmp_path)
    stock = tmp_path / "assets" / "stock"
    stock.mkdir(parents=True)
    (stock / "help.mp4").touch()
    clips = [
        dict(id=str(i), file="help.mp4", kindness=True, license_confirmed=rights,
             commercial_social_allowed=social)
        for i, (rights, social) in enumerate([(True, True), (False, True), (True, False)])
    ]
    (stock / "manifest.json").write_text(json.dumps({"clips": clips}), encoding="utf-8")
    assert [v.id for v in fallback_videos(set(), kindness=True)] == ["0"]
    assert not fallback_videos(set())
    assert not fallback_videos(set(), homecoming=True)


def test_blaze_stock_routes_and_interleaves_approved_collections(tmp_path, monkeypatch):
    import json
    from carlecool.human_moments import blaze_stock
    from carlecool import theme_gate
    monkeypatch.setattr(theme_gate, 'clip_reason', lambda v: 'off topic' if v.id == 'k4' else None)

    monkeypatch.chdir(tmp_path)
    stock = tmp_path / "assets" / "stock"
    stock.mkdir(parents=True)
    (stock / "clip.mp4").touch()
    clips = [dict(id=name, file="clip.mp4", kindness=name.startswith("k"),
                  homecoming=name.startswith("h"), license_confirmed=name != "k3",
                  commercial_social_allowed=name != "h3")
             for name in ("k1", "k2", "k3", "k4", "h1", "h2", "h3", "other")]
    (stock / "manifest.json").write_text(json.dumps({"clips": clips}), encoding="utf-8")

    assert [v.id for v in blaze_stock("kindness", "1", {"k2"})] == ["k1"]
    assert [v.id for v in blaze_stock("family_homecoming", "1", {"h1"})] == ["h2"]
    mixed = blaze_stock("homecoming_kindness", "2", set())
    assert {v.id for v in mixed} == {"k1", "k2", "h1", "h2"}
    assert [v.homecoming for v in mixed] == [False, True, False, True]
    assert not blaze_stock("mediterranean", "3", set())
    assert not blaze_stock("kindness", "4", {"k1", "k2"})
