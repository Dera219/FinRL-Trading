"""The trade-data study: no look-ahead, honest verdicts, and a harness that can find a real signal."""

from __future__ import annotations

import dataclasses

import numpy as np
import pandas as pd
import pytest

from src.strategies.defensive_carry import strategy as strategy_module
from src.strategies.defensive_carry.backtest import run_backtest
from src.strategies.defensive_carry.config import DefensiveCarryConfig
from src.strategies.defensive_carry.metrics import daily_returns, sharpe_ratio
from src.strategies.defensive_carry.strategy import DefensiveCarryStrategy
from tests.defensive_carry.conftest import SLEEVE, make_prices


def make_bars(sessions: int = 200) -> pd.DataFrame:
    rng = np.random.default_rng(3)
    frames = []
    for symbol in SLEEVE:
        close = 100 * np.cumprod(1 + rng.normal(0, 0.01, sessions))
        frames.append(
            pd.DataFrame(
                {
                    "date": pd.bdate_range("2024-01-01", periods=sessions),
                    "symbol": symbol,
                    "close": close,
                    "volume": rng.integers(1_000, 9_000, sessions),
                    "trades": rng.integers(10, 90, sessions),
                    "vwap": close * (1 + rng.normal(0, 0.001, sessions)),
                }
            )
        )
    return pd.concat(frames)


def test_no_filter_sees_the_future(study):
    bars = make_bars()
    cutoff = sorted(bars["date"].unique())[150]
    full, early = study.build_filters(bars), study.build_filters(bars[bars["date"] <= cutoff])
    assert len(full) == 4
    for label, allowed in full.items():
        pd.testing.assert_frame_equal(allowed.loc[:cutoff], early[label])
        assert allowed.to_numpy().any() and not allowed.to_numpy().all(), label


def test_a_filter_can_only_remove_sectors_and_reads_the_last_completed_session(study):
    closes = make_prices()
    symbols = list(SLEEVE)
    trend = strategy_module.trend_eligible(closes, symbols, 50)
    allowed = pd.DataFrame(True, index=closes.index, columns=symbols)
    allowed.loc[closes.index[-1], symbols[0]] = False
    with study.with_filter(allowed):
        filtered = strategy_module.trend_eligible(closes, symbols, 50)
    assert filtered.tolist() == [False] + trend.tolist()[1:]
    with study.with_filter(allowed.iloc[:-1]):  # no data for the session: hold nothing
        assert not strategy_module.trend_eligible(closes, symbols, 50).any()


def test_the_strategy_is_restored_even_if_a_run_fails(study):
    original = strategy_module.trend_eligible
    with pytest.raises(RuntimeError), study.with_filter(pd.DataFrame()):
        assert strategy_module.trend_eligible is not original
        raise RuntimeError("backtest failed")
    assert strategy_module.trend_eligible is original


def test_positive_control_the_harness_finds_a_planted_signal(study):
    """A filter that knows the future must win, or a failed filter would prove nothing.

    At session i the backtest reads rows through i-1, trades at the close of i and
    earns the return of i+1, so the planted row D holds the sign of D+2.
    """
    config = DefensiveCarryConfig(
        sleeve_symbols=SLEEVE, reserve_symbol="RSV", trend_window=50, vol_window_short=10, vol_window_long=30,
        max_weight_in_sleeve=0.40, history_sessions=120, target_vol=0.01, rebalance_band=0.0025,
    )
    closes = make_prices(sessions=400, drift=0.0003)
    planted = closes[list(SLEEVE)].pct_change().shift(-2) > 0
    sharpes = {}
    for label, allowed in {"none": None, "right": planted, "wrong": ~planted}.items():
        with study.with_filter(allowed):
            result = run_backtest(DefensiveCarryStrategy(config), closes, cost_bps=2.0)
        sharpes[label] = sharpe_ratio(daily_returns(result.equity))
    assert sharpes["right"] > sharpes["none"] + 1.0
    assert sharpes["wrong"] < sharpes["none"]


def row(label: str, sharpe: float, drawdown: str = "0.40%") -> dict:
    return {"Variant": label, "Sharpe": str(sharpe), "Max DD": drawdown, "30d DD p95": "0.20%",
            "30d median Sharpe": str(sharpe)}


def test_verdicts_pass_only_what_clears_the_bar(study):
    labels = {"clear": (2.5, "0.40%"), "short": (2.05, "0.40%"), "deeper": (2.5, "0.41%"), "equal": (2.0, "0.40%")}
    rows = [row("base", 2.0)] + [row(k, *v) for k, v in labels.items()]
    rows += [row(f"control for '{k}': no filter", 2.2) for k in labels]
    lines = study.verdicts({(2.0, "2023 (x)"): rows})
    outcome = {k: next(line for line in lines if line.startswith(f"- **{k}**")) for k in labels}
    assert outcome["clear"].endswith("PASS")
    assert "FAIL (1 of 16" in outcome["short"] and "Sharpe 2.05 vs 2.0" in outcome["short"]
    assert "max DD 0.41%" in outcome["deeper"]
    assert "FAIL" in outcome["equal"]


def test_the_study_is_pinned_and_refuses_to_run_on_other_settings(study, monkeypatch):
    assert study.study_config().fingerprint().startswith("71b014db16d8")
    changed = dataclasses.replace(study.load_config(None), trend_window=150)
    monkeypatch.setattr(study, "load_config", lambda _path: changed)
    with pytest.raises(SystemExit, match="no longer match"):
        study.study_config()
