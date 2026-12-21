"""Command line entry point for the scheduled paper-trading jobs.

    python -m src.strategies.defensive_carry.live trade [--dry-run]
    python -m src.strategies.defensive_carry.live record
    python -m src.strategies.defensive_carry.live check [--previous PATH]

``trade`` runs once per session: it reads prices and the account, asks the
strategy for target weights, and places the orders needed to get there. It is
safe to run several times a day. Only the first run that reaches the broker
trades, and later ones see that session's orders and stop.

``record`` runs after the close: it rebuilds the trade log, the daily equity
curve, the metrics and the status report from the broker's records.

``check`` runs after ``record`` commits its output: it exits non-zero if
``metrics.json`` lists a problem that was not already present in ``--previous``,
so a new problem triggers a job failure alert once without blocking the commit.

No command takes any input from a person. The only manual control is a
kill switch: if the file ``live/HALT`` exists, ``trade`` holds positions and
places nothing.

Credentials are read from the environment (``APCA_API_KEY_ID`` and
``APCA_API_SECRET_KEY``, or the FinRL-X names ``APCA_API_KEY`` and
``APCA_API_SECRET``) and are never written to any output.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import subprocess
import sys
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

import pandas as pd

from src.trading.alpaca_manager import AlpacaAccount, AlpacaManager, OrderRequest
from src.utils.logging_utils import setup_logging

from .config import DefensiveCarryConfig, load_config, set_global_seeds
from .execution import (
    ExecutionError,
    assert_account_is_manageable,
    assert_paper_account,
    execute_plan,
    plan_orders,
    read_account,
    session_order_ids,
    with_retries,
)
from .journal import (
    NEW_YORK,
    build_equity_curve,
    build_trade_log,
    carry_adjusted,
    foreign_orders,
    history_window_start,
    latest_run,
    parse_portfolio_history,
    plot_equity_curve,
    render_status,
    run_for_session,
    summarise_curve,
    write_equity_curve,
    write_json,
    write_trade_log,
)
from .market_data import (
    AlpacaDataClient,
    DataError,
    assert_fresh_and_complete,
    back_adjust_splits,
    load_adjusted_closes,
)
from .published_dividends import load_published, merge_ex_dates
from .strategy import DefensiveCarryStrategy

logger = logging.getLogger("defensive_carry.live")

PAPER_BASE_URL = "https://paper-api.alpaca.markets"
DEFAULT_OUTPUT_DIR = Path("live")
OK_STATUSES = frozenset(
    {
        "traded", "no_trade_needed", "already_traded", "already_ran",
        "market_closed", "before_start", "halted", "dry_run",
    }
)
# A session with one of these in its journal is finished; later attempts stand down.
# "traded_with_errors" is final on purpose: an order that was not filled is not
# re-sent the same day. The next session plans from the positions actually held,
# so the gap closes then, without a second decision on intraday prices.
FINAL_STATUSES = frozenset({"traded", "traded_with_errors", "no_trade_needed"})
# The broker returns at most this many orders per request.
ORDER_PAGE_LIMIT = 500


# ---------------------------------------------------------------------- #
# Wiring
# ---------------------------------------------------------------------- #
def credentials_from_env(env: Optional[Dict[str, str]] = None) -> Tuple[str, str]:
    """API key and secret from the environment; raises if either is missing."""
    source = os.environ if env is None else env
    key = source.get("APCA_API_KEY_ID") or source.get("APCA_API_KEY") or ""
    secret = source.get("APCA_API_SECRET_KEY") or source.get("APCA_API_SECRET") or ""
    if not key or not secret:
        raise ExecutionError("Alpaca credentials are not set in the environment")
    return key, secret


def build_clients(config: DefensiveCarryConfig) -> Tuple[AlpacaManager, AlpacaDataClient]:
    key, secret = credentials_from_env()
    base_url = (os.environ.get("APCA_BASE_URL") or PAPER_BASE_URL).rstrip("/")
    if base_url.endswith("/v2"):
        base_url = base_url[: -len("/v2")]
    assert_paper_account(base_url)
    account = AlpacaAccount(name="paper", api_key=key, api_secret=secret, base_url=base_url)
    return AlpacaManager([account]), AlpacaDataClient(key, secret, feed=config.data_feed)


def session_context(manager: AlpacaManager) -> Dict[str, Any]:
    """Today's session facts from the broker's clock and calendar (New York dates)."""
    clock = manager.get_clock()
    now = pd.Timestamp(clock["timestamp"]).tz_convert(NEW_YORK)
    today = now.date()
    calendar = manager.get_calendar((today - timedelta(days=15)).isoformat(), (today + timedelta(days=15)).isoformat())
    sessions = sorted(date.fromisoformat(row["date"]) for row in calendar)
    close_times = {date.fromisoformat(row["date"]): row["close"] for row in calendar}
    is_session = today in sessions
    closed_for_day = False
    if is_session:
        hour, minute = (int(part) for part in close_times[today].split(":"))
        closed_for_day = now >= now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    return {
        "now": now,
        "today": today,
        "is_open": bool(clock.get("is_open")),
        "is_session": is_session,
        "closed_for_day": closed_for_day,
        "previous_session": max((s for s in sessions if s < today), default=None),
        "next_session": min((s for s in sessions if s > today), default=None),
    }


def read_portfolio_history(manager: AlpacaManager, config: DefensiveCarryConfig, now: datetime) -> Dict[str, Any]:
    """The account's daily equity from before the start date up to ``now``.

    The end must be explicit: with a start and no end, the broker returns one
    month from the start and nothing after it.
    """
    end = pd.Timestamp(now).tz_convert(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    return manager.get_portfolio_history(timeframe="1D", start=history_window_start(config.start), end=end)


def _utc_now() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _midnight_new_york_utc(day: date) -> str:
    local = datetime(day.year, day.month, day.day, tzinfo=NEW_YORK)
    return local.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _wall_clock_session() -> str:
    """Today's New York date from this machine: used only when the broker's clock was never reached."""
    return datetime.now(NEW_YORK).date().isoformat()


def code_revision(env: Optional[Dict[str, str]] = None) -> str:
    """The commit actually checked out, not the commit the job was queued on."""
    source = os.environ if env is None else env
    try:
        done = subprocess.run(  # fixed arguments, no shell
            ["git", "rev-parse", "HEAD"], capture_output=True, text=True, timeout=10, check=True,
            cwd=Path(__file__).resolve().parent,
        )
        revision = done.stdout.strip()
        if revision:
            return revision
    except (OSError, subprocess.SubprocessError):
        pass
    return source.get("GITHUB_SHA") or "local"


def run_origin(env: Optional[Dict[str, str]] = None) -> Dict[str, str]:
    """How this run was started, so the record shows it without the Actions page.

    ``origin`` is ``github-schedule`` for GitHub's own scheduler, ``backup-timer``
    for the second clock in ``deploy/backup_trigger``, ``manual`` for a person
    pressing the button, and ``local`` outside GitHub Actions.
    """
    source = os.environ if env is None else env
    if not source.get("GITHUB_RUN_ID"):
        return {"origin": "local"}
    return {
        "origin": source.get("RUN_ORIGIN") or "unknown",
        "event": source.get("GITHUB_EVENT_NAME", ""),
        "workflow": source.get("GITHUB_WORKFLOW", ""),
        "run_id": source.get("GITHUB_RUN_ID", ""),
        "run_attempt": source.get("GITHUB_RUN_ATTEMPT", ""),
        "actor": source.get("GITHUB_ACTOR", ""),
    }


def _account_dict(account: Any) -> Dict[str, Any]:
    return {
        "equity": round(account.equity, 2),
        "cash": round(account.cash, 2),
        "positions": dict(sorted(account.positions.items())),
    }


# ---------------------------------------------------------------------- #
# trade
# ---------------------------------------------------------------------- #
def run_trade(config: DefensiveCarryConfig, output_dir: Path, dry_run: bool = False) -> Dict[str, Any]:
    """One trading run. Returns the journal entry; never raises for expected failures."""
    set_global_seeds(config.seed)
    journal: Dict[str, Any] = {
        "run_at": _utc_now(),
        "strategy": config.name,
        "version": config.version,
        "config_fingerprint": config.fingerprint(),
        "seed": config.seed,
        "code_revision": code_revision(),
        "started_by": run_origin(),
        "dry_run": dry_run,
        "status": "error",
        "message": "",
    }
    write_journal = True
    try:
        manager, data_client = build_clients(config)
        context = with_retries(lambda: session_context(manager))
        today: date = context["today"]
        journal["session"] = today.isoformat()

        if dry_run:
            # A dry run places nothing, so it may rehearse the whole pipeline at any time.
            _trade_session(config, manager, data_client, context, journal, dry_run=True)
        elif today < config.start:
            journal.update(status="before_start", message=f"first session is {config.start_date}")
        elif not (context["is_session"] and context["is_open"]):
            journal.update(status="market_closed", message="the market is not open")
        elif (output_dir / "HALT").exists():
            journal.update(status="halted", message="live/HALT exists; holding positions")
        elif _already_ran(output_dir, today):
            # An earlier attempt today finished. One decision per session: a later
            # attempt must not re-decide on intraday drift.
            journal.update(status="already_ran", message="this session already has a completed run")
            write_journal = False
        elif session_order_ids(manager, today, _midnight_new_york_utc(today)):
            journal.update(status="already_traded", message="orders for this session already exist")
            write_journal = not (output_dir / "runs" / f"{today.isoformat()}.json").exists()
        else:
            _trade_session(config, manager, data_client, context, journal, dry_run)
    except Exception as exc:  # noqa: BLE001 - the run boundary: every failure must reach the journal
        status = "traded_with_errors" if journal.get("orders") else "error"
        journal.update(status=status, message=f"{type(exc).__name__}: {exc}")
        logger.exception("trading run failed: %s", journal["message"])

    journal.setdefault("session", _wall_clock_session())
    if not dry_run and journal["status"] not in ("market_closed", "before_start"):
        session = date.fromisoformat(journal["session"])
        # A finished session's journal is never replaced: a later attempt that
        # fails early must not erase the record of the run that traded.
        if write_journal and not _already_ran(output_dir, session):
            write_json(output_dir / "runs" / f"{journal['session']}.json", journal)
        _log_attempt(output_dir, journal)
    logger.info("trade: %s %s", journal["status"], journal["message"])
    return journal


def _log_attempt(output_dir: Path, journal: Dict[str, Any]) -> None:
    """Append one line per attempt made while the market is open, whatever it did.

    Starts outside market hours or before the start date stop at once and leave no line.
    """
    path = output_dir / "runs" / f"{journal['session']}.attempts.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    line = {key: journal.get(key) for key in ("run_at", "status", "message", "code_revision", "started_by")}
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(line, sort_keys=True) + "\n")


def _already_ran(output_dir: Path, session: date) -> bool:
    """True if this session's journal records a run that reached a final state."""
    path = output_dir / "runs" / f"{session.isoformat()}.json"
    if not path.exists():
        return False
    try:
        status = json.loads(path.read_text(encoding="utf-8")).get("status")
    except (OSError, ValueError):
        return False
    return status in FINAL_STATUSES


def _trade_session(
    config: DefensiveCarryConfig,
    manager: AlpacaManager,
    data_client: AlpacaDataClient,
    context: Dict[str, Any],
    journal: Dict[str, Any],
    dry_run: bool,
) -> None:
    today: date = context["today"]
    previous: Optional[date] = context["previous_session"]
    if previous is None:
        raise DataError("the exchange calendar has no session before today")

    symbols = list(config.all_symbols)
    closes = load_adjusted_closes(data_client, symbols, previous, config.history_sessions, config.sleeve_symbols)
    assert_fresh_and_complete(closes, config.sleeve_symbols, previous, config.min_history)
    window_start, window_end = today - timedelta(days=5), today + timedelta(days=20)
    feed_ex_dates = data_client.fetch_ex_dividend_dates(symbols, window_start, window_end)
    ex_dates, published_added = merge_ex_dates(feed_ex_dates, load_published(), symbols, window_start, window_end)
    if published_added:
        journal["published_ex_dates_used"] = {s: [d.isoformat() for d in v] for s, v in published_added.items()}

    account = with_retries(lambda: read_account(manager))
    assert_account_is_manageable(account, config)
    history = parse_portfolio_history(read_portfolio_history(manager, config, context["now"]))
    before_start = history[history.index < pd.Timestamp(config.start)]
    baseline = before_start.index[-1] if len(before_start) else pd.Timestamp(config.start)
    equity = history[(history.index >= baseline) & (history.index < pd.Timestamp(today))]
    equity = pd.concat([equity, pd.Series({pd.Timestamp(today): account.equity})])

    strategy = DefensiveCarryStrategy(config)
    result = strategy.generate_weights(
        {"prices": closes, "equity": equity, "ex_dividends": ex_dates, "next_session": context["next_session"]},
        target_date=today,
    )
    decision = result.metadata["decision"]
    targets = dict(zip(result.weights["symbol"], result.weights["weight"]))

    prices = _live_prices(manager, closes, targets, account.positions, config.price_tolerance)
    plan = plan_orders(targets, account, prices, config)
    journal.update(
        decision=decision.to_dict(),
        account_before=_account_dict(account),
        prices={symbol: round(price, 4) for symbol, price in sorted(prices.items())},
        plan=[order.to_dict() for order in plan],
    )

    if dry_run:
        journal.update(status="dry_run", message=f"{len(plan)} orders planned, none placed")
        return
    if not plan:
        journal.update(status="no_trade_needed", message="every position is inside its band")
        return

    orders: List[Dict[str, Any]] = []
    journal["orders"] = orders  # filled in place, so a failure part-way still leaves a record
    journal.update(status="traded_with_errors", message="the run stopped before all orders were confirmed")
    execute_plan(manager, plan, today, config, order_factory=OrderRequest, results=orders)
    try:
        journal["account_after"] = _account_dict(with_retries(lambda: read_account(manager)))
    except RuntimeError as exc:
        logger.warning("could not read the account after trading: %s", exc)
    unfilled = [o for o in orders if o["status"] != "filled"]
    if unfilled:
        names = ", ".join(f"{o['symbol']} {o['side']} ({o['status']})" for o in unfilled)
        journal.update(status="traded_with_errors", message=f"not filled: {names}")
    else:
        journal.update(status="traded", message=f"{len(orders)} orders filled")


def _live_prices(
    manager: AlpacaManager,
    closes: pd.DataFrame,
    targets: Dict[str, float],
    positions: Any,
    tolerance: float,
) -> Dict[str, float]:
    """Latest prices for every symbol that may trade, checked against the last close."""
    needed = sorted({s for s, w in targets.items() if w > 0} | {s for s, q in positions.items() if q > 0})
    prices: Dict[str, float] = {}
    for symbol in needed:
        price = manager.get_latest_price(symbol)
        if price is None or not price > 0:
            raise DataError(f"no live price for {symbol}")
        reference = closes[symbol].dropna()
        if reference.empty:
            raise DataError(f"no reference close for {symbol}")
        last_close = float(reference.iloc[-1])
        if abs(price / last_close - 1.0) > tolerance:
            raise DataError(
                f"live price for {symbol} ({price:.2f}) is more than {tolerance:.0%} from "
                f"its last close ({last_close:.2f})"
            )
        prices[symbol] = float(price)
    return prices


# ---------------------------------------------------------------------- #
# record
# ---------------------------------------------------------------------- #
def run_record(config: DefensiveCarryConfig, output_dir: Path) -> Dict[str, Any]:
    """Rebuild every public record from the broker. Raises on failure.

    Every broker call here is a read, so each is retried: one transient error
    must not fail the job and raise a false alarm.
    """
    manager, data_client = build_clients(config)
    context = with_retries(lambda: session_context(manager))
    today: date = context["today"]

    first = config.start - timedelta(days=15)
    calendar = with_retries(lambda: manager.get_calendar(first.isoformat(), today.isoformat()))
    sessions = [date.fromisoformat(row["date"]) for row in calendar]
    completed = [s for s in sessions if s < today or (s == today and context["closed_for_day"])]

    account = with_retries(lambda: read_account(manager))
    history = parse_portfolio_history(with_retries(lambda: read_portfolio_history(manager, config, context["now"])))
    provisional = provisional_equity(context, completed, account.equity)
    curve = build_equity_curve(history, completed, config.start, provisional)

    after = f"{(config.start - timedelta(days=1)).isoformat()}T00:00:00Z"
    orders = with_retries(
        lambda: manager.get_orders(status="all", limit=ORDER_PAGE_LIMIT, direction="asc", after=after)
    )
    trades = build_trade_log(orders)

    summary = summarise_curve(curve, config.risk_free_rate)
    reserve_closes = _reserve_closes(config, data_client, curve, today)
    carry_sharpe = carry_adjusted(curve, reserve_closes)
    last_run = latest_run(output_dir / "runs")
    in_window = [s for s in completed if s >= config.start]
    checked_run = run_for_session(output_dir / "runs", in_window[-1]) if in_window else None

    problems = _problems(curve, completed, orders, trades, checked_run, today, config)
    positions = with_retries(manager.get_positions)

    output_dir.mkdir(parents=True, exist_ok=True)
    write_equity_curve(output_dir / "equity_curve.csv", curve)
    write_trade_log(output_dir / "trades.csv", trades)
    metrics = {
        "as_of": curve.iloc[-1]["date"].isoformat(),
        "generated_at": _utc_now(),
        "strategy": config.name,
        "version": config.version,
        "config_fingerprint": config.fingerprint(),
        "risk_free_rate": config.risk_free_rate,
        "sharpe_net_of_reserve_yield": carry_sharpe,
        "problems": problems,
        **summary.to_dict(),
    }
    write_json(output_dir / "metrics.json", metrics)
    status = render_status(curve, summary, carry_sharpe, positions, trades, last_run, problems, config)
    (output_dir / "STATUS.md").write_text(status, encoding="utf-8")
    plot_equity_curve(
        output_dir / "equity_curve.png", curve, f"Defensive Carry on Alpaca paper: {len(curve) - 1} sessions"
    )
    print(status)
    return metrics


def provisional_equity(context: Dict[str, Any], completed: Sequence[date], equity: float) -> Dict[date, float]:
    """The account's equity, standing in for the latest session until the broker publishes it.

    The account's equity is the latest session's closing value from that session's
    close until the next session opens. That covers the evening of a session day,
    the night after it, and any weekend or holiday that follows. The broker's
    daily history adds the session some hours later; until then the curve would
    otherwise lose that session and report it as missing.
    """
    if not completed:
        return {}
    latest = completed[-1]
    if latest == context["today"]:
        return {latest: equity}
    if not context["is_open"] and not context["closed_for_day"]:
        return {latest: equity}  # today is not a session, or it has not opened yet
    return {}


def _reserve_closes(
    config: DefensiveCarryConfig,
    data_client: AlpacaDataClient,
    curve: pd.DataFrame,
    today: date,
) -> Optional[pd.Series]:
    """Split-adjusted reserve closes for settled rows of ``curve``.

    Historical sessions strictly before ``today`` use the configured consolidated
    feed (``sip``). A settled bar dated ``today`` is fetched from ``iex`` because
    Alpaca's free plan refuses same-day ``sip`` queries with HTTP 403.
    """
    settled = curve[curve["source"] == "broker"] if "source" in curve.columns else curve
    if not config.reserve_symbol or len(settled) < 3:
        return None
    symbol = config.reserve_symbol
    start_day: date = settled.iloc[0]["date"]
    end_day: date = settled.iloc[-1]["date"]
    try:
        if end_day < today:
            raw = data_client.fetch_raw_closes([symbol], start_day, end_day)
        else:
            prior = data_client.fetch_raw_closes([symbol], start_day, today - timedelta(days=1))
            current = data_client.fetch_raw_closes([symbol], today, end_day, feed="iex")
            raw = pd.concat([prior, current])
            raw = raw[~raw.index.duplicated(keep="last")].sort_index()
        splits = data_client.fetch_splits([symbol], start_day, end_day)
        adjusted = back_adjust_splits(raw, splits)
        return adjusted[symbol].dropna()
    except DataError as exc:
        logger.warning("reserve prices unavailable for the carry-adjusted Sharpe: %s", exc)
        return None


def _problems(
    curve: pd.DataFrame,
    completed: Sequence[date],
    orders: Sequence[Dict[str, Any]],
    trades: Sequence[Dict[str, Any]],
    session_run: Optional[Dict[str, Any]],
    today: date,
    config: DefensiveCarryConfig,
) -> List[str]:
    problems: List[str] = []
    in_window = [s for s in completed if s >= config.start]
    recorded = set(curve["date"])
    missing = [s.isoformat() for s in in_window if s not in recorded]
    if missing:
        problems.append(f"no equity recorded for: {', '.join(missing)}")
    if len(orders) >= ORDER_PAGE_LIMIT:
        problems.append(f"the broker returned {len(orders)} orders, its page limit: the trade log may be incomplete")
    strangers = foreign_orders(orders)
    if strangers:
        problems.append(f"{len(strangers)} order(s) in the account were not placed by this strategy")
    bad = [t for t in trades if t["status"] not in ("filled",)]
    if bad:
        problems.append(
            "orders not filled: " + ", ".join(f"{t['session']} {t['symbol']} {t['side']} ({t['status']})" for t in bad)
        )
    if in_window:
        expected = in_window[-1].isoformat()
        if session_run is None or session_run.get("session") != expected:
            placed = [t for t in trades if str(t.get("session")) == expected]
            if placed:
                # The run traded but its journal never reached the repository
                # (a failed push). Say that, not that no run happened.
                problems.append(
                    f"the journal for {expected} is missing, but {len(placed)} order(s) of that session "
                    "are in the trade log: the run traded and its journal was not committed"
                )
            else:
                problems.append(f"no trading run was journalled for {expected}")
        elif session_run.get("status") not in OK_STATUSES:
            problems.append(f"trading run {expected}: {session_run.get('status')}: {session_run.get('message')}")
        elif session_run.get("status") == "halted":
            problems.append(f"trading was halted on {expected} by the kill switch (live/HALT)")
    return problems


# ---------------------------------------------------------------------- #
# check
# ---------------------------------------------------------------------- #
EXIT_NEW_PROBLEMS = 2


def _recorded_problems(path: Path) -> List[str]:
    """The problems listed in a ``metrics.json``; raises if the file cannot be read."""
    payload = json.loads(path.read_text(encoding="utf-8"))
    return [str(problem) for problem in payload.get("problems", [])]


def run_check(output_dir: Path, previous: Optional[Path] = None) -> int:
    """Exit status for the record job: non-zero when the report lists a problem not seen before.

    The workflow runs this last, after the records are committed and posted, so
    a bad day still leaves its full record. A failed job is what makes GitHub
    notify the repository owner. A problem already present in ``previous`` (the
    report as it stood before this run) does not fail the job again: a standing
    problem is announced once, not twice a day for the rest of the run.
    """
    try:
        problems = _recorded_problems(output_dir / "metrics.json")
    except (OSError, ValueError) as exc:
        logger.error("check: cannot read the report: %s", exc)
        return 1
    known: List[str] = []
    if previous is not None and previous.exists():
        try:
            known = _recorded_problems(previous)
        except (OSError, ValueError):
            known = []
    fresh = [problem for problem in problems if problem not in known]
    for problem in fresh:
        logger.error("check: new problem: %s", problem)
    if fresh:
        return EXIT_NEW_PROBLEMS
    logger.info("check: %d problem(s) listed, none new", len(problems))
    return 0


# ---------------------------------------------------------------------- #
# CLI
# ---------------------------------------------------------------------- #
def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="defensive_carry.live", description=__doc__.split("\n\n")[0])
    parser.add_argument("command", choices=["trade", "record", "check"])
    parser.add_argument("--config", default=None, help="path to a config YAML (default: the packaged one)")
    parser.add_argument("--output-dir", default=str(DEFAULT_OUTPUT_DIR), help="where records are written")
    parser.add_argument("--dry-run", action="store_true", help="trade: plan and print, place nothing")
    parser.add_argument("--previous", default=None, help="check: the metrics.json from before this run")
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    setup_logging(logging.INFO)
    if args.command == "check":
        return run_check(Path(args.output_dir), Path(args.previous) if args.previous else None)
    config = load_config(args.config)
    output_dir = Path(args.output_dir)
    if args.command == "trade":
        journal = run_trade(config, output_dir, dry_run=args.dry_run)
        if args.dry_run:
            print(json.dumps(journal, indent=2, default=str))
        return 0 if journal["status"] in OK_STATUSES else 1
    try:
        run_record(config, output_dir)
    except (DataError, ExecutionError, ValueError, KeyError, RuntimeError) as exc:
        logger.error("record failed: %s: %s", type(exc).__name__, exc)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
