# Defensive Carry against the strategies FinRL-Trading ships

Research note. Every figure below is written by `compare.py` from the run described
here; this file is regenerated from `results_template.md` on each run. The only
figures not produced by the run are the ones quoted from `docs/DEFENSIVE_CARRY.md`
in the "Document" column of the last section. Window: equity is 1.0 at the close of 2022-12-30, the first trades
are at the close of 2023-01-03, the last valued close is 2026-11-27
(980 daily returns, 951 overlapping 30-session windows).

> **Settings.** The Defensive Carry rows here use the settings live from 1 to 11 December 2026: a 0.5% volatility
> target, fingerprint `71b014db16d8`. The live run has used a 0.25% target since 14 December. At that setting the
> design document reports a Sharpe ratio of 10.19 and a maximum drawdown of 0.19% for 2023 to 2026.

## Results

### Whole window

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

### Rolling 30-session windows (the contest scores one 30-session run)

Every overlapping window of 30 daily returns (951 of them, step one session).
Sharpe is at 0% risk-free, annualised with sqrt(252). "Max DD" is the largest fall
from a running peak inside the window.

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

### Head to head with Defensive Carry, window by window

Share of the same 951 windows in which the alternative had the higher Sharpe
(0% risk-free), the smaller maximum drawdown, and the higher return than Defensive
Carry over the identical 30 sessions.

| Alternative | Beats ours on 30s Sharpe (0% rf) | Beats ours on 30s max DD | Ties on max DD | Beats ours on 30s return |
|---|---|---|---|---|
| Adaptive Rotation v1.2.2 (weekly weights + daily stop-loss exits) | 3.3% | 0.0% | 0.0% | 60.1% |
| Adaptive Rotation v1.2.2 (weekly weights only) | 2.2% | 0.0% | 0.0% | 61.9% |
| TSMOM sectors (framework signal, long-only, rest in cash) | 0.0% | 0.0% | 0.0% | 51.9% |
| SPY buy-and-hold | 0.3% | 0.0% | 0.0% | 65.6% |
| Equal-weight 11 sector SPDRs (monthly rebalance) | 0.0% | 0.0% | 0.0% | 67.8% |
| 60/40 SPY/BOXX (monthly rebalance) | 0.3% | 0.0% | 0.0% | 66.1% |
| BOXX alone | 91.1% | 93.8% | 0.0% | 41.7% |

## Reading

**Where Defensive Carry wins.** On the three risk measures taken at face value it is
far ahead of everything the framework ships and of every reference that holds equity
risk:

- Sharpe at 0% risk-free is 7.36; the best risk-taking row is 60/40 at
  1.35, Adaptive Rotation is 1.12 to 1.20, SPY
  1.16. Sortino tells the same story (14.09 against
  2.01 for 60/40).
- Maximum drawdown is 0.39% against 9.27% (TSMOM), 11.51%
  (60/40), 17.87% to 19.42% (Adaptive Rotation) and 19.00% (SPY).
- Stability: 98.9% of 30-session windows ended up and the worst one returned
  -0.16%. Adaptive Rotation ended up in 64.5% of windows with a worst
  window of -14.26%; SPY 70.0% and -16.45%.
- Over a single 30-session draw, which is what the contest scores, our 5th-percentile
  Sharpe (2.00) is positive while every risk-taking row's is negative
  (-2.88 for Adaptive Rotation, -2.65 for SPY). Window
  by window, Adaptive Rotation had the higher 30-session Sharpe in 3.3%
  of windows (stop-loss row; 2.2% without), SPY in 0.3%,
  60/40 in 0.3%, equal-weight sectors in 0.0%, TSMOM in
  0.0%. None of them had the smaller 30-session drawdown in any
  window (0.0%, 0.0%, 0.0%, 0.0%,
  0.0%, 0.0%).

**Where it loses.**

- **Return.** 4.66% a year against 22.62% to 25.05% for Adaptive
  Rotation, 18.14% for SPY, 13.36% for equal-weight sectors and
  12.73% for 60/40, all without dividends. In a given 30-session window the
  alternative simply made more money more often than not: Adaptive Rotation in
  60.1% of windows, SPY 65.6%, equal-weight sectors
  67.8%, 60/40 66.1%, TSMOM 51.9%.
- **Sharpe above Treasury bills.** Ours is -0.10: it earned slightly
  less than the 13-week bill (4.73% a year on the convention used here). Every
  row that holds equities is above ours: Adaptive Rotation 0.89
  to 0.97, SPY 0.86, 60/40 0.85,
  equal-weight sectors 0.70, and TSMOM marginally
  (0.04). The contest does not say which risk-free rate its Sharpe uses.
  If it is 0%, ours leads by a wide margin; if it is the bill rate, ours is at about
  zero and loses to every equity row over this window. The whole 0% Sharpe is carry:
  being paid the bill rate with almost no variance.
- **Against its own reserve.** BOXX alone beats Defensive Carry on every 0%-rate
  measure: Sharpe 11.31 against 7.36, drawdown 0.26%
  against 0.39%, every 30-session window up (100.0%), the higher
  30-session Sharpe in 91.1% of windows and the smaller drawdown in
  93.8%. The equity sleeve costs score on these measures. It did add
  return in most windows (BOXX alone had the higher 30-session return in only
  41.7%), and over the whole window ours returned 4.66% a year
  against 4.59%, but it paid for that in variance and drawdown. Against bills the order reverses: BOXX alone is
  -0.29, ours -0.10.
- **TSMOM made about the same return as ours** (4.81% against 4.66%)
  with far more volatility (6.34% against 0.62%) and a 9.27%
  drawdown. Even so its Sharpe above bills (0.04) is higher than
  ours (-0.10), because it made slightly more than bills and ours
  slightly less.

**What this does and does not show.**

- Adaptive Rotation is a real, strong alternative on return: 22.62% a year with
  the stop-loss exits applied and 25.05% without, after 2 bp costs and a
  one-session execution lag, on very high turnover (Notes column). Its own report
  for the same run (weekly, Friday-close execution, no costs) says 25.24%
  annualised, 20.41% volatility, Sharpe 1.24, drawdown
  -20.11%; the weekly-only row here is close to that, so the two engines
  agree. In this window applying its stop-losses made it slightly worse, not better.
  At 2 bp a trade its turnover is cheap. At 10 bp (`--cost-bps 10`, run 2026-12-07;
  figures typed here from `out_cost10/metrics.json`) it returns 16.31% a year with the
  stop-loss exits and 18.63% without, at a Sharpe of 0.86 and 0.94; ours returns 4.43%
  at a Sharpe of 6.91. It then has the higher 30-session Sharpe in 3.3% and 2.7% of
  windows, never the smaller drawdown, and the higher return in 56.5% and 58.6%. The
  conclusions do not depend on the cost assumption. Its universe is a fixed, hand-picked
  list of large stocks and commodity funds; whether that list benefits from hindsight
  cannot be tested with the data here.
- Its risk is ordinary equity risk: volatility of 19.94%, a 19.42%
  drawdown, and a 30-session window as bad as -14.26%. Under a rule that
  gives 20% to drawdown and 20% to stability and says high returns "without risk
  control will not score well", that is the trade it makes.
- The comparison says nothing about skill in our strategy. Its edge over its own
  reserve is not demonstrated (BOXX alone scores higher at 0%), and it would rank
  last or near last on any measure that rewards return above the bill rate.
- One window, in a rising market with bill yields between 3.60% and 5.52%.
  The 0% Sharpe of a bill-like holding scales with the level of rates; at lower rates
  it shrinks, and the gap to the equity rows on that measure would narrow.
- A 30-session Sharpe is very noisy for the equity rows (5th to 95th percentile:
  -2.65 to 6.07 for SPY, -2.88 to
  5.23 for Adaptive Rotation), so in one contest run an equity strategy
  can land almost anywhere; ours is confined to 2.00 to
  13.63.

## What could not be run

**ML and RL strategies: not run in this environment (benchmarked separately in [`../ml_drl_benchmark/results.md`](../ml_drl_benchmark/results.md)).** In the repository's own environment (`.venv`) none
of the four modules can be imported:

- `src/strategies/ml_strategy.py`: `ModuleNotFoundError: No module named 'sklearn'`
- `src/strategies/ml_bucket_selection.py`: `ModuleNotFoundError: No module named 'sklearn'`
- `src/strategies/rl_model.py`: `ModuleNotFoundError: No module named 'torch'`
- `src/strategies/fundamental_portfolio_drl.py`: `ModuleNotFoundError: No module named 'pypfopt'`

`requirements.txt` installs only what Defensive Carry needs, while scikit-learn, lightgbm,
xgboost, torch and yfinance are listed in `requirements-full.txt`, which is not
installed. Installing them into `.venv` would have changed the repository, which this
study was not allowed to do. Two further gaps would remain after installing them:
`data/fundamental_data_full.csv` (715 tickers) ends at fiscal quarter
2026-03-31, before the end of the window, and the repository holds no daily prices
for those tickers, so a backtest of the picks would need a large download that was out of scope here.
No ML or RL figure appears in this note. A follow-up study in
[`../ml_drl_benchmark/results.md`](../ml_drl_benchmark/results.md) runs all four modules
in an isolated environment on the 25 stocks with complete daily bars and point-in-time
quarterly fundamentals over the same 980-session window at 2 bps and 10 bps.

**`tsmomsignal.py` as shipped does not run on the pinned pandas (3.1.1).** Calling
`TSMOMSignalEngine.generate_signal_one_ticker` raises:

    ValueError: Invalid frequency: M. Failed to parse with error message: ValueError("'M' is no longer supported for offsets. Please use 'ME' instead.")

(the file calls `df.resample("M", ...)`; pandas 3 only accepts `"ME"`). The TSMOM row
above therefore runs the framework's method with one runtime shim, applied only for
the duration of the call and without touching the file: `DataFrame.resample` rewrites
the rule `"M"` to `"ME"`. The signal arithmetic is the framework's. The rest of that
pipeline (`BaseSignalEngine.compute_signals`) was not used because it needs a
`UniverseManager` built from an ML stock-selection table; the daily expansion of the
monthly signal follows the same rule as `_expand_signal_to_daily`.

**Adaptive Rotation ran**, unmodified, through the framework's own
`run_adaptive_rotation_strategy.run_backtest` with `AdaptiveRotationConf_v1.2.2.yaml`:
198 weekly decisions, 50 stop-loss days, 29 fast risk-off
triggers, 0 failed decision dates, regimes {"fast_risk_off": 23, "neutral": 14, "risk_off": 3, "risk_on": 158}, average weekly
invested weight 96.1%, runner error: None. It took 1011.0
seconds; the result is cached in `out/ar_run/rotation_result.json` and the runner's
full output is in `out/ar_run/runner_stdout.log`. Three things about how it is scored
here are choices, listed under Assumptions.

## Reproduce

    # once, on top of requirements-lock.txt: the framework's TSMOM signal needs a market calendar
    pip install -r research/comparison/requirements.txt

    # from the repository root, from the cached data and the cached rotation run (offline)
    python research/comparison/compare.py

    # the same rows at a 10 bp trading cost (writes out_cost10/, leaves this file alone)
    python research/comparison/compare.py --cost-bps 10

    # run the framework's rotation backtest again (it took 1011.0 seconds here, one core)
    python research/comparison/compare.py --rerun-rotation

    # download the prices and ex-dates again (the Treasury bill files are not downloaded; they are
    # yearly CSVs from home.treasury.gov); the keys are read from the environment
    # needs APCA_API_KEY_ID and APCA_API_SECRET_KEY in the environment
    python research/comparison/compare.py --refresh

Files: `compare.py` (the whole study), `results_template.md` (this text with
placeholders), `results.md` (this file), `data/` (the downloaded prices, ex-dividend
dates and Treasury bill files), `out/equity.csv` (daily equity of every row),
`out/metrics.json` (every number in full precision), `out/tables.md`, `out/ar_run/`.
A `--refresh` on a later day can change the last decimals if the vendor revises bars.

## Data

- Downloaded 2026-12-07T17:34:44+00:00 (UTC).
- **Sector SPDRs, BOXX, BIL, SPY**: Alpaca Market Data, consolidated (SIP) daily bars,
  2016-01-04 to 2026-12-04, loaded by the repository's own
  `defensive_carry.research.load_research_data`: raw closes, splits applied from
  Alpaca's corporate-actions record, **not dividend-adjusted** (an Alpaca paper
  account is not paid dividends). Ex-dividend dates from the same record.
- **Adaptive Rotation universe** (33 symbols: the four asset groups, the
  fallback set SPY QQQ IAU XLU XLV, the benchmark QQQ): same source and same
  treatment, daily open/high/low/close/volume, 2017-01-03 to 2026-12-04 (the
  configuration's `start_date` is 2017-01-01),
  written as `{SYMBOL}_daily.csv`, the format the framework expects. The framework's
  own downloader (`deploy.sh`) uses yfinance with `auto_adjust=False`, which is also
  split-adjusted and not dividend-adjusted, so the price basis is the one the
  framework itself uses. Symbols present in both downloads agree to within 0.0e+00.
  No one-day fall of 30% or more or rise of 45% or more remains in any series (the
  test for an unadjusted split); the largest one-day moves are NVDA +31.5% on 2026-11-23; FCX +29.7% on 2020-03-24; SLV -28.5% on 2026-01-30.
- **^GSPC and ^VIX** (needed by the rotation's regime and risk-off logic; Alpaca has
  no index data): Yahoo Finance chart endpoint, daily.
- **Treasury bills**: the US Treasury daily bill-rate files `tb2023.csv` to
  `tb2026.csv` (copied into `data/tbill/`), column "13 WEEKS COUPON EQUIVALENT",
  2023-01-03 to 2026-12-03.

## Assumptions

1. **Timing, identical for every row.** A decision that uses closes up to day d is
   carried out at the close of the next session and earns close-to-close returns from
   the session after that. This is the rule in `defensive_carry/backtest.py`. For
   Adaptive Rotation it means a Friday decision is traded at Monday's close; the
   framework's own performance report assumes it is traded at Friday's close.
2. **Cost.** 2 basis points of the notional traded, on every trade, for every row
   (`run_backtest`'s default and the figure in `docs/DEFENSIVE_CARRY.md`). No spread
   or market-impact model. This flatters the high-turnover rows more than ours.
3. **No dividends, and idle cash earns nothing**, for every row, because that is what
   the contest venue (an Alpaca paper account) pays. All equity rows are therefore
   price-only: the dividends of SPY, the sector funds and the stocks are absent. On a
   live account every equity row would be higher by its dividend yield, which this
   study did not measure.
   BOXX accrues in its price; any distribution it made shows as an ex-date drop in
   the price series used here (`docs/DEFENSIVE_CARRY.md` reports one, in August 2024).
4. **Defensive Carry** is not reimplemented: the row is `run_backtest` with the
   packaged `config.yaml` and its 0.5%-target settings restored (`study_config()`), called once on closes through the session after 2026-11-27.
5. **Adaptive Rotation, three choices.** (a) Weekly target weights are exactly what
   the framework's runner returned; they are traded in full each week with no
   rebalance band. (b) The runner detects daily stop-losses and removes the position
   from its tracking, but its own performance report ignores them. The first rotation
   row applies them (the stopped name is sold at the next close and the proceeds stay
   in cash until the next weekly decision, as the runner's comments describe); the
   second row ignores them, as the runner's report does. (c) The runner only logs fast
   risk-off triggers between weekly decisions ("event logged") and changes no weights;
   neither row invents an exposure cut for them. At the weekly decisions themselves
   the engine does apply its fast risk-off state (see the regime counts above). The backtest was started on 2022-12-30 so that its first
   decision is the one traded on the first session of the window; stop-loss cooldown
   state from before that date is therefore empty.
6. **TSMOM row.** Universe: the eleven sector SPDRs (the same universe as our sleeve).
   Signal: the framework's 12-month rule on month-end closes with its default 10%
   neutral band. Portfolio (my construction, the framework ships none for this
   signal): 1/11 of equity in each sector whose signal is +1, nothing in the others,
   no shorts, the remainder in cash; reset to target when a new monthly signal comes
   into force.
7. **References.** SPY and BOXX are bought once at the first close and held.
   Equal-weight sectors and 60/40 SPY/BOXX are reset to target at the first close of
   each month (decided on the last close of the month before).
8. **Metrics.** Daily simple returns of the equity curve. CAGR uses
   sessions/252 years. Volatility and Sharpe use the sample standard deviation and
   sqrt(252); Sortino is the repository's definition (root mean square of negative
   returns over all days). These are the functions in `defensive_carry/metrics.py`.
   R2 is that module's stability measure (straight-line fit to log equity).
   **Sharpe vs 13-week T-bill**: from each session's return the bill return is
   subtracted, computed as the coupon-equivalent yield published on the previous
   session, times the calendar days since the previous session, divided by 365 (days
   with no publication carry the last yield forward; the single session before the
   files begin uses the first published yield); the mean of that difference over its
   own sample standard deviation, times sqrt(252). The bill return compounded over the
   window on this convention is 4.73% a year.
9. **The contest's formulas are not published.** "Stability" is unspecified; the
   tables give R2 of log equity and the 30-session distributions as two readings of
   it. Documentation and code quality (30% of the score) are not measured here.
10. **This is one historical window, 2023 to 2026, in which US equities rose strongly
   and the 13-week bill yield ranged from 3.60% to 5.52%.** It contains no long bear
   market. Rankings on return and on Sharpe above bills would differ in one.

## Checks against docs/DEFENSIVE_CARRY.md

`compare.py` first repeats the document's 0.5% row, its headline until 13 December (the same
`run_backtest` call `research.py` makes with `--end 2026-11-25`) and then the window
used above.

| Figure | Document, 0.5% row | This run, document's period | This run, window to 2026-11-27 |
|---|---|---|---|
| CAGR | 4.66% | 4.66% | 4.66% |
| Volatility | 0.62% | 0.62% | 0.62% |
| Sharpe, 0% | 7.35 | 7.35 | 7.36 |
| Sortino | 14.07 | 14.07 | 14.09 |
| Max drawdown | 0.39% | 0.39% | 0.39% |
| R2 | 0.993 | 0.993 | 0.993 |
| 30-session windows up | 99% | 98.9% | 98.9% |
| Reserve alone: CAGR / vol / Sharpe / max DD | 4.60% / 0.40% / 11.35 / 0.26% | 4.60% / 0.40% / 11.35 / 0.26% | see BOXX alone row |
| SPY price only: CAGR / vol / Sharpe / max DD | 17.55% / 15.40% / 1.13 / 19.00% | 17.55% / 15.40% / 1.13 / 19.00% | 18.02% / n.a. / 1.15 / n.a. (raw curve) |
| Sharpe vs 13-week bill, ours | -0.08 | -0.10 | -0.10 |
| Sharpe vs 13-week bill, SPY price only | 0.84 | 0.83 | 0.85 (raw curve) |

Findings:

1. **The document's 0.5% row reproduces.** CAGR, volatility, Sharpe, Sortino, drawdown and
   R2 match the document to the printed precision. Extending the window two sessions
   to 2026-11-27 moves Sharpe from 7.35 to 7.36.
2. **The Sharpe against 13-week bills does not reproduce exactly.** The document
   then said -0.08 for ours and 0.84 for SPY; with the convention the document describes
   (coupon-equivalent yield accrued over calendar days, here on a 365-day year using
   the previous session's yield) this run gets -0.10 and 0.83 on
   the document's period. Accruing the same yield as 1/252 per session instead gives
   -0.07 for ours. No code in the repository computes the document's
   figure, so its exact convention and end date could not be checked. The sign and the
   conclusion (about zero, slightly negative) are the same; the second decimal is not
   established.
3. **The period label is one session long for the strategy rows.** The table is
   headed "2023-01-03 to 2026-11-25", but `run_backtest` needs a following session to
   value a day, so the strategy's equity in that run ends on 2026-11-24; the
   "reserve alone" and "SPY, price only" rows run to 2026-11-25. The same is visible
   in the committed `docs/backtest/equity_real_reserve.csv` (the strategy columns are
   empty on the last row). The effect on the figures is nil at the printed precision.
4. **The document's 30-session columns use every fifth window** (`research.describe`
   steps by 5); this note uses every window. Its "30d median Sharpe" of 8.54
   corresponds to 8.49 here on the document's period with every window.
   A difference of method, not an error.
5. **SPY buy-and-hold in the main table (18.14%) is not the document's SPY
   row.** The main table buys SPY at the close of 2023-01-03, as every row does; the
   document's row is the raw price curve from the close of 2022-12-30, which also
   includes the first session's return.
6. Nothing else in the document's 2023 to 2026 headline, reserve or SPY rows was
   contradicted. The ablation rows, the 2017 to 2022 table and the "Sharpe vs reserve"
   column were not recomputed here.
