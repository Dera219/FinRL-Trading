"""Reproduce the two Defensive Carry backtest tables and chart under docs/backtest.

    python -m src.strategies.defensive_carry.research                 # headline table
    python -m src.strategies.defensive_carry.research --ablations     # plus the ablations
    python -m src.strategies.defensive_carry.research --ablations --output-dir docs/backtest

It downloads consolidated daily bars from Alpaca (free accounts can read them
with a 15 minute delay), split-adjusts them, and replays the packaged
configuration through ``backtest.run_backtest``: the same code path the live
runner uses. With ``--output-dir`` it also writes the tables, every variant's
daily equity and a chart, which is how the files under ``docs/backtest`` were
made, so the figures can be checked without an Alpaca account. The rule
comparison, the ML and DRL benchmark, and the trade-data study quoted in
``docs/DEFENSIVE_CARRY.md`` have their own reproducible scripts under ``research/``.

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
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

import numpy as np
import pandas as pd

from .backtest import run_backtest
from .config import DefensiveCarryConfig, load_config, set_global_seeds
from .market_data import AlpacaDataClient, Split, assert_no_price_cliffs, back_adjust_splits
from .metrics import daily_returns, sharpe_ratio, summarise
from .strategy import DefensiveCarryStrategy

PROXY_SYMBOL = "BIL"
BENCHMARK = "SPY"
WINDOW = 30  # sessions, the length of the competition
HEADLINE = "Defensive Carry (as configured)"
RESERVE_ALONE = "reserve alone"
REAL_PERIOD_START = date(2023, 1, 3)
PROXY_PERIOD_START = date(2017, 1, 3)
PROXY_PERIOD_END = "2022-12-30"


@dataclasses.dataclass(frozen=True)
class ResearchData:
    closes: pd.DataFrame                 # split-adjusted closes: universe, proxy and benchmark
    ex_dates: Dict[str, List[date]]      # cash-dividend ex-dates per symbol
    proxy_dividends: pd.Series           # the proxy's cash dividends per share, by ex-date


@dataclasses.dataclass(frozen=True)
class PeriodResult:
    title: str
    slug: str
    rows: List[Dict[str, str]]
    curves: pd.DataFrame                 # one column of daily equity per variant, starting at 1.0


def proxy_dividend_series(
    dividends: Sequence[Tuple[str, date, float]], splits: Sequence[Split]
) -> pd.Series:
    """The proxy's dividends per share by ex-date, on the current share basis."""
    series: Dict[pd.Timestamp, float] = {}
    for _symbol, ex_date, rate in dividends:
        for split in splits:  # a dividend paid before a split was paid on the old share count
            if ex_date < split.ex_date:
                rate *= split.price_factor
        series[pd.Timestamp(ex_date)] = rate
    return pd.Series(series, dtype="float64")


def load_research_data(config: DefensiveCarryConfig, start: date, end: date) -> ResearchData:
    """Split-adjusted closes, ex-dividend dates and the reserve proxy's dividends, from Alpaca."""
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
    proxy_dividends = proxy_dividend_series(
        client.fetch_cash_dividends([PROXY_SYMBOL], start, end),
        client.fetch_splits([PROXY_SYMBOL], start, end),
    )
    return ResearchData(closes=closes, ex_dates=ex_dates, proxy_dividends=proxy_dividends)


def with_proxy_reserve(closes: pd.DataFrame, reserve: str, proxy_dividends: pd.Series) -> pd.DataFrame:
    """Extend the reserve's history backwards with the proxy's total return.

    Up to and including the reserve's first real close the series follows the
    proxy (price change plus any dividend that went ex that day); after it, the
    reserve's own price. The result is an index level starting at 100.
    """
    proxy = closes[PROXY_SYMBOL]
    total_return = (proxy + proxy_dividends.reindex(proxy.index).fillna(0.0)) / proxy.shift(1) - 1.0
    reserve_return = closes[reserve].pct_change()
    first_real = closes[reserve].first_valid_index()
    before = closes.index <= first_real if first_real is not None else np.ones(len(closes), dtype=bool)
    reserve_return[before] = total_return[before]
    extended = closes.copy()
    extended[reserve] = 100.0 * (1.0 + reserve_return.fillna(0.0)).cumprod()
    return extended


def _ratio(value: Optional[float], digits: int = 2) -> str:
    """A ratio for the table; ``n/a`` when it is undefined (for example, no volatility at all)."""
    return "n/a" if value is None else f"{value:.{digits}f}"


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
        "Sharpe": _ratio(summary.sharpe),
        "Sortino": _ratio(summary.sortino),
        "Max DD": f"{summary.max_drawdown:.2%}",
        "R2": _ratio(summary.stability_r2, 3),
        "Sharpe vs reserve": over_reserve,
        "30d gain": f"{(window_return > 0).mean():.0%}",
        "30d median Sharpe": _ratio(None if window_sharpe.dropna().empty else float(window_sharpe.median())),
        "30d DD p95": f"{window_dd.quantile(0.95):.2%}",
        "30d DD worst": f"{window_dd.max():.2%}",
        "Notes": extra,
    }


def variants(config: DefensiveCarryConfig, ablations: bool) -> Dict[str, DefensiveCarryConfig]:
    """The configured strategy and, optionally, variants that each remove or change one thing.

    The first four ablation rows are the earlier risk-target settings this entry
    has used or considered, riskiest first, so the effect of each lowering of the
    risk target can be seen.
    """
    table = {HEADLINE: config}
    if ablations:
        table.update(
            {
                "2% vol target, 25% cap, 0.25% band (the first setting)": dataclasses.replace(
                    config, target_vol=0.02, max_sleeve=0.25, rebalance_band=0.0025
                ),
                "1% vol target, 0.25% band (traded on 2026-11-30)": dataclasses.replace(
                    config, target_vol=0.01, rebalance_band=0.0025
                ),
                "1% vol target only (band unchanged)": dataclasses.replace(config, target_vol=0.01),
                "0.5% vol target, 0.125% band (traded 2026-12-01 to 12-11)": dataclasses.replace(
                    config, target_vol=0.005, rebalance_band=0.00125
                ),
                "no ex-dividend step-aside": dataclasses.replace(config, skip_ex_dividend=False),
                "no drawdown governor": dataclasses.replace(config, dd_soft=0.5, dd_hard=0.6),
                "no trend filter (hold all sectors)": dataclasses.replace(config, use_trend_filter=False),
                "sleeve alone (cash reserve)": dataclasses.replace(config, reserve_symbol=None),
            }
        )
    return table


def run_period(
    title: str,
    slug: str,
    config: DefensiveCarryConfig,
    closes: pd.DataFrame,
    ex_dates: Dict[str, List[date]],
    start: date,
    ablations: bool,
) -> PeriodResult:
    """Backtest every variant from ``start`` and tabulate it against the reserve and the benchmark."""
    reserve = config.reserve_symbol
    first = int(closes.index.searchsorted(pd.Timestamp(start)))
    segment = closes.iloc[first - 1:]
    reserve_curve = segment[reserve] / segment[reserve].iloc[0]
    benchmark_curve = segment[BENCHMARK] / segment[BENCHMARK].iloc[0]
    rows: List[Dict[str, str]] = []
    curves: Dict[str, pd.Series] = {}
    for label, variant in variants(config, ablations).items():
        result = run_backtest(DefensiveCarryStrategy(variant), closes, ex_dates=ex_dates, start=start)
        notes = f"sleeve avg {result.sleeve_fraction.mean():.1%}, turnover {result.annual_turnover:.1f}x/yr"
        rows.append(describe(label, result.equity, reserve_curve, notes))
        curves[label] = result.equity
    benchmark_label = f"{BENCHMARK}, price only"
    rows.append(describe(RESERVE_ALONE, reserve_curve))
    rows.append(describe(benchmark_label, benchmark_curve, reserve_curve))
    curves[RESERVE_ALONE] = reserve_curve
    curves[benchmark_label] = benchmark_curve
    frame = pd.DataFrame(curves)
    frame.index.name = "date"
    return PeriodResult(title=title, slug=slug, rows=rows, curves=frame)


def to_markdown(rows: Sequence[Dict[str, str]]) -> str:
    headers = list(rows[0])
    lines = ["| " + " | ".join(headers) + " |", "|" + "---|" * len(headers)]
    lines += ["| " + " | ".join(str(row[h]) for h in headers) + " |" for row in rows]
    return "\n".join(lines)


def render_report(header: str, periods: Sequence[PeriodResult]) -> str:
    parts = [header]
    for period in periods:
        parts.append(f"\n### {period.title}\n\n{to_markdown(period.rows)}")
    return "\n".join(parts) + "\n"


def plot_periods(path: Path, periods: Sequence[PeriodResult]) -> None:
    """The configured strategy against its own reserve, one panel per period."""
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    figure, axes = plt.subplots(len(periods), 1, figsize=(9, 3.6 * len(periods)), squeeze=False)
    for axis, period in zip(axes[:, 0], periods):
        growth = (period.curves - 1.0) * 100.0
        axis.plot(growth.index, growth[HEADLINE], color="#1f4e79", linewidth=1.6, label=HEADLINE)
        axis.plot(growth.index, growth[RESERVE_ALONE], color="#8a8a8a", linewidth=1.2, label=RESERVE_ALONE)
        axis.set_title(period.title, fontsize=10)
        axis.set_ylabel("Growth since start (%)")
        axis.grid(alpha=0.3)
        axis.legend(loc="upper left", frameon=False)
    figure.tight_layout()
    path.parent.mkdir(parents=True, exist_ok=True)
    figure.savefig(path, dpi=130)
    plt.close(figure)


def write_evidence(output_dir: Path, report: str, periods: Sequence[PeriodResult]) -> List[Path]:
    """Write the tables, each period's daily equity per variant, and the chart."""
    output_dir.mkdir(parents=True, exist_ok=True)
    written = [output_dir / "tables.md"]
    written[0].write_text(report, encoding="utf-8")
    for period in periods:
        path = output_dir / f"equity_{period.slug}.csv"
        period.curves.round(6).to_csv(path, date_format="%Y-%m-%d", lineterminator="\n")
        written.append(path)
    chart = output_dir / "equity_curves.png"
    plot_periods(chart, periods)
    written.append(chart)
    return written


def run_research(
    config: DefensiveCarryConfig, data: ResearchData, end: date, ablations: bool
) -> Tuple[str, List[PeriodResult]]:
    """Both periods for ``config`` on ``data``: the report text and the per-period results."""
    reserve = config.reserve_symbol
    if not reserve:
        raise ValueError("research needs a reserve symbol in the configuration")
    closes = data.closes
    header = (
        f"Config {config.fingerprint()[:12]}, {len(closes)} sessions "
        f"{closes.index[0].date()} to {closes.index[-1].date()}"
    )
    periods = [
        run_period(
            f"{REAL_PERIOD_START} to {end} (real {reserve})", "real_reserve",
            config, closes, data.ex_dates, REAL_PERIOD_START, ablations,
        )
    ]
    early = with_proxy_reserve(closes, reserve, data.proxy_dividends).loc[: pd.Timestamp(PROXY_PERIOD_END)]
    periods.append(
        run_period(
            f"{PROXY_PERIOD_START} to {PROXY_PERIOD_END} ({PROXY_SYMBOL} total return as the reserve)",
            "proxy_reserve", config, early, data.ex_dates, PROXY_PERIOD_START, ablations,
        )
    )
    return render_report(header, periods), periods


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").split("\n\n")[0])
    parser.add_argument("--config", default=None)
    parser.add_argument("--end", default="2026-11-25", help="last session to include (YYYY-MM-DD)")
    parser.add_argument("--ablations", action="store_true")
    parser.add_argument("--output-dir", default=None, help="also write tables, equity CSVs and a chart here")
    args = parser.parse_args(argv)

    config = load_config(args.config)
    set_global_seeds(config.seed)
    if not config.reserve_symbol:
        raise SystemExit("research needs a reserve symbol in the configuration")
    end = date.fromisoformat(args.end)
    data = load_research_data(config, date(2016, 1, 1), end)
    report, periods = run_research(config, data, end, args.ablations)
    print(report)
    if args.output_dir:
        for path in write_evidence(Path(args.output_dir), report, periods):
            print(f"wrote {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
