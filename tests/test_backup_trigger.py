"""The backup starter: when it starts a workflow, when it stays out of the way."""

from __future__ import annotations

import importlib.util
import os
from datetime import UTC, datetime
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("backup_trigger", ROOT / "deploy" / "backup_trigger" / "trigger.py")
trigger = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(trigger)

NOW = datetime(2026, 11, 30, 15, 20, tzinfo=UTC)
SLOT_2 = datetime(2026, 11, 30, 16, 20, tzinfo=UTC)
SLOT_3 = datetime(2026, 11, 30, 17, 20, tzinfo=UTC)
RECORD_1 = datetime(2026, 11, 30, 21, 45, tzinfo=UTC)
RECORD_2 = datetime(2026, 12, 1, 2, 45, tzinfo=UTC)


def a_run(event="schedule", created="2026-11-30T15:07:00Z", conclusion=None, head_branch="master"):
    return {"event": event, "created_at": created, "conclusion": conclusion, "head_branch": head_branch}


class FakeGitHub:
    def __init__(self, runs):
        self.runs = runs
        self.calls = []

    def __call__(self, method, url, token, body=None):
        self.calls.append((method, url, body))
        return {"workflow_runs": self.runs} if method == "GET" else None

    @property
    def posts(self):
        return [call for call in self.calls if call[0] == "POST"]


@pytest.mark.parametrize("conclusion", [None, "success"])
@pytest.mark.parametrize("event", ["schedule", "workflow_dispatch"])
def test_a_scheduled_or_backup_run_in_the_window_covers_the_slot(conclusion, event):
    assert trigger.scheduled_run_covers_slot([a_run(event=event, conclusion=conclusion)], NOW, 45)


@pytest.mark.parametrize(
    "run",
    [
        a_run(event="push"),
        a_run(created="2026-11-30T14:05:00Z"),
        a_run(created="2026-11-27T15:07:00Z"),
        a_run(conclusion="failure"),
        a_run(conclusion="cancelled"),
        a_run(head_branch="feature-test"),
        {"event": "schedule"},
    ],
)
def test_other_runs_do_not_cover_the_slot(run):
    assert not trigger.scheduled_run_covers_slot([run], NOW, 45, ref="master")


def test_earlier_same_day_trade_run_covers_later_backup_slots():
    first_slot_dispatch = a_run(event="workflow_dispatch", created="2026-11-30T15:20:27Z", conclusion="success")
    assert trigger.scheduled_run_covers_slot([first_slot_dispatch], SLOT_2, 45, workflow="paper-trade", ref="master")
    assert trigger.scheduled_run_covers_slot([first_slot_dispatch], SLOT_3, 45, workflow="paper-trade", ref="master")


def test_failed_first_slot_trade_run_retries_at_later_backup_slots():
    failed_first = a_run(event="workflow_dispatch", created="2026-11-30T15:20:27Z", conclusion="failure")
    assert not trigger.scheduled_run_covers_slot([failed_first], SLOT_2, 45, workflow="paper-trade", ref="master")


@pytest.mark.parametrize("created", ["2026-11-30T07:37:00Z", "2026-11-30T14:32:00Z", "2026-11-30T15:04:59Z"])
def test_stray_pre_1505_schedule_run_that_stood_down_does_not_block_real_trade(created):
    stray = a_run(event="schedule", created=created, conclusion="success")
    assert not trigger.scheduled_run_covers_slot([stray], NOW, 45, workflow="paper-trade", ref="master")


def test_afternoon_record_run_does_not_suppress_evening_record_pass():
    afternoon = a_run(event="workflow_dispatch", created="2026-11-30T21:45:20Z", conclusion="success")
    assert trigger.scheduled_run_covers_slot([afternoon], RECORD_1, 45, workflow="paper-record", ref="master")
    assert not trigger.scheduled_run_covers_slot([afternoon], RECORD_2, 45, workflow="paper-record", ref="master")


def test_no_runs_at_all_does_not_cover_the_slot():
    assert not trigger.scheduled_run_covers_slot([], NOW, 45)


def test_starts_the_trading_workflow_for_real_when_only_pre_1505_stray_ran():
    github = FakeGitHub([a_run(event="schedule", created="2026-11-30T14:23:00Z", conclusion="success")])
    outcome = trigger.run("paper-trade", "o/r", "master", "t", 45, NOW, github)
    assert outcome.startswith("started")
    (method, url, body), = github.posts
    assert url == "https://api.github.com/repos/o/r/actions/workflows/paper-trade.yml/dispatches"
    assert body == {"ref": "master", "inputs": {"dry_run": "false", "origin": "backup-timer"}}


def test_skips_later_trade_slot_after_backup_timer_already_ran_first_slot():
    github = FakeGitHub([a_run(event="workflow_dispatch", created="2026-11-30T15:20:26Z", conclusion="success")])
    outcome = trigger.run("paper-trade", "o/r", "master", "t", 45, SLOT_2, github)
    assert outcome.startswith("skipped")
    assert github.posts == []


def test_record_workflow_is_started_without_inputs():
    github = FakeGitHub([])
    trigger.run("paper-record", "o/r", "master", "t", 45, RECORD_1, github)
    assert github.posts[0][2] == {"ref": "master", "inputs": {}}


def test_stays_out_of_the_way_when_github_ran_the_slot():
    github = FakeGitHub([a_run()])
    outcome = trigger.run("paper-trade", "o/r", "master", "t", 45, NOW, github)
    assert outcome.startswith("skipped")
    assert github.posts == []


def test_token_file_must_exist_be_private_and_non_empty(tmp_path):
    missing = tmp_path / "none"
    with pytest.raises(trigger.TriggerError, match="does not exist"):
        trigger.read_token(str(missing))
    token = tmp_path / "token"
    token.write_text("abc\n")
    os.chmod(token, 0o644)
    with pytest.raises(trigger.TriggerError, match="readable by others"):
        trigger.read_token(str(token))
    os.chmod(token, 0o600)
    assert trigger.read_token(str(token)) == "abc"
    token.write_text("\n")
    with pytest.raises(trigger.TriggerError, match="empty"):
        trigger.read_token(str(token))


def test_missing_token_exits_with_the_config_code_and_never_calls_github(tmp_path, capsys):
    code = trigger.main(["paper-trade", "--token-file", str(tmp_path / "none")])
    assert code == trigger.EXIT_CONFIG
    assert "not started" in capsys.readouterr().err


def test_api_failure_exits_with_the_api_code_and_hides_the_token(tmp_path, capsys, monkeypatch):
    token = tmp_path / "token"
    token.write_text("secret-value")
    os.chmod(token, 0o600)

    def boom(*args, **kwargs):
        raise trigger.TriggerError("GitHub answered 401 to GET x")

    monkeypatch.setattr(trigger, "recent_runs", boom)
    code = trigger.main(["paper-record", "--token-file", str(token)])
    captured = capsys.readouterr()
    assert code == trigger.EXIT_API
    assert "secret-value" not in captured.err + captured.out


def test_timers_start_fifteen_minutes_after_each_github_slot():
    folder = ROOT / "deploy" / "backup_trigger"
    trade = (folder / "finrl-backup-trade.timer").read_text()
    record = (folder / "finrl-backup-record.timer").read_text()
    for slot in ("10:20", "11:20", "12:20"):
        assert f"OnCalendar=Mon..Fri {slot} America/New_York" in trade
    for slot in ("16:45", "21:45"):
        assert f"OnCalendar=Mon..Fri {slot} America/New_York" in record
    assert "finrl-backup@paper-trade.service" in trade
    assert "finrl-backup@paper-record.service" in record
