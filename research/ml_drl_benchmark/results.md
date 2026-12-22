# FinRL-X ML and DRL Benchmark Against Defensive Carry

This study extends [`research/comparison/`](../comparison/results.md) to the four machine-learning and deep-reinforcement-learning modules shipped in `src/strategies/` (`ml_strategy.py`, `ml_bucket_selection.py`, `rl_model.py`, and `fundamental_portfolio_drl.py`), benchmarked head-to-head against both the live Defensive Carry v1.1.0 setting (`0.25%` volatility target, fingerprint `cb0ab0eaf890`) and the earlier v1.0.0 setting (`0.50%` volatility target, fingerprint `71b014db16d8`), plus an unconfounded equal-weight baseline on the same 25-stock universe and a modular risk-overlay control that wraps the ML and DRL allocators inside the identical `BOXX + 0.25%` volatility-target overlay.

## Protocol and Zero-Lookahead Rules

- **Window**: `2022-12-30` baseline (`1.0`) through `2026-11-27` (`980` trading sessions, `951` overlapping 30-session contest windows).
- **Simulator and venue parity**: Every row uses `research/comparison/compare.py`'s `simulate` engine with a one-session execution lag (decisions formed on close `d` trade at the close of the first session after `d` and earn returns from the session after that), split-adjusted and non-dividend-adjusted prices, 0% return on idle cash, and identical transaction costs (`2 bps` and `10 bps` of notional traded).
- **Single-stock universe (`25` equities)**: Intersection of `data/fundamental_data_full.csv` and the committed daily OHLCV cache in `research/comparison/data/ar_daily/` with complete history across the window (`AAPL, AMZN, AXP, CAT, COP, CVX, DE, DUK, FCX, GOOGL, GS, HD, JNJ, JPM, KO, META, MSFT, NEE, NVDA, PEP, PG, TSLA, UNH, UNP, XOM`). Because that 25-name list comes from the upstream 2026 configuration, `Equal-weight 25 single stocks (monthly rebalance)` is included alongside `Equal-weight 11 sector SPDRs` to separate ML/DRL stock-picking alpha from the ex-post single-stock universe.
- **Point-in-time ML fundamentals**: Quarterly records in `data/fundamental_data_full.csv` become eligible only on `ml_bucket_selection.datadate_to_tradedate` (`03-31 -> 06-01`, `06-30 -> 09-01`, `09-30 -> 12-01`, `12-31 -> 03-01` of the next year). For each rebalance quarter `q`, rows after `q` are excluded and `q`'s own forward `y_return` target is masked to `NaN` before fitting.
- **Walk-forward DRL**: Annual out-of-sample folds (`3` years train, `1` year validation, and `1` year out-of-sample trade across `2023`, `2024`, `2025`, and `2026`) on FinRL's `StockPortfolioEnv` (`252`-day rolling return covariance plus `stockstats` technical indicators), rebalanced weekly on Fridays (`seed=42`).
- **Module import check in the isolated ML/DRL environment**: `{"fundamental_portfolio_drl": "imports", "ml_bucket_selection": "imports", "ml_strategy": "imports", "rl_model": "imports"}`.

## Cost = 2 bps

### Full-Window Performance

| Strategy | CAGR | Vol | Sharpe 0% rf | Sharpe vs 13w T-bill | Sortino 0% rf | Max DD | R2 | Notes |
|---|---|---|---|---|---|---|---|---|
| Defensive Carry v1.1.0 (live 0.25% vol, cb0ab0eaf890) | 4.65% | 0.45% | 10.20 | -0.15 | 24.40 | 0.19% | 0.995 | sleeve avg 2.1%, turnover 1.8x/yr |
| Defensive Carry v1.0.0 (0.50% vol, 71b014db16d8) | 4.66% | 0.62% | 7.36 | -0.10 | 14.09 | 0.39% | 0.993 | sleeve avg 4.2%, turnover 2.8x/yr |
| Adaptive Rotation v1.2.2 (weekly weights + daily stop-loss exits) | 22.62% | 19.94% | 1.12 | 0.89 | 1.70 | 19.42% | 0.946 | turnover 66.0x/yr, 50 stop-loss days |
| Adaptive Rotation v1.2.2 (weekly weights only) | 25.05% | 20.32% | 1.20 | 0.97 | 1.83 | 17.87% | 0.947 | turnover 65.8x/yr |
| TSMOM sectors (framework signal, long-only, rest in cash) | 4.81% | 6.34% | 0.77 | 0.04 | 1.09 | 9.27% | 0.913 | turnover 1.9x/yr, avg 4.9 of 11 sectors held |
| FinRL-X ML Stock Selection (equal weight, quarterly PIT) | 20.12% | 13.52% | 1.42 | 1.08 | 2.20 | 14.35% | 0.936 | 15 quarterly rebalances, models=gbm,lgbm,rf, turnover 3.3x/yr |
| FinRL-X ML Stock Selection (min-variance, quarterly PIT) | 22.88% | 21.46% | 1.07 | 0.85 | 1.59 | 23.98% | 0.934 | 15 quarterly rebalances, SLSQP min-var, turnover 5.4x/yr |
| FinRL-X Sector-Neutral ML (per-sector, quarterly PIT) | 17.52% | 15.90% | 1.09 | 0.80 | 1.63 | 18.62% | 0.921 | 15 quarterly rebalances, turnover 3.3x/yr |
| FinRL-X ML Bucket Selection (Stacking/RF/GBM/XGB/LGBM, quarterly PIT) | 11.51% | 18.18% | 0.69 | 0.44 | 1.02 | 23.68% | 0.843 | 15 quarterly rebalances, top-2/bucket, turnover 4.8x/yr |
| FinRL DRL Portfolio (PPO, walk-forward weekly) | 21.27% | 13.81% | 1.47 | 1.13 | 2.20 | 16.67% | 0.971 | annual walk-forward 3y train, StockPortfolioEnv, 25 stocks (207 rebalances), turnover 1.6x/yr |
| FinRL DRL Portfolio (A2C, walk-forward weekly) | 20.04% | 13.45% | 1.43 | 1.08 | 2.14 | 16.31% | 0.970 | annual walk-forward 3y train, StockPortfolioEnv, 25 stocks (207 rebalances), turnover 1.7x/yr |
| FinRL DRL Ensemble (rl_model.py best of A2C/PPO/DDPG) | 20.97% | 13.49% | 1.48 | 1.14 | 2.23 | 16.89% | 0.975 | val-selected (2023:A2C, 2024:DDPG, 2025:DDPG, 2026:DDPG), 25 stocks (207 rebalances), turnover 1.9x/yr |
| Equal-weight 25 single stocks (monthly rebalance) | 21.29% | 13.75% | 1.47 | 1.14 | 2.21 | 16.83% | 0.968 | same 25-stock ML/DRL universe, turnover 0.9x/yr |
| SPY buy-and-hold | 18.14% | 15.41% | 1.16 | 0.86 | 1.72 | 19.00% | 0.961 | turnover 0.3x/yr |
| Equal-weight 11 sector SPDRs (monthly rebalance) | 13.36% | 12.50% | 1.07 | 0.70 | 1.55 | 16.17% | 0.958 | turnover 0.6x/yr |
| 60/40 SPY/BOXX (monthly rebalance) | 12.73% | 9.16% | 1.35 | 0.85 | 2.01 | 11.51% | 0.971 | turnover 0.4x/yr |
| BOXX alone | 4.59% | 0.40% | 11.31 | -0.29 | 23.95 | 0.26% | 0.997 | turnover 0.3x/yr |

### Rolling 30-Session Contest Windows and Head-to-Head vs Live v1.1.0

| Alternative | 30s Windows Up | Worst 30s Ret | 30s Med Sharpe | Worst 30s DD | Beats v1.1.0 on 30s Sharpe | Beats v1.1.0 on 30s DD | Beats v1.1.0 on 30s Ret |
|---|---|---|---|---|---|---|---|
| Defensive Carry v1.1.0 (live 0.25% vol, cb0ab0eaf890) | 100.0% | 0.14% | 11.26 | 0.19% | n/a | n/a | n/a |
| Defensive Carry v1.0.0 (0.50% vol, 71b014db16d8) | 98.9% | -0.16% | 8.47 | 0.39% | 0.3% | 1.3% | 58.4% |
| Adaptive Rotation v1.2.2 (weekly weights + daily stop-loss exits) | 64.5% | -14.26% | 1.02 | 14.80% | 0.4% | 0.0% | 60.3% |
| Adaptive Rotation v1.2.2 (weekly weights only) | 65.0% | -12.14% | 1.11 | 14.02% | 0.2% | 0.0% | 61.6% |
| TSMOM sectors (framework signal, long-only, rest in cash) | 66.4% | -6.17% | 1.21 | 6.33% | 0.0% | 0.0% | 52.6% |
| FinRL-X ML Stock Selection (equal weight, quarterly PIT) | 70.8% | -9.93% | 1.56 | 10.61% | 0.3% | 0.0% | 66.1% |
| FinRL-X ML Stock Selection (min-variance, quarterly PIT) | 67.2% | -16.89% | 1.36 | 16.89% | 0.2% | 0.0% | 63.4% |
| FinRL-X Sector-Neutral ML (per-sector, quarterly PIT) | 71.5% | -13.91% | 1.54 | 13.91% | 0.0% | 0.0% | 66.1% |
| FinRL-X ML Bucket Selection (Stacking/RF/GBM/XGB/LGBM, quarterly PIT) | 65.8% | -16.33% | 1.06 | 17.67% | 0.0% | 0.0% | 61.4% |
| FinRL DRL Portfolio (PPO, walk-forward weekly) | 77.2% | -14.26% | 2.26 | 14.31% | 0.0% | 0.0% | 74.0% |
| FinRL DRL Portfolio (A2C, walk-forward weekly) | 76.8% | -13.96% | 2.19 | 13.96% | 0.0% | 0.0% | 72.0% |
| FinRL DRL Ensemble (rl_model.py best of A2C/PPO/DDPG) | 77.1% | -14.23% | 2.26 | 14.24% | 0.0% | 0.0% | 73.7% |
| Equal-weight 25 single stocks (monthly rebalance) | 76.8% | -14.42% | 2.30 | 14.46% | 0.0% | 0.0% | 73.9% |
| SPY buy-and-hold | 70.0% | -16.45% | 1.66 | 16.49% | 0.3% | 0.0% | 65.6% |
| Equal-weight 11 sector SPDRs (monthly rebalance) | 71.9% | -14.00% | 1.67 | 14.28% | 0.0% | 0.0% | 67.8% |
| 60/40 SPY/BOXX (monthly rebalance) | 73.5% | -9.86% | 1.91 | 9.90% | 0.3% | 0.0% | 65.9% |
| BOXX alone | 100.0% | 0.28% | 12.83 | 0.26% | 77.4% | 81.3% | 41.9% |

## Cost = 10 bps

### Full-Window Performance

| Strategy | CAGR | Vol | Sharpe 0% rf | Sharpe vs 13w T-bill | Sortino 0% rf | Max DD | R2 | Notes |
|---|---|---|---|---|---|---|---|---|
| Defensive Carry v1.1.0 (live 0.25% vol, cb0ab0eaf890) | 4.50% | 0.46% | 9.66 | -0.43 | 21.40 | 0.19% | 0.995 | sleeve avg 2.1%, turnover 1.8x/yr |
| Defensive Carry v1.0.0 (0.50% vol, 71b014db16d8) | 4.43% | 0.63% | 6.91 | -0.43 | 12.83 | 0.40% | 0.993 | sleeve avg 4.2%, turnover 2.8x/yr |
| Adaptive Rotation v1.2.2 (weekly weights + daily stop-loss exits) | 16.31% | 19.94% | 0.86 | 0.63 | 1.28 | 20.70% | 0.909 | turnover 66.0x/yr, 50 stop-loss days |
| Adaptive Rotation v1.2.2 (weekly weights only) | 18.63% | 20.30% | 0.94 | 0.71 | 1.42 | 19.16% | 0.913 | turnover 65.8x/yr |
| TSMOM sectors (framework signal, long-only, rest in cash) | 4.66% | 6.34% | 0.75 | 0.02 | 1.06 | 9.32% | 0.909 | turnover 1.9x/yr, avg 4.9 of 11 sectors held |
| FinRL-X ML Stock Selection (equal weight, quarterly PIT) | 19.80% | 13.53% | 1.40 | 1.06 | 2.16 | 14.41% | 0.934 | 15 quarterly rebalances, models=gbm,lgbm,rf, turnover 3.3x/yr |
| FinRL-X ML Stock Selection (min-variance, quarterly PIT) | 22.35% | 21.47% | 1.05 | 0.83 | 1.55 | 24.07% | 0.932 | 15 quarterly rebalances, SLSQP min-var, turnover 5.4x/yr |
| FinRL-X Sector-Neutral ML (per-sector, quarterly PIT) | 17.21% | 15.90% | 1.08 | 0.79 | 1.61 | 18.68% | 0.918 | 15 quarterly rebalances, turnover 3.3x/yr |
| FinRL-X ML Bucket Selection (Stacking/RF/GBM/XGB/LGBM, quarterly PIT) | 11.08% | 18.19% | 0.67 | 0.41 | 0.99 | 23.84% | 0.835 | 15 quarterly rebalances, top-2/bucket, turnover 4.8x/yr |
| FinRL DRL Portfolio (PPO, walk-forward weekly) | 21.11% | 13.81% | 1.46 | 1.12 | 2.19 | 16.70% | 0.971 | annual walk-forward 3y train, StockPortfolioEnv, 25 stocks (207 rebalances), turnover 1.6x/yr |
| FinRL DRL Portfolio (A2C, walk-forward weekly) | 19.88% | 13.45% | 1.42 | 1.07 | 2.12 | 16.33% | 0.970 | annual walk-forward 3y train, StockPortfolioEnv, 25 stocks (207 rebalances), turnover 1.7x/yr |
| FinRL DRL Ensemble (rl_model.py best of A2C/PPO/DDPG) | 20.79% | 13.49% | 1.47 | 1.13 | 2.21 | 16.91% | 0.975 | val-selected (2023:A2C, 2024:DDPG, 2025:DDPG, 2026:DDPG), 25 stocks (207 rebalances), turnover 1.9x/yr |
| Equal-weight 25 single stocks (monthly rebalance) | 21.20% | 13.75% | 1.47 | 1.13 | 2.20 | 16.85% | 0.967 | same 25-stock ML/DRL universe, turnover 0.9x/yr |
| SPY buy-and-hold | 18.11% | 15.41% | 1.16 | 0.86 | 1.72 | 19.00% | 0.961 | turnover 0.3x/yr |
| Equal-weight 11 sector SPDRs (monthly rebalance) | 13.31% | 12.50% | 1.06 | 0.69 | 1.55 | 16.18% | 0.958 | turnover 0.6x/yr |
| 60/40 SPY/BOXX (monthly rebalance) | 12.69% | 9.16% | 1.35 | 0.85 | 2.01 | 11.51% | 0.971 | turnover 0.4x/yr |
| BOXX alone | 4.57% | 0.40% | 11.14 | -0.33 | 23.05 | 0.26% | 0.997 | turnover 0.3x/yr |

### Rolling 30-Session Contest Windows and Head-to-Head vs Live v1.1.0

| Alternative | 30s Windows Up | Worst 30s Ret | 30s Med Sharpe | Worst 30s DD | Beats v1.1.0 on 30s Sharpe | Beats v1.1.0 on 30s DD | Beats v1.1.0 on 30s Ret |
|---|---|---|---|---|---|---|---|
| Defensive Carry v1.1.0 (live 0.25% vol, cb0ab0eaf890) | 100.0% | 0.12% | 11.03 | 0.19% | n/a | n/a | n/a |
| Defensive Carry v1.0.0 (0.50% vol, 71b014db16d8) | 98.8% | -0.21% | 8.19 | 0.40% | 0.7% | 2.0% | 53.6% |
| Adaptive Rotation v1.2.2 (weekly weights + daily stop-loss exits) | 60.0% | -14.81% | 0.73 | 15.09% | 0.3% | 0.0% | 56.8% |
| Adaptive Rotation v1.2.2 (weekly weights only) | 61.2% | -12.67% | 0.84 | 14.31% | 0.2% | 0.0% | 58.8% |
| TSMOM sectors (framework signal, long-only, rest in cash) | 65.9% | -6.19% | 1.13 | 6.35% | 0.0% | 0.0% | 52.7% |
| FinRL-X ML Stock Selection (equal weight, quarterly PIT) | 70.7% | -10.00% | 1.55 | 10.61% | 0.4% | 0.0% | 66.1% |
| FinRL-X ML Stock Selection (min-variance, quarterly PIT) | 67.0% | -16.89% | 1.34 | 16.89% | 0.2% | 0.0% | 63.1% |
| FinRL-X Sector-Neutral ML (per-sector, quarterly PIT) | 71.2% | -13.97% | 1.51 | 13.97% | 0.0% | 0.0% | 66.2% |
| FinRL-X ML Bucket Selection (Stacking/RF/GBM/XGB/LGBM, quarterly PIT) | 65.6% | -16.45% | 1.02 | 17.67% | 0.0% | 0.0% | 61.3% |
| FinRL DRL Portfolio (PPO, walk-forward weekly) | 77.2% | -14.28% | 2.25 | 14.33% | 0.0% | 0.0% | 74.1% |
| FinRL DRL Portfolio (A2C, walk-forward weekly) | 76.8% | -13.98% | 2.18 | 13.98% | 0.0% | 0.0% | 72.1% |
| FinRL DRL Ensemble (rl_model.py best of A2C/PPO/DDPG) | 77.0% | -14.25% | 2.23 | 14.25% | 0.0% | 0.0% | 73.8% |
| Equal-weight 25 single stocks (monthly rebalance) | 76.8% | -14.43% | 2.30 | 14.47% | 0.0% | 0.0% | 74.2% |
| SPY buy-and-hold | 70.0% | -16.45% | 1.66 | 16.49% | 0.3% | 0.0% | 65.7% |
| Equal-weight 11 sector SPDRs (monthly rebalance) | 71.8% | -14.00% | 1.66 | 14.28% | 0.0% | 0.0% | 67.9% |
| 60/40 SPY/BOXX (monthly rebalance) | 73.5% | -9.87% | 1.91 | 9.90% | 0.3% | 0.0% | 66.1% |
| BOXX alone | 100.0% | 0.28% | 12.83 | 0.26% | 79.8% | 81.4% | 46.5% |

## Matched 0.25% Volatility-Target Overlay Over BOXX (Modular Risk-Overlay Control)

FinRL-X's pipeline contract (`w_t = R_t(T_t(A_t(S_t(X_<=t))))`) lets the same daily `v1.1.0` risk overlay `R_t` (`0.25%` annualised target volatility from `max(20d, 60d)` realized sleeve covariance, `15%` sleeve cap, `0.2%` cash buffer, and the residual in `BOXX` with ex-dividend step-aside) wrap any upstream ML or DRL sleeve without lookahead (`wrap_vol_target_over_reserve`). The tables below isolate what changes when only the inner equity sleeve is swapped at the exact `0.25%` volatility budget.

### Vol-Matched 0.25% Overlay at Cost = 2 bps

| Strategy | CAGR | Vol | Sharpe 0% rf | Sharpe vs 13w T-bill | Sortino 0% rf | Max DD | R2 | Notes |
|---|---|---|---|---|---|---|---|---|
| Defensive Carry v1.1.0 (live 0.25% vol, cb0ab0eaf890) | 4.65% | 0.45% | 10.20 | -0.15 | 24.40 | 0.19% | 0.995 | sleeve avg 2.1%, turnover 1.8x/yr |
| BOXX + 0.25% vol FinRL DRL Ensemble | 4.87% | 0.44% | 10.80 | 0.28 | 27.23 | 0.14% | 0.997 | DRL Ensemble sleeve, sleeve avg 2.0%, turnover 1.0x/yr |
| BOXX + 0.25% vol FinRL DRL PPO | 4.87% | 0.44% | 10.81 | 0.28 | 26.98 | 0.14% | 0.997 | DRL PPO sleeve, sleeve avg 2.0%, turnover 1.0x/yr |
| BOXX + 0.25% vol FinRL DRL A2C | 4.86% | 0.44% | 10.79 | 0.26 | 26.76 | 0.14% | 0.997 | DRL A2C sleeve, sleeve avg 2.0%, turnover 1.0x/yr |
| BOXX + 0.25% vol FinRL-X ML Stock Selection (equal weight, PIT) | 4.81% | 0.40% | 11.70 | 0.18 | 31.48 | 0.12% | 0.996 | ML equal-weight (10% cap leaves 30-40% unallocated), sleeve avg 0.8%, turnover 0.9x/yr |
| BOXX + 0.25% vol Equal-weight 25 single stocks | 4.87% | 0.44% | 10.81 | 0.28 | 26.97 | 0.14% | 0.997 | same 25-stock universe 1/N control, sleeve avg 2.0%, turnover 1.0x/yr |
| BOXX + 0.25% vol SPY | 4.78% | 0.44% | 10.54 | 0.10 | 25.90 | 0.13% | 0.996 | SPY sleeve, sleeve avg 1.8%, turnover 1.0x/yr |
| BOXX alone | 4.59% | 0.40% | 11.31 | -0.29 | 23.95 | 0.26% | 0.997 | turnover 0.3x/yr |

#### Rolling 30-Session Windows vs Live v1.1.0 (2 bps)

| Alternative | 30s Windows Up | Worst 30s Ret | 30s Med Sharpe | Worst 30s DD | Beats v1.1.0 on 30s Sharpe | Beats v1.1.0 on 30s DD | Beats v1.1.0 on 30s Ret |
|---|---|---|---|---|---|---|---|
| Defensive Carry v1.1.0 (live 0.25% vol, cb0ab0eaf890) | 100.0% | 0.14% | 11.26 | 0.19% | n/a | n/a | n/a |
| BOXX + 0.25% vol FinRL DRL Ensemble | 100.0% | 0.20% | 12.04 | 0.14% | 72.7% | 71.5% | 76.2% |
| BOXX + 0.25% vol FinRL DRL PPO | 100.0% | 0.21% | 12.19 | 0.14% | 75.4% | 69.3% | 78.2% |
| BOXX + 0.25% vol FinRL DRL A2C | 100.0% | 0.21% | 12.17 | 0.14% | 72.8% | 61.9% | 76.7% |
| BOXX + 0.25% vol FinRL-X ML Stock Selection (equal weight, PIT) | 100.0% | 0.29% | 12.82 | 0.12% | 82.6% | 76.1% | 64.2% |
| BOXX + 0.25% vol Equal-weight 25 single stocks | 100.0% | 0.21% | 12.18 | 0.14% | 75.5% | 69.3% | 77.9% |
| BOXX + 0.25% vol SPY | 100.0% | 0.21% | 11.81 | 0.13% | 67.0% | 65.1% | 66.1% |
| BOXX alone | 100.0% | 0.28% | 12.83 | 0.26% | 77.4% | 81.3% | 41.9% |

### Vol-Matched 0.25% Overlay at Cost = 10 bps

| Strategy | CAGR | Vol | Sharpe 0% rf | Sharpe vs 13w T-bill | Sortino 0% rf | Max DD | R2 | Notes |
|---|---|---|---|---|---|---|---|---|
| Defensive Carry v1.1.0 (live 0.25% vol, cb0ab0eaf890) | 4.50% | 0.46% | 9.66 | -0.43 | 21.40 | 0.19% | 0.995 | sleeve avg 2.1%, turnover 1.8x/yr |
| BOXX + 0.25% vol FinRL DRL Ensemble | 4.79% | 0.45% | 10.38 | 0.11 | 24.16 | 0.18% | 0.997 | DRL Ensemble sleeve, sleeve avg 2.0%, turnover 1.0x/yr |
| BOXX + 0.25% vol FinRL DRL PPO | 4.79% | 0.45% | 10.39 | 0.11 | 24.02 | 0.18% | 0.997 | DRL PPO sleeve, sleeve avg 2.0%, turnover 1.0x/yr |
| BOXX + 0.25% vol FinRL DRL A2C | 4.77% | 0.45% | 10.37 | 0.09 | 23.84 | 0.18% | 0.997 | DRL A2C sleeve, sleeve avg 2.0%, turnover 1.0x/yr |
| BOXX + 0.25% vol FinRL-X ML Stock Selection (equal weight, PIT) | 4.74% | 0.41% | 11.21 | 0.02 | 27.16 | 0.18% | 0.996 | ML equal-weight (10% cap leaves 30-40% unallocated), sleeve avg 0.8%, turnover 0.9x/yr |
| BOXX + 0.25% vol Equal-weight 25 single stocks | 4.79% | 0.45% | 10.39 | 0.11 | 24.02 | 0.18% | 0.997 | same 25-stock universe 1/N control, sleeve avg 2.0%, turnover 1.0x/yr |
| BOXX + 0.25% vol SPY | 4.70% | 0.45% | 10.14 | -0.06 | 23.22 | 0.18% | 0.996 | SPY sleeve, sleeve avg 1.8%, turnover 1.0x/yr |
| BOXX alone | 4.57% | 0.40% | 11.14 | -0.33 | 23.05 | 0.26% | 0.997 | turnover 0.3x/yr |

#### Rolling 30-Session Windows vs Live v1.1.0 (10 bps)

| Alternative | 30s Windows Up | Worst 30s Ret | 30s Med Sharpe | Worst 30s DD | Beats v1.1.0 on 30s Sharpe | Beats v1.1.0 on 30s DD | Beats v1.1.0 on 30s Ret |
|---|---|---|---|---|---|---|---|
| Defensive Carry v1.1.0 (live 0.25% vol, cb0ab0eaf890) | 100.0% | 0.12% | 11.03 | 0.19% | n/a | n/a | n/a |
| BOXX + 0.25% vol FinRL DRL Ensemble | 100.0% | 0.20% | 11.87 | 0.18% | 77.1% | 71.7% | 79.9% |
| BOXX + 0.25% vol FinRL DRL PPO | 100.0% | 0.21% | 12.08 | 0.18% | 78.4% | 68.2% | 82.1% |
| BOXX + 0.25% vol FinRL DRL A2C | 100.0% | 0.21% | 12.06 | 0.18% | 77.1% | 64.2% | 81.0% |
| BOXX + 0.25% vol FinRL-X ML Stock Selection (equal weight, PIT) | 100.0% | 0.29% | 12.72 | 0.18% | 84.4% | 76.7% | 68.5% |
| BOXX + 0.25% vol Equal-weight 25 single stocks | 100.0% | 0.21% | 12.08 | 0.18% | 78.3% | 69.3% | 82.0% |
| BOXX + 0.25% vol SPY | 100.0% | 0.21% | 11.69 | 0.18% | 71.3% | 65.0% | 71.0% |
| BOXX alone | 100.0% | 0.28% | 12.83 | 0.26% | 79.8% | 81.4% | 46.5% |

## What the Results Show

- **On the challenge's risk-control and 0%-rf axes, unscaled ML and DRL modules lose to Defensive Carry because of volatility budget, not code defects.** At 2 bps, live `Defensive Carry v1.1.0` posts a `10.20` Sharpe at 0% risk-free (`24.40` Sortino, `0.19%` maximum drawdown, `0.995` log-equity R2, `100.0%` positive 30-session windows). Across the `951` overlapping 30-session windows, none of the seven unscaled ML and DRL rows ever had a smaller drawdown (`0.0%`), and their 30-session 0%-rf Sharpe beat `v1.1.0` in `0.0%` to `0.3%` of windows (`0.0%` to `0.4%` at 10 bps).
- **Controlling for the 25-stock universe shows the DRL and ML gains over SPY come from the 25-stock universe itself rather than active weight tilts.** On the same 25 stocks at 2 bps, plain `Equal-weight 25 single stocks (monthly rebalance)` achieves `21.29%` CAGR, `1.47` Sharpe at 0% risk-free, `1.14` Sharpe above 13-week bills, and `16.83%` max drawdown with `0.9x/yr` turnover. That matches `FinRL DRL Ensemble` (`20.97%` CAGR, `1.48` Sharpe at 0% rf, `1.14` Sharpe above bills, mean L1 distance `0.4079` from uniform `1/25`) and `FinRL DRL PPO` (`21.27%` CAGR, `1.47` Sharpe at 0% rf, `1.13` Sharpe above bills, mean L1 distance `0.0028` from uniform `1/25` under `StockPortfolioEnv`'s bounded softmax action mapping), and exceeds `FinRL DRL A2C` (`1.43` / `1.08`, L1 `0.2725`) and all four ML stock-selection rows (`0.69` to `1.42` Sharpe at 0% rf, `0.44` to `1.08` above bills).
- **Inside the matched `BOXX + 0.25%` daily volatility overlay, `R_t` supplies over 90% of the risk-adjusted profile and `1/25` equal weight matches DRL to the basis point.** Applying `v1.1.0`'s daily `BOXX + 0.25%` overlay to `FinRL DRL Ensemble` lifts its 0%-rf Sharpe at 2 bps from `1.48` to `10.80` (`4.87%` CAGR, `+0.28` Sharpe above 13-week bills, `0.14%` max drawdown, `2.0%` average sleeve), matching `BOXX + 0.25% vol FinRL DRL PPO` (`10.81` Sharpe at 0% rf, `+0.28` above bills, `0.14%` max drawdown) and `BOXX + 0.25% vol Equal-weight 25 single stocks` (`10.81` Sharpe at 0% rf, `+0.28` above bills, `0.14%` max drawdown). `BOXX + 0.25% vol FinRL-X ML Stock Selection (equal weight, PIT)` posts a higher `11.70` 0%-rf Sharpe (`+0.18` above bills, `0.12%` max drawdown) because `ml_strategy.py`'s `10%` single-name cap leaves `30%` to `40%` of its 6 to 7 quarterly picks unallocated, shrinking average equity exposure to `0.8%` (`BOXX` alone is `11.31`). Live `Defensive Carry v1.1.0` trades the 11 GICS sector SPDRs rather than the upstream config's 25 single stocks so the universe has zero ex-post single-stock selection bias and a single issuer-published dividend calendar.

## Upstream FinRL-X Bugs Found and Shimmed Without Modifying Framework Files

Running the four upstream ML and DRL modules uncovered three defects in the upstream framework code:

1. **Missing `self.logger` on `BaseStrategy` (`src/strategies/base_strategy.py` vs `ml_strategy.py:862`)**: `MLStockSelectionStrategy.generate_weights` logs model training status via `self.logger.info(...)`, which `BaseStrategy.__init__` never initialises (`AttributeError`). `benchmark.py` attaches a standard Python logger on the strategy instance before calling `generate_weights`.
2. **Terminal `DummyVecEnv` auto-reset wipes DRL action history (`src/strategies/rl_model.py:67` and `src/strategies/fundamental_portfolio_drl.py:72`)**: `_safe_DRL_prediction` steps a Stable-Baselines3 `DummyVecEnv` until `dones[0]` is True and only then calls `test_env.env_method("save_action_memory")`. Because `DummyVecEnv.step` automatically calls `env.reset()` on the terminal step before returning, `actions_memory` and `asset_memory` are wiped back to a single initial equal-weight row. `rollout_unwrapped` in `benchmark.py` steps the unwrapped `StockPortfolioEnv` and exits at `terminal`, preserving the complete out-of-sample weight and return trajectory.
3. **`StockPortfolioEnv` constructor mismatch (`src/strategies/fundamental_portfolio_drl.py:293`)**: `fundamental_portfolio_drl.py` passes `k_eig=10` and `state_space = stock_dim + 10 + stock_dim * len(IND)` to `finrl==0.3.7`'s `StockPortfolioEnv`, which accepts no `k_eig` argument and requires `state_space == stock_dim` (matching its `(stock_dim + len(tech_indicator_list), stock_dim)` observation).

## Reproducing

To verify `results.md` from the committed `out/metrics.json` using only `requirements-lock.txt`:

```bash
python research/ml_drl_benchmark/benchmark.py --render-only
```

To re-train all ML and DRL folds from scratch in a separate virtual environment (keeping the live trading environment untouched):

```bash
python3.11 -m venv .venv-ml && source .venv-ml/bin/activate
pip install --require-hashes -r requirements-lock.txt
pip install -r research/comparison/requirements.txt -r research/ml_drl_benchmark/requirements.txt
python research/ml_drl_benchmark/benchmark.py
```
