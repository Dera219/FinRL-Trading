"""The scheduled jobs are part of the system, so their definitions are tested too."""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

WORKFLOWS = sorted((Path(__file__).resolve().parents[1] / ".github" / "workflows").glob("*.yml"))


def load(path: Path) -> dict:
    document = yaml.safe_load(path.read_text(encoding="utf-8"))
    # YAML 1.1 reads the bare key ``on`` as the boolean True.
    document["on"] = document.pop(True)
    return document


def test_all_three_workflows_exist():
    assert [p.name for p in WORKFLOWS] == ["ci.yml", "paper-record.yml", "paper-trade.yml"]


@pytest.mark.parametrize("path", WORKFLOWS, ids=lambda p: p.name)
def test_workflow_is_valid_yaml_with_bounded_jobs(path):
    document = load(path)
    assert document["jobs"]
    for job in document["jobs"].values():
        assert job["runs-on"] == "ubuntu-24.04"
        assert job["timeout-minutes"] <= 20
        assert all("run" in step or "uses" in step for step in job["steps"])


@pytest.mark.parametrize("name", ["paper-trade.yml", "paper-record.yml"])
def test_paper_jobs_share_one_queue_and_read_keys_only_from_secrets(name):
    path = next(p for p in WORKFLOWS if p.name == name)
    document = load(path)
    assert document["concurrency"] == {"group": "paper-account", "cancel-in-progress": False}
    assert document["permissions"]["contents"] == "write"
    job = next(iter(document["jobs"].values()))
    assert job["env"]["APCA_API_KEY_ID"] == "${{ secrets.APCA_API_KEY_ID }}"
    assert job["env"]["APCA_API_SECRET_KEY"] == "${{ secrets.APCA_API_SECRET_KEY }}"
    assert "schedule" in document["on"] and "workflow_dispatch" in document["on"]


def test_trading_is_scheduled_inside_regular_hours_on_weekdays():
    document = load(next(p for p in WORKFLOWS if p.name == "paper-trade.yml"))
    for entry in document["on"]["schedule"]:
        minute, hour, _, _, weekdays = entry["cron"].split()
        assert weekdays == "1-5"
        # 14:35 to 17:55 UTC is inside the regular session in both standard and daylight
        # time, and before the 13:00 New York close of a half day in standard time.
        assert (14, 35) <= (int(hour), int(minute)) <= (17, 55)


def test_a_manual_run_defaults_to_a_dry_run():
    document = load(next(p for p in WORKFLOWS if p.name == "paper-trade.yml"))
    assert document["on"]["workflow_dispatch"]["inputs"]["dry_run"]["default"] is True


def test_workflows_install_the_hashed_lock_and_the_lock_matches_the_direct_pins():
    root = WORKFLOWS[0].parents[2]
    for path in WORKFLOWS:
        text = path.read_text()
        assert "pip install --require-hashes -r requirements-lock.txt" in text, path.name
        assert "pip install -r requirements.txt" not in text, path.name
    lock = (root / "requirements-lock.txt").read_text().lower()
    pins = [
        line.split("#")[0].strip().lower()
        for line in (root / "requirements.txt").read_text().splitlines()
        if "==" in line and not line.lstrip().startswith("#")
    ]
    assert len(pins) >= 10
    for pin in pins:
        assert f"\n{pin} \\\n" in "\n" + lock, f"{pin} is not in the lock file"
    assert "--hash=sha256:" in lock


def test_the_record_job_saves_everything_before_it_can_fail_on_a_problem():
    document = load(next(p for p in WORKFLOWS if p.name == "paper-record.yml"))
    steps = [step.get("name", step.get("run", step.get("uses", ""))) for step in document["jobs"]["record"]["steps"]]
    order = [steps.index(name) for name in (
        "Keep the report as it stood before this run", "Record", "Commit the records",
        "Post the status to the log issue (once per session)", "Fail if the report lists a new problem",
    )]
    assert order == sorted(order) and order[-1] == len(steps) - 1


def test_a_scheduled_trade_run_that_arrives_before_its_earliest_slot_stands_down():
    document = load(next(p for p in WORKFLOWS if p.name == "paper-trade.yml"))
    crons = [entry["cron"] for entry in document[True if True in document else "on"]["schedule"]]
    earliest = min(int(c.split()[1]) * 100 + int(c.split()[0]) for c in crons)
    trade = next(step for step in document["jobs"]["trade"]["steps"] if step.get("name") == "Trade")
    guard, command = trade["run"].split("workflow_dispatch", 1)
    assert f'-lt {earliest:04d} ]' in guard and '= "schedule" ]' in guard and "exit 0" in guard
    assert "live trade" in command and "live trade" not in guard

