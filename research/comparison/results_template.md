# Defensive Carry against the strategies FinRL-Trading ships

Research note. Every figure below is written by `compare.py` from the run described
here; this file is regenerated from `results_template.md` on each run. The only
figures not produced by the run are the ones quoted from `docs/DEFENSIVE_CARRY.md`
in the "Document" column of the last section. Window: equity is 1.0 at the close of {{FIRST}}, the first trades
are at the close of 2023-01-03, the last valued close is {{LAST}}
({{SESSIONS}} daily returns, {{WINDOWS}} overlapping 30-session windows).

> **Settings.** The Defensive Carry rows here use the settings live from 1 to 11 December 2026: a 0.5% volatility
> target, fingerprint `71b014db16d8`. The live run has used a 0.25% target since 14 December. At that setting the
> design document reports a Sharpe ratio of 10.19 and a maximum drawdown of 0.19% for 2023 to 2026.

## Results

### Whole window

{{TABLE1}}

### Rolling 30-session windows (the contest scores one 30-session run)

Every overlapping window of 30 daily returns ({{WINDOWS}} of them, step one session).
Sharpe is at 0% risk-free, annualised with sqrt(252). "Max DD" is the largest fall
from a running peak inside the window.

{{TABLE2}}

### Head to head with Defensive Carry, window by window

Share of the same {{WINDOWS}} windows in which the alternative had the higher Sharpe
(0% risk-free), the smaller maximum drawdown, and the higher return than Defensive
Carry over the identical 30 sessions.

{{TABLE3}}

## Reading

**Where Defensive Carry wins.** On the three risk measures taken at face value it is
far ahead of everything the framework ships and of every reference that holds equity
risk:

- Sharpe at 0% risk-free is {{DC.sharpe0}}; the best risk-taking row is 60/40 at
  {{6040.sharpe0}}, Adaptive Rotation is {{ARS.sharpe0}} to {{ARW.sharpe0}}, SPY
  {{SPY.sharpe0}}. Sortino tells the same story ({{DC.sortino0}} against
  {{6040.sortino0}} for 60/40).
- Maximum drawdown is {{DC.maxdd}} against {{TSMOM.maxdd}} (TSMOM), {{6040.maxdd}}
  (60/40), {{ARW.maxdd}} to {{ARS.maxdd}} (Adaptive Rotation) and {{SPY.maxdd}} (SPY).
- Stability: {{DC.w_up}} of 30-session windows ended up and the worst one returned
  {{DC.w_worst}}. Adaptive Rotation ended up in {{ARS.w_up}} of windows with a worst
  window of {{ARS.w_worst}}; SPY {{SPY.w_up}} and {{SPY.w_worst}}.
- Over a single 30-session draw, which is what the contest scores, our 5th-percentile
  Sharpe ({{DC.w_sharpe_p05}}) is positive while every risk-taking row's is negative
  ({{ARS.w_sharpe_p05}} for Adaptive Rotation, {{SPY.w_sharpe_p05}} for SPY). Window
  by window, Adaptive Rotation had the higher 30-session Sharpe in {{ARS.sharpe_beats}}
  of windows (stop-loss row; {{ARW.sharpe_beats}} without), SPY in {{SPY.sharpe_beats}},
  60/40 in {{6040.sharpe_beats}}, equal-weight sectors in {{EW.sharpe_beats}}, TSMOM in
  {{TSMOM.sharpe_beats}}. None of them had the smaller 30-session drawdown in any
  window ({{ARS.dd_beats}}, {{ARW.dd_beats}}, {{TSMOM.dd_beats}}, {{SPY.dd_beats}},
  {{EW.dd_beats}}, {{6040.dd_beats}}).

**Where it loses.**

- **Return.** {{DC.cagr}} a year against {{ARS.cagr}} to {{ARW.cagr}} for Adaptive
  Rotation, {{SPY.cagr}} for SPY, {{EW.cagr}} for equal-weight sectors and
  {{6040.cagr}} for 60/40, all without dividends. In a given 30-session window the
  alternative simply made more money more often than not: Adaptive Rotation in
  {{ARS.ret_beats}} of windows, SPY {{SPY.ret_beats}}, equal-weight sectors
  {{EW.ret_beats}}, 60/40 {{6040.ret_beats}}, TSMOM {{TSMOM.ret_beats}}.
- **Sharpe above Treasury bills.** Ours is {{DC.sharpe_tbill}}: it earned slightly
  less than the 13-week bill ({{BILL_CAGR}} a year on the convention used here). Every
  row that holds equities is above ours: Adaptive Rotation {{ARS.sharpe_tbill}}
  to {{ARW.sharpe_tbill}}, SPY {{SPY.sharpe_tbill}}, 60/40 {{6040.sharpe_tbill}},
  equal-weight sectors {{EW.sharpe_tbill}}, and TSMOM marginally
  ({{TSMOM.sharpe_tbill}}). The contest does not say which risk-free rate its Sharpe uses.
  If it is 0%, ours leads by a wide margin; if it is the bill rate, ours is at about
  zero and loses to every equity row over this window. The whole 0% Sharpe is carry:
  being paid the bill rate with almost no variance.
- **Against its own reserve.** BOXX alone beats Defensive Carry on every 0%-rate
  measure: Sharpe {{BOXX.sharpe0}} against {{DC.sharpe0}}, drawdown {{BOXX.maxdd}}
  against {{DC.maxdd}}, every 30-session window up ({{BOXX.w_up}}), the higher
  30-session Sharpe in {{BOXX.sharpe_beats}} of windows and the smaller drawdown in
  {{BOXX.dd_beats}}. The equity sleeve costs score on these measures. It did add
  return in most windows (BOXX alone had the higher 30-session return in only
  {{BOXX.ret_beats}}), and over the whole window ours returned {{DC.cagr}} a year
  against {{BOXX.cagr}}, but it paid for that in variance and drawdown. Against bills the order reverses: BOXX alone is
  {{BOXX.sharpe_tbill}}, ours {{DC.sharpe_tbill}}.
- **TSMOM made about the same return as ours** ({{TSMOM.cagr}} against {{DC.cagr}})
  with far more volatility ({{TSMOM.vol}} against {{DC.vol}}) and a {{TSMOM.maxdd}}
  drawdown. Even so its Sharpe above bills ({{TSMOM.sharpe_tbill}}) is higher than
  ours ({{DC.sharpe_tbill}}), because it made slightly more than bills and ours
  slightly less.

**What this does and does not show.**

- Adaptive Rotation is a real, strong alternative on return: {{ARS.cagr}} a year with
  the stop-loss exits applied and {{ARW.cagr}} without, after 2 bp costs and a
  one-session execution lag, on very high turnover (Notes column). Its own report
  for the same run (weekly, Friday-close execution, no costs) says {{AR_OWN_RETURN}}
  annualised, {{AR_OWN_VOL}} volatility, Sharpe {{AR_OWN_SHARPE}}, drawdown
  {{AR_OWN_MAXDD}}; the weekly-only row here is close to that, so the two engines
  agree. In this window applying its stop-losses made it slightly worse, not better.
  At 2 bp a trade its turnover is cheap. At 10 bp (`--cost-bps 10`, run 2026-12-07;
  figures typed here from `out_cost10/metrics.json`) it returns 16.31% a year with the
  stop-loss exits and 18.63% without, at a Sharpe of 0.86 and 0.94; ours returns 4.43%
  at a Sharpe of 6.91. It then has the higher 30-session Sharpe in 3.3% and 2.7% of
  windows, never the smaller drawdown, and the higher return in 56.5% and 58.6%. The
  conclusions do not depend on the cost assumption. Its universe is a fixed, hand-picked
  list of large stocks and commodity funds; whether that list benefits from hindsight
  cannot be tested with the data here.
- Its risk is ordinary equity risk: volatility of {{ARS.vol}}, a {{ARS.maxdd}}
  drawdown, and a 30-session window as bad as {{ARS.w_worst}}. Under a rule that
  gives 20% to drawdown and 20% to stability and says high returns "without risk
  control will not score well", that is the trade it makes.
- The comparison says nothing about skill in our strategy. Its edge over its own
  reserve is not demonstrated (BOXX alone scores higher at 0%), and it would rank
  last or near last on any measure that rewards return above the bill rate.
- One window, in a rising market with bill yields between {{TB_MIN}} and {{TB_MAX}}.
  The 0% Sharpe of a bill-like holding scales with the level of rates; at lower rates
  it shrinks, and the gap to the equity rows on that measure would narrow.
- A 30-session Sharpe is very noisy for the equity rows (5th to 95th percentile:
  {{SPY.w_sharpe_p05}} to {{SPY.w_sharpe_p95}} for SPY, {{ARS.w_sharpe_p05}} to
  {{ARS.w_sharpe_p95}} for Adaptive Rotation), so in one contest run an equity strategy
  can land almost anywhere; ours is confined to {{DC.w_sharpe_p05}} to
  {{DC.w_sharpe_p95}}.

## What could not be run

**ML and RL strategies: not run in this environment (benchmarked separately in [`../ml_drl_benchmark/results.md`](../ml_drl_benchmark/results.md)).** In the repository's own environment (`.venv`) none
of the four modules can be imported:

{{ML_PROBE}}

`requirements.txt` installs only what Defensive Carry needs, while scikit-learn, lightgbm,
xgboost, torch and yfinance are listed in `requirements-full.txt`, which is not
installed. Installing them into `.venv` would have changed the repository, which this
study was not allowed to do. Two further gaps would remain after installing them:
`data/fundamental_data_full.csv` ({{FUND_TICKERS}} tickers) ends at fiscal quarter
{{FUND_LAST}}, before the end of the window, and the repository holds no daily prices
for those tickers, so a backtest of the picks would need a large download that was out of scope here.
No ML or RL figure appears in this note. A follow-up study in
[`../ml_drl_benchmark/results.md`](../ml_drl_benchmark/results.md) runs all four modules
in an isolated environment on the 25 stocks with complete daily bars and point-in-time
quarterly fundamentals over the same 980-session window at 2 bps and 10 bps.

**`tsmomsignal.py` as shipped does not run on the pinned pandas ({{PANDAS}}).** Calling
`TSMOMSignalEngine.generate_signal_one_ticker` raises:

    {{TSMOM_ERROR}}

(the file calls `df.resample("M", ...)`; pandas 3 only accepts `"ME"`). The TSMOM row
above therefore runs the framework's method with one runtime shim, applied only for
the duration of the call and without touching the file: `DataFrame.resample` rewrites
the rule `"M"` to `"ME"`. The signal arithmetic is the framework's. The rest of that
pipeline (`BaseSignalEngine.compute_signals`) was not used because it needs a
`UniverseManager` built from an ML stock-selection table; the daily expansion of the
monthly signal follows the same rule as `_expand_signal_to_daily`.

**Adaptive Rotation ran**, unmodified, through the framework's own
`run_adaptive_rotation_strategy.run_backtest` with `AdaptiveRotationConf_v1.2.2.yaml`:
{{AR_WEEKLY}} weekly decisions, {{AR_STOPS}} stop-loss days, {{AR_FAST}} fast risk-off
triggers, {{AR_FAILED}} failed decision dates, regimes {{AR_REGIMES}}, average weekly
invested weight {{AR_INVESTED}}, runner error: {{AR_ERROR}}. It took {{AR_SECONDS}}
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

    # run the framework's rotation backtest again (it took {{AR_SECONDS}} seconds here, one core)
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

- Downloaded {{DOWNLOADED}} (UTC).
- **Sector SPDRs, BOXX, BIL, SPY**: Alpaca Market Data, consolidated (SIP) daily bars,
  {{DC_FIRST}} to {{DC_LAST}}, loaded by the repository's own
  `defensive_carry.research.load_research_data`: raw closes, splits applied from
  Alpaca's corporate-actions record, **not dividend-adjusted** (an Alpaca paper
  account is not paid dividends). Ex-dividend dates from the same record.
- **Adaptive Rotation universe** ({{AR_SYMBOLS}} symbols: the four asset groups, the
  fallback set SPY QQQ IAU XLU XLV, the benchmark QQQ): same source and same
  treatment, daily open/high/low/close/volume, {{AR_FIRST}} to {{AR_LAST}} (the
  configuration's `start_date` is 2017-01-01),
  written as `{SYMBOL}_daily.csv`, the format the framework expects. The framework's
  own downloader (`deploy.sh`) uses yfinance with `auto_adjust=False`, which is also
  split-adjusted and not dividend-adjusted, so the price basis is the one the
  framework itself uses. Symbols present in both downloads agree to within {{MAX_GAP}}.
  No one-day fall of 30% or more or rise of 45% or more remains in any series (the
  test for an unadjusted split); the largest one-day moves are {{LARGEST_MOVES}}.
- **^GSPC and ^VIX** (needed by the rotation's regime and risk-off logic; Alpaca has
  no index data): Yahoo Finance chart endpoint, daily.
- **Treasury bills**: the US Treasury daily bill-rate files `tb2023.csv` to
  `tb2026.csv` (copied into `data/tbill/`), column "13 WEEKS COUPON EQUIVALENT",
  {{TB_FIRST}} to {{TB_LAST}}.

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
   packaged `config.yaml` and its 0.5%-target settings restored (`study_config()`), called once on closes through the session after {{LAST}}.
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
   window on this convention is {{BILL_CAGR}} a year.
9. **The contest's formulas are not published.** "Stability" is unspecified; the
   tables give R2 of log equity and the 30-session distributions as two readings of
   it. Documentation and code quality (30% of the score) are not measured here.
10. **This is one historical window, 2023 to 2026, in which US equities rose strongly
   and the 13-week bill yield ranged from {{TB_MIN}} to {{TB_MAX}}.** It contains no long bear
   market. Rankings on return and on Sharpe above bills would differ in one.

## Checks against docs/DEFENSIVE_CARRY.md

`compare.py` first repeats the document's 0.5% row, its headline until 13 December (the same
`run_backtest` call `research.py` makes with `--end 2026-11-25`) and then the window
used above.

| Figure | Document, 0.5% row | This run, document's period | This run, window to {{LAST}} |
|---|---|---|---|
| CAGR | 4.66% | {{DOC_CAGR}} | {{DC.cagr}} |
| Volatility | 0.62% | {{DOC_VOL}} | {{DC.vol}} |
| Sharpe, 0% | 7.35 | {{DOC_SHARPE}} | {{DC.sharpe0}} |
| Sortino | 14.07 | {{DOC_SORTINO}} | {{DC.sortino0}} |
| Max drawdown | 0.39% | {{DOC_MAXDD}} | {{DC.maxdd}} |
| R2 | 0.993 | {{DOC_R2}} | {{DC.r2}} |
| 30-session windows up | 99% | {{DOC_W_UP}} | {{DC.w_up}} |
| Reserve alone: CAGR / vol / Sharpe / max DD | 4.60% / 0.40% / 11.35 / 0.26% | {{DOC_BOXX_CAGR}} / {{DOC_BOXX_VOL}} / {{DOC_BOXX_SHARPE}} / {{DOC_BOXX_DD}} | see BOXX alone row |
| SPY price only: CAGR / vol / Sharpe / max DD | 17.55% / 15.40% / 1.13 / 19.00% | {{DOC_SPY_CAGR}} / {{DOC_SPY_VOL}} / {{DOC_SPY_SHARPE}} / {{DOC_SPY_DD}} | {{SPY_RAW_CAGR}} / n.a. / {{SPY_RAW_SHARPE0}} / n.a. (raw curve) |
| Sharpe vs 13-week bill, ours | -0.08 | {{DOC_TBILL}} | {{DC.sharpe_tbill}} |
| Sharpe vs 13-week bill, SPY price only | 0.84 | {{DOC_SPY_TBILL}} | {{SPY_RAW_TBILL}} (raw curve) |

Findings:

1. **The document's 0.5% row reproduces.** CAGR, volatility, Sharpe, Sortino, drawdown and
   R2 match the document to the printed precision. Extending the window two sessions
   to {{LAST}} moves Sharpe from {{DOC_SHARPE}} to {{DC.sharpe0}}.
2. **The Sharpe against 13-week bills does not reproduce exactly.** The document
   then said -0.08 for ours and 0.84 for SPY; with the convention the document describes
   (coupon-equivalent yield accrued over calendar days, here on a 365-day year using
   the previous session's yield) this run gets {{DOC_TBILL}} and {{DOC_SPY_TBILL}} on
   the document's period. Accruing the same yield as 1/252 per session instead gives
   {{DOC_TBILL_FLAT}} for ours. No code in the repository computes the document's
   figure, so its exact convention and end date could not be checked. The sign and the
   conclusion (about zero, slightly negative) are the same; the second decimal is not
   established.
3. **The period label is one session long for the strategy rows.** The table is
   headed "2023-01-03 to 2026-11-25", but `run_backtest` needs a following session to
   value a day, so the strategy's equity in that run ends on {{DOC_LAST}}; the
   "reserve alone" and "SPY, price only" rows run to 2026-11-25. The same is visible
   in the committed `docs/backtest/equity_real_reserve.csv` (the strategy columns are
   empty on the last row). The effect on the figures is nil at the printed precision.
4. **The document's 30-session columns use every fifth window** (`research.describe`
   steps by 5); this note uses every window. Its "30d median Sharpe" of 8.54
   corresponds to {{DOC_W_MED}} here on the document's period with every window.
   A difference of method, not an error.
5. **SPY buy-and-hold in the main table ({{SPY.cagr}}) is not the document's SPY
   row.** The main table buys SPY at the close of 2023-01-03, as every row does; the
   document's row is the raw price curve from the close of {{DOC_FIRST}}, which also
   includes the first session's return.
6. Nothing else in the document's 2023 to 2026 headline, reserve or SPY rows was
   contradicted. The ablation rows, the 2017 to 2022 table and the "Sharpe vs reserve"
   column were not recomputed here.
