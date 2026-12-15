from carlecool.hook_experiment import STRATEGIES, learn


def results():
    return {"posts": {
        f"{batch}-{strategy}": {
            "track_id": "track",
            "facts": {"hook_batch": str(batch), "hook_strategy": strategy},
            "checkpoints": {"d2": {"age_hours": 48, "platforms": {
                platform: {"views": 250 if strategy == "motion" else 180}
                for platform in ("instagram", "tiktok")
            }}},
        }
        for batch in range(3) for strategy in STRATEGIES
    }}


def test_each_platform_learns_on_its_own_and_the_song_follows_agreement():
    data = results()
    winner = learn(data)
    assert winner["track"]["strategy"] == "motion"
    assert set(winner["track"]["platforms"]) == {"instagram", "tiktok"}
    assert winner["track"]["rounds"] == 3

    stats = data["posts"]["2-motion"]["checkpoints"]["d2"]["platforms"]
    stats["tiktok"]["views"] = 120  # TikTok no longer clear → Instagram alone decides
    one = learn(data)
    assert one["track"]["strategy"] == "motion" and set(one["track"]["platforms"]) == {"instagram"}
    assert learn(data, winner) == winner


def test_platforms_that_disagree_keep_the_song_open():
    data = results()
    for batch in range(3):
        data["posts"][f"{batch}-motion"]["checkpoints"]["d2"]["platforms"]["tiktok"]["views"] = 150
        data["posts"][f"{batch}-music"]["checkpoints"]["d2"]["platforms"]["tiktok"]["views"] = 260
    out = learn(data)["track"]
    assert out["strategy"] is None
    assert out["platforms"]["tiktok"]["strategy"] == "music" and out["platforms"]["instagram"]["strategy"] == "motion"


def test_thirty_views_and_two_rounds_are_enough_but_less_is_not():
    data = results()
    for key in [k for k in data["posts"] if k.startswith("2-")]:
        del data["posts"][key]  # two rounds left
    for post in data["posts"].values():
        for p in post["checkpoints"]["d2"]["platforms"].values():
            p["views"] = 45 if post["facts"]["hook_strategy"] == "motion" else 31
    assert learn(data)["track"]["rounds"] == 2
    data["posts"]["0-music"]["checkpoints"]["d2"]["platforms"]["tiktok"]["views"] = 29
    assert set(learn(data)["track"]["platforms"]) == {"instagram"}


def test_incomplete_or_unfair_batches_do_not_count():
    for age in (39, 59, 61):  # outside 40–60 h, or 11 h apart from its batch
        data = results()
        data["posts"]["0-motion"]["checkpoints"]["d2"]["age_hours"] = age
        out = learn(data)
        rounds = out["track"]["rounds"]
        assert rounds == 2  # the unfair batch is left out, the other two decide

    data = results()
    del data["posts"]["0-motion"]["checkpoints"]["d2"]["platforms"]["instagram"]
    out = learn(data)["track"]
    assert out["platforms"]["instagram"]["rounds"] == 2 and out["platforms"]["tiktok"]["rounds"] == 3


def test_hook_masters_can_be_retrieved_by_the_gmail_approval_workflow():
    from carlecool.mailstore import SAFE_OUTPUT

    for strategy in STRATEGIES:
        assert SAFE_OUTPUT.fullmatch(f"output/hook_{strategy}/carlecool_123.mp4")
    assert not SAFE_OUTPUT.fullmatch("output/hook_music/../carlecool_123.mp4")
    assert not SAFE_OUTPUT.fullmatch("output/hook_other/carlecool_123.mp4")
