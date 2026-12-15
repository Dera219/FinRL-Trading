"""The comparison script: its simulator, its bill rate and its published numbers."""

from __future__ import annotations

import json

import numpy as np
import pandas as pd
import pytest


@pytest.fixture
def week(compare, monkeypatch):
    """Five sessions; the window runs from the second to the fifth."""
    sessions = pd.to_datetime(["2024-01-05", "2024-01-08", "2024-01-09", "2024-01-10", "2024-01-11"])
    monkeypatch.setattr(compare, "WINDOW_START", sessions[1].date())
    monkeypatch.setattr(compare, "WINDOW_END", sessions[-1].date())
    monkeypatch.setattr(compare, "COST_BPS", 0.0)
    return pd.DataFrame({"UP": [100.0, 110.0, 121.0, 133.1, 146.41], "FLAT": [50.0] * 5}, index=sessions)


def test_an_instruction_trades_at_the_next_close_and_earns_from_the_session_after(compare, week):
    equity, _ = compare.simulate(week, {week.index[0]: [("target", {"UP": 1.0})]})
    # Known on the 5th, traded at the close of the 8th: the 8th's own +10% is not earned.
    assert equity.tolist() == pytest.approx([1.0, 1.0, 1.1, 1.21, 1.331])


def test_costs_are_charged_on_the_notional_traded_and_idle_cash_earns_nothing(compare, week, monkeypatch):
    monkeypatch.setattr(compare, "COST_BPS", 10.0)
    orders = {week.index[0]: [("target", {"UP": 0.5})], week.index[2]: [("zero", ["UP"])]}
    equity, turnover = compare.simulate(week, orders)
    drifted = 0.5 * 1.1 / 1.05 * 1.1 / (1 + 0.5 * 1.1 / 1.05 * 0.1)  # the weight when it is sold
    bought = 1 - 0.5 * 0.001
    peak = bought * 1.05 * (1 + 0.5 * 1.1 / 1.05 * 0.1)
    assert equity.iloc[1] == pytest.approx(bought)
    assert equity.iloc[3] == pytest.approx(peak * (1 - drifted * 0.001))
    assert equity.iloc[4] == pytest.approx(equity.iloc[3])
    assert turnover == pytest.approx((0.5 + drifted) / (4 / 252))


@pytest.mark.parametrize(
    "instruction, message",
    [
        (("target", {"UP": 0.7, "FLAT": 0.4}), "weights out of range"),
        (("target", {"UP": -0.1}), "weights out of range"),
        (("target", {"NONE": 1.0}), "no prices"),
        (("double", ["UP"]), "double"),
    ],
)
def test_the_simulator_refuses_bad_instructions(compare, week, instruction, message):
    with pytest.raises(ValueError, match=message):
        compare.simulate(week, {week.index[0]: [instruction]})


def test_the_simulator_refuses_to_hold_a_symbol_without_a_price(compare, week):
    week.loc[week.index[3], "UP"] = np.nan
    with pytest.raises(ValueError, match="no price"):
        compare.simulate(week, {week.index[0]: [("target", {"UP": 1.0})]})


def test_the_bill_return_uses_the_previous_sessions_yield_over_calendar_days(compare):
    sessions = pd.to_datetime(["2024-01-04", "2024-01-05", "2024-01-08"])  # Thursday, Friday, Monday
    rates = pd.Series([3.65, 7.30, 36.5], index=sessions)
    assert compare.tbill_daily(sessions, rates).tolist() == pytest.approx([0.0001, 0.0006])


def test_monthly_rebalances_use_the_last_session_of_each_month(compare, monkeypatch):
    sessions = pd.bdate_range("2023-12-29", "2024-03-05")
    monkeypatch.setattr(compare, "WINDOW_START", sessions[1].date())
    monkeypatch.setattr(compare, "WINDOW_END", sessions[-1].date())
    dates = [d.strftime("%Y-%m-%d") for d in compare.month_end_info_dates(sessions)]
    assert dates == ["2023-12-29", "2024-01-31", "2024-02-29", "2024-03-05"]


def test_the_comparison_is_pinned_to_the_settings_it_was_run_on(compare):
    assert compare.study_config().fingerprint().startswith("71b014db16d8")


def test_the_published_figures_follow_from_the_published_curves(compare):
    """metrics.json must be what the script computes from the committed equity.csv."""
    frame = pd.read_csv(compare.OUT / "equity.csv", index_col=0, parse_dates=True)
    published = json.loads((compare.OUT / "metrics.json").read_text())["stats"]
    bill = compare.tbill_daily(frame.index, compare.load_tbill_13w())
    assert set(frame.columns) == set(published)
    for label in frame.columns:
        computed = compare.measure(frame[label], bill)
        for figure in ("cagr", "vol", "sharpe0", "sharpe_tbill", "sortino0", "maxdd", "r2", "w_up"):
            assert computed[figure] == pytest.approx(published[label][figure], rel=1e-4, abs=1e-6), (label, figure)
