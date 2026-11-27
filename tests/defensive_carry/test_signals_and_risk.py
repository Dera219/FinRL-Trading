from __future__ import annotations

from datetime import date

import numpy as np
import pandas as pd
import pytest

from src.strategies.defensive_carry.risk import (
    drawdown_governor,
    ex_dividend_blocked,
    volatility_target_fraction,
)
from src.strategies.defensive_carry.signals import (
    _cap_and_redistribute,
    inverse_volatility_weights,
    portfolio_volatility,
    trend_eligible,
)

from .conftest import make_prices


def test_trend_eligible_compares_last_close_with_its_average():
    index = pd.bdate_range("2026-01-01", periods=10)
    closes = pd.DataFrame({"UP": np.arange(1.0, 11.0), "DOWN": np.arange(10.0, 0.0, -1.0)}, index=index)
    result = trend_eligible(closes, ["UP", "DOWN"], window=5)
    assert result.to_dict() == {"UP": True, "DOWN": False}


def test_trend_eligible_never_selects_on_missing_data():
    index = pd.bdate_range("2026-01-01", periods=10)
    closes = pd.DataFrame({"GAP": np.arange(1.0, 11.0), "SHORT": np.arange(1.0, 11.0)}, index=index)
    closes.loc[index[7], "GAP"] = np.nan
    assert not trend_eligible(closes, ["GAP"], window=5)["GAP"]
    assert not trend_eligible(closes.iloc[-3:], ["SHORT"], window=5)["SHORT"]
    with pytest.raises(ValueError):
        trend_eligible(closes, ["GAP"], window=1)


def test_inverse_volatility_weights_favour_the_calmer_name():
    rng = np.random.default_rng(1)
    returns = pd.DataFrame({"CALM": rng.normal(0, 0.005, 60), "WILD": rng.normal(0, 0.02, 60)})
    eligible = pd.Series({"CALM": True, "WILD": True})
    weights = inverse_volatility_weights(returns, eligible, window=60, max_weight=1.0)
    assert weights.sum() == pytest.approx(1.0)
    assert weights["CALM"] > 3 * weights["WILD"]
    ratio = returns["WILD"].std() / returns["CALM"].std()
    assert weights["CALM"] / weights["WILD"] == pytest.approx(ratio)


def test_cap_leaves_the_shortfall_unallocated_when_few_names_qualify():
    rng = np.random.default_rng(2)
    returns = pd.DataFrame(rng.normal(0, 0.01, (40, 3)), columns=list("ABC"))
    eligible = pd.Series({"A": True, "B": True, "C": False})
    weights = inverse_volatility_weights(returns, eligible, window=40, max_weight=0.30)
    assert weights["C"] == 0.0
    assert weights["A"] == pytest.approx(0.30) and weights["B"] == pytest.approx(0.30)
    assert weights.sum() == pytest.approx(0.60)


def test_cap_redistributes_excess_to_uncapped_names():
    capped = _cap_and_redistribute(pd.Series({"A": 0.7, "B": 0.2, "C": 0.1}), cap=0.5)
    assert capped["A"] == pytest.approx(0.5)
    assert capped.sum() == pytest.approx(1.0)
    assert capped["B"] / capped["C"] == pytest.approx(2.0)


def test_no_eligible_names_means_no_weights_and_bad_windows_raise():
    returns = pd.DataFrame(np.zeros((30, 2)), columns=["A", "B"])
    none = pd.Series({"A": False, "B": False})
    assert inverse_volatility_weights(returns, none, 30, 0.5).sum() == 0.0
    both = pd.Series({"A": True, "B": True})
    with pytest.raises(ValueError, match="volatility"):
        inverse_volatility_weights(returns, both, 30, 0.5)       # zero variance
    with pytest.raises(ValueError, match="incomplete"):
        inverse_volatility_weights(returns.iloc[:10], both, 30, 0.5)
    with pytest.raises(ValueError):
        inverse_volatility_weights(returns, both, 30, 0.0)


def test_portfolio_volatility_takes_the_larger_window():
    calm_then_wild = np.concatenate([np.full(50, 0.0001) * np.tile([1, -1], 25), np.tile([0.02, -0.02], 5)])
    returns = pd.DataFrame({"A": calm_then_wild})
    weights = pd.Series({"A": 1.0})
    estimate = portfolio_volatility(returns, weights, short_window=10, long_window=60)
    short = np.std(calm_then_wild[-10:], ddof=1) * np.sqrt(252)
    long_ = np.std(calm_then_wild, ddof=1) * np.sqrt(252)
    assert estimate == pytest.approx(max(short, long_))
    assert estimate == pytest.approx(short)
    assert portfolio_volatility(returns, pd.Series({"A": 0.0}), 10, 60) == 0.0


def test_portfolio_volatility_matches_a_hand_computed_two_asset_case():
    prices = make_prices(symbols=("A", "B"), sessions=80)
    returns = prices.pct_change()
    weights = pd.Series({"A": 0.25, "B": 0.75})
    combined = (returns[["A", "B"]].iloc[-60:] * [0.25, 0.75]).sum(axis=1)
    expected = max(combined.std(ddof=1), combined.iloc[-20:].std(ddof=1)) * np.sqrt(252)
    assert portfolio_volatility(returns, weights, 20, 60) == pytest.approx(expected)


def test_volatility_target_fraction():
    assert volatility_target_fraction(0.10, 0.01, 0.15) == pytest.approx(0.10)
    assert volatility_target_fraction(0.04, 0.01, 0.15) == pytest.approx(0.15)   # capped
    assert volatility_target_fraction(0.0, 0.01, 0.15) == 0.0                    # nothing held
    for bad in (float("nan"), -0.1, float("inf")):
        with pytest.raises(ValueError):
            volatility_target_fraction(bad, 0.01, 0.15)
    with pytest.raises(ValueError):
        volatility_target_fraction(0.1, 0.0, 0.15)


@pytest.mark.parametrize(
    "last, level, multiplier",
    [(100.0, "normal", 1.0), (99.5, "normal", 1.0), (99.0, "soft", 0.5), (98.6, "soft", 0.5), (98.5, "hard", 0.0), (90.0, "hard", 0.0)],
)
def test_drawdown_governor_levels(last, level, multiplier):
    equity = pd.Series([99.0, 100.0, last])
    state = drawdown_governor(equity, window=63, soft=0.01, hard=0.015, soft_multiplier=0.5)
    assert (state.level, state.multiplier) == (level, multiplier)
    assert state.drawdown == pytest.approx(1 - last / 100.0)


def test_drawdown_governor_rearms_when_the_peak_leaves_the_window():
    equity = pd.Series([100.0] + [98.0] * 10)
    assert drawdown_governor(equity, 63, 0.01, 0.015, 0.5).level == "hard"
    assert drawdown_governor(equity, 5, 0.01, 0.015, 0.5).level == "normal"


def test_drawdown_governor_edge_inputs():
    assert drawdown_governor(None, 63, 0.01, 0.015, 0.5).multiplier == 1.0
    assert drawdown_governor(pd.Series([], dtype=float), 63, 0.01, 0.015, 0.5).multiplier == 1.0
    assert drawdown_governor(pd.Series([np.nan]), 63, 0.01, 0.015, 0.5).multiplier == 1.0
    with pytest.raises(ValueError):
        drawdown_governor(pd.Series([100.0, 0.0]), 63, 0.01, 0.015, 0.5)


def test_ex_dividend_blocked():
    ex_dates = {"A": [date(2026, 12, 21)], "B": [date(2026, 12, 22)], "C": []}
    assert ex_dividend_blocked(ex_dates, date(2026, 12, 21)) == {"A"}
    assert ex_dividend_blocked(ex_dates, date(2026, 12, 23)) == set()
    assert ex_dividend_blocked(ex_dates, None) == set()
    assert ex_dividend_blocked(None, date(2026, 12, 21)) == set()
