# Changes in this fork

This repository is a fork of
[AI4Finance-Foundation/FinRL-Trading](https://github.com/AI4Finance-Foundation/FinRL-Trading)
(FinRL-X), licensed under Apache-2.0. The licence is unchanged and is in
[LICENSE](LICENSE). As section 4(b) of the licence requires, this file lists
what was changed. Forked at upstream commit `4409abe`.

## Added

| Path | What |
|---|---|
| `src/strategies/defensive_carry/` | The Defensive Carry strategy: configuration, data, signals, risk overlay, backtest, execution, journal, command line |
| `tests/` | The test suite (the upstream repository has none) |
| `docs/DEFENSIVE_CARRY.md` | Design, reasoning, backtest and limits |
| `docs/JUDGES_GUIDE.md` | Rules-to-evidence table, ten-minute browser check, and plain-language file tour |
| `research/` | Reproducible comparisons against the framework's rule (`comparison/`), ML and DRL (`ml_drl_benchmark/`) strategies, plus the market trade-data study (`trade_data/`) |
| `.github/workflows/`, `.github/scripts/` | CI, the daily paper-trading job and the daily record job |
| `deploy/backup_trigger/` | External timer and dispatch script covering delayed GitHub Actions cron slots |
| `live/` | Trade log, equity curve, run journals and status, written by the workflows |
| `src/utils/logging_utils.py` | `setup_logging`. `src/main.py` imported this module but it did not exist |
| `requirements.txt` | Exact pinned versions for the strategy, its jobs and its tests |
| `requirements-lock.txt` | Every transitive dependency, pinned with hashes; the workflows install from it |
| `docs/backtest/` | The backtest tables, each variant's daily equity and a chart, written by `research.py` |
| `pyproject.toml` | pytest, coverage and ruff settings |

## Modified upstream files

| File | Change | Why |
|---|---|---|
| `src/trading/alpaca_manager.py` | `OrderRequest.client_order_id`, passed through to the order payload | Lets a retried job be refused by the broker instead of placing an order twice |
| | `get_clock`, `get_calendar`, `get_latest_price`; `after` on `get_orders`; `start` and `end` on `get_portfolio_history` | Public access to calls the strategy needs |
| | Removed a `print` that ran on import | It wrote to stdout in every job |
| | `except Exception as e` in the sell-price fallback | The handler referenced `e` without binding it, so it would have raised `NameError` |
| `src/config/settings.py` | Default Alpaca base URL no longer ends in `/v2` | Request paths already start with `/v2`, so the default produced `/v2/v2/...` |
| `requirements.txt` -> `requirements-full.txt` | Renamed, content unchanged | The original full dependency list is kept; `setup.py` and `Dockerfile` now read it |
| `setup.py`, `Dockerfile` | Read `requirements-full.txt` | Follows the rename |
| `README.md` | A boxed section at the top describing this fork | The upstream text below it is unchanged |
| `.gitignore` | Added `.ruff_cache/` | |

No other upstream file was changed.

## Added 2026-11-27, before the first trading day

`deploy/backup_trigger/` (new): a timer and a small script that start `paper-trade` or
`paper-record` through the GitHub API when GitHub's scheduler has not started them fifteen
minutes after a slot. Added because the first scheduled run on this fork was dropped.
The workflows, the strategy and its configuration were not changed.

## Changed 2026-11-29, before the first trading day

After an independent review of the repository. None of these changes the strategy's parameters
(the configuration fingerprint is unchanged) or its trading decisions.

- The run journal records how each run was started and the commit actually checked out; every
  start of the trading job is appended to `live/runs/<date>.attempts.jsonl`; a later failed
  attempt can no longer replace a finished session's journal.
- The status report lists a halted session and a full page of orders as problems.
- The backtest sells the reserve for a night when it goes ex-dividend, as the live planner does.
  The published tables were regenerated: the headline Sharpe ratio moved from 4.24 to 4.30.
- `research.py` writes its evidence to `docs/backtest/`, shows the two settings that were changed
  after the first backtest one at a time, is covered by tests and is inside the coverage gate.
- Change notices were added to `setup.py` and `Dockerfile`.

## Changed 2026-11-30: lower risk target, run restarted

`config.yaml` and the matching defaults in `config.py`: `target_vol` 0.01 to 0.005, `rebalance_band`
0.0025 to 0.00125, `start_date` 2026-11-30 to 2026-12-01. The configuration fingerprint changed from
`f53e8404a927` to `71b014db16d8`. The reasons and the effect on the record are in
`docs/DEFENSIVE_CARRY.md` under "Restart on 1 December". The backtest evidence was regenerated.

## Changed 2026-12-02: reporting fix (no trading logic)

`live.py` (`run_record`, `_problems`) and `journal.py` (`run_for_session`): the daily report now
checks the journal of the session it reports on, not the newest journal. A record job that
GitHub delivered nineteen hours late had raised a false "no trading run was journalled" problem.
The order path, the strategy and the configuration were not touched (commit `72b4bc2`).

## Changed 2026-12-06: documentation corrections (no trading logic, no parameter change)

Stale statements in `README.md`, `docs/DEFENSIVE_CARRY.md`, `deploy/backup_trigger/README.md`,
`live/runs/README.md` and the header comment of `config.yaml` were corrected, and the runs that
were started by hand are now listed in the design document. The parsed configuration and its
fingerprint (`71b014db16d8`) are unchanged. The headline backtest figures quoted earlier in this
file (Sharpe 4.24 to 4.30) describe the 1% setting; the configured 0.5% setting is 7.35.

Also on 2026-12-06, reporting only: every broker read in the record job is retried, so one
transient error no longer fails the job; and a session whose orders are in the trade log but whose
journal is missing is reported as exactly that, not as "no trading run". The header comment of
`paper-trade.yml` now says a clock starts the run (the scheduler or the backup clock). The order
path, the strategy and the configuration were not touched.

On 2026-12-07, research and documentation only: `research/comparison/` adds a reproducible backtest
of this strategy beside the framework's own Adaptive Rotation v1.2.2, a TSMOM portfolio and four
plain references, with its data, script and written reading. Its table is summarised in the design
document, including where this strategy loses (return, and Sharpe above the bill rate). The
bill-rate Sharpe quoted in the design document is now "about -0.1" (an independent recomputation
gave -0.10 where -0.08 was printed; the difference is the accrual convention). Nothing under `src/`,
`tests/`, `live/` or the workflows changed; the configuration fingerprint is still `71b014db16d8`.

Also on 2026-12-07, documentation only: `docs/JUDGES_GUIDE.md` matches each line of the challenge
page to the file that shows it, gives a ten-minute browser check, and describes each source file in
plain language. No code, test, workflow, setting or record changed.

On 2026-12-09, reporting only: a record run that GitHub started after midnight New York (01:00 on
12-09) found no broker point yet for the previous session, published a curve ending on 12-07 and
reported 12-08 as missing. The next run restored it. The account's equity is the previous session's
closing value until the next session opens, so the record job now uses it as that session's
provisional value during those hours, as it already did on the evening of a session. Two tests
added (223). The order path, the strategy and the configuration (`71b014db16d8`) are unchanged.

Also on 2026-12-09, found by a review of the dates still ahead:

- The broker's portfolio history was read with a start and no end. The broker then returns one
  month from the start (checked against the account: a start of 2026-10-01 with no end stops on
  10-30), so from about 2026-12-21 the record job would have lost every session after that date and
  the trading run's drawdown check would have stopped seeing new peaks. Both reads now pass the
  broker clock's time as the end. Up to today the history was complete, so no decision or published
  figure so far was affected. This is the one change in this file that touches a value the trading
  run reads (the account's equity history, used only by the drawdown check); the strategy, its
  settings and the order path are unchanged.
- The kill switch is now checked after the market-hours check, so a halt left in place over a
  weekend or holiday no longer writes a journal for a day with no session.
- The attempts log's description now says what it records: starts made while the market is open.
- The `paper-record.yml` comment now says when the broker publishes its daily point (overnight).

Two tests added (225). The configuration fingerprint is still `71b014db16d8`.

Also on 2026-12-09, found by installing the public repository from scratch as a reader would:
`requirements-lock.txt` and `requirements.txt` both install cleanly and all 225 tests pass, but the
comparison in `research/comparison/` did not run. It needs one library the strategy itself does not
(the framework's TSMOM signal imports `pandas_market_calendars`), now listed in
`research/comparison/requirements.txt`, and the framework runner's log, which the repository's
`*.log` rule had kept out; it is now committed. With both, a fresh clone reproduces `results.md`
exactly. The daily status is now posted to the log issue once per session instead of after every
evening run. No strategy code, setting or record changed.

2026-12-10: added `research/trade_data/`, an offline study of whether daily
market trade data (dollar volume, trade count, VWAP) improves the strategy. The
pass bar was committed with the study and written before any result was seen.
No filter passed; each did no better than a plain smaller sleeve of the same
size. Research only: no strategy code, setting or record changed.

2026-12-10: the ex-dividend step-aside now also reads the fund issuer's
published ex-dates. State Street's 2026 distribution calendar lists all eleven
sector funds going ex on 2026-12-21. The broker's feed lists a distribution only
once it is declared (on 2026-12-09, DIA, ex on 12-18 on the same calendar, was
not yet listed), and the declaration can come after the morning run on Friday
12-18 that must step aside for Monday. Holding through the ex-date on a paper
account, which credits no dividend, would cost about $17 on the 12-09 holdings,
about as much as the whole gain so far. The dates are in
`src/strategies/defensive_carry/published_ex_dates.json` with their source;
`published_dividends.py` adds them to the feed's dates, and where the feed lists
a distribution within ten days of a published date the feed's date is used. The
journal records any published date that was used (`published_ex_dates_used`).
This brings the live run in line with the backtest, which already assumed the
ex-date is known a session ahead. No setting changed (fingerprint still
`71b014db16d8`); the order path is unchanged. A dry run against the account on
2026-12-09 planned no orders; replayed with the real feed, the 12-18 decision
steps aside from all eleven funds for 12-21 and the 12-21 decision buys them
back. Six tests added (231).

2026-12-13: the equity sleeve was halved and the 30 sessions restarted from
2026-12-14. `target_vol` went from 0.5% to 0.25% and `rebalance_band` from
0.125% to 0.0625%; `start_date` is 2026-12-14; version 1.1.0; fingerprint
`cb0ab0eaf890` (was `71b014db16d8`). No code path changed. The reason is a live
result and is stated as one: over the nine sessions from 1 to 11 December the
reserve earned about $97 and the sleeve lost about $107 in a market that fell
about 3%, leaving the account at -0.010% with a Sharpe ratio of -0.95. The
0.25% setting has been a row in the published backtest table since 30 November
(added about 25 minutes after that day's first orders, before the 1 December
start; an earlier version of this entry wrongly said before the first trade). As on 1 December, a parameter change means a restart, not a
mid-run change. The first run's records are preserved unedited in
`live/first_run_2026-12-01_to_2026-12-11/` and its journals stay in
`live/runs/`. `docs/backtest/` was regenerated under the new settings (the
former settings are now the row "0.5% vol target, 0.125% band"), and the two
studies in `research/` are pinned to the settings they were run on, so their
published results still reproduce exactly. Rehearsed on 2026-12-13 without
placing orders: the dry run plans four sleeve sells and one reserve buy, and
the record job starts a new curve from the 11 December close.

Also on 2026-12-13, before the first session of the restarted run: a scheduled
`paper-trade` run that starts before 15:05 UTC now stands down. GitHub has been
starting scheduled runs up to a day late (one was created at 14:23 UTC on
2026-12-02, seven minutes before the open), so a stray run could have traded in
the first minutes of the next session, on opening prices. The backup clock and
the three slots from 15:05 UTC are unaffected. Workflow only; one test added
(232).

2026-12-15: documentation corrected after a review of the whole entry; no code,
setting or workflow changed. The most important correction: the 0.25% setting was
published about 25 minutes after the first orders of 30 November, not before them.
Also: lower risk targets improve Sharpe, Sortino and drawdown, but not stability
in 2017 to 2022; the Sharpe ratio above Treasury bills is now given at the present
setting (-0.15); passages left behind by the restart were brought up to date; the
comparison and the trade-data study now state which settings they used. Data, Risk
management and Results sections were added, and the restart history moved to the end
of the design document. The README now states the restarts and shows the backtest.

Also on 2026-12-15: tests were added for the two research scripts, and the lint
check now covers `research/` and `deploy/`. The test of the early-start rule now runs
the trade step's real shell script at sample times. 257 tests. No strategy code,
research code, setting or workflow changed.

2026-12-17: the comparison script's long `main` was split into one function per step,
and the settings and bar download that both research scripts repeated moved to
`research/shared.py`. Every published research output regenerates byte for byte, at both
trading costs. 263 tests. No strategy code, setting or workflow changed.

2026-12-20: tooling and workflow hygiene only (no strategy, order-path, or
parameter change, fingerprint still `cb0ab0eaf890`). `deploy/backup_trigger/trigger.py`
now treats an earlier non-failed `paper-trade` run (`schedule` or
`workflow_dispatch`) on `master` created on the same UTC date at or after 15:05
UTC as covering the remaining 11:20 and 12:20 backup slots (while still ignoring
delayed pre-15:05 scheduled runs that stood down without trading, and still
retrying failed runs). `.github/scripts/commit-live.sh` merges concurrent
append-only `live/runs/*.attempts.jsonl` rebase conflicts by ordered line union
while still refusing to overwrite an existing session journal. Thirteen tests
added (276).

Also on 2026-12-20: reporting, workflow hygiene, and public ML/DRL benchmark
documentation only (strategy, order path, and parsed `config.yaml` untouched,
fingerprint still `cb0ab0eaf890`):

- `live.py` (`_reserve_closes`) and `journal.py` (`carry_adjusted`): historical
  settled reserve closes are now fetched from the consolidated feed (`sip`) and
  split-adjusted (`iex` is used only when a settled close is dated today), and
  `carry_adjusted` excludes trailing `provisional` after-hours equity snapshots
  and unrecorded session gaps so `sharpe_net_of_reserve_yield` compares settled
  regular-session closes on both sides.
- `.github/scripts/commit-live.sh`: skips duplicate `paper-record` commits when
  the only changes under `live/` are `live/metrics.json`'s `generated_at`
  timestamp and/or re-rendered `live/equity_curve.png` bytes.
- `research/ml_drl_benchmark/`: adds a reproducible zero-lookahead benchmark of
  all four upstream FinRL-X ML and DRL modules (`ml_strategy.py`,
  `ml_bucket_selection.py`, `rl_model.py`, `fundamental_portfolio_drl.py`)
  against both `v1.1.0` (`0.25%` target) and `v1.0.0` (`0.50%` target) across
  2023 to 2026 at 2 bps and 10 bps, documenting three upstream framework bugs
  found and shimmed without editing upstream files. `docs/DEFENSIVE_CARRY.md`
  also states `signals.portfolio_volatility`'s `allocated * 0.25%` scaling when
  fewer than four sectors qualify under the 30% cap. Seven tests added (283).
- Docstrings, cross-references, and inventory tables only: synced the module
  summary in `src/strategies/defensive_carry/__init__.py`, the `check`
  subcommand usage in `src/strategies/defensive_carry/live.py`, the scope and
  four-variant docstrings in `src/strategies/defensive_carry/research.py` and
  `research/shared.py`, the fifteen-file package table in `docs/JUDGES_GUIDE.md`,
  the `0.2%` cash-buffer reserve top-up description in `docs/DEFENSIVE_CARRY.md`,
  the cross-reference from `research/comparison/results.md` to
  `research/ml_drl_benchmark/results.md`, and the top `Added` index in this file.
  Zero executable statements or parameters changed (fingerprint still
  `cb0ab0eaf890`).

2026-12-22: research benchmark controls and documentation only (no strategy,
order-path, workflow, or parameter change, fingerprint still `cb0ab0eaf890`).
Extended `research/ml_drl_benchmark/` with an unconfounded `Equal-weight 25
single stocks (monthly rebalance)` baseline on the same 25-stock ML/DRL
universe, the `mean_l1_from_uniform` action-concentration diagnostic for the
DRL policies, and `wrap_vol_target_over_reserve`, which composes the upstream
ML and DRL allocators with `v1.1.0`'s daily `BOXX + 0.25%` volatility-target
risk overlay (`w_t = R_t(sleeve_t)`) at 2 bps and 10 bps without lookahead.
Synced the summary table and test count in `docs/DEFENSIVE_CARRY.md`,
`docs/JUDGES_GUIDE.md`, and `README.md`. Three tests added (286).
