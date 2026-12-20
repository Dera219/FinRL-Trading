"""The scheduled jobs are part of the system, so their definitions are tested too."""

from __future__ import annotations

import json
import subprocess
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


@pytest.mark.parametrize(
    "event, dry_run, utc, expected",
    [
        ("schedule", "", "0008", None),
        ("schedule", "", "0905", None),  # a leading zero must not be read as octal
        ("schedule", "", "1432", None),  # two minutes after the open
        ("schedule", "", "1504", None),
        ("schedule", "", "1505", "live trade"),
        ("schedule", "", "1705", "live trade"),
        ("workflow_dispatch", "false", "1432", "live trade"),  # the rule is for GitHub's scheduler only
        ("workflow_dispatch", "true", "1520", "live trade --dry-run"),
    ],
)
def test_the_trade_step_runs_the_right_command_at_each_time(tmp_path, event, dry_run, utc, expected):
    """Runs the step's real shell script, with stand-ins for ``date`` and ``python``."""
    document = load(next(p for p in WORKFLOWS if p.name == "paper-trade.yml"))
    script = next(step for step in document["jobs"]["trade"]["steps"] if step.get("name") == "Trade")["run"]
    script = script.replace("${{ github.event_name }}", event).replace("${{ inputs.dry_run }}", dry_run)
    assert "${{" not in script
    for name, body in {"date": f"echo {utc}", "python": 'echo "RAN $*"'}.items():
        stand_in = tmp_path / name
        stand_in.write_text(f"#!/bin/sh\n{body}\n")
        stand_in.chmod(0o755)
    result = subprocess.run(
        ["bash", "-e", "-c", script],
        env={"PATH": f"{tmp_path}:/usr/bin:/bin"}, capture_output=True, text=True, timeout=20, check=False,
    )
    assert result.returncode == 0 and not result.stderr
    ran = [line for line in result.stdout.splitlines() if line.startswith("RAN ")]
    if expected is None:
        assert not ran and "standing down" in result.stdout
    else:
        assert len(ran) == 1 and ran[0].endswith(expected)


def test_the_stand_down_time_is_the_earliest_scheduled_slot():
    document = load(next(p for p in WORKFLOWS if p.name == "paper-trade.yml"))
    slots = [entry["cron"].split() for entry in document["on"]["schedule"]]
    earliest = min(int(hour) * 100 + int(minute) for minute, hour, *_ in slots)
    trade = next(step for step in document["jobs"]["trade"]["steps"] if step.get("name") == "Trade")
    assert f"-lt {earliest:04d} ]" in trade["run"]


def _init_bare_and_two_clones(tmp_path: Path):
    remote = tmp_path / "remote.git"
    subprocess.run(["git", "init", "--bare", "-b", "master", str(remote)], check=True, capture_output=True)
    clone_a = tmp_path / "a"
    clone_b = tmp_path / "b"
    subprocess.run(["git", "clone", str(remote), str(clone_a)], check=True, capture_output=True)
    for key, val in [("user.name", "test"), ("user.email", "test@example.com")]:
        subprocess.run(["git", "-C", str(clone_a), "config", key, val], check=True)
    (clone_a / "live" / "runs").mkdir(parents=True)
    (clone_a / "live" / "STATUS.md").write_text("init\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(clone_a), "add", "live"], check=True)
    subprocess.run(["git", "-C", str(clone_a), "commit", "-m", "init"], check=True, capture_output=True)
    subprocess.run(["git", "-C", str(clone_a), "push", "-u", "origin", "master"], check=True, capture_output=True)
    subprocess.run(["git", "clone", str(remote), str(clone_b)], check=True, capture_output=True)
    (clone_b / "live" / "runs").mkdir(parents=True, exist_ok=True)
    return remote, clone_a, clone_b


def _run_commit_live(clone: Path, message: str) -> subprocess.CompletedProcess:
    script = WORKFLOWS[0].parents[2] / ".github" / "scripts" / "commit-live.sh"
    assert script.stat().st_mode & 0o111, "commit-live.sh must be executable because workflows invoke it directly"
    py_dir = str(Path(subprocess.check_output(["which", "python3"], text=True).strip()).parent)
    env = {"PATH": f"{py_dir}:/usr/bin:/bin:/opt/homebrew/bin", "GITHUB_REF_NAME": "master", "COMMIT_LIVE_SLEEP_BASE": "0"}
    return subprocess.run(
        [str(script), message],
        cwd=str(clone), env=env, capture_output=True, text=True, timeout=30, check=False,
    )


def test_commit_live_rebases_disjoint_live_updates(tmp_path):
    _, clone_a, clone_b = _init_bare_and_two_clones(tmp_path)
    (clone_a / "live" / "STATUS.md").write_text("updated status\n", encoding="utf-8")
    assert _run_commit_live(clone_a, "paper: records").returncode == 0

    (clone_b / "live" / "runs" / "2026-12-21.json").write_text('{"status": "traded"}\n', encoding="utf-8")
    res = _run_commit_live(clone_b, "paper: trade run")
    assert res.returncode == 0
    assert (clone_b / "live" / "STATUS.md").read_text(encoding="utf-8") == "updated status\n"


def test_commit_live_merges_concurrent_attempts_jsonl_by_line_union(tmp_path):
    _, clone_a, clone_b = _init_bare_and_two_clones(tmp_path)
    line_a = '{"run_at":"2026-12-21T15:20:50Z","status":"traded"}\n'
    line_b = '{"run_at":"2026-12-21T19:39:10Z","status":"already_ran"}\n'
    (clone_a / "live" / "runs" / "2026-12-21.attempts.jsonl").write_text(line_a, encoding="utf-8")
    assert _run_commit_live(clone_a, "paper: trade a").returncode == 0

    (clone_b / "live" / "runs" / "2026-12-21.attempts.jsonl").write_text(line_b, encoding="utf-8")
    res = _run_commit_live(clone_b, "paper: trade b")
    assert res.returncode == 0, res.stderr
    merged = (clone_b / "live" / "runs" / "2026-12-21.attempts.jsonl").read_text(encoding="utf-8")
    assert merged == line_a + line_b
    assert "<<<<<<<" not in merged


def test_commit_live_aborts_without_overwriting_conflicting_session_journal(tmp_path):
    remote, clone_a, clone_b = _init_bare_and_two_clones(tmp_path)
    (clone_a / "live" / "runs" / "2026-12-21.json").write_text('{"status": "traded"}\n', encoding="utf-8")
    assert _run_commit_live(clone_a, "paper: trade first").returncode == 0

    (clone_b / "live" / "runs" / "2026-12-21.json").write_text('{"status": "error"}\n', encoding="utf-8")
    res = _run_commit_live(clone_b, "paper: trade late")
    assert res.returncode == 1
    assert "2026-12-21.json" in res.stderr

    verify = tmp_path / "verify"
    subprocess.run(["git", "clone", str(remote), str(verify)], check=True, capture_output=True)
    assert (verify / "live" / "runs" / "2026-12-21.json").read_text(encoding="utf-8") == '{"status": "traded"}\n'


def test_commit_live_skips_noop_timestamp_and_png_refresh_but_commits_real_metric_changes(tmp_path):
    _, clone_a, _ = _init_bare_and_two_clones(tmp_path)
    metrics = {"as_of": "2026-12-18", "end_equity": 99895.08, "generated_at": "2026-12-19T02:30:00Z", "problems": []}
    (clone_a / "live" / "metrics.json").write_text(json.dumps(metrics, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    (clone_a / "live" / "equity_curve.csv").write_text("date,equity\n2026-12-18,99895.08\n", encoding="utf-8")
    (clone_a / "live" / "equity_curve.png").write_bytes(b"png-bytes-v1")
    assert _run_commit_live(clone_a, "paper: records initial").returncode == 0

    def commit_count() -> int:
        out = subprocess.check_output(["git", "-C", str(clone_a), "rev-list", "--count", "HEAD"], text=True)
        return int(out.strip())

    before = commit_count()

    # Refreshing only generated_at and re-rendering equity_curve.png bytes must not add a duplicate commit.
    metrics["generated_at"] = "2026-12-19T08:18:17Z"
    (clone_a / "live" / "metrics.json").write_text(json.dumps(metrics, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    (clone_a / "live" / "equity_curve.png").write_bytes(b"png-bytes-v2")
    noop = _run_commit_live(clone_a, "paper: records noop")
    assert noop.returncode == 0, noop.stderr
    assert "timestamp/chart refresh only" in noop.stdout
    assert commit_count() == before
    status = subprocess.check_output(["git", "-C", str(clone_a), "status", "--porcelain"], text=True)
    assert status.strip() == ""

    # A real change in metrics.json (even without other files changing) must still commit and push.
    metrics["generated_at"] = "2026-12-19T09:00:00Z"
    metrics["problems"] = ["no trading run was journalled for 2026-12-18"]
    (clone_a / "live" / "metrics.json").write_text(json.dumps(metrics, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    real = _run_commit_live(clone_a, "paper: records problem")
    assert real.returncode == 0, real.stderr
    assert commit_count() == before + 1
