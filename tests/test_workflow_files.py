"""GitHub rejects workflow files with duplicate keys; PyYAML silently accepts them.

zernio-preflight.yml had `name:` twice and failed on every push without a log.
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


def test_schedule_sends_three_reels_with_three_themes_a_day():
    """Owner, 9 Dec: three single Reels a day (own run, own theme); the hook experiment
    (one song, three openings) runs only by hand."""
    text = Path(".github/workflows/daily-reel.yml").read_text(encoding="utf-8")
    assert "vars.CARLECOOL_HOOK_EXPERIMENT" not in text
    assert "HOOK_EXPERIMENT: ${{ inputs.mode == 'review' && inputs.hook_experiment == true }}" in text
    assert "slots(sys.argv[1])[:3]" in text and "All three daily Reels already delivered" in text
    assert "github.event_name == 'schedule') && needs.guard.outputs.date" in text


def test_first_reel_of_the_day_is_night_sports():
    """Owner, 9 Dec: one sports Reel every day (the first daily slot)."""
    text = Path(".github/workflows/daily-reel.yml").read_text(encoding="utf-8")
    assert 'if [ "$slot" = "$day" ]; then echo "sports=true"' in text
    assert "needs.guard.outputs.sports == 'true' && 'night'" in text
    assert "needs.guard.outputs.sports == 'true' && 'stadium'" in text
