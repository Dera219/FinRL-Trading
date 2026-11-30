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


def a_run(event="schedule", created="2026-11-30T15:07:00Z", conclusion=None):
    return {"event": event, "created_at": created, "conclusion": conclusion}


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
def test_a_scheduled_run_in_the_window_covers_the_slot(conclusion):
    assert trigger.scheduled_run_covers_slot([a_run(conclusion=conclusion)], NOW, 45)


@pytest.mark.parametrize(
    "run",
    [
        a_run(event="workflow_dispatch"),
        a_run(created="2026-11-30T14:05:00Z"),
        a_run(created="2026-11-27T15:07:00Z"),
        a_run(conclusion="failure"),
        a_run(conclusion="cancelled"),
        {"event": "schedule"},
    ],
)
def test_other_runs_do_not_cover_the_slot(run):
    assert not trigger.scheduled_run_covers_slot([run], NOW, 45)


def test_no_runs_at_all_does_not_cover_the_slot():
    assert not trigger.scheduled_run_covers_slot([], NOW, 45)


def test_starts_the_trading_workflow_for_real_when_github_did_not():
    github = FakeGitHub([a_run(event="workflow_dispatch")])
    outcome = trigger.run("paper-trade", "o/r", "master", "t", 45, NOW, github)
    assert outcome.startswith("started")
    (method, url, body), = github.posts
    assert url == "https://api.github.com/repos/o/r/actions/workflows/paper-trade.yml/dispatches"
    assert body == {"ref": "master", "inputs": {"dry_run": "false", "origin": "backup-timer"}}


def test_record_workflow_is_started_without_inputs():
    github = FakeGitHub([])
    trigger.run("paper-record", "o/r", "master", "t", 45, NOW, github)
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
