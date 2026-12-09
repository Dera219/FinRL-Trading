Config 71b014db16d8; pass bar in PASS_BAR.md

### 2017-01-03 to 2022-12-30 (BIL total return as the reserve), 2 bps per trade

| Variant | CAGR | Vol | Sharpe | Sortino | Max DD | R2 | Sharpe vs reserve | 30d gain | 30d median Sharpe | 30d DD p95 | 30d DD worst | Notes |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Defensive Carry (as configured) | 1.28% | 0.53% | 2.40 | 3.45 | 0.56% | 0.918 | 0.54 | 81% | 2.52 | 0.42% | 0.55% | sleeve avg 4.1%, turnover 1.9x/yr |
| volume-confirmed trend (50-day up minus down dollar volume > 0) | 1.22% | 0.51% | 2.36 | 3.38 | 0.54% | 0.916 | 0.43 | 80% | 2.57 | 0.46% | 0.54% | sleeve avg 3.9%, turnover 3.0x/yr |
| skip abnormal volume (last day > 3x its 60-day median) | 1.29% | 0.53% | 2.44 | 3.52 | 0.61% | 0.916 | 0.57 | 82% | 2.48 | 0.42% | 0.51% | sleeve avg 4.1%, turnover 2.1x/yr |
| close above VWAP (20-day average) | 1.06% | 0.47% | 2.26 | 3.29 | 0.79% | 0.873 | 0.10 | 77% | 2.14 | 0.27% | 0.50% | sleeve avg 3.4%, turnover 3.7x/yr |
| rising participation (20-day trades >= 100-day trades) | 1.10% | 0.45% | 2.45 | 3.56 | 0.54% | 0.913 | 0.21 | 80% | 2.63 | 0.39% | 0.54% | sleeve avg 2.1%, turnover 2.3x/yr |
| control for 'volume-confirmed trend': no filter, target vol 0.47% | 1.28% | 0.51% | 2.50 | 3.61 | 0.53% | 0.919 | 0.56 | 81% | 2.54 | 0.39% | 0.52% | sleeve avg 3.9%, turnover 1.8x/yr |
| control for 'skip abnormal volume': no filter, target vol 0.50% | 1.28% | 0.53% | 2.40 | 3.45 | 0.56% | 0.918 | 0.54 | 81% | 2.52 | 0.42% | 0.55% | sleeve avg 4.1%, turnover 1.9x/yr |
| control for 'close above VWAP': no filter, target vol 0.42% | 1.24% | 0.46% | 2.67 | 3.92 | 0.44% | 0.914 | 0.54 | 81% | 2.75 | 0.34% | 0.44% | sleeve avg 3.4%, turnover 1.6x/yr |
| control for 'rising participation': no filter, target vol 0.26% | 1.14% | 0.34% | 3.34 | 5.22 | 0.30% | 0.896 | 0.47 | 83% | 3.04 | 0.21% | 0.29% | sleeve avg 2.1%, turnover 1.0x/yr |

### 2023-01-03 to 2026-11-25 (real BOXX), 2 bps per trade

| Variant | CAGR | Vol | Sharpe | Sortino | Max DD | R2 | Sharpe vs reserve | 30d gain | 30d median Sharpe | 30d DD p95 | 30d DD worst | Notes |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Defensive Carry (as configured) | 4.66% | 0.62% | 7.35 | 14.07 | 0.39% | 0.993 | 0.10 | 99% | 8.54 | 0.23% | 0.39% | sleeve avg 4.2%, turnover 2.8x/yr |
| volume-confirmed trend (50-day up minus down dollar volume > 0) | 4.49% | 0.61% | 7.23 | 13.59 | 0.36% | 0.992 | -0.22 | 99% | 8.39 | 0.25% | 0.36% | sleeve avg 3.9%, turnover 4.1x/yr |
| skip abnormal volume (last day > 3x its 60-day median) | 4.66% | 0.62% | 7.37 | 14.09 | 0.39% | 0.993 | 0.10 | 99% | 8.62 | 0.23% | 0.39% | sleeve avg 4.2%, turnover 2.9x/yr |
| close above VWAP (20-day average) | 4.50% | 0.57% | 7.77 | 15.19 | 0.39% | 0.992 | -0.22 | 99% | 8.52 | 0.16% | 0.39% | sleeve avg 3.1%, turnover 4.5x/yr |
| rising participation (20-day trades >= 100-day trades) | 4.69% | 0.52% | 8.80 | 18.09 | 0.36% | 0.996 | 0.22 | 99% | 10.07 | 0.18% | 0.36% | sleeve avg 2.5%, turnover 3.1x/yr |
| control for 'volume-confirmed trend': no filter, target vol 0.45% | 4.66% | 0.58% | 7.82 | 15.52 | 0.36% | 0.994 | 0.12 | 99% | 8.95 | 0.21% | 0.36% | sleeve avg 3.9%, turnover 2.6x/yr |
| control for 'skip abnormal volume': no filter, target vol 0.50% | 4.66% | 0.62% | 7.35 | 14.07 | 0.39% | 0.993 | 0.10 | 99% | 8.54 | 0.23% | 0.39% | sleeve avg 4.2%, turnover 2.8x/yr |
| control for 'close above VWAP': no filter, target vol 0.37% | 4.66% | 0.52% | 8.75 | 18.62 | 0.29% | 0.995 | 0.15 | 100% | 9.86 | 0.18% | 0.29% | sleeve avg 3.1%, turnover 2.2x/yr |
| control for 'rising participation': no filter, target vol 0.29% | 4.65% | 0.47% | 9.69 | 22.20 | 0.23% | 0.995 | 0.14 | 100% | 10.66 | 0.15% | 0.23% | sleeve avg 2.5%, turnover 1.9x/yr |

### 2017-01-03 to 2022-12-30 (BIL total return as the reserve), 10 bps per trade

| Variant | CAGR | Vol | Sharpe | Sortino | Max DD | R2 | Sharpe vs reserve | 30d gain | 30d median Sharpe | 30d DD p95 | 30d DD worst | Notes |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Defensive Carry (as configured) | 1.13% | 0.54% | 2.11 | 2.99 | 0.66% | 0.907 | 0.23 | 79% | 2.27 | 0.43% | 0.56% | sleeve avg 4.1%, turnover 1.9x/yr |
| volume-confirmed trend (50-day up minus down dollar volume > 0) | 0.98% | 0.52% | 1.89 | 2.66 | 0.60% | 0.892 | -0.08 | 76% | 2.17 | 0.47% | 0.54% | sleeve avg 3.9%, turnover 3.0x/yr |
| skip abnormal volume (last day > 3x its 60-day median) | 1.12% | 0.53% | 2.11 | 2.99 | 0.71% | 0.902 | 0.21 | 79% | 2.29 | 0.44% | 0.52% | sleeve avg 4.1%, turnover 2.1x/yr |
| close above VWAP (20-day average) | 0.76% | 0.47% | 1.62 | 2.29 | 1.02% | 0.802 | -0.60 | 70% | 1.59 | 0.29% | 0.51% | sleeve avg 3.4%, turnover 3.7x/yr |
| rising participation (20-day trades >= 100-day trades) | 0.91% | 0.45% | 2.03 | 2.88 | 0.57% | 0.890 | -0.27 | 77% | 1.99 | 0.40% | 0.55% | sleeve avg 2.1%, turnover 2.3x/yr |
| control for 'volume-confirmed trend': no filter, target vol 0.47% | 1.13% | 0.51% | 2.20 | 3.15 | 0.62% | 0.909 | 0.25 | 80% | 2.30 | 0.41% | 0.53% | sleeve avg 3.9%, turnover 1.8x/yr |
| control for 'skip abnormal volume': no filter, target vol 0.50% | 1.13% | 0.54% | 2.11 | 2.99 | 0.66% | 0.907 | 0.23 | 79% | 2.27 | 0.43% | 0.56% | sleeve avg 4.1%, turnover 1.9x/yr |
| control for 'close above VWAP': no filter, target vol 0.42% | 1.11% | 0.46% | 2.39 | 3.45 | 0.51% | 0.904 | 0.23 | 80% | 2.52 | 0.35% | 0.45% | sleeve avg 3.4%, turnover 1.6x/yr |
| control for 'rising participation': no filter, target vol 0.26% | 1.06% | 0.34% | 3.08 | 4.71 | 0.34% | 0.889 | 0.15 | 82% | 2.96 | 0.21% | 0.29% | sleeve avg 2.1%, turnover 1.0x/yr |

### 2023-01-03 to 2026-11-25 (real BOXX), 10 bps per trade

| Variant | CAGR | Vol | Sharpe | Sortino | Max DD | R2 | Sharpe vs reserve | 30d gain | 30d median Sharpe | 30d DD p95 | 30d DD worst | Notes |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Defensive Carry (as configured) | 4.42% | 0.63% | 6.90 | 12.81 | 0.40% | 0.993 | -0.33 | 99% | 8.19 | 0.25% | 0.40% | sleeve avg 4.2%, turnover 2.8x/yr |
| volume-confirmed trend (50-day up minus down dollar volume > 0) | 4.14% | 0.62% | 6.60 | 11.96 | 0.36% | 0.991 | -0.89 | 99% | 7.87 | 0.27% | 0.36% | sleeve avg 3.9%, turnover 4.1x/yr |
| skip abnormal volume (last day > 3x its 60-day median) | 4.42% | 0.63% | 6.91 | 12.82 | 0.40% | 0.993 | -0.34 | 99% | 8.24 | 0.25% | 0.40% | sleeve avg 4.2%, turnover 2.9x/yr |
| close above VWAP (20-day average) | 4.12% | 0.58% | 7.01 | 13.03 | 0.39% | 0.989 | -1.04 | 99% | 7.88 | 0.20% | 0.39% | sleeve avg 3.1%, turnover 4.5x/yr |
| rising participation (20-day trades >= 100-day trades) | 4.43% | 0.53% | 8.20 | 16.06 | 0.37% | 0.996 | -0.40 | 99% | 9.67 | 0.20% | 0.37% | sleeve avg 2.5%, turnover 3.1x/yr |
| control for 'volume-confirmed trend': no filter, target vol 0.45% | 4.44% | 0.59% | 7.36 | 14.10 | 0.37% | 0.993 | -0.33 | 99% | 8.74 | 0.23% | 0.37% | sleeve avg 3.9%, turnover 2.6x/yr |
| control for 'skip abnormal volume': no filter, target vol 0.50% | 4.42% | 0.63% | 6.90 | 12.81 | 0.40% | 0.993 | -0.33 | 99% | 8.20 | 0.25% | 0.40% | sleeve avg 4.2%, turnover 2.8x/yr |
| control for 'close above VWAP': no filter, target vol 0.37% | 4.48% | 0.53% | 8.27 | 16.78 | 0.30% | 0.994 | -0.31 | 100% | 9.56 | 0.19% | 0.30% | sleeve avg 3.1%, turnover 2.2x/yr |
| control for 'rising participation': no filter, target vol 0.29% | 4.49% | 0.48% | 9.18 | 19.71 | 0.24% | 0.995 | -0.34 | 100% | 10.53 | 0.18% | 0.24% | sleeve avg 2.5%, turnover 1.9x/yr |

## Verdicts against the pass bar

- **volume-confirmed trend (50-day up minus down dollar volume > 0)**: FAIL (11 of 16 checks): Sharpe 2.36 vs 2.40 (2017-01-03 to 2022-12-30 at 2 bps); 30d DD p95 0.46% vs 0.42% (2017-01-03 to 2022-12-30 at 2 bps); Sharpe 7.23 vs 7.35 (2023-01-03 to 2026-11-25 at 2 bps); 30d DD p95 0.25% vs 0.23% (2023-01-03 to 2026-11-25 at 2 bps); ...
  - against its same-size control: lower on 7 of 8 Sharpe comparisons
- **skip abnormal volume (last day > 3x its 60-day median)**: FAIL (8 of 16 checks): Sharpe 2.44 vs 2.40 (2017-01-03 to 2022-12-30 at 2 bps); max DD 0.61% vs 0.56% (2017-01-03 to 2022-12-30 at 2 bps); 30d median Sharpe 2.48 vs 2.52 (2017-01-03 to 2022-12-30 at 2 bps); Sharpe 7.37 vs 7.35 (2023-01-03 to 2026-11-25 at 2 bps); ...
  - against its same-size control: lower on 1 of 8 Sharpe comparisons
- **close above VWAP (20-day average)**: FAIL (8 of 16 checks): Sharpe 2.26 vs 2.40 (2017-01-03 to 2022-12-30 at 2 bps); max DD 0.79% vs 0.56% (2017-01-03 to 2022-12-30 at 2 bps); 30d median Sharpe 2.14 vs 2.52 (2017-01-03 to 2022-12-30 at 2 bps); 30d median Sharpe 8.52 vs 8.54 (2023-01-03 to 2026-11-25 at 2 bps); ...
  - against its same-size control: lower on 8 of 8 Sharpe comparisons
- **rising participation (20-day trades >= 100-day trades)**: FAIL (3 of 16 checks): Sharpe 2.45 vs 2.40 (2017-01-03 to 2022-12-30 at 2 bps); Sharpe 2.03 vs 2.11 (2017-01-03 to 2022-12-30 at 10 bps); 30d median Sharpe 1.99 vs 2.27 (2017-01-03 to 2022-12-30 at 10 bps)
  - against its same-size control: lower on 8 of 8 Sharpe comparisons
