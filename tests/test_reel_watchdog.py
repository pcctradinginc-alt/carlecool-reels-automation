from datetime import datetime
from unittest.mock import Mock, call

import pytest

from carlecool import reel_watchdog as watchdog, rotation


def berlin(h, m):
    return datetime(2026, 12, 17, h, m, tzinfo=rotation.BERLIN)


def run(now, rows, status="completed"):
    def read(key):
        return rows.get(key), None

    request = Mock(return_value={"workflow_runs": [{"status": status}]})
    count = watchdog.check(now, read, request)
    return count, request


def test_wait_for_slot_and_grace():
    assert run(berlin(5, 26), {})[1].call_count == 0
    assert run(berlin(5, 27), {})[0] == 1


def test_two_missing_morning_deliveries_go_through_regular_guard():
    count, api = run(berlin(11, 55), {})
    assert count == 2
    assert api.call_args_list[1:] == [call("POST", "actions/workflows/daily-reel.yml/dispatches",
        json_body={"ref": "main", "inputs": {"slot_run": True}})] * 2


@pytest.mark.parametrize("status", ["pending", "queued", "in_progress", "waiting"])
def test_active_reel_blocks_parallel_recovery(status):
    count, api = run(berlin(10, 0), {}, status)
    assert count == 0 and api.call_count == 1


def test_sent_and_recent_attempts_are_left_alone():
    rows = {"2026-12-17": {"status": "EMAIL_SENT"},
            "2026-12-17-2": {"status": "FAILED", "reserved_at": berlin(9, 0).isoformat()}}
    assert run(berlin(9, 25), rows)[1].call_count == 0
    assert run(berlin(9, 41), rows)[0] == 1


@pytest.mark.parametrize("record", [{"status": "SENDING"}, {"status": "FAILED", "attempts": 3},
                                    {"status": "UNKNOWN"}])
def test_report_blocked_without_resending(record):
    request = Mock()
    with pytest.raises(RuntimeError, match="2026-12-17"):
        watchdog.check(berlin(7, 0), lambda key: (record, None), request)
    request.assert_not_called()


def test_full_day_never_requests_a_sixth():
    rows = {slot.key: {"status": "EMAIL_SENT"} for slot in rotation.due_slots(berlin(23, 55))}
    assert len(rows) == 5
    assert run(berlin(23, 55), rows)[1].call_count == 0
