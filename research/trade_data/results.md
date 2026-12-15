# Does market trade data improve Defensive Carry?

**No.** Four filters built from daily trade data were added, one at a time, on
top of the strategy's trend filter. None passed the bar written before any
result was seen ([PASS_BAR.md](PASS_BAR.md)). Each filter also made the stock
sleeve smaller, and a smaller sleeve on its own (the same strategy with a lower
volatility target, no filter) did better than three of the four; the fourth,
"skip abnormal volume", was within noise of it. Only these four filters were
tested, at one setting each.

This is research only. It was run on the settings live from 1 to 11 December
(fingerprint `71b014db16d8`, 0.5% volatility target) and stays pinned to them; the
live run has used a 0.25% target since 14 December.

## What was tested

Inputs are daily bars from Alpaca's consolidated feed for the eleven sector
funds, 2016 to 2026-11-25. Only measures that a stock split cannot distort are
used (dollar volume, number of trades, VWAP relative to the close). Each one is
read through the previous session, as the live run would see it.

| Filter (a sector is held only if it is in an uptrend and...) | Idea |
|---|---|
| volume-confirmed trend | dollar volume on up days beat down days over 50 sessions |
| skip abnormal volume | yesterday's dollar volume was under 3x its 60-day median |
| close above VWAP | closes sat above the day's VWAP on average over 20 sessions |
| rising participation | the 20-day average trade count is at least the 100-day average |

Both of the strategy's test periods (2017-2022 with BIL as the reserve, and
2023-2026 with real BOXX) were run at 2 and 10 basis points per trade.

## Results

Sharpe ratio at 0%, the filter against the same strategy with no filter and a
sleeve of the same average size:

| Filter | 2017-22, 2 bp | 2023-26, 2 bp | 2017-22, 10 bp | 2023-26, 10 bp | Pass bar |
|---|---|---|---|---|---|
| As configured (no filter) | 2.40 | 7.35 | 2.11 | 6.90 | |
| volume-confirmed trend | 2.36 vs 2.50 | 7.23 vs 7.82 | 1.89 vs 2.20 | 6.60 vs 7.36 | fail, 11 of 16 checks |
| skip abnormal volume | 2.44 vs 2.40 | 7.37 vs 7.35 | 2.11 vs 2.11 | 6.91 vs 6.90 | fail, 8 of 16 |
| close above VWAP | 2.26 vs 2.67 | 7.77 vs 8.75 | 1.62 vs 2.39 | 7.01 vs 8.27 | fail, 8 of 16 |
| rising participation | 2.45 vs 3.34 | 8.80 vs 9.69 | 2.03 vs 3.08 | 8.20 vs 9.18 | fail, 3 of 16 |

Every figure, including the drawdown and 30-session columns, is in
[results_tables.md](results_tables.md).

What it shows:

- "Rising participation" came closest to the bar, and in the recent period it
  raised the Sharpe ratio from 7.35 to 8.80. But it did so by holding a sleeve
  of 2.5% instead of 4.2%. Holding 2.5% with no filter scores 9.69, so the
  trade-count signal subtracts value rather than adding it.
- "Skip abnormal volume" barely changes what is held, and its result is within
  noise of the strategy as configured.
- The sleeve is about 4% of the account, so no filter on it can move the score
  much. The other 96% sits in the reserve.

The study can find a signal when there is one: a test plants a filter that knows
the future in synthetic prices and checks that the same harness rewards it
(`tests/research/test_trade_data_study.py`).

## Reproduce

    # from the repository root, offline, from the committed cache in ./data
    python research/trade_data/study.py

    # or re-download the data first (any Alpaca paper key can read it)
    python research/trade_data/study.py --refresh
