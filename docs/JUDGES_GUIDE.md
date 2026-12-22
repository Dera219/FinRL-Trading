# A reader's guide for judges

This page is for someone who has to decide, in a short sitting, whether this
entry meets the challenge rules and how it should be scored. It has three parts:
the rules matched to evidence, a ten-minute check you can run without installing
anything, and a tour of the code in plain language.

The reasoning behind the design, the backtests and the known weaknesses are in
[DEFENSIVE_CARRY.md](DEFENSIVE_CARRY.md). Every change made since the run began
is in [FORK_CHANGES.md](../FORK_CHANGES.md).

## 1. The rules, matched to evidence

The left column quotes the challenge page. The right column says where to look.

| The challenge asks for | Where it is shown |
|---|---|
| "Must use official FinRL-Trading framework" | This repository is a fork of it. The strategy is a subclass of the framework's `BaseStrategy` ([strategy.py](../src/strategies/defensive_carry/strategy.py)) and its orders go through the framework's `AlpacaManager` ([execution.py](../src/strategies/defensive_carry/execution.py)). The design document lists exactly which framework parts are used. |
| "Must connect to Alpaca Paper Trading. No mock data or simulated environments" | The code refuses any broker address other than `paper-api.alpaca.markets`. The equity curve is rebuilt from the broker's own account history twice a day, and every order in [live/trades.csv](../live/trades.csv) carries the broker's order id. |
| "Asset Universe: U.S. Equities" | Twelve U.S.-listed exchange-traded funds: the eleven Select Sector SPDR funds and BOXX. Alpaca classes all twelve as `us_equity`. The design document discusses this choice under "Is this within the rules, and in their spirit?". |
| "Min Period: 30 Trading Days" | One continuous run from 14 December 2026 (a first run of nine sessions, 1 to 11 December, was restarted with a smaller equity sleeve and is published in [live/first_run_2026-12-01_to_2026-12-11/](../live/first_run_2026-12-01_to_2026-12-11/); the design document's "Restart on 14 December" gives the reason and the result). The thirtieth session is 27 January 2027. [live/equity_curve.csv](../live/equity_curve.csv) has one row per session; [live/STATUS.md](../live/STATUS.md) shows the session count. |
| "Public GitHub repo, clear requirements.txt" | [requirements.txt](../requirements.txt), plus [requirements-lock.txt](../requirements-lock.txt) with every dependency pinned and hashed. |
| "Fixed random seeds where applicable" | The strategy draws no random numbers. The seed in [config.yaml](../src/strategies/defensive_carry/config.yaml) is still set in every process, so that no library can introduce randomness. |
| "Trade logs" | [live/trades.csv](../live/trades.csv), rebuilt from the broker. Each session also has a journal in [live/runs/](../live/runs/) with the prices used, the plan, and the orders. |
| "Daily equity curve" | [live/equity_curve.csv](../live/equity_curve.csv) and [live/equity_curve.png](../live/equity_curve.png). |
| "No manual intervention during execution" | Every run is started by a clock. Each journal records what started it and at which code revision. The design document lists the three runs that were started by hand (none of them placed an order) and explains how to verify the rest. |
| "Risk-adjusted return (Sharpe/Sortino)", "Maximum drawdown", "Performance stability" | [live/metrics.json](../live/metrics.json) and [live/STATUS.md](../live/STATUS.md), recomputed after every session from the broker's figures. |
| "Strategy documentation" | [DEFENSIVE_CARRY.md](DEFENSIVE_CARRY.md), this page, [FORK_CHANGES.md](../FORK_CHANGES.md), a [comparison with the framework's rule strategies](../research/comparison/results.md), a [zero-lookahead benchmark of the framework's ML and DRL strategies](../research/ml_drl_benchmark/results.md), and a [study of whether trade data helps](../research/trade_data/results.md). |
| "Code quality" | 286 automated tests and a lint check run on every code change. Both cover the strategy, the research scripts and the backup clock, with a rule that at least 90% of the strategy's lines are exercised by tests. The results are public under the repository's Actions tab. |

## 2. A ten-minute check, in a browser

1. **Is the record continuous?** Open [live/equity_curve.csv](../live/equity_curve.csv).
   There should be one row for every U.S. trading session since 14 December 2026
   (the first row, 11 December, is the baseline)
   and no gaps.
2. **Did the settings change during the run?** Each journal in
   [live/runs/](../live/runs/) records a `config_fingerprint`. It should be the
   same value, `cb0ab0eaf890`, in every journal from 14 December onward. Journals
   from 1 to 11 December carry `71b014db16d8`: that is the first run, restarted
   on 14 December, as the design document explains.
3. **Did a person place a trade?** In each journal, `started_by` names what
   started the run. Every run that placed orders should show an `origin` that
   is a clock (GitHub's schedule or `backup-timer`), not `manual`.
4. **Do the trades match the plan?** Pick any session. The `plan` in its journal
   lists the orders the strategy wanted; the same orders should appear for that
   session in [live/trades.csv](../live/trades.csv).
5. **Was anything hidden?** [live/STATUS.md](../live/STATUS.md) has a "problems"
   section. The recording job fails publicly whenever a new problem appears there,
   and each failure is visible in the Actions tab and on issue #1.
6. **Is the code tested?** The Actions tab shows the `ci` result for every code
   change.

## 3. The code in plain language

The strategy package is about 3,000 lines across fifteen files under
[src/strategies/defensive_carry/](../src/strategies/defensive_carry/). Each
Python module opens with a short description of its job.

| File | What it does |
|---|---|
| `__init__.py` | Package overview and public exports (`DefensiveCarryConfig`, `DefensiveCarryStrategy`, `load_config`). |
| `config.yaml` | Every strategy setting, with a comment on each. A few safety limits, such as the 30% bad-price check, are constants in the code. |
| `config.py` | Reads those settings, rejects anything out of range, and computes the fingerprint that proves they did not change. |
| `market_data.py` | Fetches daily prices from Alpaca, adjusts them for stock splits, and looks up ex-dividend dates. |
| `published_ex_dates.json` | Issuer-published sector ex-dividend dates, with source metadata, read alongside the broker's dividend feed. |
| `published_dividends.py` | Merges `published_ex_dates.json` into the broker's feed (letting the feed win within ten days), so a dividend declared late is still stepped around. |
| `signals.py` | Decides which sector funds are eligible (price above its 200-day average) and how to weight them (less to the more volatile). |
| `risk.py` | Sets how much of the account the sector funds may take, and cuts or closes that share if the account falls from its recent peak. |
| `strategy.py` | Puts the pieces together and returns one target weight per fund. This is the framework's `BaseStrategy` contract. |
| `execution.py` | Turns target weights into orders and places them through the framework's broker layer. It also holds the safety rules: paper account only, no borrowing, no short sales, no order for a fund outside the list, no second decision in one session. |
| `live.py` | The three command-line steps used by the scheduled jobs: `trade` each morning, `record` after the close, and `check` to fail the job on any newly reported problem. |
| `journal.py` | Writes the public record: the trade log, the equity curve, the metrics and the status report. |
| `metrics.py` | The arithmetic for return, volatility, Sharpe, Sortino, drawdown and stability. |
| `backtest.py` | Replays the strategy on past prices, one day at a time, using only information available on that day. |
| `research.py` | Reproduces the two backtest tables in the design document with one command. The rule comparison, the ML and DRL benchmark, and the trade-data study have their own scripts under `research/`. |

What happens on a trading day:

1. A clock starts the morning job at about 10:20 New York time.
2. The job loads prices, checks they are fresh and plausible, and asks the
   strategy for target weights.
3. It compares the targets with what the account holds and places only the
   orders that are large enough to matter.
4. It writes the session's journal and commits it to this repository.
5. After the close, a second job reads the account from the broker, rebuilds the
   trade log, equity curve and metrics, and commits them.

If a step fails before any order is sent, the job stops, records why, and the next
scheduled attempt tries again. If only some orders fill, the session is closed and
the next session corrects the gap. Nothing is repaired by hand.

## 4. What this entry does not claim

- It does not claim to predict the market. Most of the account sits in a fund
  that earns roughly the Treasury bill rate; a small part follows a simple rule
  on sector funds. The design document says this in its first section.
- Its Sharpe ratio is high at a 0% risk-free rate and slightly negative (-0.15)
  when measured above the 13-week Treasury bill. Both figures are published.
- The framework's own Adaptive Rotation, ML stock-selection, and FinRL DRL
  strategies earned far more over the same backtest period (11.5% to 25.0% a
  year, and 1.08 to 1.14 Sharpe above 13-week bills for the top ML and DRL
  rows, matching 1.14 for equal-weight 1/25 on the same 25 stocks), with
  maximum drawdowns of 14.4% to 24.0% unscaled against 0.19% here. Both the
  [rule-strategy comparison](../research/comparison/results.md) and the
  [ML and DRL benchmark](../research/ml_drl_benchmark/results.md) (including a
  matched `BOXX + 0.25%` volatility-overlay control) show both sides.
