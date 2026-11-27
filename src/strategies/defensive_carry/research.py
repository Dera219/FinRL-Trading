"""Reproduce every backtest figure quoted in the documentation.

    python -m src.strategies.defensive_carry.research            # headline table
    python -m src.strategies.defensive_carry.research --ablations  # plus the ablations

It downloads consolidated daily bars from Alpaca (free accounts can read them
with a 15 minute delay), split-adjusts them, and replays the packaged
configuration through ``backtest.run_backtest``: the same code path the live
runner uses.

Two periods are reported, and the difference between them matters:

* from 2023-01-03 the reserve is the real instrument (BOXX started trading on
  2022-12-28);
* before that the reserve is a stand-in: the total return of BIL, a one-to-three
  month Treasury bill ETF, with its dividends added back. Rates were close to
  zero for most of that period, which is exactly why it is shown.

Sector prices are split-adjusted but not dividend-adjusted, because an Alpaca
paper account is not paid dividends.
"""

from __future__ import annotations

import argparse
import dataclasses
import os
import sys
from datetime import date
from typing import Dict, List, Optional, Sequence

import numpy as np
import pandas as pd

from .backtest import run_backtest
from .config import DefensiveCarryConfig, load_config, set_global_seeds
from .market_data import AlpacaDataClient, assert_no_price_cliffs, back_adjust_splits
from .metrics import daily_returns, sharpe_ratio, summarise
from .strategy import DefensiveCarryStrategy

PROXY_SYMBOL = "BIL"
BENCHMARK = "SPY"
WINDOW = 30  # sessions, the length of the competition


def load_research_data(config: DefensiveCarryConfig, start: date, end: date) -> Dict[str, object]:
    """Split-adjusted closes, ex-dividend dates and the reserve proxy's dividends."""
    key = os.environ.get("APCA_API_KEY_ID") or os.environ.get("APCA_API_KEY")
    secret = os.environ.get("APCA_API_SECRET_KEY") or os.environ.get("APCA_API_SECRET")
    if not key or not secret:
        raise SystemExit("Set APCA_API_KEY_ID and APCA_API_SECRET_KEY (a free paper account is enough).")
    client = AlpacaDataClient(key, secret, feed="sip")
    symbols = list(config.all_symbols) + [PROXY_SYMBOL, BENCHMARK]
    raw = client.fetch_raw_closes(symbols, start, end)
    closes = back_adjust_splits(raw, client.fetch_splits(symbols, start, end))
    assert_no_price_cliffs(closes, config.sleeve_symbols)
    ex_dates = client.fetch_ex_dividend_dates(symbols, start, end)
    dividends = client._corporate_actions([PROXY_SYMBOL], "cash_dividend", start, end).get("cash_dividends", [])
    splits = client.fetch_splits([PROXY_SYMBOL], start, end)
    proxy_dividends = {}
    for item in dividends:
        ex_date = date.fromisoformat(item["ex_date"])
        rate = float(item["rate"])
        for split in splits:  # put a pre-split dividend on the current share basis
            if ex_date < split.ex_date:
                rate *= split.price_factor
        proxy_dividends[pd.Timestamp(ex_date)] = rate
    return {"closes": closes, "ex_dates": ex_dates, "proxy_dividends": pd.Series(proxy_dividends, dtype="float64")}


def with_proxy_reserve(closes: pd.DataFrame, reserve: str, proxy_dividends: pd.Series) -> pd.DataFrame:
    """Extend the reserve's history backwards with the proxy's total return."""
    proxy = closes[PROXY_SYMBOL]
    total_return = (proxy + proxy_dividends.reindex(proxy.index).fillna(0.0)) / proxy.shift(1) - 1.0
    reserve_return = closes[reserve].pct_change()
    first_real = closes[reserve].first_valid_index()
    before = closes.index <= first_real
    reserve_return[before] = total_return[before]
    extended = closes.copy()
    extended[reserve] = 100.0 * (1.0 + reserve_return.fillna(0.0)).cumprod()
    return extended


def describe(label: str, equity: pd.Series, reserve: Optional[pd.Series] = None, extra: str = "") -> Dict[str, str]:
    """One table row: full-period figures and the distribution over 30-session windows."""
    summary = summarise(equity)
    returns = daily_returns(equity)
    years = len(returns) / 252.0
    cagr = (equity.iloc[-1] / equity.iloc[0]) ** (1.0 / years) - 1.0
    window_return = equity.pct_change(WINDOW).dropna()
    starts = range(0, len(returns) - WINDOW, 5)
    window_sharpe = pd.Series([sharpe_ratio(returns.iloc[i:i + WINDOW]) for i in starts], dtype="float64")
    window_dd = pd.Series(
        [float((1.0 - equity.iloc[i:i + WINDOW + 1] / equity.iloc[i:i + WINDOW + 1].cummax()).max()) for i in starts]
    )
    over_reserve = ""
    if reserve is not None:
        excess = (equity.pct_change() - reserve.pct_change().reindex(equity.index)).dropna()
        if excess.std(ddof=1) > 1e-12:
            over_reserve = f"{excess.mean() / excess.std(ddof=1) * np.sqrt(252):.2f}"
    return {
        "Variant": label,
        "CAGR": f"{cagr:.2%}",
        "Vol": f"{summary.annualised_volatility:.2%}",
        "Sharpe": f"{summary.sharpe:.2f}",
        "Sortino": f"{summary.sortino:.2f}",
        "Max DD": f"{summary.max_drawdown:.2%}",
        "R2": f"{summary.stability_r2:.3f}",
        "Sharpe vs reserve": over_reserve,
        "30d gain": f"{(window_return > 0).mean():.0%}",
        "30d median Sharpe": f"{window_sharpe.median():.2f}",
        "30d DD p95": f"{window_dd.quantile(0.95):.2%}",
        "30d DD worst": f"{window_dd.max():.2%}",
        "Notes": extra,
    }


def variants(config: DefensiveCarryConfig, ablations: bool) -> Dict[str, DefensiveCarryConfig]:
    table = {"Defensive Carry (as configured)": config}
    if ablations:
        table.update(
            {
                "2% vol target, 25% cap": dataclasses.replace(config, target_vol=0.02, max_sleeve=0.25),
                "no ex-dividend step-aside": dataclasses.replace(config, skip_ex_dividend=False),
                "no drawdown governor": dataclasses.replace(config, dd_soft=0.5, dd_hard=0.6),
                "no trend filter (hold all sectors)": dataclasses.replace(config, use_trend_filter=False),
                "sleeve alone (cash reserve)": dataclasses.replace(config, reserve_symbol=None),
            }
        )
    return table


def run_period(
    title: str,
    config: DefensiveCarryConfig,
    closes: pd.DataFrame,
    ex_dates: Dict[str, List[date]],
    start: date,
    ablations: bool,
) -> List[Dict[str, str]]:
    reserve = config.reserve_symbol
    first = int(closes.index.searchsorted(pd.Timestamp(start)))
    segment = closes.iloc[first - 1:]
    reserve_curve = segment[reserve] / segment[reserve].iloc[0]
    rows = []
    for label, variant in variants(config, ablations).items():
        result = run_backtest(DefensiveCarryStrategy(variant), closes, ex_dates=ex_dates, start=start)
        notes = f"sleeve avg {result.sleeve_fraction.mean():.1%}, turnover {result.annual_turnover:.1f}x/yr"
        rows.append(describe(label, result.equity, reserve_curve, notes))
    rows.append(describe("reserve alone", reserve_curve))
    rows.append(describe(f"{BENCHMARK}, price only", segment[BENCHMARK] / segment[BENCHMARK].iloc[0], reserve_curve))
    print(f"\n### {title}\n")
    print(to_markdown(rows))
    return rows


def to_markdown(rows: Sequence[Dict[str, str]]) -> str:
    headers = list(rows[0])
    lines = ["| " + " | ".join(headers) + " |", "|" + "---|" * len(headers)]
    lines += ["| " + " | ".join(str(row[h]) for h in headers) + " |" for row in rows]
    return "\n".join(lines)


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--config", default=None)
    parser.add_argument("--end", default="2026-11-25", help="last session to include (YYYY-MM-DD)")
    parser.add_argument("--ablations", action="store_true")
    args = parser.parse_args(argv)

    config = load_config(args.config)
    set_global_seeds(config.seed)
    if not config.reserve_symbol:
        raise SystemExit("research needs a reserve symbol in the configuration")
    end = date.fromisoformat(args.end)
    data = load_research_data(config, date(2016, 1, 1), end)
    closes: pd.DataFrame = data["closes"]  # type: ignore[assignment]
    ex_dates: Dict[str, List[date]] = data["ex_dates"]  # type: ignore[assignment]

    print(
        f"Config {config.fingerprint()[:12]}, {len(closes)} sessions "
        f"{closes.index[0].date()} to {closes.index[-1].date()}"
    )
    reserve = config.reserve_symbol
    run_period(f"2023-01-03 to {end} (real {reserve})", config, closes, ex_dates, date(2023, 1, 3), args.ablations)
    extended = with_proxy_reserve(closes, reserve, data["proxy_dividends"])  # type: ignore[arg-type]
    early = extended.loc[: pd.Timestamp("2022-12-30")]
    title = f"2017-01-03 to 2022-12-30 ({PROXY_SYMBOL} total return as the reserve)"
    run_period(title, config, early, ex_dates, date(2017, 1, 3), args.ablations)
    return 0


if __name__ == "__main__":
    sys.exit(main())
