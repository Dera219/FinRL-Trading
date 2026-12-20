"""Tests for the zero-lookahead FinRL-X ML and DRL benchmark script and published outputs."""

from __future__ import annotations

import json

import pandas as pd
import pytest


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

    expected_ml_drl = {
        "FinRL-X ML Stock Selection (equal weight, quarterly PIT)",
        "FinRL-X ML Stock Selection (min-variance, quarterly PIT)",
        "FinRL-X Sector-Neutral ML (per-sector, quarterly PIT)",
        "FinRL-X ML Bucket Selection (Stacking/RF/GBM/XGB/LGBM, quarterly PIT)",
        "FinRL DRL Portfolio (PPO, walk-forward weekly)",
        "FinRL DRL Portfolio (A2C, walk-forward weekly)",
        "FinRL DRL Ensemble (rl_model.py best of A2C/PPO/DDPG)",
    }
    for cost_key in ("2bps", "10bps"):
        block = payload["costs"][cost_key]
        stats = block["stats"]
        duel = block["head_to_head_vs_live_v110"]
        assert len(stats) == 16
        assert ml_drl.LIVE_LABEL in stats and ml_drl.V100_LABEL in stats
        assert expected_ml_drl.issubset(stats)
        for row in stats.values():
            assert row["sessions"] == 980 and row["w_count"] == 951
        for label in expected_ml_drl:
            assert duel[label]["sharpe_compared"] == 951
            assert duel[label]["dd_beats"] == 0.0

    v110_2bps = payload["costs"]["2bps"]["stats"][ml_drl.LIVE_LABEL]
    assert v110_2bps["sharpe0"] == pytest.approx(10.198155, rel=1e-4)
    assert v110_2bps["maxdd"] == pytest.approx(0.0018858, rel=1e-3)
    assert v110_2bps["w_up"] == 1.0

    # results.md must match render_report(metrics.json) byte for byte, and --render-only must reproduce it.
    committed_report = report_path.read_text(encoding="utf-8")
    assert ml_drl.render_report(payload) == committed_report

    out_copy = tmp_path / "out"
    out_copy.mkdir()
    (out_copy / "metrics.json").write_text(metrics_path.read_text(encoding="utf-8"), encoding="utf-8")
    monkeypatch.setattr(ml_drl, "HERE", tmp_path)
    monkeypatch.setattr(ml_drl, "OUT", out_copy)
    assert ml_drl.main(["--render-only"]) == 0
    assert (tmp_path / "results.md").read_text(encoding="utf-8") == committed_report
