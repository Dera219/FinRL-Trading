"""Tests for the zero-lookahead FinRL-X ML and DRL benchmark script and published outputs."""

from __future__ import annotations

import datetime as dt
import json

import numpy as np
import pandas as pd
import pytest

from src.strategies.defensive_carry.config import load_config


def test_quarter_to_tradedate_enforces_filing_lag(ml_drl):
    assert ml_drl.quarter_to_tradedate("2023-03-31") == "2023-06-01"
    assert ml_drl.quarter_to_tradedate("2023-06-30") == "2023-09-01"
    assert ml_drl.quarter_to_tradedate("2023-09-30") == "2023-12-01"
    assert ml_drl.quarter_to_tradedate("2023-12-31") == "2024-03-01"
    assert ml_drl.quarter_to_tradedate("2023-05-15") is None
    assert ml_drl.quarter_to_tradedate("bad") is None
    assert ml_drl.quarter_to_tradedate(None) is None


def test_pit_info_date_executes_on_or_after_tradedate_never_before(ml_drl, compare):
    sessions = pd.to_datetime(["2022-12-30", "2023-01-03", "2023-05-31", "2023-06-01", "2023-06-02"])
    prior = sessions[0]
    # A pre-window tradedate (e.g. 2022-09-30 -> 2022-12-01) anchors at the baseline session prior to WINDOW_START.
    assert ml_drl.pit_info_date("2022-12-01", sessions, prior) == pd.Timestamp("2022-12-30")
    # Q1 2023 (2023-03-31 -> 2023-06-01) maps to decision close 2023-05-31 so simulate() trades at close of 2023-06-01.
    info_dt = ml_drl.pit_info_date("2023-06-01", sessions, prior)
    assert info_dt == pd.Timestamp("2023-05-31")
    exec_pos = int(sessions.searchsorted(info_dt, side="right"))
    assert sessions[exec_pos] == pd.Timestamp("2023-06-01")


def test_rollout_unwrapped_preserves_full_trajectory_unlike_autoreset_vec_env(ml_drl):
    """Regression test for upstream rl_model._safe_DRL_prediction terminal auto-reset loss."""
    dates = pd.to_datetime(["2025-01-02", "2025-01-03", "2025-01-06", "2025-01-07"])
    rows = []
    for idx, day in enumerate(dates):
        for sym in ("AAA", "BBB"):
            rows.append({"date": day, "tic": sym, "step": idx})
    df = pd.DataFrame(rows).set_index("step")

    class FakePortfolioEnv:
        def __init__(self, frame):
            self.df = frame
            self.dates = sorted(frame["date"].unique())
            self.day = 0
            self.actions_memory = []
            self.returns_memory = []

        def reset(self):
            self.day = 0
            self.actions_memory = [[0.5, 0.5]]
            self.returns_memory = [0.0]
            return [0.0, 0.0], {}

        def step(self, action):
            self.day += 1
            total = float(sum(action))
            weights = [float(x) / total for x in action]
            self.actions_memory.append(weights)
            self.returns_memory.append(0.01 * self.day)
            terminal = self.day >= len(self.dates) - 1
            return weights, 0.0, terminal, False, {}

        def save_asset_memory(self):
            return pd.DataFrame({"date": self.dates[: len(self.returns_memory)], "daily_return": self.returns_memory})

        def save_action_memory(self):
            idx = self.dates[: len(self.actions_memory)]
            return pd.DataFrame(self.actions_memory, index=idx, columns=["AAA", "BBB"])

    class AutoResetVecWrapper:
        """Mimics Stable-Baselines3 DummyVecEnv auto-resetting on terminal step."""

        def __init__(self, inner):
            self.inner = inner

        def step(self, action):
            obs, reward, terminal, truncated, info = self.inner.step(action)
            if terminal or truncated:
                obs, _ = self.inner.reset()
            return obs, reward, [terminal], info

    class Policy:
        def predict(self, _obs, deterministic=True):
            assert deterministic is True
            return [0.8, 0.2], None

    # Upstream pattern: stepping through auto-resetting wrapper wipes memory on the terminal step.
    broken_env = FakePortfolioEnv(df)
    broken_env.reset()
    vec = AutoResetVecWrapper(broken_env)
    for _ in range(len(dates) - 1):
        act, _ = Policy().predict(None)
        _, _, dones, _ = vec.step(act)
        if dones[0]:
            break
    assert len(broken_env.save_action_memory()) == 1

    # Fixed pattern in benchmark.py: rollout_unwrapped preserves all 4 sessions.
    clean_env = FakePortfolioEnv(df)
    df_ret, df_act = ml_drl.rollout_unwrapped(Policy(), clean_env)
    assert len(df_act) == 4 and len(df_ret) == 4
    assert df_act.iloc[-1]["AAA"] == pytest.approx(0.8)
    assert df_act.iloc[-1]["BBB"] == pytest.approx(0.2)


def test_wrap_vol_target_over_reserve_enforces_zero_lookahead_and_partial_allocation(ml_drl):
    rng = np.random.default_rng(7)
    sessions = pd.bdate_range("2024-01-02", periods=90)
    rets_a = rng.normal(0.0005, 0.012, size=len(sessions))
    rets_b = rng.normal(0.0003, 0.015, size=len(sessions))
    closes = pd.DataFrame(
        {
            "AAA": 100.0 * np.cumprod(1.0 + rets_a),
            "BBB": 80.0 * np.cumprod(1.0 + rets_b),
            "BOXX": 105.0 * np.cumprod(np.full(len(sessions), 1.0 + 0.045 / 252.0)),
        },
        index=sessions,
    )
    cfg = load_config()
    w_start = sessions[65]
    w_end = sessions[85]
    prior = sessions[64]

    full_inst = {prior: [("target", {"AAA": 0.5, "BBB": 0.5})]}
    half_inst = {prior: [("target", {"AAA": 0.3, "BBB": 0.3})]}

    wrapped_full, sf_full = ml_drl.wrap_vol_target_over_reserve(
        full_inst, closes, cfg, ex_dates=None, window_start=w_start, window_end=w_end, daily_resize=True
    )
    wrapped_half, sf_half = ml_drl.wrap_vol_target_over_reserve(
        half_inst, closes, cfg, ex_dates=None, window_start=w_start, window_end=w_end, daily_resize=True
    )
    assert sf_half == pytest.approx(0.6 * sf_full, rel=1e-9)
    for items in wrapped_full.values():
        weights = items[0][1]
        assert sum(weights.values()) == pytest.approx(1.0 - cfg.cash_buffer, abs=1e-7)
        assert weights["BOXX"] > 0.80

    # Zero-lookahead check: shocking closes strictly after sessions[70] cannot change decisions up to sessions[70].
    shocked = closes.copy()
    shocked.iloc[71:, shocked.columns.get_loc("AAA")] *= 0.40
    wrapped_shocked, _ = ml_drl.wrap_vol_target_over_reserve(
        full_inst, shocked, cfg, ex_dates=None, window_start=w_start, window_end=w_end, daily_resize=True
    )
    for idx in range(64, 71):
        dt_key = sessions[idx]
        assert wrapped_shocked[dt_key] == wrapped_full[dt_key]

    with pytest.raises(ValueError, match="window bounds"):
        ml_drl.wrap_vol_target_over_reserve(
            full_inst, closes, cfg, window_start=sessions[0], window_end=w_end
        )
    with pytest.raises(ValueError, match="unsupported instruction kind"):
        ml_drl.wrap_vol_target_over_reserve(
            {prior: [("bogus", {})]}, closes, cfg, window_start=w_start, window_end=w_end
        )


def test_wrap_vol_target_over_reserve_steps_aside_on_reserve_ex_dividend(ml_drl):
    rng = np.random.default_rng(11)
    sessions = pd.bdate_range("2024-03-01", periods=80)
    closes = pd.DataFrame(
        {
            "AAA": 50.0 * np.cumprod(1.0 + rng.normal(0.0004, 0.01, size=len(sessions))),
            "BOXX": 106.0 * np.cumprod(np.full(len(sessions), 1.0 + 0.045 / 252.0)),
        },
        index=sessions,
    )
    cfg = load_config()
    w_start = sessions[65]
    w_end = sessions[75]
    prior = sessions[64]
    ex_day = dt.date.fromisoformat(sessions[70].strftime("%Y-%m-%d"))
    ex_dates = {"BOXX": {ex_day}}
    inst = {prior: [("target", {"AAA": 1.0})], sessions[72]: [("zero", ["AAA"])]}

    for daily_flag in (True, False):
        wrapped, _ = ml_drl.wrap_vol_target_over_reserve(
            inst,
            closes,
            cfg,
            ex_dates=ex_dates,
            window_start=w_start,
            window_end=w_end,
            daily_resize=daily_flag,
        )
        # Decision at sessions[68] trades at close of sessions[69], which holds into ex_day = sessions[70].
        assert wrapped[sessions[68]][0][1]["BOXX"] == 0.0
        # Decision at sessions[69] trades at close of sessions[70] (after the ex-dividend open), restoring BOXX.
        assert wrapped[sessions[69]][0][1]["BOXX"] > 0.80
    # After zeroing AAA at sessions[72], reserve absorbs the full non-buffer portfolio.
    assert wrapped[sessions[72]][0][1] == {"BOXX": pytest.approx(1.0 - cfg.cash_buffer)}


def test_mean_l1_from_uniform_measures_distance_from_equal_weight(ml_drl):
    universe = ["A", "B", "C", "D"]
    t0 = pd.Timestamp("2025-01-02")
    t1 = pd.Timestamp("2025-01-03")
    assert ml_drl.mean_l1_from_uniform({}, universe) == 0.0
    assert ml_drl.mean_l1_from_uniform({t0: [("target", {"A": 1.0})]}, []) == 0.0
    uniform_inst = {t0: [("target", dict.fromkeys(universe, 0.25))]}
    assert ml_drl.mean_l1_from_uniform(uniform_inst, universe) == pytest.approx(0.0, abs=1e-12)
    concentrated_inst = {
        t0: [("target", {"A": 1.0})],
        t1: [("target", dict.fromkeys(universe, 0.25))],
    }
    assert ml_drl.mean_l1_from_uniform(concentrated_inst, universe) == pytest.approx(0.75, abs=1e-12)


def test_published_ml_drl_metrics_and_report_are_consistent_and_reproducible(ml_drl, tmp_path, monkeypatch):
    metrics_path = ml_drl.OUT / "metrics.json"
    report_path = ml_drl.HERE / "results.md"
    assert metrics_path.exists() and report_path.exists()

    payload = json.loads(metrics_path.read_text(encoding="utf-8"))
    assert payload["probe"] == {
        "ml_strategy": "imports",
        "ml_bucket_selection": "imports",
        "rl_model": "imports",
        "fundamental_portfolio_drl": "imports",
    }
    assert len(payload["universe_25"]) == 25
    assert set(payload["costs"]) == {"2bps", "10bps"}
    assert set(payload["vol_matched_025"]) == {"2bps", "10bps"}
    assert set(payload["drl_l1_from_uniform_25"]) == {"ppo", "a2c", "ensemble"}
    assert payload["drl_l1_from_uniform_25"]["ppo"] < 0.01
    assert payload["drl_l1_from_uniform_25"]["ensemble"] > 0.30

    expected_ml_drl = {
        "FinRL-X ML Stock Selection (equal weight, quarterly PIT)",
        "FinRL-X ML Stock Selection (min-variance, quarterly PIT)",
        "FinRL-X Sector-Neutral ML (per-sector, quarterly PIT)",
        "FinRL-X ML Bucket Selection (Stacking/RF/GBM/XGB/LGBM, quarterly PIT)",
        "FinRL DRL Portfolio (PPO, walk-forward weekly)",
        "FinRL DRL Portfolio (A2C, walk-forward weekly)",
        "FinRL DRL Ensemble (rl_model.py best of A2C/PPO/DDPG)",
    }
    expected_vol_matched = {
        ml_drl.LIVE_LABEL,
        "BOXX + 0.25% vol FinRL DRL Ensemble",
        "BOXX + 0.25% vol FinRL DRL PPO",
        "BOXX + 0.25% vol FinRL DRL A2C",
        "BOXX + 0.25% vol FinRL-X ML Stock Selection (equal weight, PIT)",
        "BOXX + 0.25% vol Equal-weight 25 single stocks",
        "BOXX + 0.25% vol SPY",
        "BOXX alone",
    }
    for cost_key in ("2bps", "10bps"):
        block = payload["costs"][cost_key]
        stats = block["stats"]
        duel = block["head_to_head_vs_live_v110"]
        assert len(stats) == 17
        assert ml_drl.LIVE_LABEL in stats and ml_drl.V100_LABEL in stats and ml_drl.EW25_LABEL in stats
        assert expected_ml_drl.issubset(stats)
        for row in stats.values():
            assert row["sessions"] == 980 and row["w_count"] == 951
        for label in expected_ml_drl:
            assert duel[label]["sharpe_compared"] == 951
            assert duel[label]["dd_beats"] == 0.0

        vblock = payload["vol_matched_025"][cost_key]
        vstats = vblock["stats"]
        vduel = vblock["head_to_head_vs_live_v110"]
        assert set(vstats) == expected_vol_matched
        for row in vstats.values():
            assert row["sessions"] == 980 and row["w_count"] == 951
        assert len(vduel) == 7

    v110_2bps = payload["costs"]["2bps"]["stats"][ml_drl.LIVE_LABEL]
    assert v110_2bps["sharpe0"] == pytest.approx(10.198155, rel=1e-4)
    assert v110_2bps["maxdd"] == pytest.approx(0.0018858, rel=1e-3)
    assert v110_2bps["w_up"] == 1.0

    # Equal-weight 25 control matches DRL PPO and DRL Ensemble at 2 bps, both raw and vol-matched.
    ew25_2bps = payload["costs"]["2bps"]["stats"][ml_drl.EW25_LABEL]
    ppo_2bps = payload["costs"]["2bps"]["stats"]["FinRL DRL Portfolio (PPO, walk-forward weekly)"]
    assert abs(ew25_2bps["sharpe0"] - ppo_2bps["sharpe0"]) < 0.01

    vew25_2bps = payload["vol_matched_025"]["2bps"]["stats"]["BOXX + 0.25% vol Equal-weight 25 single stocks"]
    vppo_2bps = payload["vol_matched_025"]["2bps"]["stats"]["BOXX + 0.25% vol FinRL DRL PPO"]
    assert abs(vew25_2bps["sharpe0"] - vppo_2bps["sharpe0"]) < 0.005

    # results.md must match render_report(metrics.json) byte for byte, and --render-only must reproduce it.
    committed_report = report_path.read_text(encoding="utf-8")
    assert "\u2014" not in committed_report and ";" not in committed_report
    assert ml_drl.render_report(payload) == committed_report

    out_copy = tmp_path / "out"
    out_copy.mkdir()
    (out_copy / "metrics.json").write_text(metrics_path.read_text(encoding="utf-8"), encoding="utf-8")
    monkeypatch.setattr(ml_drl, "HERE", tmp_path)
    monkeypatch.setattr(ml_drl, "OUT", out_copy)
    assert ml_drl.main(["--render-only"]) == 0
    assert (tmp_path / "results.md").read_text(encoding="utf-8") == committed_report
