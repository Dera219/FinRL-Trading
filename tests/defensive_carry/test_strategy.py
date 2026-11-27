from __future__ import annotations

from datetime import date

import numpy as np
import pandas as pd
import pytest

from src.strategies.base_strategy import BaseStrategy, StrategyResult
from src.strategies.defensive_carry.strategy import DefensiveCarryStrategy

from .conftest import SLEEVE, make_prices, replace


def weights_of(result: StrategyResult) -> dict:
    return dict(zip(result.weights["symbol"], result.weights["weight"]))


def test_strategy_honours_the_framework_contract(config, prices):
    strategy = DefensiveCarryStrategy(config)
    assert isinstance(strategy, BaseStrategy)
    result = strategy.generate_weights({"prices": prices})
    assert isinstance(result, StrategyResult)
    assert result.strategy_name == "defensive_carry"
    assert list(result.weights.columns) == ["gvkey", "symbol", "weight"]
    assert list(result.weights["gvkey"]) == list(result.weights["symbol"])
    assert result.metadata["config_fingerprint"] == config.fingerprint()


@pytest.mark.parametrize("seed", range(12))
def test_weights_are_long_only_unlevered_and_capped_for_any_market(config, seed):
    prices = make_prices(seed=seed, drift=0.0015 * (seed % 3 - 1), vol=0.004 + 0.004 * seed)
    weights = weights_of(DefensiveCarryStrategy(config).generate_weights({"prices": prices}))
    assert set(weights) == set(config.all_symbols)
    assert all(w >= 0 for w in weights.values())
    assert sum(weights.values()) <= 1.0 - config.cash_buffer + 1e-9
    sleeve = sum(weights[s] for s in SLEEVE)
    assert sleeve <= config.max_sleeve + 1e-9
    assert weights["RSV"] == pytest.approx(1.0 - config.cash_buffer - sleeve)


def test_account_volatility_hits_the_target_when_the_cap_does_not_bind(config, prices):
    loose = replace(config, max_sleeve=0.9, cash_buffer=0.0)
    decision = DefensiveCarryStrategy(loose).decide(prices)
    assert decision.vol_fraction < 0.9
    assert decision.vol_fraction * decision.estimated_vol == pytest.approx(loose.target_vol)


def test_same_inputs_give_identical_outputs(config, prices):
    first = DefensiveCarryStrategy(config).generate_weights({"prices": prices})
    second = DefensiveCarryStrategy(config).generate_weights({"prices": prices.copy()})
    pd.testing.assert_frame_equal(first.weights, second.weights, check_exact=True)


def test_target_date_hides_that_session_and_everything_after(config, prices):
    strategy = DefensiveCarryStrategy(config)
    cutoff = prices.index[-20]
    honest = strategy.generate_weights({"prices": prices.loc[prices.index < cutoff]})
    tampered = prices.copy()
    tampered.loc[tampered.index >= cutoff, list(SLEEVE)] *= 3.0
    leaky_input = strategy.generate_weights({"prices": tampered}, target_date=cutoff)
    pd.testing.assert_frame_equal(honest.weights, leaky_input.weights, check_exact=True)
    assert leaky_input.metadata["decision"].as_of == prices.index[-21].date()


def test_downtrending_sector_is_excluded(config, prices):
    falling = prices.copy()
    falling["AAA"] = np.linspace(100.0, 40.0, len(falling))
    decision = DefensiveCarryStrategy(config).decide(falling)
    assert decision.eligible["AAA"] is False
    assert decision.weights["AAA"] == 0.0


def test_everything_falling_means_all_reserve(config, prices):
    falling = prices.copy()
    for symbol in SLEEVE:
        falling[symbol] = np.linspace(100.0, 40.0, len(falling))
    decision = DefensiveCarryStrategy(config).decide(falling)
    assert decision.sleeve_fraction == 0.0
    assert decision.weights["RSV"] == pytest.approx(1.0 - config.cash_buffer)


def test_drawdown_governor_halves_then_closes_the_sleeve(config, prices):
    strategy = DefensiveCarryStrategy(config)
    normal = strategy.decide(prices, equity=pd.Series([100.0, 100.0]))
    soft = strategy.decide(prices, equity=pd.Series([100.0, 98.9]))
    hard = strategy.decide(prices, equity=pd.Series([100.0, 98.0]))
    assert normal.sleeve_fraction > 0
    assert soft.sleeve_fraction == pytest.approx(0.5 * normal.sleeve_fraction)
    assert (soft.drawdown_level, hard.drawdown_level) == ("soft", "hard")
    assert hard.sleeve_fraction == 0.0
    assert hard.weights["RSV"] == pytest.approx(1.0 - config.cash_buffer)


def test_ex_dividend_step_aside_parks_only_the_blocked_name(config, prices):
    strategy = DefensiveCarryStrategy(config)
    base = strategy.decide(prices)
    held = next(s for s in SLEEVE if base.weights[s] > 0)
    tomorrow = date(2026, 11, 27)
    stepped = strategy.decide(prices, ex_dates={held: [tomorrow]}, next_session=tomorrow)
    assert stepped.blocked == (held,)
    assert stepped.weights[held] == 0.0
    for other in SLEEVE:
        if other != held and base.weights[other] > 0:
            assert stepped.weights[other] > 0
    not_tomorrow = strategy.decide(prices, ex_dates={held: [tomorrow]}, next_session=date(2026, 11, 30))
    assert not_tomorrow.weights[held] == pytest.approx(base.weights[held])
    disabled = DefensiveCarryStrategy(replace(config, skip_ex_dividend=False)).decide(
        prices, ex_dates={held: [tomorrow]}, next_session=tomorrow
    )
    assert disabled.weights[held] == pytest.approx(base.weights[held])


def test_reserve_steps_aside_for_its_own_distribution(config, prices):
    tomorrow = date(2026, 11, 27)
    decision = DefensiveCarryStrategy(config).decide(prices, ex_dates={"RSV": [tomorrow]}, next_session=tomorrow)
    assert decision.weights["RSV"] == 0.0 and "RSV" in decision.blocked


def test_cash_reserve_configuration(config, prices):
    decision = DefensiveCarryStrategy(replace(config, reserve_symbol=None)).decide(prices[list(SLEEVE)])
    assert set(decision.weights) == set(SLEEVE)
    assert sum(decision.weights.values()) <= config.max_sleeve + 1e-9


def test_bad_inputs_are_refused(config, prices):
    strategy = DefensiveCarryStrategy(config)
    with pytest.raises(KeyError):
        strategy.generate_weights({})
    with pytest.raises(ValueError, match="missing sleeve symbols"):
        strategy.decide(prices.drop(columns=["AAA"]))
    with pytest.raises(ValueError, match="sessions of prices"):
        strategy.decide(prices.iloc[-10:])
    with pytest.raises(ValueError, match="sorted"):
        strategy.decide(prices.iloc[::-1])


def test_decision_serialises_to_plain_json(config, prices):
    import json

    payload = DefensiveCarryStrategy(config).decide(prices).to_dict()
    assert json.loads(json.dumps(payload)) == payload


def test_invariant_check_catches_a_broken_weight_vector(config):
    strategy = DefensiveCarryStrategy(config)
    good = dict.fromkeys(SLEEVE, 0.01) | {"RSV": 0.9}
    strategy._check_weights(good)
    for bad in (good | {"ZZZ": 0.1}, good | {"AAA": -0.01}, good | {"AAA": float("nan")}, good | {"AAA": 0.5}, good | {"RSV": 0.99}):
        with pytest.raises(AssertionError):
            strategy._check_weights(bad)


def test_trend_filter_can_be_switched_off_for_the_ablation(config, prices):
    falling = prices.copy()
    falling["AAA"] = np.linspace(100.0, 40.0, len(falling)) * (1 + 0.01 * np.sin(np.arange(len(falling))))
    filtered = DefensiveCarryStrategy(config).decide(falling)
    unfiltered = DefensiveCarryStrategy(replace(config, use_trend_filter=False)).decide(falling)
    assert filtered.weights["AAA"] == 0.0
    assert unfiltered.weights["AAA"] > 0.0
    assert all(unfiltered.eligible.values())
