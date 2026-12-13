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


def test_schedule_sends_four_reels_a_day():
    """Owner, 10 Dec: four single Reels a day (own run each); the hook experiment
    (one song, three openings) runs only by hand."""
    text = Path(".github/workflows/daily-reel.yml").read_text(encoding="utf-8")
    assert "vars.CARLECOOL_HOOK_EXPERIMENT" not in text
    assert "HOOK_EXPERIMENT: ${{ inputs.mode == 'review' && inputs.hook_experiment == true }}" in text
    assert "slots(sys.argv[1])[:4]" in text and "All four daily Reels already delivered" in text
    assert "github.event_name == 'schedule') && needs.guard.outputs.date" in text


def test_daily_lineup_lana_sport_lana_night_goodvibes():
    """Owner, 10 Dec: LANA + Sport, LANA (no sport), NIGHT, LANA GOODVIBES (no sport), odd times."""
    import re
    text = Path(".github/workflows/daily-reel.yml").read_text(encoding="utf-8")
    assert '"$day") echo "style=lana" >> "$GITHUB_OUTPUT"; echo "theme=sportsday"' in text
    assert '"$day-2") echo "style=lana" >> "$GITHUB_OUTPUT"; echo "theme_skip=sportsday"' in text
    assert '"$day-3") echo "style=night"' in text and "lana_goodvibes" not in text  # owner, 11 Dec
    assert '*) echo "style=lana" >> "$GITHUB_OUTPUT"; echo "theme_skip=sportsday"' in text
    assert "needs.guard.outputs.style || inputs.style" in text
    assert "needs.guard.outputs.theme || inputs.theme" in text
    assert "CARLECOOL_THEME_SKIP: ${{ needs.guard.outputs.theme_skip || '' }}" in text
    times = [(int(m), int(h)) for m, h in re.findall(r"cron: '(\d+) (\d+) \* \* \*'", text)]
    assert len(times) >= 5 and all(m % 2 and h % 2 for m, h in times), times
