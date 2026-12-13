"""Does market trade data improve Defensive Carry? An offline study.

Each variant keeps the configured strategy (fingerprint 71b014db16d8) and adds
one filter, built from daily trade data, on top of the 200-day trend filter: a
sector is held only if it is in an uptrend AND the filter agrees. Inputs are
split-invariant (dollar volume, trade count, VWAP relative to the close) and are
read through the previous session only, exactly as the live run would see them.

The pass bar is in PASS_BAR.md and was written before any result was seen.

Usage, from the repository root:

    python research/trade_data/study.py            # from the committed cache
    python research/trade_data/study.py --refresh  # re-download (any Alpaca paper key)
"""

from __future__ import annotations

import argparse
import contextlib
import dataclasses
import json
import os
import sys
from datetime import date
from pathlib import Path
from typing import Callable, Dict, Iterator, List

import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from src.strategies.defensive_carry import strategy as strategy_module  # noqa: E402
from src.strategies.defensive_carry.backtest import run_backtest  # noqa: E402
from src.strategies.defensive_carry.config import load_config, set_global_seeds  # noqa: E402
from src.strategies.defensive_carry.market_data import AlpacaDataClient  # noqa: E402
from src.strategies.defensive_carry.research import (  # noqa: E402
    PROXY_PERIOD_END,
    PROXY_PERIOD_START,
    PROXY_SYMBOL,
    REAL_PERIOD_START,
    ResearchData,
    describe,
    load_research_data,
    with_proxy_reserve,
)
from src.strategies.defensive_carry.strategy import DefensiveCarryStrategy  # noqa: E402

HERE = Path(__file__).resolve().parent
DATA = HERE / "data"
START, END = date(2016, 1, 1), date(2026, 11, 25)
BASELINE = "Defensive Carry (as configured)"
COSTS = (2.0, 10.0)


def study_config():
    """The settings this study was run on (fingerprint 71b014db16d8, live 2026-12-01 to 12-11).

    The live configuration has changed since; pinning the study's settings keeps
    its published results reproducible.
    """
    config = dataclasses.replace(
        load_config(None), target_vol=0.005, rebalance_band=0.00125, start_date="2026-12-01", version="1.0.0"
    )
    if not config.fingerprint().startswith("71b014db16d8"):
        raise SystemExit("the study's pinned settings no longer match fingerprint 71b014db16d8")
    return config


# --------------------------------------------------------------------------- #
# Data
# --------------------------------------------------------------------------- #
def download(config) -> None:
    key = os.environ.get("APCA_API_KEY_ID")
    secret = os.environ.get("APCA_API_SECRET_KEY")
    if not key or not secret:
        raise SystemExit("Set APCA_API_KEY_ID and APCA_API_SECRET_KEY to refresh the cache.")
    DATA.mkdir(parents=True, exist_ok=True)
    research = load_research_data(config, START, END)
    research.closes.to_csv(DATA / "closes.csv")
    (DATA / "ex_dates.json").write_text(
        json.dumps({s: [d.isoformat() for d in v] for s, v in research.ex_dates.items()}, indent=1)
    )
    research.proxy_dividends.rename("dividend").to_csv(DATA / "proxy_dividends.csv")

    client = AlpacaDataClient(key, secret, feed="sip")
    symbols = list(config.sleeve_symbols)
    params = {
        "symbols": ",".join(symbols), "timeframe": "1Day", "start": START.isoformat(),
        "end": END.isoformat(), "adjustment": "raw", "feed": "sip", "limit": 10000,
    }
    rows: List[Dict[str, object]] = []
    while True:
        payload = client._get("/v2/stocks/bars", params)
        for symbol, bars in (payload.get("bars") or {}).items():
            for bar in bars or []:
                rows.append({"date": str(bar["t"])[:10], "symbol": symbol, "close": bar["c"],
                             "volume": bar["v"], "trades": bar.get("n"), "vwap": bar.get("vw")})
        token = payload.get("next_page_token")
        if not token:
            break
        params["page_token"] = token
    pd.DataFrame(rows).sort_values(["symbol", "date"]).to_csv(DATA / "bars.csv", index=False)


def load_cache() -> tuple[ResearchData, pd.DataFrame]:
    closes = pd.read_csv(DATA / "closes.csv", index_col=0, parse_dates=True)
    ex_dates = {s: [date.fromisoformat(d) for d in v]
                for s, v in json.loads((DATA / "ex_dates.json").read_text()).items()}
    dividends = pd.read_csv(DATA / "proxy_dividends.csv", index_col=0, parse_dates=True)["dividend"]
    bars = pd.read_csv(DATA / "bars.csv", parse_dates=["date"])
    return ResearchData(closes=closes, ex_dates=ex_dates, proxy_dividends=dividends), bars


# --------------------------------------------------------------------------- #
# Filters: one boolean per (session, sector), true when the sector may be held.
# Row D uses data through D only; the strategy reads row D-1 when deciding for D.
# --------------------------------------------------------------------------- #
def build_filters(bars: pd.DataFrame) -> Dict[str, pd.DataFrame]:
    wide = {field: bars.pivot(index="date", columns="symbol", values=field)
            for field in ("close", "volume", "trades", "vwap")}
    close, dollars = wide["close"], wide["close"] * wide["volume"]
    up = close.pct_change().apply(lambda col: col.map(lambda r: 1.0 if r > 0 else (-1.0 if r < 0 else 0.0)))
    return {
        # Buying pressure: dollar volume on up days beat dollar volume on down days over 50 sessions.
        "volume-confirmed trend (50-day up minus down dollar volume > 0)":
            (up * dollars).rolling(50).sum() > 0,
        # Event days: skip a sector the session after it traded over 3x its usual dollar volume.
        "skip abnormal volume (last day > 3x its 60-day median)":
            dollars <= 3.0 * dollars.shift(1).rolling(60).median(),
        # Closes above the day's VWAP on average: buyers in control late in the day.
        "close above VWAP (20-day average)":
            (close / wide["vwap"] - 1.0).rolling(20).mean() > 0,
        # Rising participation: more trades lately than over the last 100 sessions.
        "rising participation (20-day trades >= 100-day trades)":
            wide["trades"].rolling(20).mean() >= wide["trades"].rolling(100).mean(),
    }


@contextlib.contextmanager
def with_filter(allowed: pd.DataFrame | None) -> Iterator[None]:
    """Make the strategy's trend filter also require ``allowed`` on the last completed session."""
    original: Callable = strategy_module.trend_eligible
    if allowed is None:
        yield
        return

    def combined(closes: pd.DataFrame, symbols, window: int) -> pd.Series:
        eligible = original(closes, symbols, window)
        as_of = closes.index[-1]
        row = allowed.loc[as_of] if as_of in allowed.index else pd.Series(False, index=list(symbols))
        return eligible & row.reindex(list(symbols)).fillna(False).astype(bool)

    strategy_module.trend_eligible = combined
    try:
        yield
    finally:
        strategy_module.trend_eligible = original


# --------------------------------------------------------------------------- #
# Study
# --------------------------------------------------------------------------- #
def run(config, research: ResearchData, bars: pd.DataFrame) -> tuple[str, Dict]:
    filters = build_filters(bars)
    reserve = config.reserve_symbol
    periods = {
        f"{PROXY_PERIOD_START} to {PROXY_PERIOD_END} ({PROXY_SYMBOL} total return as the reserve)":
            (with_proxy_reserve(research.closes, reserve, research.proxy_dividends)
             .loc[: pd.Timestamp(PROXY_PERIOD_END)], PROXY_PERIOD_START),
        f"{REAL_PERIOD_START} to {END} (real {reserve})": (research.closes, REAL_PERIOD_START),
    }
    variants = {BASELINE: None, **filters}
    lines = [f"Config {config.fingerprint()[:12]}; pass bar in PASS_BAR.md", ""]
    raw: Dict = {}
    for cost in COSTS:
        for title, (closes, start) in periods.items():
            first = int(closes.index.searchsorted(pd.Timestamp(start)))
            segment = closes.iloc[first - 1:]
            reserve_curve = segment[reserve] / segment[reserve].iloc[0]
            rows, sleeves = [], {}
            for label, allowed in variants.items():
                with with_filter(allowed):
                    result = run_backtest(DefensiveCarryStrategy(config), closes,
                                          ex_dates=research.ex_dates, cost_bps=cost, start=start)
                sleeves[label] = result.sleeve_fraction.mean()
                note = f"sleeve avg {result.sleeve_fraction.mean():.1%}, turnover {result.annual_turnover:.1f}x/yr"
                rows.append(describe(label, result.equity, reserve_curve, note))
            # Control: each filter also shrinks the sleeve. The configured strategy with a lower
            # volatility target, picked so its average sleeve matches the filter's, shows how much
            # of any gain comes from simply holding less.
            for label in filters:
                target = sleeves[label]
                # The average sleeve grows almost in proportion to the target, so scale it
                # and refine twice rather than search a grid.
                volatility, best = config.target_vol, None
                for _ in range(3):
                    candidate = dataclasses.replace(config, target_vol=round(volatility, 6))
                    result = run_backtest(DefensiveCarryStrategy(candidate), closes,
                                          ex_dates=research.ex_dates, cost_bps=cost, start=start)
                    gap = abs(result.sleeve_fraction.mean() - target)
                    if best is None or gap < best[0]:
                        best = (gap, candidate.target_vol, result)
                    volatility *= target / max(result.sleeve_fraction.mean(), 1e-9)
                note = f"sleeve avg {best[2].sleeve_fraction.mean():.1%}, turnover {best[2].annual_turnover:.1f}x/yr"
                rows.append(describe(f"control for '{label.split(' (')[0]}': no filter, target vol {best[1]:.2%}",
                                     best[2].equity, reserve_curve, note))
            raw[(cost, title)] = rows
            lines += [f"### {title}, {cost:g} bps per trade", "",
                      "| " + " | ".join(rows[0]) + " |", "|" + "---|" * len(rows[0])]
            lines += ["| " + " | ".join(r.values()) + " |" for r in rows]
            lines.append("")
    return "\n".join(lines), raw


def verdicts(raw: Dict) -> List[str]:
    def num(text: str) -> float:
        return float(text.rstrip("%"))

    labels = [r["Variant"] for r in next(iter(raw.values()))][1:5]
    out = []
    for label in labels:
        fails = []
        for (cost, title), rows in raw.items():
            base = rows[0]
            row = next(r for r in rows if r["Variant"] == label)
            tag = f"{title.split(' (')[0]} at {cost:g} bps"
            if num(row["Sharpe"]) < num(base["Sharpe"]) + 0.10:
                fails.append(f"Sharpe {row['Sharpe']} vs {base['Sharpe']} ({tag})")
            if num(row["Max DD"]) > num(base["Max DD"]):
                fails.append(f"max DD {row['Max DD']} vs {base['Max DD']} ({tag})")
            if num(row["30d DD p95"]) > num(base["30d DD p95"]):
                fails.append(f"30d DD p95 {row['30d DD p95']} vs {base['30d DD p95']} ({tag})")
            if num(row["30d median Sharpe"]) < num(base["30d median Sharpe"]):
                fails.append(f"30d median Sharpe {row['30d median Sharpe']} vs {base['30d median Sharpe']} ({tag})")
        out.append(f"- **{label}**: " + ("PASS" if not fails else f"FAIL ({len(fails)} of 16 checks): "
                                         + "; ".join(fails[:4]) + ("; ..." if len(fails) > 4 else "")))
        short = label.split(" (")[0]
        worse = sum(
            1
            for rows in raw.values()
            for metric in ("Sharpe", "30d median Sharpe")
            if num(next(r for r in rows if r["Variant"] == label)[metric])
            < num(next(r for r in rows if r["Variant"].startswith(f"control for '{short}'"))[metric])
        )
        out.append(f"  - against its same-size control: lower on {worse} of 8 Sharpe comparisons")
    return out


def main() -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").split("\n\n")[0])
    parser.add_argument("--refresh", action="store_true")
    args = parser.parse_args()
    config = study_config()
    set_global_seeds(config.seed)
    if args.refresh or not (DATA / "bars.csv").exists():
        download(config)
    research, bars = load_cache()
    tables, raw = run(config, research, bars)
    report = tables + "\n## Verdicts against the pass bar\n\n" + "\n".join(verdicts(raw)) + "\n"
    (HERE / "results_tables.md").write_text(report)
    print(report)
    return 0


if __name__ == "__main__":
    sys.exit(main())
