"""Defensive Carry against the strategies FinRL-Trading ships, on one window.

    # once, on top of requirements-lock.txt (the framework's TSMOM signal needs a market calendar)
    pip install -r research/comparison/requirements.txt

    # from the repository root, offline, from the committed cache in ./data
    python research/comparison/compare.py

    # the same rows at a wider trading cost (writes ./out_cost10/, leaves results.md alone)
    python research/comparison/compare.py --cost-bps 10

    # download the market data again (needs APCA_API_KEY_ID and APCA_API_SECRET_KEY
    # in the environment; market-data endpoints only)
    python research/comparison/compare.py --refresh

Read-only with respect to the FinRL-Trading checkout: it is imported, never
written (bytecode caching is switched off, and the framework runner is called
with the working directory set to ./out/ar_run so its relative output paths land
here). Only market-data endpoints are called. Nothing under src/trading is
imported.

Outputs: ./out/equity.csv (daily equity per strategy), ./out/metrics.json,
./out/ar_run/ (the framework runner's own log and files), ./results.md.
"""

# ruff: noqa: E402  (the import path is set before the framework is imported)
from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import argparse
import contextlib
import dataclasses
import io
import json
import os
import re
import shutil
import time
import traceback
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

import numpy as np
import pandas as pd
import requests

HERE = Path(__file__).resolve().parent
REPO = Path(os.environ.get("FINRL_REPO", HERE.parents[1])).resolve()
DATA = HERE / "data"
OUT = HERE / "out"
AR_DAILY = DATA / "ar_daily"
TBILL_DIR = DATA / "tbill"
sys.path.insert(0, str(REPO))  # `src.strategies...` (our strategy, the rotation runner)
sys.path.insert(1, str(REPO / "src"))  # `strategies...` (how tsmomsignal.py imports its siblings)

from src.strategies.defensive_carry import metrics as dc_metrics  # noqa: E402
from src.strategies.defensive_carry.backtest import run_backtest  # noqa: E402
from src.strategies.defensive_carry.config import load_config  # noqa: E402
from src.strategies.defensive_carry.market_data import (  # noqa: E402
    AlpacaDataClient,
    assert_no_price_cliffs,
)
from src.strategies.defensive_carry.strategy import DefensiveCarryStrategy  # noqa: E402

WINDOW_START = date(2023, 1, 3)  # first session of the window
WINDOW_END = date(2026, 11, 27)  # last session of the window
DOC_END = date(2026, 11, 25)  # the --end used for docs/DEFENSIVE_CARRY.md
FETCH_START = date(2016, 1, 1)  # what research.py requests
AR_DATA_START = date(2017, 1, 1)  # dates.start_date in AdaptiveRotationConf_v1.2.2.yaml
FETCH_END = date(2026, 12, 4)
COST_BPS = 2.0  # run_backtest's default, the figure in the design document
WINDOW = 30  # sessions in the contest
AR_CONFIG = REPO / "src" / "strategies" / "AdaptiveRotationConf_v1.2.2.yaml"
AR_BACKTEST_START = "2022-12-30"  # a Friday: the decision executed on the first window session
SECTORS = ["XLB", "XLC", "XLE", "XLF", "XLI", "XLK", "XLP", "XLRE", "XLU", "XLV", "XLY"]


def study_config():
    """The settings this comparison was run on (fingerprint 71b014db16d8, live 2026-12-01 to 12-11).

    The live configuration has changed since; pinning the study's settings keeps
    its published results reproducible.
    """
    config = dataclasses.replace(
        load_config(None), target_vol=0.005, rebalance_band=0.00125, start_date="2026-12-01", version="1.0.0"
    )
    if not config.fingerprint().startswith("71b014db16d8"):
        raise SystemExit("the comparison's pinned settings no longer match fingerprint 71b014db16d8")
    return config

OURS = "Defensive Carry (ours)"


# --------------------------------------------------------------------------- #
# Data
# --------------------------------------------------------------------------- #
def _alpaca_client() -> AlpacaDataClient:
    key = os.environ.get("APCA_API_KEY_ID") or os.environ.get("APCA_API_KEY")
    secret = os.environ.get("APCA_API_SECRET_KEY") or os.environ.get("APCA_API_SECRET")
    if not key or not secret:
        raise SystemExit("No cache and no Alpaca market-data keys in the environment; see the module docstring.")
    return AlpacaDataClient(key, secret, feed="sip")


def download_defensive_carry_data() -> None:
    """Exactly what research.py loads for the design document, through FETCH_END."""
    from src.strategies.defensive_carry.research import load_research_data

    data = load_research_data(study_config(), FETCH_START, FETCH_END)
    data.closes.to_csv(DATA / "dc_closes.csv", date_format="%Y-%m-%d")
    ex = {s: [d.isoformat() for d in ds] for s, ds in data.ex_dates.items()}
    (DATA / "dc_ex_dates.json").write_text(json.dumps(ex, indent=1, sort_keys=True))


def download_rotation_bars(symbols: Sequence[str]) -> None:
    """Split-adjusted, not dividend-adjusted daily OHLCV, one `{SYM}_daily.csv` per symbol.

    The framework's own downloader (deploy.sh) uses yfinance with auto_adjust=False,
    whose `close` is likewise split-adjusted and not dividend-adjusted.
    """
    client = _alpaca_client()
    rows: Dict[str, list] = {s: [] for s in symbols}
    params = {
        "symbols": ",".join(symbols),
        "timeframe": "1Day",
        "start": AR_DATA_START.isoformat(),
        "end": FETCH_END.isoformat(),
        "adjustment": "raw",
        "feed": "sip",
        "limit": 10000,
    }
    while True:
        payload = client._get("/v2/stocks/bars", params)
        for symbol, bars in (payload.get("bars") or {}).items():
            for bar in bars or []:
                rows[symbol].append((str(bar["t"])[:10], bar["o"], bar["h"], bar["l"], bar["c"], bar["v"]))
        token = payload.get("next_page_token")
        if not token:
            break
        params["page_token"] = token
    splits = client.fetch_splits(list(symbols), AR_DATA_START, FETCH_END)
    for symbol in symbols:
        frame = pd.DataFrame(rows[symbol], columns=["date", "open", "high", "low", "close", "volume"])
        if frame.empty:
            raise SystemExit(f"no bars returned for {symbol}")
        frame = frame.astype(dict.fromkeys(["open", "high", "low", "close", "volume"], "float64"))
        stamps = pd.to_datetime(frame["date"])
        for split in splits:
            if split.symbol != symbol:
                continue
            before = (stamps < pd.Timestamp(split.ex_date)).to_numpy()
            for column in ["open", "high", "low", "close"]:
                frame.loc[before, column] = frame.loc[before, column] * split.price_factor
            frame.loc[before, "volume"] = frame.loc[before, "volume"] / split.price_factor
        frame.sort_values("date").to_csv(AR_DAILY / f"{symbol}_daily.csv", index=False)


def download_index(symbol: str) -> None:
    """^GSPC / ^VIX daily bars from Yahoo's chart endpoint (Alpaca has no index data)."""
    response = requests.get(
        f"https://query1.finance.yahoo.com/v8/finance/chart/{requests.utils.quote(symbol)}",
        params={
            "period1": int(datetime(2016, 12, 30, tzinfo=UTC).timestamp()),
            "period2": int(datetime(FETCH_END.year, FETCH_END.month, FETCH_END.day, 23, tzinfo=UTC).timestamp()),
            "interval": "1d",
        },
        headers={"User-Agent": "Mozilla/5.0"},
        timeout=30,
    )
    response.raise_for_status()
    result = response.json()["chart"]["result"][0]
    zone = result["meta"]["exchangeTimezoneName"]
    quote = result["indicators"]["quote"][0]
    stamps = pd.to_datetime(result["timestamp"], unit="s", utc=True).tz_convert(zone)
    frame = pd.DataFrame(
        {
            "date": stamps.strftime("%Y-%m-%d"),
            "open": quote["open"],
            "high": quote["high"],
            "low": quote["low"],
            "close": quote["close"],
            "volume": quote["volume"],
        }
    ).dropna(subset=["close"])
    frame["volume"] = frame["volume"].fillna(0)
    frame = frame[(frame["date"] >= AR_DATA_START.isoformat()) & (frame["date"] <= FETCH_END.isoformat())]
    frame.drop_duplicates("date").sort_values("date").to_csv(AR_DAILY / f"{symbol}_daily.csv", index=False)


def rotation_symbols() -> List[str]:
    import yaml

    config = yaml.safe_load(AR_CONFIG.read_text())
    symbols = set()
    for group in config["asset_groups"].values():
        symbols.update(group["symbols"])
    symbols.update(config["portfolio"]["fallback"]["symbols"])
    symbols.add(config["benchmark"]["excess_return_benchmark"])
    symbols.update(["SPY", "QQQ"])
    return sorted(symbols)


def ensure_data(refresh: bool) -> Dict[str, str]:
    for folder in (DATA, AR_DAILY, TBILL_DIR, OUT):
        folder.mkdir(parents=True, exist_ok=True)
    meta_path = DATA / "meta.json"
    if refresh or not meta_path.exists():
        download_defensive_carry_data()
        download_rotation_bars(rotation_symbols())
        for index in ("^GSPC", "^VIX"):
            download_index(index)
        # The Treasury's daily bill-rate files (data/tbill/tb<year>.csv) are not downloaded here:
        # they come from home.treasury.gov, "Daily Treasury Bill Rates", one CSV per year.
        meta_path.write_text(json.dumps({"downloaded_utc": datetime.now(UTC).isoformat(timespec="seconds")}))
    return json.loads(meta_path.read_text())


def load_dc_data() -> Tuple[pd.DataFrame, Dict[str, List[date]]]:
    closes = pd.read_csv(DATA / "dc_closes.csv", index_col=0, parse_dates=True)
    closes.index.name = "date"
    ex = json.loads((DATA / "dc_ex_dates.json").read_text())
    return closes, {s: [date.fromisoformat(d) for d in ds] for s, ds in ex.items()}


def load_rotation_closes() -> pd.DataFrame:
    series = {}
    for path in sorted(AR_DAILY.glob("*_daily.csv")):
        symbol = path.name[: -len("_daily.csv")]
        if symbol.startswith("^"):
            continue
        frame = pd.read_csv(path, parse_dates=["date"])
        series[symbol] = frame.set_index("date")["close"]
    return pd.DataFrame(series).sort_index()


def load_tbill_13w() -> pd.Series:
    """13-week coupon-equivalent yield, percent, by publication date."""
    parts = []
    for path in sorted(TBILL_DIR.glob("tb*.csv")):
        frame = pd.read_csv(path)
        parts.append(
            pd.Series(
                pd.to_numeric(frame["13 WEEKS COUPON EQUIVALENT"], errors="coerce").to_numpy(),
                index=pd.to_datetime(frame["Date"], format="%m/%d/%Y"),
            )
        )
    if not parts:
        raise SystemExit(f"no Treasury bill files in {TBILL_DIR}")
    return pd.concat(parts).sort_index().dropna()


# --------------------------------------------------------------------------- #
# One simulator for every alternative, with the timing and cost of our backtest
# --------------------------------------------------------------------------- #
Instruction = Tuple[str, object]  # ("target", {symbol: weight}) or ("zero", [symbols])


def simulate(closes: pd.DataFrame, instructions: Dict[pd.Timestamp, List[Instruction]]) -> Tuple[pd.Series, float]:
    """Daily equity for a list of dated instructions. Returns (equity, annual turnover).

    Same conventions as defensive_carry.backtest.run_backtest: an instruction that
    uses information up to date d is carried out at the close of the first session
    after d, earns close-to-close returns from the session after that, and pays
    COST_BPS on the notional traded. Weights drift between instructions. Whatever
    is not allocated is cash and earns nothing (idle cash earns nothing on an
    Alpaca paper account). Equity is 1.0 at the close of the session before
    WINDOW_START.
    """
    sessions = closes.index
    first = int(sessions.searchsorted(pd.Timestamp(WINDOW_START)))
    last = int(sessions.searchsorted(pd.Timestamp(WINDOW_END)))
    if sessions[first] != pd.Timestamp(WINDOW_START) or sessions[last] != pd.Timestamp(WINDOW_END):
        raise ValueError("window bounds are not sessions in the price data")
    by_session: Dict[pd.Timestamp, List[Instruction]] = {}
    for info_date in sorted(instructions):
        position = int(sessions.searchsorted(pd.Timestamp(info_date), side="right"))
        if position < first or position > last:
            continue
        by_session.setdefault(sessions[position], []).extend(instructions[info_date])

    symbols = sorted({s for items in by_session.values() for kind, body in items for s in body})
    missing = [s for s in symbols if s not in closes.columns]
    if missing:
        raise ValueError(f"no prices for {missing}")
    returns = closes[symbols].pct_change()
    held = pd.Series(0.0, index=symbols)
    equity_value = 1.0
    points = {sessions[first - 1]: 1.0}
    traded_total = 0.0
    for i in range(first, last + 1):
        session = sessions[i]
        day = returns.iloc[i]
        if (held[day.isna()] > 0).any():
            raise ValueError(f"holding a symbol with no price on {session.date()}")
        day = day.fillna(0.0)
        growth = 1.0 + float((held * day).sum())
        equity_value *= growth
        held = held * (1.0 + day) / growth
        if session in by_session:
            new_held = held.copy()
            for kind, body in by_session[session]:
                if kind == "target":
                    new_held = pd.Series(body, dtype="float64").reindex(symbols).fillna(0.0)
                elif kind == "zero":
                    new_held[list(body)] = 0.0
                else:
                    raise ValueError(kind)
            if new_held.sum() > 1.0 + 1e-9 or (new_held < 0).any():
                raise ValueError(f"weights out of range on {session.date()}")
            traded = float((new_held - held).abs().sum())
            equity_value *= 1.0 - traded * COST_BPS / 1e4
            traded_total += traded
            held = new_held
        points[session] = equity_value
    equity = pd.Series(points, name="equity")
    return equity, traded_total / ((len(equity) - 1) / 252.0)


def month_end_info_dates(sessions: pd.DatetimeIndex) -> List[pd.Timestamp]:
    """The session before the window, then the last session of every month in it."""
    first = int(sessions.searchsorted(pd.Timestamp(WINDOW_START)))
    inside = sessions[(sessions >= pd.Timestamp(WINDOW_START)) & (sessions <= pd.Timestamp(WINDOW_END))]
    month_ends = list(pd.Series(inside, index=inside).groupby([inside.year, inside.month]).max())
    return [sessions[first - 1]] + month_ends


# --------------------------------------------------------------------------- #
# Strategies
# --------------------------------------------------------------------------- #
def run_defensive_carry(closes: pd.DataFrame, ex_dates, end: date):
    """Our strategy through the existing backtest. Equity ends on `end`."""
    position = int(closes.index.searchsorted(pd.Timestamp(end)))
    segment = closes.iloc[: position + 2]  # run_backtest needs one session after the last one it values
    result = run_backtest(
        DefensiveCarryStrategy(study_config()), segment, ex_dates=ex_dates, cost_bps=COST_BPS, start=WINDOW_START
    )
    return result.equity.loc[: pd.Timestamp(end)], result


def run_adaptive_rotation(rerun: bool) -> Dict[str, object]:
    """The framework's own run_backtest, unmodified config, from the cached CSVs.

    The runner takes several minutes (it recomputes rolling statistics over the whole
    history on every session), so what it produced is kept in ./out/ar_run/rotation_result.json
    and reused unless --rerun-rotation or --refresh is given.
    """
    run_dir = OUT / "ar_run"
    run_dir.mkdir(parents=True, exist_ok=True)
    log_path = run_dir / "runner_stdout.log"
    cache_path = run_dir / "rotation_result.json"
    if cache_path.exists() and not rerun:
        saved = json.loads(cache_path.read_text())
        saved["weekly"] = {pd.Timestamp(d): w for d, w in saved["weekly"].items()}
        saved["stops"] = [(pd.Timestamp(d), names) for d, names in saved["stops"]]
        saved["fast"] = [pd.Timestamp(d) for d in saved["fast"]]
        return saved
    previous = Path.cwd()
    started = time.time()
    error = None
    results = None
    with log_path.open("w", buffering=1) as handle:
        try:
            os.chdir(run_dir)
            with contextlib.redirect_stdout(handle), contextlib.redirect_stderr(handle):
                from src.strategies import run_adaptive_rotation_strategy as runner

                results = runner.run_backtest(
                    config_path=str(AR_CONFIG),
                    start_date=AR_BACKTEST_START,
                    end_date=WINDOW_END.isoformat(),
                    data_dir=str(AR_DAILY),
                    freq="W-FRI",
                    daily_fast_track=True,
                )
        except BaseException as exc:  # reported, never hidden
            error = f"{type(exc).__name__}: {exc}\n{traceback.format_exc()}"
        finally:
            os.chdir(previous)
    log = log_path.read_text()
    stops = [
        (m.group(1), [s.strip() for s in m.group(2).split(",")])
        for m in re.finditer(r"\[STOP-LOSS TRIGGERED\] (\d{4}-\d{2}-\d{2}): (.+)", log)
    ]
    fast = re.findall(r"\[FAST TRACK TRIGGERED\] (\d{4}-\d{2}-\d{2})", log)
    failed = re.findall(r"Warning: (\d{4}-\d{2}-\d{2}) failed - (.+)", log)
    weekly = {}
    regimes: Dict[str, int] = {}
    for row in results or []:
        weekly[pd.Timestamp(row["date"]).strftime("%Y-%m-%d")] = {
            s: float(w) for s, w in row["weights"].weights.items() if w > 0
        }
        regimes[str(row["regime"])] = regimes.get(str(row["regime"]), 0) + 1
    saved = {
        "error": error,
        "weekly": weekly,
        "stops": stops,
        "fast": fast,
        "failed": failed,
        "regimes": regimes,
        "seconds": time.time() - started,
        "log": "out/ar_run/runner_stdout.log",
    }
    if error is None:
        cache_path.write_text(json.dumps(saved, indent=1))
    return run_adaptive_rotation(rerun=False) if error is None else {**saved, "weekly": {}, "stops": [], "fast": []}


def tsmom_signals(closes: pd.DataFrame) -> Dict[str, object]:
    """Monthly +1/0/-1 signals from the framework's TSMOMSignalEngine.generate_signal_one_ticker."""
    from strategies.tsmomsignal import TSMOMSignalEngine

    class _Quiet:  # the engine only calls logger.log_error at construction
        def __getattr__(self, _name):
            return lambda *args, **kwargs: None

    engine = TSMOMSignalEngine(logger=_Quiet())  # shipped defaults: 12 months, 10% neutral band
    frames = {s: pd.DataFrame({"date": closes.index, "close": closes[s].to_numpy()}).dropna() for s in SECTORS}
    native_error = None
    try:
        engine.generate_signal_one_ticker(frames[SECTORS[0]])
    except Exception as exc:
        native_error = f"{type(exc).__name__}: {exc}"
    original = pd.DataFrame.resample

    def patched(self, rule, *args, **kwargs):
        return original(self, "ME" if rule == "M" else rule, *args, **kwargs)

    signals = {}
    try:
        if native_error is not None:
            pd.DataFrame.resample = patched
        for symbol in SECTORS:
            signals[symbol] = engine.generate_signal_one_ticker(frames[symbol])
    finally:
        pd.DataFrame.resample = original
    return {"signals": pd.DataFrame(signals), "native_error": native_error, "pandas": pd.__version__}


def tsmom_instructions(signals: pd.DataFrame, sessions: pd.DatetimeIndex) -> Dict[pd.Timestamp, List[Instruction]]:
    """Long, equal 1/11 each, the sectors whose signal is +1; the rest in cash.

    As in BaseSignalEngine._expand_signal_to_daily, the signal labelled with a
    month-end date is in force from that date until the next label. The book is
    reset to target whenever the label in force changes.
    """
    first = int(sessions.searchsorted(pd.Timestamp(WINDOW_START)))
    labels = signals.index
    out: Dict[pd.Timestamp, List[Instruction]] = {}
    previous_label = None
    for i in range(first - 1, len(sessions)):
        info = sessions[i]
        position = int(labels.searchsorted(info, side="right")) - 1
        if position < 0:
            continue
        label = labels[position]
        if label != previous_label:
            row = signals.iloc[position]
            out[info] = [("target", {s: 1.0 / len(SECTORS) for s in SECTORS if row[s] == 1})]
            previous_label = label
    return out


def probe_ml_strategies() -> Dict[str, str]:
    """Try to import the ML/RL modules in the repository's environment; report what happens."""
    outcome = {}
    for module in ("ml_strategy", "ml_bucket_selection", "rl_model", "fundamental_portfolio_drl"):
        try:
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                __import__(f"strategies.{module}")
            outcome[module] = "imports"
        except BaseException as exc:
            outcome[module] = f"{type(exc).__name__}: {exc}"
    return outcome


# --------------------------------------------------------------------------- #
# Metrics
# --------------------------------------------------------------------------- #
def tbill_daily(equity_index: pd.DatetimeIndex, rates: pd.Series) -> pd.Series:
    """Bill return earned over each session: the 13-week coupon-equivalent yield published
    on the previous session (carried forward over days with no publication; the first
    available value is used for the one session before the files begin), accrued over the
    calendar days since the previous session on a 365-day year."""
    published = rates.reindex(rates.index.union(equity_index)).ffill().bfill().reindex(equity_index)
    days = pd.Series(equity_index, index=equity_index).diff().dt.days
    return (published.shift(1) / 100.0 * days / 365.0).iloc[1:]


def window_table(equity: pd.Series) -> pd.DataFrame:
    """Every overlapping 30-session window: return, Sharpe at 0% and drawdown inside it."""
    returns = dc_metrics.daily_returns(equity)
    values = equity.to_numpy()
    rows = []
    for i in range(len(returns) - WINDOW + 1):
        chunk = returns.iloc[i : i + WINDOW]
        path = values[i : i + WINDOW + 1]
        sharpe = dc_metrics.sharpe_ratio(chunk)
        rows.append(
            (
                path[-1] / path[0] - 1.0,
                np.nan if sharpe is None else sharpe,
                float((1.0 - path / np.maximum.accumulate(path)).max()),
            )
        )
    return pd.DataFrame(rows, columns=["ret", "sharpe", "dd"], index=returns.index[WINDOW - 1 :])


def measure(equity: pd.Series, bill: pd.Series) -> Dict[str, float]:
    returns = dc_metrics.daily_returns(equity)
    years = len(returns) / 252.0
    excess = returns - bill.reindex(returns.index)
    windows = window_table(equity)
    return {
        "sessions": int(len(returns)),
        "cagr": float((equity.iloc[-1] / equity.iloc[0]) ** (1.0 / years) - 1.0),
        "vol": float(returns.std(ddof=1) * np.sqrt(252)),
        "sharpe0": dc_metrics.sharpe_ratio(returns),
        "sharpe_tbill": float(excess.mean() / excess.std(ddof=1) * np.sqrt(252)),
        "sortino0": dc_metrics.sortino_ratio(returns),
        "maxdd": dc_metrics.max_drawdown(equity),
        "r2": dc_metrics.stability_r2(equity),
        "w_count": int(len(windows)),
        "w_up": float((windows["ret"] > 0).mean()),
        "w_worst": float(windows["ret"].min()),
        "w_sharpe_med": float(windows["sharpe"].median()),
        "w_sharpe_p05": float(windows["sharpe"].quantile(0.05)),
        "w_sharpe_p95": float(windows["sharpe"].quantile(0.95)),
        "w_sharpe_undefined": int(windows["sharpe"].isna().sum()),
        "w_dd_med": float(windows["dd"].median()),
        "w_dd_worst": float(windows["dd"].max()),
    }


def head_to_head(ours: pd.Series, other: pd.Series) -> Dict[str, float]:
    a, b = window_table(ours), window_table(other)
    both = a["sharpe"].notna() & b["sharpe"].notna()
    return {
        "sharpe_beats": float((b["sharpe"][both] > a["sharpe"][both]).mean()),
        "sharpe_compared": int(both.sum()),
        "dd_beats": float((b["dd"] < a["dd"]).mean()),
        "dd_ties": float((b["dd"] == a["dd"]).mean()),
        "ret_beats": float((b["ret"] > a["ret"]).mean()),
    }


# --------------------------------------------------------------------------- #
# Report
# --------------------------------------------------------------------------- #
def pct(value: float, digits: int = 2) -> str:
    return f"{value * 100:.{digits}f}%"


def num(value: Optional[float], digits: int = 2) -> str:
    return "n/a" if value is None or (isinstance(value, float) and np.isnan(value)) else f"{value:.{digits}f}"


def markdown(headers: Sequence[str], rows: Sequence[Sequence[str]]) -> str:
    lines = ["| " + " | ".join(headers) + " |", "|" + "---|" * len(headers)]
    lines += ["| " + " | ".join(row) + " |" for row in rows]
    return "\n".join(lines)


def main(argv: Optional[Sequence[str]] = None) -> int:
    global COST_BPS, OUT
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--refresh", action="store_true", help="download the market data again")
    parser.add_argument("--rerun-rotation", action="store_true", help="run the framework's rotation backtest again")
    parser.add_argument(
        "--cost-bps",
        type=float,
        default=COST_BPS,
        help="trading cost in basis points of notional; any value but the default writes ./out_cost<N>/ only",
    )
    args = parser.parse_args(argv)

    sensitivity = args.cost_bps != COST_BPS
    rotation_cache = OUT / "ar_run" / "rotation_result.json"
    if sensitivity:
        COST_BPS = args.cost_bps
        OUT = HERE / f"out_cost{args.cost_bps:g}"
        (OUT / "ar_run").mkdir(parents=True, exist_ok=True)
        if rotation_cache.exists() and not args.rerun_rotation:
            for name in ("rotation_result.json", "runner_stdout.log"):
                shutil.copy2(rotation_cache.parent / name, OUT / "ar_run" / name)

    meta = ensure_data(args.refresh)
    dc_closes, ex_dates = load_dc_data()
    ar_closes = load_rotation_closes()
    rates = load_tbill_13w()
    notes: Dict[str, object] = {"downloaded_utc": meta["downloaded_utc"]}

    # One price table for the simulator. Symbols present in both downloads must agree.
    shared = [c for c in ar_closes.columns if c in dc_closes.columns]
    gap = (ar_closes[shared].reindex(dc_closes.index) / dc_closes[shared] - 1.0).abs().max().max()
    notes["max_gap_between_downloads"] = float(gap)
    if not gap < 1e-9:
        raise SystemExit(f"the two downloads disagree on shared symbols (max relative gap {gap})")
    closes = dc_closes.join(ar_closes.drop(columns=shared), how="left")
    # Unhandled-split check. The sector funds, BIL and SPY were already checked at 30% by
    # research.load_research_data. Single stocks can move more than that on a real day
    # (NVDA closed +31.5% on 2026-11-23 after -14.0% the session before, with matching
    # open/high/low), so for the rotation universe the test is: no one-day fall of 30%
    # or more (an unadjusted 3-for-2 split is -33%) and no rise of 45% or more.
    etfs = [c for c in dc_closes.columns if c != "BOXX"]
    assert_no_price_cliffs(closes.loc[pd.Timestamp(AR_DATA_START) :], etfs)
    moves = closes.loc[pd.Timestamp(AR_DATA_START) :].pct_change(fill_method=None)
    suspect = moves[(moves <= -0.30) | (moves >= 0.45)].stack().dropna()
    if len(suspect):
        raise SystemExit(f"possible unadjusted corporate action:\n{suspect}")
    largest = moves.abs().stack().dropna().sort_values(ascending=False).head(3)
    notes["largest_one_day_moves"] = [
        f"{sym} {moves.loc[day, sym]:+.1%} on {day.date()}" for (day, sym) in largest.index
    ]
    sessions = closes.index
    prior = sessions[int(sessions.searchsorted(pd.Timestamp(WINDOW_START))) - 1]

    curves: Dict[str, pd.Series] = {}
    extra: Dict[str, str] = {}

    # a. Defensive Carry, through its own backtest.
    ours, ours_result = run_defensive_carry(dc_closes, ex_dates, WINDOW_END)
    curves[OURS] = ours
    in_window = ours_result.sleeve_fraction.loc[: pd.Timestamp(WINDOW_END)]
    ours_turnover = ours_result.turnover.loc[: pd.Timestamp(WINDOW_END)].sum() / (len(in_window) / 252)
    extra[OURS] = f"sleeve avg {in_window.mean():.1%}, turnover {ours_turnover:.1f}x/yr"

    # Check against the design document: same call research.py makes with --end 2026-11-25.
    doc_closes = dc_closes.loc[: pd.Timestamp(DOC_END)]
    doc_result = run_backtest(
        DefensiveCarryStrategy(study_config()), doc_closes, ex_dates=ex_dates, start=WINDOW_START
    )
    doc_summary = dc_metrics.summarise(doc_result.equity)
    doc_returns = dc_metrics.daily_returns(doc_result.equity)
    seg = doc_closes.loc[prior:]
    notes["doc_check"] = {
        "equity_first": str(doc_result.equity.index[0].date()),
        "equity_last": str(doc_result.equity.index[-1].date()),
        "cagr": float((doc_result.equity.iloc[-1]) ** (252.0 / len(doc_returns)) - 1.0),
        "vol": doc_summary.annualised_volatility,
        "sharpe": doc_summary.sharpe,
        "sortino": doc_summary.sortino,
        "maxdd": doc_summary.max_drawdown,
        "r2": doc_summary.stability_r2,
        "boxx_raw": {
            k: v
            for k, v in dc_metrics.summarise(seg["BOXX"] / seg["BOXX"].iloc[0]).to_dict().items()
            if k in ("annualised_volatility", "sharpe", "max_drawdown")
        },
        "spy_raw": {
            k: v
            for k, v in dc_metrics.summarise(seg["SPY"] / seg["SPY"].iloc[0]).to_dict().items()
            if k in ("annualised_volatility", "sharpe", "max_drawdown")
        },
    }

    # b. Adaptive Rotation v1.2.2 through the framework's runner.
    rotation = run_adaptive_rotation(rerun=args.refresh or args.rerun_rotation)
    notes["rotation"] = {
        "error": rotation["error"],
        "seconds": round(rotation["seconds"], 1),
        "weekly_decisions": len(rotation["weekly"]),
        "stop_loss_events": len(rotation["stops"]),
        "fast_risk_off_events": len(rotation["fast"]),
        "failed_dates": rotation["failed"][:10],
        "failed_count": len(rotation["failed"]),
        "regimes": rotation["regimes"],
        "log": rotation["log"],
    }
    if rotation["error"] is None and rotation["weekly"]:
        weekly = {d: [("target", w)] for d, w in rotation["weekly"].items()}
        with_stops = {d: list(v) for d, v in weekly.items()}
        for stop_date, names in rotation["stops"]:
            with_stops.setdefault(stop_date, []).append(("zero", names))
        label_stops = "Adaptive Rotation v1.2.2 (weekly weights + daily stop-loss exits)"
        label_weekly = "Adaptive Rotation v1.2.2 (weekly weights only)"
        curves[label_stops], turn = simulate(closes, with_stops)
        extra[label_stops] = f"turnover {turn:.1f}x/yr, {len(rotation['stops'])} stop-loss days"
        curves[label_weekly], turn = simulate(closes, weekly)
        extra[label_weekly] = f"turnover {turn:.1f}x/yr"
        invested = pd.Series({d: sum(w.values()) for d, w in rotation["weekly"].items()})
        notes["rotation"]["avg_invested_weekly"] = float(invested.mean())
        notes["rotation"]["symbols_held"] = sorted({s for w in rotation["weekly"].values() for s in w})

    # c. Time-series momentum on the framework's signal class, sector SPDR universe.
    tsmom = tsmom_signals(closes)
    notes["tsmom"] = {"native_error": tsmom["native_error"], "pandas": tsmom["pandas"]}
    instructions = tsmom_instructions(tsmom["signals"], sessions)
    label = "TSMOM sectors (framework signal, long-only, rest in cash)"
    curves[label], turn = simulate(closes, instructions)
    counts = [len(body) for items in instructions.values() for _, body in items]
    extra[label] = f"turnover {turn:.1f}x/yr, avg {np.mean(counts):.1f} of 11 sectors held"

    # d. Simple references.
    rebalance_dates = month_end_info_dates(sessions)
    references = {
        "SPY buy-and-hold": {prior: [("target", {"SPY": 1.0})]},
        "Equal-weight 11 sector SPDRs (monthly rebalance)": {
            d: [("target", {s: 1.0 / len(SECTORS) for s in SECTORS})] for d in rebalance_dates
        },
        "60/40 SPY/BOXX (monthly rebalance)": {d: [("target", {"SPY": 0.6, "BOXX": 0.4})] for d in rebalance_dates},
        "BOXX alone": {prior: [("target", {"BOXX": 1.0})]},
    }
    for label, plan in references.items():
        curves[label], turn = simulate(closes, plan)
        extra[label] = f"turnover {turn:.1f}x/yr"

    # e. ML / RL strategies: can they even be imported here?
    notes["ml_probe"] = probe_ml_strategies()
    fundamentals = pd.read_csv(REPO / "data" / "fundamental_data_full.csv", usecols=["ticker", "datadate"])
    notes["fundamentals"] = {
        "tickers": int(fundamentals["ticker"].nunique()),
        "last_datadate": str(fundamentals["datadate"].max()),
    }
    notes["data_span"] = {
        "dc_first": str(dc_closes.index[0].date()),
        "dc_last": str(dc_closes.index[-1].date()),
        "ar_first": str(ar_closes.index[0].date()),
        "ar_last": str(ar_closes.index[-1].date()),
        "ar_symbols": int(ar_closes.shape[1]),
    }

    # ---- metrics ----
    frame = pd.DataFrame(curves)
    if frame.isna().any().any() or frame.index[0] != prior or frame.index[-1] != pd.Timestamp(WINDOW_END):
        raise SystemExit("equity curves are not aligned on the window")
    frame.index.name = "date"
    frame.round(8).to_csv(OUT / "equity.csv", date_format="%Y-%m-%d")
    bill = tbill_daily(frame.index, rates)
    notes["tbill"] = {
        "first_rate_date": str(rates.index[0].date()),
        "last_rate_date": str(rates.index[-1].date()),
        "bill_cagr": float((1.0 + bill).prod() ** (252.0 / len(bill)) - 1.0),
        "min_yield": float(rates.loc[prior : pd.Timestamp(WINDOW_END)].min()),
        "max_yield": float(rates.loc[prior : pd.Timestamp(WINDOW_END)].max()),
    }
    stats = {label: measure(frame[label], bill) for label in frame.columns}
    # The design document's period (closes through DOC_END), measured the same way.
    doc_bill = tbill_daily(doc_closes.loc[prior:].index, rates)
    notes["doc_check"]["ours_full"] = measure(doc_result.equity, doc_bill)
    notes["doc_check"]["boxx_full"] = measure(seg["BOXX"] / seg["BOXX"].iloc[0], doc_bill)
    notes["doc_check"]["spy_full"] = measure(seg["SPY"] / seg["SPY"].iloc[0], doc_bill)
    flat = (
        rates.reindex(rates.index.union(doc_closes.index)).ffill().bfill().reindex(doc_result.equity.index).shift(1)
        / 100.0
        / 252.0
    )
    flat_excess = (dc_metrics.daily_returns(doc_result.equity) - flat).dropna()
    notes["doc_check"]["ours_tbill_flat252"] = float(flat_excess.mean() / flat_excess.std(ddof=1) * np.sqrt(252))
    own = {}
    for name, pattern in (
        ("ann_return", r"Annualized Return\s+(-?[\d.]+)%"),
        ("ann_vol", r"Annualized Volatility\s+(-?[\d.]+)%"),
        ("sharpe", r"Sharpe Ratio\s+(-?[\d.]+)"),
        ("maxdd", r"Max Drawdown\s+(-?[\d.]+)%"),
    ):
        found = re.search(pattern, (OUT / "ar_run" / "runner_stdout.log").read_text())
        own[name] = found.group(1) if found else "not found"
    notes["rotation"]["own_report"] = own
    duel = {label: head_to_head(frame[OURS], frame[label]) for label in frame.columns if label != OURS}
    # SPY as a raw price curve from the first window session's prior close (how the design document measures it).
    raw_spy = closes["SPY"].loc[prior : pd.Timestamp(WINDOW_END)]
    notes["spy_raw_window"] = measure(raw_spy / raw_spy.iloc[0], bill)
    (OUT / "metrics.json").write_text(
        json.dumps({"stats": stats, "head_to_head": duel, "notes": notes, "extra": extra}, indent=1, default=str)
    )

    write_results(frame, stats, duel, notes, extra)
    print((HERE / "results.md").read_text())
    return 0


def write_results(frame, stats, duel, notes, extra) -> None:
    labels = list(frame.columns)
    table1 = markdown(
        [
            "Strategy",
            "CAGR",
            "Vol",
            "Sharpe 0% rf",
            "Sharpe vs 13w T-bill",
            "Sortino 0% rf",
            "Max DD",
            "R2 (log equity)",
            "Notes",
        ],
        [
            [
                label,
                pct(s["cagr"]),
                pct(s["vol"]),
                num(s["sharpe0"]),
                num(s["sharpe_tbill"]),
                num(s["sortino0"]),
                pct(s["maxdd"]),
                num(s["r2"], 3),
                extra.get(label, ""),
            ]
            for label, s in ((name, stats[name]) for name in labels)
        ],
    )
    table2 = markdown(
        [
            "Strategy",
            "30-session windows up",
            "Worst 30-session return",
            "30s Sharpe p5",
            "30s Sharpe median",
            "30s Sharpe p95",
            "Median 30s max DD",
            "Worst 30s max DD",
        ],
        [
            [
                label,
                pct(s["w_up"], 1),
                pct(s["w_worst"]),
                num(s["w_sharpe_p05"]),
                num(s["w_sharpe_med"]),
                num(s["w_sharpe_p95"]),
                pct(s["w_dd_med"]),
                pct(s["w_dd_worst"]),
            ]
            for label, s in ((name, stats[name]) for name in labels)
        ],
    )
    table3 = markdown(
        [
            "Alternative",
            "Beats ours on 30s Sharpe (0% rf)",
            "Beats ours on 30s max DD",
            "Ties on max DD",
            "Beats ours on 30s return",
        ],
        [
            [label, pct(d["sharpe_beats"], 1), pct(d["dd_beats"], 1), pct(d["dd_ties"], 1), pct(d["ret_beats"], 1)]
            for label, d in duel.items()
        ],
    )
    (OUT / "tables.md").write_text("\n\n".join([table1, table2, table3]) + "\n")
    if OUT != HERE / "out":
        return  # a cost-sensitivity run: results.md describes the default run only
    template = HERE / "results_template.md"
    if not template.exists():
        (HERE / "results.md").write_text("\n\n".join([table1, table2, table3]) + "\n")
        return
    doc = notes["doc_check"]
    rotation = notes["rotation"]
    values = {
        "TABLE1": table1,
        "TABLE2": table2,
        "TABLE3": table3,
        "DOWNLOADED": notes["downloaded_utc"],
        "FIRST": str(frame.index[0].date()),
        "LAST": str(frame.index[-1].date()),
        "SESSIONS": str(stats[OURS]["sessions"]),
        "WINDOWS": str(stats[OURS]["w_count"]),
        "DOC_LAST": doc["equity_last"],
        "DOC_CAGR": pct(doc["cagr"]),
        "DOC_VOL": pct(doc["vol"]),
        "DOC_SHARPE": num(doc["sharpe"]),
        "DOC_SORTINO": num(doc["sortino"]),
        "DOC_MAXDD": pct(doc["maxdd"]),
        "DOC_R2": num(doc["r2"], 3),
        "DOC_BOXX_SHARPE": num(doc["boxx_raw"]["sharpe"]),
        "DOC_BOXX_VOL": pct(doc["boxx_raw"]["annualised_volatility"]),
        "DOC_BOXX_DD": pct(doc["boxx_raw"]["max_drawdown"]),
        "DOC_SPY_SHARPE": num(doc["spy_raw"]["sharpe"]),
        "DOC_SPY_VOL": pct(doc["spy_raw"]["annualised_volatility"]),
        "DOC_SPY_DD": pct(doc["spy_raw"]["max_drawdown"]),
        "SPY_RAW_TBILL": num(notes["spy_raw_window"]["sharpe_tbill"]),
        "SPY_RAW_SHARPE0": num(notes["spy_raw_window"]["sharpe0"]),
        "SPY_RAW_CAGR": pct(notes["spy_raw_window"]["cagr"]),
        "BILL_CAGR": pct(notes["tbill"]["bill_cagr"]),
        "TB_MIN": f"{notes['tbill']['min_yield']:.2f}%",
        "TB_MAX": f"{notes['tbill']['max_yield']:.2f}%",
        "FUND_TICKERS": str(notes["fundamentals"]["tickers"]),
        "FUND_LAST": notes["fundamentals"]["last_datadate"],
        "DC_FIRST": notes["data_span"]["dc_first"],
        "DC_LAST": notes["data_span"]["dc_last"],
        "AR_FIRST": notes["data_span"]["ar_first"],
        "AR_LAST": notes["data_span"]["ar_last"],
        "AR_SYMBOLS": str(notes["data_span"]["ar_symbols"]),
        "LARGEST_MOVES": "; ".join(notes["largest_one_day_moves"]),
        "TB_FIRST": notes["tbill"]["first_rate_date"],
        "TB_LAST": notes["tbill"]["last_rate_date"],
        "AR_SECONDS": str(rotation["seconds"]),
        "AR_WEEKLY": str(rotation["weekly_decisions"]),
        "AR_STOPS": str(rotation["stop_loss_events"]),
        "AR_FAST": str(rotation["fast_risk_off_events"]),
        "AR_FAILED": str(rotation["failed_count"]),
        "AR_REGIMES": json.dumps(rotation["regimes"], sort_keys=True),
        "AR_INVESTED": pct(rotation.get("avg_invested_weekly", float("nan")), 1),
        "AR_ERROR": str(rotation["error"]),
        "TSMOM_ERROR": str(notes["tsmom"]["native_error"]),
        "PANDAS": notes["tsmom"]["pandas"],
        "ML_PROBE": "\n".join(f"- `src/strategies/{m}.py`: `{r}`" for m, r in notes["ml_probe"].items()),
        "MAX_GAP": f"{notes['max_gap_between_downloads']:.1e}",
    }
    own = rotation["own_report"]
    values.update(
        {
            "AR_OWN_RETURN": own["ann_return"] + "%",
            "AR_OWN_VOL": own["ann_vol"] + "%",
            "AR_OWN_SHARPE": own["sharpe"],
            "AR_OWN_MAXDD": own["maxdd"] + "%",
            "DOC_TBILL": num(doc["ours_full"]["sharpe_tbill"]),
            "DOC_TBILL_FLAT": num(doc["ours_tbill_flat252"]),
            "DOC_SPY_TBILL": num(doc["spy_full"]["sharpe_tbill"]),
            "DOC_SPY_CAGR": pct(doc["spy_full"]["cagr"]),
            "DOC_BOXX_CAGR": pct(doc["boxx_full"]["cagr"]),
            "DOC_W_UP": pct(doc["ours_full"]["w_up"], 1),
            "DOC_W_MED": num(doc["ours_full"]["w_sharpe_med"]),
            "DOC_FIRST": doc["equity_first"],
        }
    )
    short = ["DC", "ARS", "ARW", "TSMOM", "SPY", "EW", "6040", "BOXX"]
    if len(short) != len(labels):
        raise SystemExit("row list changed; update the short names used by results_template.md")
    for key, label in zip(short, labels):
        for name, value in stats[label].items():
            if name in ("sessions", "w_count", "w_sharpe_undefined"):
                values[f"{key}.{name}"] = str(value)
            elif name in ("sharpe0", "sharpe_tbill", "sortino0", "w_sharpe_med", "w_sharpe_p05", "w_sharpe_p95"):
                values[f"{key}.{name}"] = num(value)
            elif name == "r2":
                values[f"{key}.{name}"] = num(value, 3)
            elif name == "w_up":
                values[f"{key}.{name}"] = pct(value, 1)
            else:
                values[f"{key}.{name}"] = pct(value)
        for name, value in duel.get(label, {}).items():
            values[f"{key}.{name}"] = str(value) if name == "sharpe_compared" else pct(value, 1)
    text = template.read_text()
    unknown = sorted({m for m in re.findall(r"\{\{([^}]+)\}\}", text) if m not in values})
    if unknown:
        raise SystemExit(f"results_template.md uses unknown fields: {unknown}\navailable: {sorted(values)}")
    (HERE / "results.md").write_text(re.sub(r"\{\{([^}]+)\}\}", lambda m: values[m.group(1)], text))


if __name__ == "__main__":
    sys.exit(main())
