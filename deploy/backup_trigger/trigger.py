#!/usr/bin/env python3
"""Backup starter for the scheduled paper workflows.

GitHub's scheduler is best-effort and can drop a scheduled run entirely. This
script runs from a timer on a separate machine a few minutes after each
scheduled slot. If GitHub did not start the workflow for that slot, it starts
the same workflow through the API. It holds no broker keys and makes no trading
decision: the workflow, the strategy and the idempotency rules are unchanged, so
a second start of the same session is refused by the run itself.

    trigger.py paper-trade
    trigger.py paper-record

Standard library only. The token needs "Actions: read and write" on this one
repository and is read from a file that only its owner can read.
"""

from __future__ import annotations

import argparse
import json
import os
import stat
import sys
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, Mapping, Optional, Sequence

API = "https://api.github.com"
DEFAULT_REPO = "Dera219/FinRL-Trading"
DEFAULT_REF = "master"
DEFAULT_TOKEN_FILE = "~/.config/ai4finance/github_token"
# Inputs sent with each start. A backup start of the trading job is a real run.
WORKFLOW_INPUTS: Mapping[str, Mapping[str, str]] = {
    "paper-trade": {"dry_run": "false", "origin": "backup-timer"},
    "paper-record": {},
}
# A scheduled run that ended in one of these states did not do the slot's work.
FAILED_CONCLUSIONS = frozenset({"failure", "cancelled", "timed_out", "startup_failure", "skipped"})
COVERING_EVENTS = frozenset({"schedule", "workflow_dispatch"})
EARLIEST_TRADE_SLOT_UTC = (15, 5)
EXIT_OK, EXIT_CONFIG, EXIT_API = 0, 2, 3


class TriggerError(Exception):
    """The backup starter could not do its job."""


def parse_time(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def scheduled_run_covers_slot(
    runs: Iterable[Mapping[str, Any]],
    now: datetime,
    window_minutes: int,
    workflow: str = "",
    ref: Optional[str] = None,
) -> bool:
    """True if a usable scheduled or backup run already covers this slot.

    For ``paper-trade``, any non-failed ``schedule`` or ``workflow_dispatch`` run
    created on the same UTC date at or after 15:05 UTC (the earliest session
    trade slot; earlier delayed ``schedule`` runs stand down in the workflow
    without trading) covers the day's remaining backup slots. For ``paper-record``
    (which has separate afternoon and evening passes), any non-failed run within
    ``window_minutes`` covers the slot.
    """
    now_utc = now.astimezone(timezone.utc)
    earliest = now_utc - timedelta(minutes=window_minutes)
    for run in runs:
        if run.get("event") not in COVERING_EVENTS:
            continue
        head_branch = run.get("head_branch")
        if ref and head_branch and head_branch != ref:
            continue
        created = run.get("created_at")
        if not created:
            continue
        created_utc = parse_time(created).astimezone(timezone.utc)
        if workflow == "paper-trade":
            if created_utc.date() != now_utc.date():
                continue
            if (created_utc.hour, created_utc.minute) < EARLIEST_TRADE_SLOT_UTC:
                continue
        elif created_utc < earliest:
            continue
        if run.get("conclusion") in FAILED_CONCLUSIONS:
            continue
        return True
    return False


def read_token(path: str) -> str:
    """The token from ``GITHUB_TOKEN_FILE``-style storage; refuse a readable-by-others file."""
    token_path = Path(path).expanduser()
    if not token_path.is_file():
        raise TriggerError(f"token file {token_path} does not exist")
    mode = stat.S_IMODE(token_path.stat().st_mode)
    if mode & (stat.S_IRWXG | stat.S_IRWXO):
        raise TriggerError(f"token file {token_path} is readable by others (mode {mode:o}); run chmod 600")
    token = token_path.read_text(encoding="utf-8").strip()
    if not token:
        raise TriggerError(f"token file {token_path} is empty")
    return token


def api_request(method: str, url: str, token: str, body: Optional[Dict[str, Any]] = None) -> Any:
    data = json.dumps(body).encode("utf-8") if body is not None else None
    request = urllib.request.Request(url, data=data, method=method)
    request.add_header("Accept", "application/vnd.github+json")
    request.add_header("Authorization", f"Bearer {token}")
    request.add_header("X-GitHub-Api-Version", "2022-11-28")
    request.add_header("User-Agent", "finrl-backup-trigger")
    if data is not None:
        request.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(request, timeout=30) as response:  # noqa: S310 (fixed https host)
            payload = response.read()
    except urllib.error.HTTPError as error:
        raise TriggerError(f"GitHub answered {error.code} to {method} {url.split('?')[0]}") from None
    except (urllib.error.URLError, TimeoutError) as error:
        raise TriggerError(f"could not reach GitHub: {error}") from None
    return json.loads(payload) if payload else None


def recent_runs(repo: str, workflow: str, token: str, request=api_request) -> Sequence[Mapping[str, Any]]:
    url = f"{API}/repos/{repo}/actions/workflows/{workflow}.yml/runs?per_page=20"
    payload = request("GET", url, token)
    return list((payload or {}).get("workflow_runs", []))


def dispatch(repo: str, workflow: str, ref: str, token: str, request=api_request) -> None:
    url = f"{API}/repos/{repo}/actions/workflows/{workflow}.yml/dispatches"
    request("POST", url, token, {"ref": ref, "inputs": dict(WORKFLOW_INPUTS[workflow])})


def run(
    workflow: str,
    repo: str,
    ref: str,
    token: str,
    window_minutes: int,
    now: Optional[datetime] = None,
    request=api_request,
) -> str:
    """Start ``workflow`` unless a usable scheduled or backup run already covered it."""
    moment = now or datetime.now(timezone.utc)
    if scheduled_run_covers_slot(
        recent_runs(repo, workflow, token, request),
        moment,
        window_minutes,
        workflow=workflow,
        ref=ref,
    ):
        return "skipped: an existing run already covers this slot"
    dispatch(repo, workflow, ref, token, request)
    return "started: no covering run found for this slot"


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("workflow", choices=sorted(WORKFLOW_INPUTS))
    parser.add_argument("--repo", default=os.environ.get("BACKUP_TRIGGER_REPO", DEFAULT_REPO))
    parser.add_argument("--ref", default=os.environ.get("BACKUP_TRIGGER_REF", DEFAULT_REF))
    parser.add_argument("--token-file", default=os.environ.get("BACKUP_TRIGGER_TOKEN_FILE", DEFAULT_TOKEN_FILE))
    parser.add_argument("--window-minutes", type=int, default=45, help="how far back a scheduled run counts")
    args = parser.parse_args(argv)
    if args.window_minutes < 1:
        parser.error("--window-minutes must be positive")

    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    try:
        token = read_token(args.token_file)
    except TriggerError as error:
        print(f"{stamp} {args.workflow} not started: {error}", file=sys.stderr)
        return EXIT_CONFIG
    try:
        outcome = run(args.workflow, args.repo, args.ref, token, args.window_minutes)
    except TriggerError as error:
        print(f"{stamp} {args.workflow} not started: {error}", file=sys.stderr)
        return EXIT_API
    print(f"{stamp} {args.workflow} {outcome}")
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
