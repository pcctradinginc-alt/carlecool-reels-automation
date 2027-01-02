"""GitHub rejects workflow files with duplicate keys; PyYAML silently accepts them.

A workflow (13 Dec: since removed) had `name:` twice and failed on every push without a log.
"""
from pathlib import Path

import pytest
import yaml


class StrictLoader(yaml.SafeLoader):
    pass


def _no_duplicates(loader, node, deep=False):
    seen = set()
    for key_node, _ in node.value:
        key = loader.construct_object(key_node, deep=deep)
        if key in seen:
            raise ValueError(f"duplicate key {key!r} at line {key_node.start_mark.line + 1}")
        seen.add(key)
    return yaml.SafeLoader.construct_mapping(loader, node, deep)


StrictLoader.add_constructor(yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, _no_duplicates)
WORKFLOWS = sorted(Path(".github/workflows").glob("*.yml"))


@pytest.mark.parametrize("path", WORKFLOWS, ids=[p.name for p in WORKFLOWS])
def test_workflow_has_no_duplicate_keys(path):
    yaml.load(path.read_text(encoding="utf-8"), Loader=StrictLoader)


def test_schedule_makes_five_regular_reels_a_day_without_push():
    """Creative Director System V2 (owner, 13 Dec): 05:17 / 08:47 / 12:17 / 17:17 / 20:47 Berlin, the director
    from the continuous rotation, no push trigger, hook experiment only by hand."""
    text = Path(".github/workflows/daily-reel.yml").read_text(encoding="utf-8")
    on = yaml.safe_load(text)[True]
    assert "push" not in on and "schedule" in on and "workflow_dispatch" in on
    crons = [(c["cron"], c.get("timezone")) for c in on["schedule"]]
    assert all(tz == "Europe/Berlin" for _c, tz in crons)
    starts = {c for c, _tz in crons}
    assert {"17 5 * * *", "17 12 * * *", "17 17 * * *", "47 8 * * *", "47 20 * * *"} <= starts
    assert not {"0 6 * * *", "0 12 * * *", "0 18 * * *"} & starts
    assert "vars.CARLECOOL_HOOK_EXPERIMENT" not in text
    assert "HOOK_EXPERIMENT: ${{ inputs.mode == 'review' && inputs.hook_experiment == true }}" in text
    assert "python -m carlecool.rotation guard" in text
    assert "python -m carlecool.production_journal reserve" in text
    assert "python -m carlecool.production_journal fail" in text
    assert "CARLECOOL_REGULAR" in text and "CARLECOOL_SLOT" in text
    # the repository variables never steer a scheduled Reel
    assert "CARLECOOL_DIRECTORS: ${{ !(github.event_name == 'schedule' || inputs.slot_run == true) && vars.CARLECOOL_DIRECTORS || '' }}" in text
    assert "CARLECOOL_TREND_VARIANT: ${{ (github.event_name == 'schedule' || inputs.slot_run == true) && 'off'" in text


def test_no_workflow_publishes_without_owner_approval():
    """Publication (carlecool.approve) runs only from an owner comment / manual start, never on
    a schedule or a push; the signed approval and SHA-256 checks stay in that one workflow."""
    for path in WORKFLOWS:
        text = path.read_text(encoding="utf-8")
        on = yaml.safe_load(text).get(True) or {}
        if "python -m carlecool.approve" in text:
            assert set(on) <= {"issue_comment", "workflow_dispatch", "repository_dispatch"}, path.name
            assert "--validate" in text and "--preflight" in text, path.name
        if "schedule" in on or "push" in on:
            assert "carlecool.approve" not in text, path.name


def test_every_workflow_that_makes_reels_reaches_the_private_archive():
    """23 Dec: revisions had no archive access and repeated old stock clips (12 of 28)."""
    from pathlib import Path
    makers = {}
    for path in Path(".github/workflows").glob("*.yml"):
        for job in yaml.safe_load(path.read_text())["jobs"].values():
            for step in job.get("steps", []):
                run = step.get("run") or ""
                if "carlecool.revise" in run or "carlecool.main --mode" in run:
                    makers[path.name] = (job, step)
    assert set(makers) == {"daily-reel.yml", "revise-reel.yml"}
    for job, step in makers.values():
        for name in ("CARLECOOL_PRIVATE_SCENES", "CARLECOOL_SCENE_STORE", "FOOTAGE_REPO"):
            assert job["env"][name] == "${{ vars.%s }}" % name
        assert step["env"]["FOOTAGE_TOKEN"] == "${{ secrets.FOOTAGE_TOKEN }}"
        assert "FOOTAGE_TOKEN" not in job["env"]
        others = [s for s in job["steps"] if s is not step]
        assert "secrets.FOOTAGE_TOKEN" not in str(others)      # only the rendering step


@pytest.mark.parametrize("name, makes", [("daily-reel.yml", "carlecool.main --mode"), ("revise-reel.yml", "carlecool.revise")])
def test_the_text_recognition_is_there_before_a_reel_is_made(name, makes):
    """1 Jan: the final check of an EP Reel reads the picture. A change of a Reel had nothing to read it with and always failed."""
    jobs = yaml.safe_load(Path(".github/workflows", name).read_text(encoding="utf-8"))["jobs"].values()
    runs = next(runs for job in jobs if makes in str(runs := [s.get("run") or "" for s in job.get("steps", [])]))
    install, make = (next(i for i, run in enumerate(runs) if what in run) for what in ("tesseract-ocr tesseract-ocr-deu", makes))
    assert install < make
