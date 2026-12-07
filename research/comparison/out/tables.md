| Strategy | CAGR | Vol | Sharpe 0% rf | Sharpe vs 13w T-bill | Sortino 0% rf | Max DD | R2 (log equity) | Notes |
|---|---|---|---|---|---|---|---|---|
| Defensive Carry (ours) | 4.66% | 0.62% | 7.36 | -0.10 | 14.09 | 0.39% | 0.993 | sleeve avg 4.2%, turnover 2.8x/yr |
| Adaptive Rotation v1.2.2 (weekly weights + daily stop-loss exits) | 22.62% | 19.94% | 1.12 | 0.89 | 1.70 | 19.42% | 0.946 | turnover 66.0x/yr, 50 stop-loss days |
| Adaptive Rotation v1.2.2 (weekly weights only) | 25.05% | 20.32% | 1.20 | 0.97 | 1.83 | 17.87% | 0.947 | turnover 65.8x/yr |
| TSMOM sectors (framework signal, long-only, rest in cash) | 4.81% | 6.34% | 0.77 | 0.04 | 1.09 | 9.27% | 0.913 | turnover 1.9x/yr, avg 4.9 of 11 sectors held |
| SPY buy-and-hold | 18.14% | 15.41% | 1.16 | 0.86 | 1.72 | 19.00% | 0.961 | turnover 0.3x/yr |
| Equal-weight 11 sector SPDRs (monthly rebalance) | 13.36% | 12.50% | 1.07 | 0.70 | 1.55 | 16.17% | 0.958 | turnover 0.6x/yr |
| 60/40 SPY/BOXX (monthly rebalance) | 12.73% | 9.16% | 1.35 | 0.85 | 2.01 | 11.51% | 0.971 | turnover 0.4x/yr |
| BOXX alone | 4.59% | 0.40% | 11.31 | -0.29 | 23.95 | 0.26% | 0.997 | turnover 0.3x/yr |

| Strategy | 30-session windows up | Worst 30-session return | 30s Sharpe p5 | 30s Sharpe median | 30s Sharpe p95 | Median 30s max DD | Worst 30s max DD |
|---|---|---|---|---|---|---|---|
| Defensive Carry (ours) | 98.9% | -0.16% | 2.00 | 8.47 | 13.63 | 0.07% | 0.39% |
| Adaptive Rotation v1.2.2 (weekly weights + daily stop-loss exits) | 64.5% | -14.26% | -2.88 | 1.02 | 5.23 | 4.77% | 14.80% |
| Adaptive Rotation v1.2.2 (weekly weights only) | 65.0% | -12.14% | -2.38 | 1.11 | 5.18 | 5.22% | 14.02% |
| TSMOM sectors (framework signal, long-only, rest in cash) | 66.4% | -6.17% | -2.98 | 1.21 | 4.81 | 1.47% | 6.33% |
| SPY buy-and-hold | 70.0% | -16.45% | -2.65 | 1.66 | 6.07 | 2.98% | 16.49% |
| Equal-weight 11 sector SPDRs (monthly rebalance) | 71.9% | -14.00% | -3.13 | 1.67 | 5.06 | 2.70% | 14.28% |
| 60/40 SPY/BOXX (monthly rebalance) | 73.5% | -9.86% | -2.46 | 1.91 | 6.37 | 1.77% | 9.90% |
| BOXX alone | 100.0% | 0.28% | 7.97 | 12.83 | 18.39 | 0.03% | 0.26% |

| Alternative | Beats ours on 30s Sharpe (0% rf) | Beats ours on 30s max DD | Ties on max DD | Beats ours on 30s return |
|---|---|---|---|---|
| Adaptive Rotation v1.2.2 (weekly weights + daily stop-loss exits) | 3.3% | 0.0% | 0.0% | 60.1% |
| Adaptive Rotation v1.2.2 (weekly weights only) | 2.2% | 0.0% | 0.0% | 61.9% |
| TSMOM sectors (framework signal, long-only, rest in cash) | 0.0% | 0.0% | 0.0% | 51.9% |
| SPY buy-and-hold | 0.3% | 0.0% | 0.0% | 65.6% |
| Equal-weight 11 sector SPDRs (monthly rebalance) | 0.0% | 0.0% | 0.0% | 67.8% |
| 60/40 SPY/BOXX (monthly rebalance) | 0.3% | 0.0% | 0.0% | 66.1% |
| BOXX alone | 91.1% | 93.8% | 0.0% | 41.7% |
