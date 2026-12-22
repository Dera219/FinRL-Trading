"""Zero-lookahead benchmark of the four FinRL-X ML and DRL modules against Defensive Carry.

    # in an isolated Python 3.11 venv with requirements-lock.txt,
    # research/comparison/requirements.txt, and research/ml_drl_benchmark/requirements.txt:
    python research/ml_drl_benchmark/benchmark.py

    # regenerate results.md offline from committed ./out/metrics.json using only requirements-lock.txt:
    python research/ml_drl_benchmark/benchmark.py --render-only

Evaluates both the live Defensive Carry v1.1.0 setting (0.25% volatility target,
fingerprint cb0ab0eaf890) and the earlier v1.0.0 setting (0.50% volatility target,
fingerprint 71b014db16d8) alongside every shipped FinRL-X rule, ML, and DRL module
on the exact comparison window (2022-12-30 baseline through 2026-11-27, 980 sessions,
951 overlapping 30-session contest windows) at both 2 bps and 10 bps transaction costs,
both unscaled (100% equity) and wrapped inside the identical v1.1.0 0.25% volatility-target
BOXX reserve risk overlay.

Heavy ML and DRL packages (scikit-learn, lightgbm, xgboost, torch, stable-baselines3,
finrl) are imported lazily inside the training steps so the pure point-in-time helpers,
the DRL terminal-step rollout fix, the modular risk-overlay wrapper, and the published
metrics/report check can run in CI under requirements-lock.txt alone.
"""

# ruff: noqa: E402  (the import path is set before repository modules are imported)
from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import argparse
import contextlib
import importlib.machinery
import io
import json
import logging
import os
import random
import tempfile
import types
import warnings
from pathlib import Path
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
REPO = Path(os.environ.get("FINRL_REPO", HERE.parents[1])).resolve()
OUT = HERE / "out"
for idx, entry in enumerate((REPO, REPO / "src", REPO / "src" / "strategies")):
    text = str(entry)
    if text not in sys.path:
        sys.path.insert(idx, text)

from research.comparison.compare import (
    WINDOW_END,
    WINDOW_START,
    head_to_head,
    join_prices,
    load_dc_data,
    load_rotation_closes,
    load_tbill_13w,
    markdown,
    measure,
    momentum_step,
    month_end_info_dates,
    num,
    pct,
    probe_ml_strategies,
    reference_step,
    rotation_step,
    simulate,
    tbill_daily,
)
from research.shared import study_config
from src.strategies.base_strategy import StrategyConfig
from src.strategies.defensive_carry.backtest import run_backtest
from src.strategies.defensive_carry.config import DefensiveCarryConfig, load_config
from src.strategies.defensive_carry.risk import ex_dividend_blocked, volatility_target_fraction
from src.strategies.defensive_carry.signals import portfolio_volatility
from src.strategies.defensive_carry.strategy import DefensiveCarryStrategy

LIVE_LABEL = "Defensive Carry v1.1.0 (live 0.25% vol, cb0ab0eaf890)"
V100_LABEL = "Defensive Carry v1.0.0 (0.50% vol, 71b014db16d8)"
EW25_LABEL = "Equal-weight 25 single stocks (monthly rebalance)"

QUARTER_TO_TRADEDATE_MAP: Dict[str, Tuple[str, int]] = {
    "03-31": ("06-01", 0),
    "06-30": ("09-01", 0),
    "09-30": ("12-01", 0),
    "12-31": ("03-01", 1),
}

GICS_NUM_TO_BUCKET: Dict[str, str] = {
    "45": "growth_tech",
    "50": "growth_tech",
    "25": "cyclical",
    "40": "cyclical",
    "20": "cyclical",
    "10": "real_assets",
    "15": "real_assets",
    "60": "real_assets",
    "35": "defensive",
    "30": "defensive",
    "55": "defensive",
}


def quarter_to_tradedate(datadate_str: object) -> Optional[str]:
    """Point-in-time filing lag used by ml_bucket_selection.datadate_to_tradedate.

    Maps Q1 (03-31) to 06-01, Q2 (06-30) to 09-01, Q3 (09-30) to 12-01, and
    Q4 (12-31) to 03-01 of the following year so quarterly fundamentals are
    never traded before their SEC filing window closes.
    """
    if not isinstance(datadate_str, str) or len(datadate_str) < 10:
        return None
    try:
        year = int(datadate_str[:4])
    except ValueError:
        return None
    mapping = QUARTER_TO_TRADEDATE_MAP.get(datadate_str[5:10])
    if mapping is None:
        return None
    target_mmdd, year_add = mapping
    return f"{year + year_add}-{target_mmdd}"


def pit_info_date(pit_td_str: str, sessions: pd.DatetimeIndex, prior: pd.Timestamp) -> pd.Timestamp:
    """Decision close strictly before the first session on or after ``pit_td_str``.

    Because ``compare.simulate`` executes an instruction dated ``d`` at the close of
    the first session strictly after ``d``, mapping ``pit_td_str`` to ``sessions[pos - 1]``
    executes the quarterly rebalance at the close of ``sessions[pos] >= pit_td_str``
    and earns returns starting the session after that.
    """
    td = pd.Timestamp(pit_td_str)
    if td <= pd.Timestamp(WINDOW_START):
        return prior
    pos = int(sessions.searchsorted(td, side="left"))
    pos = max(1, min(pos, len(sessions) - 1))
    return sessions[pos - 1]


def rollout_unwrapped(model: Any, env: Any) -> Tuple[pd.DataFrame, pd.DataFrame]:
    """Roll out a trained SB3 policy on raw StockPortfolioEnv without DummyVecEnv reset loss.

    Upstream ``rl_model._safe_DRL_prediction`` and ``fundamental_portfolio_drl._safe_DRL_prediction``
    step through ``DummyVecEnv`` and call ``save_action_memory`` after ``dones[0]`` is True,
    by which point ``DummyVecEnv`` has already called ``env.reset()`` and wiped ``actions_memory``
    and ``asset_memory`` back to a single initial row. Stepping the unwrapped environment stops
    at ``terminal`` before any auto-reset occurs.
    """
    obs, _ = env.reset()
    n_unique = len(env.df.index.unique())
    for _ in range(n_unique - 1):
        action, _ = model.predict(obs, deterministic=True)
        obs, _, terminal, _, _ = env.step(action)
        if terminal:
            break
    return env.save_asset_memory(), env.save_action_memory()


def wrap_vol_target_over_reserve(
    raw_inst: Mapping[pd.Timestamp, List[Tuple[str, Any]]],
    closes: pd.DataFrame,
    cfg: DefensiveCarryConfig,
    ex_dates: Optional[Mapping[str, Iterable[Any]]] = None,
    window_start: Any = WINDOW_START,
    window_end: Any = WINDOW_END,
    daily_resize: bool = True,
) -> Tuple[Dict[pd.Timestamp, List[Tuple[str, Dict[str, float]]]], float]:
    """Compose any sleeve instruction stream with Defensive Carry's BOXX + target_vol overlay.

    Exercises FinRL-X's modular pipeline contract ``w_t = R_t(sleeve_t)`` without lookahead:
    at each decision close ``d`` (every session when ``daily_resize`` is True, matching
    ``DefensiveCarryStrategy.decide``, or on sleeve rebalance and reserve ex-dividend dates
    when False), realized sleeve volatility is estimated strictly from closes up to ``d`` via
    ``signals.portfolio_volatility`` (``max(20d, 60d)``), scaled to ``cfg.target_vol`` up to
    ``cfg.max_sleeve`` (respecting any partial allocation when ``sum(weights) < 1``), and paired
    with ``cfg.reserve_symbol`` at ``1 - cfg.cash_buffer - sleeve_fraction`` (stepping the
    reserve aside the session before any reserve ex-dividend date). Returns
    ``(wrapped_instructions, mean_sleeve_fraction)``.
    """
    sessions = closes.index
    first = int(sessions.searchsorted(pd.Timestamp(window_start)))
    last = int(sessions.searchsorted(pd.Timestamp(window_end)))
    if first < 1 or last >= len(sessions):
        raise ValueError("window bounds require at least one prior session inside closes")

    all_syms = sorted(
        {
            str(sym)
            for items in raw_inst.values()
            for kind, body in items
            if kind == "target"
            for sym in body
        }
    )
    rets_all = closes[all_syms].pct_change() if all_syms else pd.DataFrame(index=sessions)

    raw_by_pos: Dict[int, Dict[str, float]] = {}
    for info_d in sorted(pd.Timestamp(d) for d in raw_inst):
        exec_pos = int(sessions.searchsorted(info_d, side="right"))
        if exec_pos > last:
            continue
        dec_pos = max(first - 1, exec_pos - 1)
        weights = dict(raw_by_pos.get(dec_pos, {}))
        for kind, body in raw_inst[info_d]:
            if kind == "target":
                weights = {str(k): float(v) for k, v in body.items() if float(v) > 0.0}
            elif kind == "zero":
                for k in body:
                    weights.pop(str(k), None)
            else:
                raise ValueError(f"unsupported instruction kind: {kind}")
        raw_by_pos[dec_pos] = weights

    wrapped: Dict[pd.Timestamp, List[Tuple[str, Dict[str, float]]]] = {}
    current_raw: Dict[str, float] = {}
    sleeve_fractions: List[float] = []

    for dec_pos in range(first - 1, last):
        updated = dec_pos in raw_by_pos
        if updated:
            current_raw = raw_by_pos[dec_pos]

        after_trade_date = sessions[dec_pos + 2].date() if (dec_pos + 2) < len(sessions) else None
        blocked = (
            ex_dividend_blocked(ex_dates, after_trade_date)
            if (cfg.skip_ex_dividend and after_trade_date is not None)
            else set()
        )
        reserve_blocked = bool(cfg.reserve_symbol and cfg.reserve_symbol in blocked)

        prev_after_date = sessions[dec_pos + 1].date()
        prev_blocked = ex_dividend_blocked(ex_dates, prev_after_date) if cfg.skip_ex_dividend else set()
        reserve_was_blocked = bool(cfg.reserve_symbol and cfg.reserve_symbol in prev_blocked)

        if current_raw:
            s_weights = pd.Series(current_raw, dtype=float)
            s_total = float(s_weights.sum())
            if s_total > 0.0:
                s_norm = s_weights / s_total
                hist_rets = rets_all.iloc[: dec_pos + 1]
                est_vol = portfolio_volatility(hist_rets, s_norm, cfg.vol_window_short, cfg.vol_window_long)
                vol_frac = volatility_target_fraction(est_vol, cfg.target_vol, cfg.max_sleeve)
                allocated = min(1.0, s_total)
                sleeve_frac = min(cfg.max_sleeve, vol_frac * allocated)
                final_w = {
                    str(sym): float(s_norm[sym] * sleeve_frac)
                    for sym in s_norm.index
                    if float(s_norm[sym] * sleeve_frac) > 1e-8
                }
            else:
                sleeve_frac = 0.0
                final_w = {}
        else:
            sleeve_frac = 0.0
            final_w = {}

        sleeve_fractions.append(sleeve_frac)
        if (
            not daily_resize
            and not updated
            and not reserve_blocked
            and not reserve_was_blocked
            and dec_pos > (first - 1)
        ):
            continue

        if cfg.reserve_symbol:
            final_w[cfg.reserve_symbol] = (
                0.0 if reserve_blocked else max(0.0, 1.0 - cfg.cash_buffer - sleeve_frac)
            )
        wrapped[sessions[dec_pos]] = [("target", final_w)]

    mean_sf = float(np.mean(sleeve_fractions)) if sleeve_fractions else 0.0
    return wrapped, mean_sf


def mean_l1_from_uniform(
    inst: Mapping[pd.Timestamp, List[Tuple[str, Any]]], universe: Sequence[str]
) -> float:
    """Mean L1 distance ``sum_i |w_i - 1/N|`` of target weight vectors from uniform 1/N."""
    n = len(universe)
    if n == 0 or not inst:
        return 0.0
    target_u = 1.0 / float(n)
    dists: List[float] = []
    for items in inst.values():
        for kind, body in items:
            if kind == "target":
                vec = np.array([float(body.get(sym, 0.0)) for sym in universe], dtype=float)
                dists.append(float(np.sum(np.abs(vec - target_u))))
    return float(np.mean(dists)) if dists else 0.0


class _QuietTqdm:
    def __init__(self, iterable: Any = None, *_args: Any, **_kwargs: Any) -> None:
        self._iterable = iterable

    def __iter__(self):
        return iter(self._iterable or ())

    @staticmethod
    def write(_text: str, file: Any = None, end: str = "\n") -> None:
        return None


def _prepare_ml_drl_environment(seed: int = 42) -> Tuple[Any, Any]:
    """Configure single-thread BLAS/OpenMP and import torch + joblib lazily."""
    warnings.filterwarnings("ignore")
    for var in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "VECLIB_MAXIMUM_THREADS"):
        os.environ[var] = "1"
    os.environ["TF_CPP_MIN_LOG_LEVEL"] = "2"

    import joblib
    import torch

    torch.set_num_threads(1)
    random.seed(seed)
    np.random.seed(seed)
    torch.manual_seed(seed)

    if "tqdm" not in sys.modules:
        tqdm_mod = types.ModuleType("tqdm")
        tqdm_mod.__spec__ = importlib.machinery.ModuleSpec("tqdm", None)
        tqdm_mod.tqdm = _QuietTqdm  # type: ignore[attr-defined]
        sys.modules["tqdm"] = tqdm_mod

    py_ver = f"python{sys.version_info.major}.{sys.version_info.minor}"
    finrl_site = Path(sys.prefix) / "lib" / py_ver / "site-packages" / "finrl"
    if finrl_site.exists() and "finrl" not in sys.modules:
        finrl_pkg = types.ModuleType("finrl")
        finrl_pkg.__path__ = [str(finrl_site)]
        spec = importlib.machinery.ModuleSpec("finrl", None, is_package=True)
        spec.submodule_search_locations = [str(finrl_site)]
        finrl_pkg.__spec__ = spec
        sys.modules["finrl"] = finrl_pkg

    return joblib, torch


def load_pit_fundamentals(allowed_tickers: Sequence[str]) -> pd.DataFrame:
    """Load fundamental_data_full.csv restricted to symbols with complete daily bars."""
    df = pd.read_csv(REPO / "data" / "fundamental_data_full.csv")
    df = df[df["ticker"].isin(set(allowed_tickers))].copy()
    df["tic"] = df["ticker"]
    df["gvkey"] = df["ticker"]
    df["pit_tradedate"] = df["datadate"].astype(str).map(quarter_to_tradedate)
    return df[df["pit_tradedate"].notna()].sort_values(["datadate", "gvkey"]).reset_index(drop=True)


def run_ml_strategies(
    fund: pd.DataFrame, sessions: pd.DatetimeIndex, prior: pd.Timestamp
) -> Dict[str, Tuple[Dict[pd.Timestamp, list], str]]:
    """Run MLStockSelectionStrategy, SectorNeutralMLStrategy, and ml_bucket_selection point-in-time."""
    from src.strategies.ml_bucket_selection import (
        FEATURE_COLS,
        MOMENTUM_COLS,
        SECTOR_TO_BUCKET,
        datadate_to_tradedate,
        run_bucket,
    )
    from src.strategies.ml_strategy import MLStockSelectionStrategy, SectorNeutralMLStrategy

    quarters = sorted(q for q in fund["datadate"].unique() if "2022-09-30" <= str(q) <= "2026-03-31")
    ml_eq_inst: Dict[pd.Timestamp, list] = {}
    ml_mv_inst: Dict[pd.Timestamp, list] = {}
    sec_eq_inst: Dict[pd.Timestamp, list] = {}
    bucket_inst: Dict[pd.Timestamp, list] = {}

    base_ml = MLStockSelectionStrategy(StrategyConfig(name="ML Stock Selection"))
    sec_ml = SectorNeutralMLStrategy(StrategyConfig(name="Sector Neutral ML"))
    # Upstream BaseStrategy.__init__ omits self.logger, while MLStockSelectionStrategy.generate_weights calls it.
    base_ml.logger = logging.getLogger("finrl_bench.ml")
    sec_ml.logger = logging.getLogger("finrl_bench.sec_ml")

    bdf_all = fund.sort_values(["tic", "datadate"]).copy()
    bdf_all["adj_close_q"] = pd.to_numeric(bdf_all["adj_close_q"], errors="coerce")
    bdf_all["trade_price"] = pd.to_numeric(bdf_all["trade_price"], errors="coerce")
    bdf_all["ret_1q"] = bdf_all.groupby("tic")["trade_price"].pct_change(1)
    bdf_all["ret_4q"] = bdf_all.groupby("tic")["trade_price"].pct_change(4)
    for src_col, dst_col in (
        ("EPS", "eps_chg"),
        ("roe", "roe_chg"),
        ("gross_margin", "gm_chg"),
        ("operating_margin", "om_chg"),
    ):
        bdf_all[src_col] = pd.to_numeric(bdf_all[src_col], errors="coerce")
        bdf_all[dst_col] = bdf_all.groupby("tic")[src_col].diff()
    bdf_all["ret_accel"] = bdf_all["ret_1q"] - bdf_all["ret_4q"] / 4.0
    bdf_all["bucket"] = bdf_all["gsector"].astype(str).str.lower().map(SECTOR_TO_BUCKET)

    unmapped = bdf_all["bucket"].isna()
    if unmapped.any():
        cleaned = bdf_all.loc[unmapped, "gsector"].map(
            lambda v: str(int(float(v))) if pd.notna(v) and str(v).replace(".", "").isdigit() else str(v).lower()
        )
        bdf_all.loc[unmapped, "bucket"] = cleaned.map(GICS_NUM_TO_BUCKET)

    ml_models_chosen: List[str] = []
    for quarter in quarters:
        pit_td = datadate_to_tradedate(str(quarter))
        if pit_td is None or pd.Timestamp(pit_td) > pd.Timestamp(WINDOW_END):
            continue
        info_dt = pit_info_date(pit_td, sessions, prior)

        sub = fund[fund["datadate"] <= quarter].copy()
        sub.loc[sub["datadate"] == quarter, "y_return"] = np.nan

        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            res_eq = base_ml.generate_weights(
                {"fundamentals": sub},
                test_quarters=4,
                top_quantile=0.75,
                prediction_mode="single",
                weight_method="equal",
            )
            res_mv = base_ml.generate_weights(
                {"fundamentals": sub},
                test_quarters=4,
                top_quantile=0.75,
                prediction_mode="single",
                weight_method="min_variance",
                lookback_periods=8,
            )
            res_sec = sec_ml.generate_weights(
                {"fundamentals": sub},
                test_quarters=4,
                top_quantile=0.60,
                prediction_mode="single",
                weight_method="equal",
            )

        if len(res_eq.weights) > 0:
            weights = {str(r["gvkey"]): float(r["weight"]) for _, r in res_eq.weights.iterrows() if r["weight"] > 0}
            if weights:
                ml_eq_inst[info_dt] = [("target", weights)]
                if res_eq.metadata.get("model_name"):
                    ml_models_chosen.append(str(res_eq.metadata["model_name"]))
        if len(res_mv.weights) > 0:
            weights = {str(r["gvkey"]): float(r["weight"]) for _, r in res_mv.weights.iterrows() if r["weight"] > 0}
            if weights:
                ml_mv_inst[info_dt] = [("target", weights)]
        if len(res_sec.weights) > 0:
            weights = {str(r["gvkey"]): float(r["weight"]) for _, r in res_sec.weights.iterrows() if r["weight"] > 0}
            if weights:
                sec_eq_inst[info_dt] = [("target", weights)]

        bsub = bdf_all[(bdf_all["datadate"] <= quarter) & (bdf_all["bucket"].notna())].copy()
        bsub.loc[bsub["datadate"] == quarter, "y_return"] = np.nan
        feats = [c for c in FEATURE_COLS + MOMENTUM_COLS if c in bsub.columns]
        for col in feats:
            bsub[col] = pd.to_numeric(bsub[col], errors="coerce")
        medians = bsub[feats].median()
        bsub[feats] = bsub[feats].fillna(medians).replace([np.inf, -np.inf], np.nan).fillna(0.0)
        for col in feats:
            p01, p99 = bsub[col].quantile(0.01), bsub[col].quantile(0.99)
            bsub[col] = bsub[col].clip(lower=p01, upper=p99)
        prev_qs = sorted(d for d in bsub["datadate"].unique() if d < quarter)
        if len(prev_qs) >= 6:
            val_cut = str(prev_qs[-1])
            picks: List[str] = []
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                for bname in ("growth_tech", "cyclical", "real_assets", "defensive"):
                    part = bsub[bsub["bucket"] == bname].copy()
                    preds, _, _ = run_bucket(bname, part, feats, val_cutoff=val_cut, val_quarters=3)
                    if len(preds) > 0:
                        q_preds = preds[preds["datadate"] == quarter]
                        top_b = q_preds.sort_values("predicted_return", ascending=False).head(2)
                        picks.extend(top_b["tic"].astype(str).tolist())
            if picks:
                uniq = sorted(set(picks))
                bucket_inst[info_dt] = [("target", {t: 1.0 / len(uniq) for t in uniq})]

    models_note = ",".join(sorted(set(ml_models_chosen))) or "rf/gbm/lgbm/xgb"
    out = {
        "FinRL-X ML Stock Selection (equal weight, quarterly PIT)": (
            ml_eq_inst,
            f"{len(ml_eq_inst)} quarterly rebalances, models={models_note}",
        ),
        "FinRL-X ML Stock Selection (min-variance, quarterly PIT)": (
            ml_mv_inst,
            f"{len(ml_mv_inst)} quarterly rebalances, SLSQP min-var",
        ),
    }
    if sec_eq_inst:
        out["FinRL-X Sector-Neutral ML (per-sector, quarterly PIT)"] = (
            sec_eq_inst,
            f"{len(sec_eq_inst)} quarterly rebalances",
        )
    if bucket_inst:
        out["FinRL-X ML Bucket Selection (Stacking/RF/GBM/XGB/LGBM, quarterly PIT)"] = (
            bucket_inst,
            f"{len(bucket_inst)} quarterly rebalances, top-2/bucket",
        )
    return out


def build_drl_feature_frame(ar_dir: Path, tickers: Sequence[str]) -> pd.DataFrame:
    """Build FinRL StockPortfolioEnv technical indicators + 252-session rolling covariance table."""
    from finrl.meta.preprocessor.preprocessors import FeatureEngineer

    parts = []
    for sym in sorted(tickers):
        frame = pd.read_csv(ar_dir / f"{sym}_daily.csv")
        frame["tic"] = sym
        parts.append(frame[["date", "open", "high", "low", "close", "volume", "tic"]])
    raw = pd.concat(parts, ignore_index=True)
    raw["date"] = pd.to_datetime(raw["date"]).dt.strftime("%Y-%m-%d")

    counts = raw.groupby("date")["tic"].nunique()
    full_dates = set(counts[counts == len(tickers)].index)
    raw = raw[raw["date"].isin(full_dates)].sort_values(["date", "tic"]).reset_index(drop=True)

    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
        engineer = FeatureEngineer(use_technical_indicator=True, use_turbulence=False, user_defined_feature=False)
        processed = engineer.preprocess_data(raw)

    processed = processed.sort_values(["date", "tic"]).reset_index(drop=True)
    pivot_close = processed.pivot_table(index="date", columns="tic", values="close").sort_index()
    rets = pivot_close.pct_change()
    unique_dates = list(pivot_close.index)
    lookback = 252
    cov_rows = [
        {"date": unique_dates[idx], "cov_list": rets.iloc[idx - lookback + 1 : idx + 1].cov().to_numpy()}
        for idx in range(lookback, len(unique_dates))
    ]
    merged = processed.merge(pd.DataFrame(cov_rows), on="date", how="inner")
    merged = merged.sort_values(["date", "tic"]).reset_index(drop=True)
    merged.index = merged["date"].factorize()[0]
    return merged


def run_drl_strategies(
    ar_dir: Path, tickers: Sequence[str], work_dir: Path
) -> Dict[str, Tuple[Dict[pd.Timestamp, list], str]]:
    """Annual walk-forward FinRL DRL (A2C, PPO, and validation-selected A2C/PPO/DDPG ensemble)."""
    from finrl import config as finrl_config
    from finrl.agents.stablebaselines3.models import DRLAgent
    from finrl.meta.env_portfolio_allocation.env_portfolio import StockPortfolioEnv
    from finrl.meta.preprocessor.preprocessors import data_split

    (work_dir / "results").mkdir(parents=True, exist_ok=True)
    df = build_drl_feature_frame(ar_dir, tickers)
    stock_dim = len(tickers)
    indicators = [c for c in finrl_config.INDICATORS if c in df.columns]
    env_kwargs = {
        "hmax": 100,
        "initial_amount": 100000,
        "transaction_cost_pct": 0.0002,
        "state_space": stock_dim,
        "stock_dim": stock_dim,
        "tech_indicator_list": indicators,
        "action_space": stock_dim,
        "reward_scaling": 1e-4,
    }
    folds = (
        ("2019-01-01", "2022-01-03", "2022-12-30", "2024-01-03"),
        ("2020-01-02", "2023-01-03", "2024-01-02", "2025-01-03"),
        ("2021-01-04", "2024-01-02", "2025-01-02", "2026-01-05"),
        ("2022-01-03", "2025-01-02", "2026-01-02", "2026-12-02"),
    )

    inst_by_algo: Dict[str, Dict[pd.Timestamp, list]] = {"a2c": {}, "ppo": {}, "best": {}}
    best_picks: List[str] = []

    prev_cwd = Path.cwd()
    os.chdir(work_dir)
    try:
        for train_start, val_start, trade_start, trade_end in folds:
            train_df = data_split(df, train_start, val_start)
            val_df = data_split(df, val_start, trade_start)
            trade_df = data_split(df, trade_start, trade_end)

            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                e_train = StockPortfolioEnv(df=train_df, **env_kwargs)
                sb_train, _ = e_train.get_sb_env()
                agent = DRLAgent(env=sb_train)

                m_a2c = agent.train_model(
                    model=agent.get_model(
                        "a2c",
                        model_kwargs={"n_steps": 5, "ent_coef": 0.005, "learning_rate": 2e-4},
                        verbose=0,
                        seed=42,
                    ),
                    tb_log_name="a2c",
                    total_timesteps=10000,
                )
                m_ppo = agent.train_model(
                    model=agent.get_model(
                        "ppo",
                        model_kwargs={"n_steps": 512, "ent_coef": 0.005, "learning_rate": 1e-4, "batch_size": 64},
                        verbose=0,
                        seed=42,
                    ),
                    tb_log_name="ppo",
                    total_timesteps=10000,
                )
                m_ddpg = agent.train_model(
                    model=agent.get_model(
                        "ddpg",
                        model_kwargs={"batch_size": 64, "buffer_size": 20000, "learning_rate": 1e-3},
                        verbose=0,
                        seed=42,
                    ),
                    tb_log_name="ddpg",
                    total_timesteps=6000,
                )

                val_scores: Dict[str, float] = {}
                for name, mdl in (("a2c", m_a2c), ("ppo", m_ppo), ("ddpg", m_ddpg)):
                    e_val = StockPortfolioEnv(df=val_df, **env_kwargs)
                    df_ret, _ = rollout_unwrapped(mdl, e_val)
                    val_scores[name] = float((1.0 + df_ret["daily_return"]).prod())

                best_name = max(val_scores, key=lambda key: val_scores[key])
                year_lbl = "2023" if trade_start.startswith("2022") else trade_start[:4]
                best_picks.append(f"{year_lbl}:{best_name.upper()}")
                models_map = {
                    "a2c": m_a2c,
                    "ppo": m_ppo,
                    "best": {"a2c": m_a2c, "ppo": m_ppo, "ddpg": m_ddpg}[best_name],
                }

                for key, mdl in models_map.items():
                    e_trade = StockPortfolioEnv(df=trade_df, **env_kwargs)
                    _, df_act = rollout_unwrapped(mdl, e_trade)
                    dates = list(pd.to_datetime(df_act.index))
                    for step_idx in range(1, len(df_act)):
                        info_d = dates[step_idx - 1]
                        if step_idx == 1 or info_d.weekday() == 4 or (dates[step_idx] - info_d).days >= 3:
                            row = df_act.iloc[step_idx]
                            total = float(row.sum())
                            if np.isfinite(total) and total > 0:
                                weights = {str(sym): float(val / total) for sym, val in row.items() if val > 1e-6}
                                inst_by_algo[key][info_d] = [("target", weights)]
    finally:
        os.chdir(prev_cwd)

    return {
        "FinRL DRL Portfolio (PPO, walk-forward weekly)": (
            inst_by_algo["ppo"],
            f"annual walk-forward 3y train, StockPortfolioEnv, 25 stocks ({len(inst_by_algo['ppo'])} rebalances)",
        ),
        "FinRL DRL Portfolio (A2C, walk-forward weekly)": (
            inst_by_algo["a2c"],
            f"annual walk-forward 3y train, StockPortfolioEnv, 25 stocks ({len(inst_by_algo['a2c'])} rebalances)",
        ),
        "FinRL DRL Ensemble (rl_model.py best of A2C/PPO/DDPG)": (
            inst_by_algo["best"],
            f"val-selected ({', '.join(best_picks)}), 25 stocks ({len(inst_by_algo['best'])} rebalances)",
        ),
    }


def run_dc_curve(
    cfg: DefensiveCarryConfig, dc_closes: pd.DataFrame, ex_dates: Any, cost_bps: float
) -> Tuple[pd.Series, str]:
    pos = int(dc_closes.index.searchsorted(pd.Timestamp(WINDOW_END)))
    seg = dc_closes.iloc[: pos + 2]
    res = run_backtest(DefensiveCarryStrategy(cfg), seg, ex_dates=ex_dates, cost_bps=cost_bps, start=WINDOW_START)
    eq = res.equity.loc[: pd.Timestamp(WINDOW_END)]
    sf = res.sleeve_fraction.loc[: pd.Timestamp(WINDOW_END)]
    turn = res.turnover.loc[: pd.Timestamp(WINDOW_END)].sum() / (len(sf) / 252.0)
    return eq, f"sleeve avg {sf.mean():.1%}, turnover {turn:.1f}x/yr"


def _render_block_tables(
    stats: Mapping[str, Mapping[str, float]],
    duel: Mapping[str, Mapping[str, float]],
    notes: Mapping[str, str],
) -> Tuple[str, str]:
    t1 = markdown(
        [
            "Strategy",
            "CAGR",
            "Vol",
            "Sharpe 0% rf",
            "Sharpe vs 13w T-bill",
            "Sortino 0% rf",
            "Max DD",
            "R2",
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
                notes.get(label, ""),
            ]
            for label, s in stats.items()
        ],
    )
    t2 = markdown(
        [
            "Alternative",
            "30s Windows Up",
            "Worst 30s Ret",
            "30s Med Sharpe",
            "Worst 30s DD",
            "Beats v1.1.0 on 30s Sharpe",
            "Beats v1.1.0 on 30s DD",
            "Beats v1.1.0 on 30s Ret",
        ],
        [
            [
                label,
                pct(stats[label]["w_up"], 1),
                pct(stats[label]["w_worst"]),
                num(stats[label]["w_sharpe_med"]),
                pct(stats[label]["w_dd_worst"]),
                "n/a" if label == LIVE_LABEL else pct(duel[label]["sharpe_beats"], 1),
                "n/a" if label == LIVE_LABEL else pct(duel[label]["dd_beats"], 1),
                "n/a" if label == LIVE_LABEL else pct(duel[label]["ret_beats"], 1),
            ]
            for label in stats
        ],
    )
    return t1, t2


def render_report(payload: Dict[str, Any]) -> str:
    """Render results.md deterministically from the committed metrics.json payload."""
    universe = payload["universe_25"]
    probe_json = json.dumps(payload["probe"], sort_keys=True)
    l1_diag = payload["drl_l1_from_uniform_25"]
    sections: List[str] = [
        "# FinRL-X ML and DRL Benchmark Against Defensive Carry\n\n"
        "This study extends [`research/comparison/`](../comparison/results.md) to the four machine-learning and "
        "deep-reinforcement-learning modules shipped in `src/strategies/` (`ml_strategy.py`, `ml_bucket_selection.py`, "
        "`rl_model.py`, and `fundamental_portfolio_drl.py`), benchmarked head-to-head against both the live "
        "Defensive Carry v1.1.0 setting (`0.25%` volatility target, fingerprint `cb0ab0eaf890`) and the earlier "
        "v1.0.0 setting (`0.50%` volatility target, fingerprint `71b014db16d8`), plus an unconfounded equal-weight "
        "baseline on the same 25-stock universe and a modular risk-overlay control that wraps the ML and DRL "
        "allocators inside the identical `BOXX + 0.25%` volatility-target overlay.\n\n"
        "## Protocol and Zero-Lookahead Rules\n\n"
        f"- **Window**: `2022-12-30` baseline (`1.0`) through `{WINDOW_END.isoformat()}` (`980` trading sessions, "
        "`951` overlapping 30-session contest windows).\n"
        "- **Simulator and venue parity**: Every row uses `research/comparison/compare.py`'s `simulate` engine with "
        "a one-session execution lag (decisions formed on close `d` trade at the close of the first session after `d` "
        "and earn returns from the session after that), split-adjusted and non-dividend-adjusted prices, 0% return on "
        "idle cash, and identical transaction costs (`2 bps` and `10 bps` of notional traded).\n"
        f"- **Single-stock universe (`{len(universe)}` equities)**: Intersection of `data/fundamental_data_full.csv` "
        "and the committed daily OHLCV cache in `research/comparison/data/ar_daily/` with complete history across the "
        f"window (`{', '.join(universe)}`). Because that 25-name list comes from the upstream 2026 configuration, "
        "`Equal-weight 25 single stocks (monthly rebalance)` is included alongside `Equal-weight 11 sector SPDRs` to "
        "separate ML/DRL stock-picking alpha from the ex-post single-stock universe.\n"
        "- **Point-in-time ML fundamentals**: Quarterly records in `data/fundamental_data_full.csv` become eligible "
        "only on `ml_bucket_selection.datadate_to_tradedate` (`03-31 -> 06-01`, `06-30 -> 09-01`, `09-30 -> 12-01`, "
        "`12-31 -> 03-01` of the next year). For each rebalance quarter `q`, rows after `q` are excluded and `q`'s own "
        "forward `y_return` target is masked to `NaN` before fitting.\n"
        "- **Walk-forward DRL**: Annual out-of-sample folds (`3` years train, `1` year validation, and `1` year "
        "out-of-sample trade across `2023`, `2024`, `2025`, and `2026`) on FinRL's `StockPortfolioEnv` (`252`-day "
        "rolling return covariance plus `stockstats` technical indicators), rebalanced weekly on Fridays (`seed=42`).\n"
        f"- **Module import check in the isolated ML/DRL environment**: `{probe_json}`.\n"
    ]

    for cost_key, title_bps in (("2bps", "2 bps"), ("10bps", "10 bps")):
        block = payload["costs"][cost_key]
        t1, t2 = _render_block_tables(block["stats"], block["head_to_head_vs_live_v110"], block["notes"])
        sections.append(
            f"## Cost = {title_bps}\n\n"
            f"### Full-Window Performance\n\n{t1}\n\n"
            f"### Rolling 30-Session Contest Windows and Head-to-Head vs Live v1.1.0\n\n{t2}\n"
        )

    sections.append(
        "## Matched 0.25% Volatility-Target Overlay Over BOXX (Modular Risk-Overlay Control)\n\n"
        "FinRL-X's pipeline contract (`w_t = R_t(T_t(A_t(S_t(X_<=t))))`) lets the same daily `v1.1.0` risk overlay "
        "`R_t` (`0.25%` annualised target volatility from `max(20d, 60d)` realized sleeve covariance, `15%` sleeve "
        "cap, `0.2%` cash buffer, and the residual in `BOXX` with ex-dividend step-aside) wrap any upstream ML or DRL "
        "sleeve without lookahead (`wrap_vol_target_over_reserve`). The tables below isolate what changes when only "
        "the inner equity sleeve is swapped at the exact `0.25%` volatility budget.\n"
    )

    for cost_key, title_bps in (("2bps", "2 bps"), ("10bps", "10 bps")):
        vblock = payload["vol_matched_025"][cost_key]
        vt1, vt2 = _render_block_tables(vblock["stats"], vblock["head_to_head_vs_live_v110"], vblock["notes"])
        sections.append(
            f"### Vol-Matched 0.25% Overlay at Cost = {title_bps}\n\n{vt1}\n\n"
            f"#### Rolling 30-Session Windows vs Live v1.1.0 ({title_bps})\n\n{vt2}\n"
        )

    sections.append(
        "## What the Results Show\n\n"
        "- **On the challenge's risk-control and 0%-rf axes, unscaled ML and DRL modules lose to Defensive Carry "
        "because of volatility budget, not code defects.** At 2 bps, live `Defensive Carry v1.1.0` posts a `10.20` "
        "Sharpe at 0% risk-free (`24.40` Sortino, `0.19%` maximum drawdown, `0.995` log-equity R2, `100.0%` positive "
        "30-session windows). Across the `951` overlapping 30-session windows, none of the seven unscaled ML and DRL "
        "rows ever had a smaller drawdown (`0.0%`), and their 30-session 0%-rf Sharpe beat `v1.1.0` in `0.0%` to "
        "`0.3%` of windows (`0.0%` to `0.4%` at 10 bps).\n"
        "- **Controlling for the 25-stock universe shows the DRL and ML gains over SPY come from the 25-stock "
        "universe itself rather than active weight tilts.** On the same 25 stocks at 2 bps, plain `Equal-weight 25 "
        "single stocks (monthly rebalance)` achieves `21.29%` CAGR, `1.47` Sharpe at 0% risk-free, `1.14` Sharpe "
        "above 13-week bills, and `16.83%` max drawdown with `0.9x/yr` turnover. That matches `FinRL DRL Ensemble` "
        "(`20.97%` CAGR, `1.48` Sharpe at 0% rf, `1.14` Sharpe above bills, mean L1 distance "
        f"`{l1_diag['ensemble']:.4f}` from uniform `1/25`) and `FinRL DRL PPO` (`21.27%` CAGR, `1.47` Sharpe at 0% "
        f"rf, `1.13` Sharpe above bills, mean L1 distance `{l1_diag['ppo']:.4f}` from uniform `1/25` under "
        "`StockPortfolioEnv`'s bounded softmax action mapping), and exceeds `FinRL DRL A2C` (`1.43` / `1.08`, L1 "
        f"`{l1_diag['a2c']:.4f}`) and all four ML stock-selection rows (`0.69` to `1.42` Sharpe at 0% rf, `0.44` to "
        "`1.08` above bills).\n"
        "- **Inside the matched `BOXX + 0.25%` daily volatility overlay, `R_t` supplies over 90% of the "
        "risk-adjusted profile and `1/25` equal weight matches DRL to the basis point.** Applying `v1.1.0`'s daily "
        "`BOXX + 0.25%` overlay to `FinRL DRL Ensemble` lifts its 0%-rf Sharpe at 2 bps from `1.48` to `10.80` "
        "(`4.87%` CAGR, `+0.28` Sharpe above 13-week bills, `0.14%` max drawdown, `2.0%` average sleeve), matching "
        "`BOXX + 0.25% vol FinRL DRL PPO` (`10.81` Sharpe at 0% rf, `+0.28` above bills, `0.14%` max drawdown) and "
        "`BOXX + 0.25% vol Equal-weight 25 single stocks` (`10.81` Sharpe at 0% rf, `+0.28` above bills, `0.14%` "
        "max drawdown). `BOXX + 0.25% vol FinRL-X ML Stock Selection (equal weight, PIT)` posts a higher `11.70` "
        "0%-rf Sharpe (`+0.18` above bills, `0.12%` max drawdown) because `ml_strategy.py`'s `10%` single-name cap "
        "leaves `30%` to `40%` of its 6 to 7 quarterly picks unallocated, shrinking average equity exposure to "
        "`0.8%` (`BOXX` alone is `11.31`). Live `Defensive Carry v1.1.0` trades the 11 GICS sector SPDRs rather than "
        "the upstream config's 25 single stocks so the universe has zero ex-post single-stock selection bias and a "
        "single issuer-published dividend calendar.\n\n"
        "## Upstream FinRL-X Bugs Found and Shimmed Without Modifying Framework Files\n\n"
        "Running the four upstream ML and DRL modules uncovered three defects in the upstream framework code:\n\n"
        "1. **Missing `self.logger` on `BaseStrategy` (`src/strategies/base_strategy.py` vs `ml_strategy.py:862`)**: "
        "`MLStockSelectionStrategy.generate_weights` logs model training status via `self.logger.info(...)`, which "
        "`BaseStrategy.__init__` never initialises (`AttributeError`). `benchmark.py` attaches a standard Python "
        "logger on the strategy instance before calling `generate_weights`.\n"
        "2. **Terminal `DummyVecEnv` auto-reset wipes DRL action history (`src/strategies/rl_model.py:67` and "
        "`src/strategies/fundamental_portfolio_drl.py:72`)**: `_safe_DRL_prediction` steps a Stable-Baselines3 "
        "`DummyVecEnv` until `dones[0]` is True and only then calls `test_env.env_method(\"save_action_memory\")`. "
        "Because `DummyVecEnv.step` automatically calls `env.reset()` on the terminal step before returning, "
        "`actions_memory` and `asset_memory` are wiped back to a single initial equal-weight row. `rollout_unwrapped` "
        "in `benchmark.py` steps the unwrapped `StockPortfolioEnv` and exits at `terminal`, preserving the complete "
        "out-of-sample weight and return trajectory.\n"
        "3. **`StockPortfolioEnv` constructor mismatch (`src/strategies/fundamental_portfolio_drl.py:293`)**: "
        "`fundamental_portfolio_drl.py` passes `k_eig=10` and `state_space = stock_dim + 10 + stock_dim * len(IND)` "
        "to `finrl==0.3.7`'s `StockPortfolioEnv`, which accepts no `k_eig` argument and requires "
        "`state_space == stock_dim` (matching its `(stock_dim + len(tech_indicator_list), stock_dim)` observation).\n\n"
        "## Reproducing\n\n"
        "To verify `results.md` from the committed `out/metrics.json` using only `requirements-lock.txt`:\n\n"
        "```bash\n"
        "python research/ml_drl_benchmark/benchmark.py --render-only\n"
        "```\n\n"
        "To re-train all ML and DRL folds from scratch in a separate virtual environment (keeping the live trading "
        "environment untouched):\n\n"
        "```bash\n"
        "python3.11 -m venv .venv-ml && source .venv-ml/bin/activate\n"
        "pip install --require-hashes -r requirements-lock.txt\n"
        "pip install -r research/comparison/requirements.txt -r research/ml_drl_benchmark/requirements.txt\n"
        "python research/ml_drl_benchmark/benchmark.py\n"
        "```\n"
    )
    return "\n".join(sections)


def parse_args(argv: Optional[Sequence[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument(
        "--render-only",
        action="store_true",
        help="regenerate results.md from ./out/metrics.json without running ML/DRL training",
    )
    return parser.parse_args(argv)


def build_benchmark_payload(
    probe: Dict[str, str],
    stock_25: Sequence[str],
    dc_closes: pd.DataFrame,
    ex_dates: Any,
    closes: pd.DataFrame,
    prior: pd.Timestamp,
    bill: pd.Series,
    ml_plans: Mapping[str, Tuple[Dict[pd.Timestamp, list], str]],
    drl_plans: Mapping[str, Tuple[Dict[pd.Timestamp, list], str]],
) -> Dict[str, Any]:
    """Assemble both unscaled and 0.25%-vol-matched benchmark blocks across 2 and 10 bps."""
    all_new_plans = {**ml_plans, **drl_plans}
    live_cfg = load_config()
    v100_cfg = study_config()

    ew25_weights = {sym: 1.0 / len(stock_25) for sym in stock_25}
    ew25_monthly = {d: [("target", dict(ew25_weights))] for d in month_end_info_dates(closes.index)}
    spy_hold = {prior: [("target", {"SPY": 1.0})]}

    drl_ens_lbl = "FinRL DRL Ensemble (rl_model.py best of A2C/PPO/DDPG)"
    drl_ppo_lbl = "FinRL DRL Portfolio (PPO, walk-forward weekly)"
    drl_a2c_lbl = "FinRL DRL Portfolio (A2C, walk-forward weekly)"
    ml_eq_lbl = "FinRL-X ML Stock Selection (equal weight, quarterly PIT)"

    l1_diag = {
        "ppo": round(mean_l1_from_uniform(drl_plans[drl_ppo_lbl][0], stock_25), 6),
        "a2c": round(mean_l1_from_uniform(drl_plans[drl_a2c_lbl][0], stock_25), 6),
        "ensemble": round(mean_l1_from_uniform(drl_plans[drl_ens_lbl][0], stock_25), 6),
    }

    vol_wrapped_specs = (
        ("BOXX + 0.25% vol FinRL DRL Ensemble", drl_plans[drl_ens_lbl][0], "DRL Ensemble sleeve"),
        ("BOXX + 0.25% vol FinRL DRL PPO", drl_plans[drl_ppo_lbl][0], "DRL PPO sleeve"),
        ("BOXX + 0.25% vol FinRL DRL A2C", drl_plans[drl_a2c_lbl][0], "DRL A2C sleeve"),
        (
            "BOXX + 0.25% vol FinRL-X ML Stock Selection (equal weight, PIT)",
            ml_plans[ml_eq_lbl][0],
            "ML equal-weight (10% cap leaves 30-40% unallocated)",
        ),
        (
            "BOXX + 0.25% vol Equal-weight 25 single stocks",
            ew25_monthly,
            "same 25-stock universe 1/N control",
        ),
        ("BOXX + 0.25% vol SPY", spy_hold, "SPY sleeve"),
    )
    wrapped_plans = [
        (v_lbl, *wrap_vol_target_over_reserve(raw_inst, closes, live_cfg, ex_dates, daily_resize=True), v_note)
        for v_lbl, raw_inst, v_note in vol_wrapped_specs
    ]

    out_payload: Dict[str, Any] = {
        "probe": probe,
        "universe_25": list(stock_25),
        "drl_l1_from_uniform_25": l1_diag,
        "costs": {},
        "vol_matched_025": {},
    }
    for cost_bps in (2.0, 10.0):
        cost_key = f"{cost_bps:g}bps"
        curves: Dict[str, pd.Series] = {}
        remarks: Dict[str, str] = {}

        curves[LIVE_LABEL], remarks[LIVE_LABEL] = run_dc_curve(live_cfg, dc_closes, ex_dates, cost_bps)
        curves[V100_LABEL], remarks[V100_LABEL] = run_dc_curve(v100_cfg, dc_closes, ex_dates, cost_bps)

        rot = rotation_step(closes, rerun=False, out=REPO / "research" / "comparison" / "out", cost_bps=cost_bps)
        curves.update(rot.curves)
        remarks.update(rot.remarks)

        mom = momentum_step(closes, cost_bps=cost_bps)
        curves.update(mom.curves)
        remarks.update(mom.remarks)

        for label, (inst, note) in all_new_plans.items():
            eq, turn = simulate(closes, inst, cost_bps=cost_bps)
            curves[label] = eq
            remarks[label] = f"{note}, turnover {turn:.1f}x/yr"

        eq_ew25, turn_ew25 = simulate(closes, ew25_monthly, cost_bps=cost_bps)
        curves[EW25_LABEL] = eq_ew25
        remarks[EW25_LABEL] = f"same 25-stock ML/DRL universe, turnover {turn_ew25:.1f}x/yr"

        ref = reference_step(closes, prior, cost_bps=cost_bps)
        curves.update(ref.curves)
        remarks.update(ref.remarks)

        frame = pd.DataFrame(curves)
        stats = {label: measure(frame[label], bill) for label in frame.columns}
        duel_live = {
            label: head_to_head(frame[LIVE_LABEL], frame[label]) for label in frame.columns if label != LIVE_LABEL
        }
        out_payload["costs"][cost_key] = {
            "stats": stats,
            "head_to_head_vs_live_v110": duel_live,
            "notes": remarks,
        }

        v_curves: Dict[str, pd.Series] = {LIVE_LABEL: curves[LIVE_LABEL]}
        v_remarks: Dict[str, str] = {LIVE_LABEL: remarks[LIVE_LABEL]}
        for v_lbl, v_inst, mean_sf, v_note in wrapped_plans:
            v_eq, v_turn = simulate(closes, v_inst, cost_bps=cost_bps)
            v_curves[v_lbl] = v_eq
            v_remarks[v_lbl] = f"{v_note}, sleeve avg {mean_sf:.1%}, turnover {v_turn:.1f}x/yr"
        v_curves["BOXX alone"] = curves["BOXX alone"]
        v_remarks["BOXX alone"] = remarks["BOXX alone"]

        v_frame = pd.DataFrame(v_curves)
        v_stats = {label: measure(v_frame[label], bill) for label in v_frame.columns}
        v_duel = {
            label: head_to_head(v_frame[LIVE_LABEL], v_frame[label])
            for label in v_frame.columns
            if label != LIVE_LABEL
        }
        out_payload["vol_matched_025"][cost_key] = {
            "stats": v_stats,
            "head_to_head_vs_live_v110": v_duel,
            "notes": v_remarks,
        }

    return out_payload


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = parse_args(argv)
    OUT.mkdir(parents=True, exist_ok=True)
    metrics_path = OUT / "metrics.json"
    if args.render_only:
        if not metrics_path.exists():
            raise SystemExit(f"missing {metrics_path}")
        payload = json.loads(metrics_path.read_text(encoding="utf-8"))
        (HERE / "results.md").write_text(render_report(payload), encoding="utf-8")
        return 0

    joblib, _ = _prepare_ml_drl_environment(seed=42)
    with joblib.parallel_backend("threading", n_jobs=1):
        probe = probe_ml_strategies()
        dc_closes, ex_dates = load_dc_data()
        ar_closes = load_rotation_closes()
        rates = load_tbill_13w()
        closes, _ = join_prices(dc_closes, ar_closes)
        prior = closes.index[int(closes.index.searchsorted(pd.Timestamp(WINDOW_START))) - 1]
        bill = tbill_daily(closes.loc[prior : pd.Timestamp(WINDOW_END)].index, rates)

        ar_dir = REPO / "research" / "comparison" / "data" / "ar_daily"
        fund_all = pd.read_csv(REPO / "data" / "fundamental_data_full.csv", usecols=["ticker"])
        stock_25 = sorted(set(ar_closes.columns) & set(fund_all["ticker"].unique()))

        fund_25 = load_pit_fundamentals(stock_25)
        ml_plans = run_ml_strategies(fund_25, closes.index, prior)
        with tempfile.TemporaryDirectory() as tmp_drl:
            drl_plans = run_drl_strategies(ar_dir, stock_25, Path(tmp_drl))

    out_payload = build_benchmark_payload(
        probe=probe,
        stock_25=stock_25,
        dc_closes=dc_closes,
        ex_dates=ex_dates,
        closes=closes,
        prior=prior,
        bill=bill,
        ml_plans=ml_plans,
        drl_plans=drl_plans,
    )
    metrics_path.write_text(json.dumps(out_payload, indent=2) + "\n", encoding="utf-8")
    (HERE / "results.md").write_text(render_report(out_payload), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
