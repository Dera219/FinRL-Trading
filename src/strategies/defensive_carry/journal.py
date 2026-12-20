"""The public record: trade log, daily equity curve, metrics and status report.

Every file here is rebuilt from the broker's own records on each run rather
than appended to. The broker is the single source of truth, so a missed or
repeated job cannot leave a gap or a duplicate, and anyone with the account
can regenerate the same files.

Files written under the output directory (``live/`` in this repository):

    equity_curve.csv   one row per session: closing equity, return, drawdown
    trades.csv         every order the strategy submitted and how it filled
    metrics.json       the headline figures
    STATUS.md          the same figures as a short human-readable report
    equity_curve.png   the equity curve and drawdown chart
    runs/<date>.json   the decision journal of each trading run (written by live.py)
"""

from __future__ import annotations

import csv
import json
import logging
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence
from zoneinfo import ZoneInfo

import pandas as pd

from .config import DefensiveCarryConfig
from .execution import ORDER_PREFIX
from .metrics import PerformanceSummary, drawdown_series, summarise

logger = logging.getLogger(__name__)

NEW_YORK = ZoneInfo("America/New_York")
TARGET_SESSIONS = 30

TRADE_COLUMNS = [
    "session", "submitted_at", "filled_at", "symbol", "side", "qty", "filled_qty",
    "filled_avg_price", "notional", "status", "order_id", "client_order_id",
]


# ---------------------------------------------------------------------- #
# Equity curve
# ---------------------------------------------------------------------- #
def parse_portfolio_history(payload: Mapping[str, Any]) -> pd.Series:
    """Daily closing equity keyed by session date, from Alpaca's portfolio history.

    Alpaca stamps each daily point at 8 pm New York time on the session it
    describes, which is already the next day in UTC; converting to New York
    time recovers the session date. Points with no equity are dropped.
    """
    timestamps = payload.get("timestamp") or []
    equities = payload.get("equity") or []
    if len(timestamps) != len(equities):
        raise ValueError("portfolio history has mismatched timestamp and equity lengths")
    points: Dict[pd.Timestamp, float] = {}
    for stamp, equity in zip(timestamps, equities):
        if equity is None:
            continue
        session = datetime.fromtimestamp(int(stamp), tz=UTC).astimezone(NEW_YORK).date()
        points[pd.Timestamp(session)] = float(equity)
    series = pd.Series(points, dtype="float64").sort_index()
    series.index.name = "date"
    return series


def build_equity_curve(
    history: pd.Series,
    sessions: Sequence[date],
    start: date,
    provisional: Optional[Mapping[date, float]] = None,
) -> pd.DataFrame:
    """Equity at the close of each session from the one before ``start`` onwards.

    The first row is the baseline: the close of the last session before the
    strategy's first order. ``sessions`` is the exchange calendar, used to drop
    any point that is not a real session. ``provisional`` supplies today's
    value when the broker has not yet published its official daily point.
    """
    calendar = sorted(sessions)
    before = [s for s in calendar if s < start]
    if not before:
        raise ValueError("calendar must include the session before the start date")
    baseline = before[-1]
    wanted = [baseline] + [s for s in calendar if s >= start]

    earlier = history[history.index < pd.Timestamp(start)]
    if pd.Timestamp(baseline) not in history.index and len(earlier):
        # The broker publishes no point for some sessions. Before the first order the
        # account does not change, so its last published value is the baseline.
        history = pd.concat([history, pd.Series({pd.Timestamp(baseline): float(earlier.iloc[-1])})]).sort_index()

    rows = []
    for session in wanted:
        stamp = pd.Timestamp(session)
        if stamp in history.index:
            rows.append((session, float(history.loc[stamp]), "broker"))
        elif provisional and session in provisional:
            rows.append((session, float(provisional[session]), "provisional"))
    if not rows or rows[0][0] != baseline:
        raise ValueError(f"no equity available for the baseline session {baseline}")

    frame = pd.DataFrame(rows, columns=["date", "equity", "source"])
    frame["daily_return"] = frame["equity"].pct_change()
    frame["drawdown"] = drawdown_series(frame["equity"])
    return frame[["date", "equity", "daily_return", "drawdown", "source"]]


# ---------------------------------------------------------------------- #
# Trades
# ---------------------------------------------------------------------- #
def build_trade_log(orders: Sequence[Mapping[str, Any]]) -> List[Dict[str, Any]]:
    """One row per order submitted by this strategy, oldest first.

    Orders are recognised by their client order id prefix. An order placed by
    anything else would show up in the equity curve but not here, which is the
    point: ``foreign_orders`` exposes them so manual intervention is visible.
    """
    rows = []
    for order in orders:
        client_id = str(order.get("client_order_id") or "")
        if not client_id.startswith(f"{ORDER_PREFIX}-"):
            continue
        filled_qty = float(order.get("filled_qty") or 0.0)
        price = order.get("filled_avg_price")
        fill_price = float(price) if price not in (None, "") else None
        submitted = str(order.get("submitted_at") or "")
        session = ""
        if submitted:
            session = pd.Timestamp(submitted).tz_convert(NEW_YORK).date().isoformat()
        rows.append(
            {
                "session": session,
                "submitted_at": submitted,
                "filled_at": str(order.get("filled_at") or ""),
                "symbol": order.get("symbol"),
                "side": order.get("side"),
                "qty": float(order.get("qty") or 0.0),
                "filled_qty": filled_qty,
                "filled_avg_price": fill_price,
                "notional": round(filled_qty * fill_price, 2) if fill_price is not None else None,
                "status": order.get("status"),
                "order_id": order.get("id"),
                "client_order_id": client_id,
            }
        )
    return sorted(rows, key=lambda row: (row["submitted_at"], row["symbol"] or ""))


def foreign_orders(orders: Sequence[Mapping[str, Any]]) -> List[str]:
    """Ids of orders in the window that this strategy did not submit."""
    return [
        str(order.get("id"))
        for order in orders
        if not str(order.get("client_order_id") or "").startswith(f"{ORDER_PREFIX}-")
    ]


# ---------------------------------------------------------------------- #
# Writers
# ---------------------------------------------------------------------- #
def _write_text_atomic(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(text, encoding="utf-8")
    temporary.replace(path)


def write_json(path: Path, payload: Mapping[str, Any]) -> None:
    _write_text_atomic(path, json.dumps(payload, indent=2, sort_keys=True, default=str) + "\n")


def write_equity_curve(path: Path, curve: pd.DataFrame) -> None:
    out = curve.copy()
    out["date"] = [d.isoformat() for d in out["date"]]
    out["equity"] = out["equity"].map(lambda v: f"{v:.2f}")
    for column in ("daily_return", "drawdown"):
        out[column] = out[column].map(lambda v: "" if pd.isna(v) else f"{v:.8f}")
    _write_text_atomic(path, out.to_csv(index=False, lineterminator="\n"))


def write_trade_log(path: Path, rows: Sequence[Mapping[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    with temporary.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=TRADE_COLUMNS, lineterminator="\n")
        writer.writeheader()
        for row in rows:
            writer.writerow({key: ("" if row.get(key) is None else row.get(key)) for key in TRADE_COLUMNS})
    temporary.replace(path)


def plot_equity_curve(path: Path, curve: pd.DataFrame, title: str) -> None:
    """Equity and drawdown chart. Imported lazily so trading never needs matplotlib."""
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    dates = pd.to_datetime(curve["date"])
    figure, (top, bottom) = plt.subplots(
        2, 1, figsize=(9, 5.5), sharex=True, gridspec_kw={"height_ratios": [3, 1]}
    )
    top.plot(dates, curve["equity"], color="#1f4e79", linewidth=1.8, marker="o", markersize=3)
    top.set_ylabel("Account equity (USD)")
    top.set_title(title)
    top.grid(alpha=0.3)
    top.ticklabel_format(axis="y", style="plain", useOffset=False)
    bottom.fill_between(dates, -curve["drawdown"] * 100, 0, color="#b03a2e", alpha=0.6)
    bottom.set_ylabel("Drawdown (%)")
    bottom.grid(alpha=0.3)
    figure.autofmt_xdate()
    figure.tight_layout()
    path.parent.mkdir(parents=True, exist_ok=True)
    figure.savefig(path, dpi=130)
    plt.close(figure)


# ---------------------------------------------------------------------- #
# Status report
# ---------------------------------------------------------------------- #
def _pct(value: Optional[float], digits: int = 2) -> str:
    return "n/a" if value is None else f"{value * 100:+.{digits}f}%"


def _num(value: Optional[float]) -> str:
    return "n/a" if value is None else f"{value:.2f}"


def render_status(
    curve: pd.DataFrame,
    summary: PerformanceSummary,
    carry_adjusted_sharpe: Optional[float],
    positions: Sequence[Mapping[str, Any]],
    trades: Sequence[Mapping[str, Any]],
    last_run: Optional[Mapping[str, Any]],
    problems: Sequence[str],
    config: DefensiveCarryConfig,
) -> str:
    """The daily status report as Markdown."""
    last = curve.iloc[-1]
    session = last["date"]
    day_change = None if pd.isna(last["daily_return"]) else float(last["daily_return"])
    equity = float(last["equity"])
    traded_sessions = max(0, len(curve) - 1)
    lines = [
        f"# Daily status: {session.isoformat()}",
        "",
        f"Session {traded_sessions} of {TARGET_SESSIONS}. Strategy `{config.name}` v{config.version}, "
        f"config `{config.fingerprint()[:12]}`.",
        "",
        "| | |",
        "|---|---|",
        f"| Equity | ${equity:,.2f}{' (provisional)' if last['source'] != 'broker' else ''} |",
        f"| Day | {_pct(day_change, 3)} |",
        f"| Since start | {_pct(summary.total_return, 3)} (from ${summary.start_equity:,.2f}) |",
        f"| Drawdown now / max | {summary.current_drawdown * 100:.3f}% / {summary.max_drawdown * 100:.3f}% |",
        f"| Sharpe (0% risk-free) | {_num(summary.sharpe)} |",
        f"| Sharpe (net of the reserve's yield) | {_num(carry_adjusted_sharpe)} |",
        f"| Sortino | {_num(summary.sortino)} |",
        f"| Annualised volatility | {_pct(summary.annualised_volatility).lstrip('+')} |",
        f"| Days up | {'n/a' if summary.positive_days is None else f'{summary.positive_days * 100:.0f}%'} |",
        "",
    ]
    if summary.sessions < 5:
        lines += ["Ratios over fewer than five sessions are noise; they are shown for completeness.", ""]

    lines += ["## Problems", ""]
    lines += [f"- {problem}" for problem in problems] if problems else ["None."]
    lines += ["", "## Last trading run", ""]
    if last_run:
        decision = last_run.get("decision") or {}
        lines.append(
            f"{last_run.get('session')}: **{last_run.get('status')}**"
            + (f" ({last_run.get('message')})" if last_run.get("message") else "")
        )
        if decision:
            lines.append(
                f"Sleeve {float(decision.get('sleeve_fraction', 0)) * 100:.2f}% of equity, "
                f"sleeve volatility estimate {float(decision.get('estimated_vol', 0)) * 100:.1f}%, "
                f"drawdown governor {decision.get('drawdown_level')}."
            )
    else:
        lines.append("No trading run recorded yet.")

    lines += ["", "## Positions", ""]
    if positions:
        lines += ["| Symbol | Quantity | Value | Weight |", "|---|---:|---:|---:|"]
        for position in sorted(positions, key=lambda p: -float(p.get("market_value", 0))):
            value = float(position.get("market_value", 0))
            lines.append(
                f"| {position.get('symbol')} | {float(position.get('qty', 0)):.4f} | ${value:,.2f} | "
                f"{value / equity * 100:.2f}% |"
            )
    else:
        lines.append("Flat.")

    todays = [t for t in trades if t.get("session") == session.isoformat()]
    lines += ["", f"## Orders on {session.isoformat()}", ""]
    if todays:
        lines += ["| Symbol | Side | Filled | Price | Status |", "|---|---|---:|---:|---|"]
        for trade in todays:
            price = trade.get("filled_avg_price")
            lines.append(
                f"| {trade['symbol']} | {trade['side']} | {float(trade['filled_qty']):.4f} | "
                f"{'n/a' if price is None else f'${float(price):,.4f}'} | {trade['status']} |"
            )
    else:
        lines.append("None.")
    lines.append("")
    return "\n".join(lines)


def latest_run(runs_dir: Path) -> Optional[Dict[str, Any]]:
    """The most recent trading-run journal, or None."""
    if not runs_dir.is_dir():
        return None
    files = sorted(runs_dir.glob("*.json"))
    if not files:
        return None
    try:
        return json.loads(files[-1].read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        logger.warning("could not read %s: %s", files[-1], exc)
        return None


def run_for_session(runs_dir: Path, session: date) -> Optional[Dict[str, Any]]:
    """The trading-run journal of one session, or None if it has none.

    The record job can run hours late, after the next session has already
    traded, so "the newest journal" is not always the one being checked.
    """
    path = runs_dir / f"{session.isoformat()}.json"
    if not path.is_file():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        logger.warning("could not read %s: %s", path, exc)
        return None


def history_window_start(start: date) -> str:
    """RFC 3339 timestamp safely before the baseline session."""
    return f"{(start - timedelta(days=10)).isoformat()}T00:00:00Z"


def carry_adjusted(curve: pd.DataFrame, reserve_closes: Optional[pd.Series]) -> Optional[float]:
    """Sharpe ratio of settled account returns in excess of the reserve asset's return.

    This is the honest measure of skill: it is what is left after subtracting
    what holding only the reserve would have earned on the same settled closes.
    Provisional rows (live or extended-hours account equity before the broker
    publishes the official daily close) are excluded so both series are measured
    at the regular-session close.
    """
    if reserve_closes is None or len(curve) < 3:
        return None
    equities = pd.Series(curve["equity"].to_numpy(dtype="float64"), index=pd.to_datetime(curve["date"]))
    if "source" in curve.columns:
        equities = equities.where(curve["source"].to_numpy() == "broker")
    if equities.notna().sum() < 3:
        return None
    clean_reserve = reserve_closes.dropna()
    if len(clean_reserve) < 3:
        return None
    sessions = equities.index.union(clean_reserve.index).sort_values()
    account = equities.reindex(sessions).pct_change()
    reserve = clean_reserve.reindex(sessions).pct_change()
    excess = (account - reserve).dropna()
    if len(excess) < 2 or not excess.std(ddof=1) > 1e-12:
        return None
    return float(excess.mean() / excess.std(ddof=1) * (252 ** 0.5))


def summarise_curve(curve: pd.DataFrame, risk_free_rate: float) -> PerformanceSummary:
    return summarise(pd.Series(curve["equity"].to_numpy(), dtype="float64"), risk_free_rate)
