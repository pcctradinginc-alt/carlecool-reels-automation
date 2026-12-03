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


def test_song_winner_requires_repeated_agreement_on_both_platforms():
    data = results()
    winner = learn(data)
    assert winner["track"]["strategy"] == "motion"
    assert winner["track"]["rounds"] == 3

    stats = data["posts"]["2-motion"]["checkpoints"]["d2"]["platforms"]
    stats["tiktok"]["views"] = 120
    assert learn(data) == {}
    assert learn(data, winner) == winner


def test_incomplete_or_unfair_batches_cannot_lock_hook():
    for age in (39, 59, 61):
        data = results()
        data["posts"]["0-motion"]["checkpoints"]["d2"]["age_hours"] = age
        assert learn(data) == {}

    data = results()
    del data["posts"]["0-motion"]["checkpoints"]["d2"]["platforms"]["instagram"]
    assert learn(data) == {}
