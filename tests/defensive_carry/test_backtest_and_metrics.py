from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from src.strategies.defensive_carry.backtest import run_backtest
from src.strategies.defensive_carry.metrics import (
    daily_returns,
    max_drawdown,
    sharpe_ratio,
    sortino_ratio,
    stability_r2,
    summarise,
)
from src.strategies.defensive_carry.strategy import DefensiveCarryStrategy

from .conftest import SLEEVE, make_prices, replace


def test_backtest_cannot_see_the_future(config):
    """Changing prices after day t must not change anything decided up to day t."""
    prices = make_prices(sessions=260)
    strategy = DefensiveCarryStrategy(config)
    honest = run_backtest(strategy, prices)
    cut = 200
    tampered = prices.copy()
    tampered.iloc[cut:, :4] *= np.linspace(1.5, 0.5, len(prices) - cut)[:, None]
    other = run_backtest(strategy, tampered)
    # Weights chosen on session cut-1 used closes through cut-2; equity through cut-1 is settled.
    stop = prices.index[cut - 1]
    pd.testing.assert_series_equal(honest.equity.loc[:stop], other.equity.loc[:stop], check_exact=True)
    pd.testing.assert_frame_equal(honest.weights.loc[:stop], other.weights.loc[:stop], check_exact=True)
    assert not honest.equity.equals(other.equity)


def test_backtest_is_deterministic(config, prices):
    strategy = DefensiveCarryStrategy(config)
    pd.testing.assert_series_equal(run_backtest(strategy, prices).equity, run_backtest(strategy, prices).equity)


def test_all_reserve_market_earns_exactly_the_reserve_minus_costs(config):
    prices = make_prices(sessions=200)
    for symbol in SLEEVE:
        prices[symbol] = np.linspace(100.0, 50.0, len(prices))   # nothing is ever eligible
    free = run_backtest(DefensiveCarryStrategy(config), prices, cost_bps=0.0)
    invested = 1.0 - config.cash_buffer
    daily = 0.04 / 252
    periods = len(free.equity) - 2      # the first decision takes effect one session later
    assert free.equity.iloc[-1] == pytest.approx((1 + invested * daily) ** periods, rel=1e-9)
    assert free.sleeve_fraction.max() == 0.0
    costly = run_backtest(DefensiveCarryStrategy(config), prices, cost_bps=10.0)
    assert costly.equity.iloc[-1] == pytest.approx(free.equity.iloc[-1] * (1 - invested * 10 / 1e4), rel=1e-6)


def test_costs_only_ever_reduce_equity(config, prices):
    strategy = DefensiveCarryStrategy(config)
    cheap, dear = run_backtest(strategy, prices, cost_bps=0.0), run_backtest(strategy, prices, cost_bps=25.0)
    assert dear.equity.iloc[-1] < cheap.equity.iloc[-1]
    assert cheap.annual_turnover > 0


def test_backtest_never_levers_or_shorts(config, prices):
    result = run_backtest(DefensiveCarryStrategy(config), prices)
    assert (result.weights >= 0).all().all()
    assert (result.weights.sum(axis=1) <= 1.0 + 1e-9).all()


def test_rebalance_band_reduces_turnover(config, prices):
    tight = run_backtest(DefensiveCarryStrategy(replace(config, rebalance_band=0.0)), prices)
    wide = run_backtest(DefensiveCarryStrategy(replace(config, rebalance_band=0.02)), prices)
    assert wide.turnover.sum() < tight.turnover.sum()


def test_backtest_start_and_input_checks(config, prices):
    strategy = DefensiveCarryStrategy(config)
    late = run_backtest(strategy, prices, start=prices.index[250].date())
    assert late.equity.index[0] == prices.index[249]
    with pytest.raises(ValueError, match="missing symbols"):
        run_backtest(strategy, prices.drop(columns=["RSV"]))
    with pytest.raises(ValueError, match="not enough"):
        run_backtest(strategy, prices.iloc[:40])
    with pytest.raises(ValueError, match="cost_bps"):
        run_backtest(strategy, prices, cost_bps=-1)


def test_metrics_match_hand_computed_values():
    equity = pd.Series([100.0, 101.0, 99.99, 102.9897])
    returns = daily_returns(equity)
    assert returns.tolist() == pytest.approx([0.01, -0.01, 0.03])
    assert sharpe_ratio(returns) == pytest.approx(0.01 / 0.02 * np.sqrt(252))
    downside = np.sqrt((0.01**2) / 3)
    assert sortino_ratio(returns) == pytest.approx(0.01 / downside * np.sqrt(252))
    assert max_drawdown(equity) == pytest.approx(0.01)
    summary = summarise(equity)
    assert summary.sessions == 3
    assert summary.total_return == pytest.approx(0.029897)
    assert summary.positive_days == pytest.approx(2 / 3)
    assert (summary.worst_day, summary.best_day) == pytest.approx((-0.01, 0.03))
    assert summary.current_drawdown == 0.0


def test_risk_free_rate_lowers_the_ratios():
    returns = pd.Series([0.001, 0.002, -0.001, 0.0015])
    assert sharpe_ratio(returns, 0.04) < sharpe_ratio(returns, 0.0)
    assert sortino_ratio(returns, 0.04) < sortino_ratio(returns, 0.0)


def test_undefined_ratios_are_none_not_infinite():
    assert sharpe_ratio(pd.Series([0.01])) is None
    assert sharpe_ratio(pd.Series([0.01, 0.01, 0.01])) is None      # zero variance
    assert sortino_ratio(pd.Series([0.01, 0.02])) is None           # no losing day
    assert stability_r2(pd.Series([100.0, 100.0, 100.0])) is None
    single = summarise(pd.Series([100.0]))
    assert single.sessions == 0 and single.sharpe is None and single.max_drawdown == 0.0


def test_stability_is_one_for_steady_growth_and_lower_for_a_zigzag():
    steady = pd.Series(100.0 * 1.001 ** np.arange(30))
    zigzag = pd.Series(100.0 + np.tile([0.0, 3.0], 15))
    assert stability_r2(steady) == pytest.approx(1.0)
    assert stability_r2(zigzag) < 0.2


def test_metrics_reject_bad_curves():
    with pytest.raises(ValueError):
        summarise(pd.Series([], dtype=float))
    with pytest.raises(ValueError):
        daily_returns(pd.Series([100.0, 0.0]))
    assert max_drawdown(pd.Series([], dtype=float)) == 0.0


# ---------------------------------------------------------------------- #
# Conventions the documentation states: each is pinned here
# ---------------------------------------------------------------------- #
def test_each_decision_sees_closes_and_equity_only_through_the_previous_session(config, prices, monkeypatch):
    strategy = DefensiveCarryStrategy(config)
    real, seen = strategy.decide, []

    def spy(history, equity=None, ex_dates=None, next_session=None):
        seen.append((history.index[-1], equity.index[-1], pd.Timestamp(next_session)))
        return real(history, equity=equity, ex_dates=ex_dates, next_session=next_session)

    monkeypatch.setattr(strategy, "decide", spy)
    result = run_backtest(strategy, prices)
    assert len(seen) == len(result.weights) > 100
    position = {stamp: i for i, stamp in enumerate(prices.index)}
    for (last_close, last_equity, next_session), session in zip(seen, result.weights.index):
        assert position[last_close] == position[session] - 1          # D-1, never D
        assert last_equity == last_close                               # the governor sees the same day
        assert position[next_session] == position[session] + 1


def test_backtest_steps_aside_from_the_reserve_as_the_live_planner_does(config, prices):
    ex_session = prices.index[200]
    result = run_backtest(DefensiveCarryStrategy(config), prices, ex_dates={"RSV": [ex_session.date()]})
    before, on = prices.index[199], prices.index[200]
    assert result.weights.loc[before, "RSV"] == 0.0                    # not held over the ex-date
    assert result.weights.loc[on, "RSV"] > 0.8                         # bought back the next session
    plain = run_backtest(DefensiveCarryStrategy(config), prices)
    assert plain.weights.loc[before, "RSV"] > 0.8


def test_an_exit_is_never_skipped_by_the_rebalance_band(config, prices, monkeypatch):
    from types import SimpleNamespace

    config = replace(config, rebalance_band=0.05)
    strategy = DefensiveCarryStrategy(config)
    name = SLEEVE[0]
    script = iter([0.10, 0.04] + [0.0] * 1000)

    def scripted(history, equity=None, ex_dates=None, next_session=None):
        weight = next(script)
        weights = dict.fromkeys(SLEEVE, 0.0) | {name: weight, "RSV": 1.0 - config.cash_buffer - weight}
        return SimpleNamespace(weights=weights)

    monkeypatch.setattr(strategy, "decide", scripted)
    held = run_backtest(strategy, prices).weights[name]
    assert held.iloc[0] == pytest.approx(0.10) and held.iloc[1] == pytest.approx(0.04)
    assert held.iloc[2] == 0.0      # 0.04 is inside the 0.05 band, and it is still sold
