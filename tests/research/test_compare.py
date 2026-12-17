"""The comparison script: its simulator, its bill rate and its published numbers."""

from __future__ import annotations

import json
import sys
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

import src.strategies as strategies


@pytest.fixture
def week(compare, monkeypatch):
    """Five sessions; the window runs from the second to the fifth."""
    sessions = pd.to_datetime(["2024-01-05", "2024-01-08", "2024-01-09", "2024-01-10", "2024-01-11"])
    monkeypatch.setattr(compare, "WINDOW_START", sessions[1].date())
    monkeypatch.setattr(compare, "WINDOW_END", sessions[-1].date())
    return pd.DataFrame({"UP": [100.0, 110.0, 121.0, 133.1, 146.41], "FLAT": [50.0] * 5}, index=sessions)


def test_an_instruction_trades_at_the_next_close_and_earns_from_the_session_after(compare, week):
    equity, _ = compare.simulate(week, {week.index[0]: [("target", {"UP": 1.0})]}, cost_bps=0.0)
    # Known on the 5th, traded at the close of the 8th: the 8th's own +10% is not earned.
    assert equity.tolist() == pytest.approx([1.0, 1.0, 1.1, 1.21, 1.331])


def test_costs_are_charged_on_the_notional_traded_and_idle_cash_earns_nothing(compare, week):
    orders = {week.index[0]: [("target", {"UP": 0.5})], week.index[2]: [("zero", ["UP"])]}
    equity, turnover = compare.simulate(week, orders, cost_bps=10.0)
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


def test_another_cost_writes_to_its_own_folder_and_leaves_the_default_alone(compare, monkeypatch, tmp_path):
    monkeypatch.setattr(compare, "HERE", tmp_path)
    monkeypatch.setattr(compare, "OUT", tmp_path / "out")
    (tmp_path / "out" / "ar_run").mkdir(parents=True)
    for name in ("rotation_result.json", "runner_stdout.log"):
        (tmp_path / "out" / "ar_run" / name).write_text(name)
    assert compare.output_folder(compare.COST_BPS, rerun_rotation=False) == tmp_path / "out"
    other = compare.output_folder(7.5, rerun_rotation=False)
    assert other == tmp_path / "out_cost7.5"
    assert (other / "ar_run" / "rotation_result.json").read_text() == "rotation_result.json"
    assert compare.COST_BPS == 2.0
    assert compare.output_folder(2.0, rerun_rotation=False) == tmp_path / "out"


def test_prices_that_disagree_or_hide_a_split_stop_the_run(compare):
    index = pd.bdate_range("2024-01-01", periods=4)
    ours = pd.DataFrame({"SPY": [100.0, 101.0, 102.0, 103.0]}, index=index)
    stock = pd.Series([90.0, 91.0, 92.0, 93.0], index=index)
    joined, facts = compare.join_prices(ours, pd.DataFrame({"SPY": ours["SPY"], "ABC": stock}))
    assert list(joined.columns) == ["SPY", "ABC"] and facts["max_gap_between_downloads"] == 0.0
    with pytest.raises(SystemExit, match="disagree"):
        compare.join_prices(ours, pd.DataFrame({"SPY": ours["SPY"] * 1.001, "ABC": stock}))
    with pytest.raises(SystemExit, match="unadjusted"):
        compare.join_prices(ours, pd.DataFrame({"SPY": ours["SPY"], "ABC": [90.0, 91.0, 46.0, 46.5]}, index=index))


@pytest.mark.parametrize("fails", [False, True])
def test_a_rotation_run_is_parsed_and_only_a_good_one_is_kept(compare, monkeypatch, tmp_path, fails):
    def run_backtest(**_):
        print("[STOP-LOSS TRIGGERED] 2024-01-03: AAA, BBB")
        print("[FAST TRACK TRIGGERED] 2024-01-04")
        if fails:
            raise RuntimeError("no data")
        return [{"date": "2024-01-05", "weights": SimpleNamespace(weights={"AAA": 0.6, "BBB": 0.0}), "regime": "on"}]

    runner = SimpleNamespace(run_backtest=run_backtest)
    monkeypatch.setitem(sys.modules, "src.strategies.run_adaptive_rotation_strategy", runner)
    monkeypatch.setattr(strategies, "run_adaptive_rotation_strategy", runner, raising=False)
    result = compare.run_adaptive_rotation(rerun=True, out=tmp_path)
    assert (tmp_path / "ar_run" / "rotation_result.json").exists() is not fails
    if fails:
        assert "no data" in result["error"] and result["weekly"] == {} and result["stops"] == []
    else:
        assert result["weekly"] == {pd.Timestamp("2024-01-05"): {"AAA": 0.6}}
        assert result["stops"] == [(pd.Timestamp("2024-01-03"), ["AAA", "BBB"])]
        assert result["fast"] == [pd.Timestamp("2024-01-04")]


def test_the_report_refuses_a_field_it_does_not_know(compare):
    assert compare.fill_template("{{A}} and {{B}}", {"A": "1", "B": "2"}) == "1 and 2"
    with pytest.raises(SystemExit, match="MISSING"):
        compare.fill_template("{{A}} {{MISSING}}", {"A": "1"})
