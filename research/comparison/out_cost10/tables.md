| Strategy | CAGR | Vol | Sharpe 0% rf | Sharpe vs 13w T-bill | Sortino 0% rf | Max DD | R2 (log equity) | Notes |
|---|---|---|---|---|---|---|---|---|
| Defensive Carry (ours) | 4.43% | 0.63% | 6.91 | -0.43 | 12.83 | 0.40% | 0.993 | sleeve avg 4.2%, turnover 2.8x/yr |
| Adaptive Rotation v1.2.2 (weekly weights + daily stop-loss exits) | 16.31% | 19.94% | 0.86 | 0.63 | 1.28 | 20.70% | 0.909 | turnover 66.0x/yr, 50 stop-loss days |
| Adaptive Rotation v1.2.2 (weekly weights only) | 18.63% | 20.30% | 0.94 | 0.71 | 1.42 | 19.16% | 0.913 | turnover 65.8x/yr |
| TSMOM sectors (framework signal, long-only, rest in cash) | 4.66% | 6.34% | 0.75 | 0.02 | 1.06 | 9.32% | 0.909 | turnover 1.9x/yr, avg 4.9 of 11 sectors held |
| SPY buy-and-hold | 18.11% | 15.41% | 1.16 | 0.86 | 1.72 | 19.00% | 0.961 | turnover 0.3x/yr |
| Equal-weight 11 sector SPDRs (monthly rebalance) | 13.31% | 12.50% | 1.06 | 0.69 | 1.55 | 16.18% | 0.958 | turnover 0.6x/yr |
| 60/40 SPY/BOXX (monthly rebalance) | 12.69% | 9.16% | 1.35 | 0.85 | 2.01 | 11.51% | 0.971 | turnover 0.4x/yr |
| BOXX alone | 4.57% | 0.40% | 11.14 | -0.33 | 23.05 | 0.26% | 0.997 | turnover 0.3x/yr |

| Strategy | 30-session windows up | Worst 30-session return | 30s Sharpe p5 | 30s Sharpe median | 30s Sharpe p95 | Median 30s max DD | Worst 30s max DD |
|---|---|---|---|---|---|---|---|
| Defensive Carry (ours) | 98.8% | -0.21% | 1.58 | 8.19 | 13.33 | 0.08% | 0.40% |
| Adaptive Rotation v1.2.2 (weekly weights + daily stop-loss exits) | 60.0% | -14.81% | -3.22 | 0.73 | 4.91 | 5.03% | 15.09% |
| Adaptive Rotation v1.2.2 (weekly weights only) | 61.2% | -12.67% | -2.72 | 0.84 | 4.84 | 5.37% | 14.31% |
| TSMOM sectors (framework signal, long-only, rest in cash) | 65.9% | -6.19% | -3.05 | 1.13 | 4.79 | 1.47% | 6.35% |
| SPY buy-and-hold | 70.0% | -16.45% | -2.65 | 1.66 | 6.07 | 2.98% | 16.49% |
| Equal-weight 11 sector SPDRs (monthly rebalance) | 71.8% | -14.00% | -3.13 | 1.66 | 5.05 | 2.70% | 14.28% |
| 60/40 SPY/BOXX (monthly rebalance) | 73.5% | -9.87% | -2.46 | 1.91 | 6.37 | 1.77% | 9.90% |
| BOXX alone | 100.0% | 0.28% | 7.96 | 12.83 | 18.39 | 0.03% | 0.26% |

| Alternative | Beats ours on 30s Sharpe (0% rf) | Beats ours on 30s max DD | Ties on max DD | Beats ours on 30s return |
|---|---|---|---|---|
| Adaptive Rotation v1.2.2 (weekly weights + daily stop-loss exits) | 3.3% | 0.0% | 0.0% | 56.5% |
| Adaptive Rotation v1.2.2 (weekly weights only) | 2.7% | 0.0% | 0.0% | 58.6% |
| TSMOM sectors (framework signal, long-only, rest in cash) | 0.0% | 0.0% | 0.0% | 52.4% |
| SPY buy-and-hold | 0.5% | 0.0% | 0.0% | 66.0% |
| Equal-weight 11 sector SPDRs (monthly rebalance) | 0.0% | 0.0% | 0.0% | 68.0% |
| 60/40 SPY/BOXX (monthly rebalance) | 0.5% | 0.0% | 0.0% | 66.8% |
| BOXX alone | 92.2% | 93.7% | 0.0% | 46.4% |
