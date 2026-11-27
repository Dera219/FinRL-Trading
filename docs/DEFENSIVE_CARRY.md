# Defensive Carry

A competition entry for the AI4Finance Open Trading Challenge, built on FinRL-X.
Code: [`src/strategies/defensive_carry/`](../src/strategies/defensive_carry/). Live records: [`live/`](../live/).

## The strategy in one paragraph

About nine tenths of the account is held in a reserve that earns the Treasury
bill rate (BOXX, a US-listed ETF). The rest is a small sleeve of the eleven
Select Sector SPDR ETFs. A sector is held only while it is above its 200-day
average; the sectors held are weighted by inverse volatility; and the sleeve as
a whole is sized so that the account runs at 1% annualised volatility, never
above 15% of equity. A drawdown governor halves the sleeve when the account is
1.0% below its recent peak and closes it at 1.5%. The strategy runs once per
session and trades a name only when it is more than 0.25% of equity away from
its target.

## Why it looks like this

The challenge scores risk-adjusted return (30%), maximum drawdown (20%) and
stability (20%). Raw return is not scored, and the rules say that high returns
without risk control score badly. The design follows from two facts about the
venue, both of which can be checked.

**An Alpaca paper account is not paid dividends.** Alpaca's documentation says
so, and it is why this code never adjusts prices for dividends: the price-only
series is what the account earns. A dividend payer silently loses its yield on
this venue, and idle cash earns nothing.

**BOXX accrues the bill rate in its price.** It has made one distribution since
it was listed (August 2024). Over the year to November 2026 it returned 4.1%
with 0.3% volatility. On this venue it is the one cash-like holding whose
interest actually shows up in the equity curve.

So the reserve earns roughly 1.6 basis points a day with almost no variance,
and each unit of equity risk added on top of it dilutes that. The sleeve is
kept small on purpose. This is a capital-preservation strategy, and it says so.

## What is claimed, and what is not

The source of return is carry: being paid the short-term interest rate. It is
not prediction. The tables below include the strategy's Sharpe ratio measured
against its own reserve, which is what is left after subtracting what holding
only the reserve would have earned. That figure is 0.02 for 2023 to 2026 and
0.54 for 2017 to 2022. The sector sleeve has no demonstrated edge, and nothing
in this repository claims one.

The headline Sharpe ratio is computed against a 0% risk-free rate. Measured
against the bill rate it is close to zero. Both figures are published every day
in [`live/STATUS.md`](../live/STATUS.md).

## The pipeline

The strategy implements the FinRL-X weight-centric contract,
`w_t = R(T(A(S(X))))`. `DefensiveCarryStrategy` is a `BaseStrategy`; its
`generate_weights` returns a `StrategyResult`; orders go through the
framework's `AlpacaManager`.

| Stage | What it does | Where |
|---|---|---|
| S, selection | Fixed universe: XLB XLC XLE XLF XLI XLK XLP XLRE XLU XLV XLY | `config.yaml` |
| T, timing | A sector is eligible only if its last close is above its 200-day average | `signals.trend_eligible` |
| A, allocation | Inverse 60-day volatility, each name capped at 30% of the sleeve; when few sectors qualify the shortfall is left in the reserve | `signals.inverse_volatility_weights` |
| R, risk overlay | Sleeve fraction = min(15%, 1% / sleeve volatility), where sleeve volatility is the larger of the 20-day and 60-day estimates | `risk.volatility_target_fraction` |
| R, risk overlay | Drawdown from the 63-session peak: at 1.0% the sleeve is halved, at 1.5% it is closed | `risk.drawdown_governor` |
| R, venue | A name that goes ex-dividend on the next session is not held overnight | `risk.ex_dividend_blocked` |
| Reserve | Everything not in the sleeve, less a 0.2% cash buffer | `strategy.decide` |

Every stage is a pure function of prices up to the previous close. No stage
keeps state between runs, so a restart, a missed day or a repeated run gives
the same answer. Each risk control can only make the sleeve smaller.

### The ex-dividend step-aside

A position held over the close before an ex-dividend date opens lower by the
dividend. A live account receives the dividend a few days later. A paper
account does not, so on this venue the drop is a pure loss. The strategy sells
the name on the morning before the ex-date and buys it back the next morning.
This removes an artefact of the simulation; it is not a claim about dividends
in live trading, where it would be pointless. It depends on the ex-date being
published a session ahead, and the backtest ablation shows what is lost if it
is not.

## Backtest

Reproduce with `python -m src.strategies.defensive_carry.research --ablations`
(any Alpaca paper key can read the data).

Method, so the numbers can be judged:

- The backtest calls the same `decide` function as the live runner.
- The decision for session D sees closes up to D-1 and is assumed to take
  effect at the close of D, one part-day later than the live run trades.
- Every trade pays 2 basis points. The rebalance band is applied as in live.
- Prices are split-adjusted from the corporate-actions record and are not
  dividend-adjusted.
- `Sharpe vs reserve` is the Sharpe ratio of the return in excess of the
  reserve asset. The `30d` columns describe rolling 30-session windows, the
  length of the competition.
- Before 2023 BOXX did not exist. That period uses the total return of BIL as
  the reserve. Rates were near zero for most of it, so it shows the strategy
  without its tailwind.

### 2023-01-03 to 2026-11-25 (real BOXX)

| Variant | CAGR | Vol | Sharpe | Sortino | Max DD | R2 | Sharpe vs reserve | 30d gain | 30d median Sharpe | 30d DD p95 | 30d DD worst | Notes |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Defensive Carry (as configured) | 4.61% | 1.07% | 4.24 | 6.71 | 0.88% | 0.986 | 0.02 | 92% | 5.32 | 0.47% | 0.85% | sleeve avg 8.5%, turnover 4.4x/yr |
| 2% vol target, 25% cap | 4.44% | 1.99% | 2.20 | 3.17 | 2.41% | 0.944 | -0.07 | 82% | 3.24 | 1.22% | 2.17% | sleeve avg 16.5%, turnover 8.7x/yr |
| no ex-dividend step-aside | 4.62% | 1.07% | 4.22 | 6.68 | 0.85% | 0.988 | 0.02 | 92% | 5.35 | 0.48% | 0.81% | sleeve avg 8.7%, turnover 3.1x/yr |
| no drawdown governor | 4.61% | 1.07% | 4.24 | 6.71 | 0.88% | 0.986 | 0.02 | 92% | 5.32 | 0.47% | 0.85% | sleeve avg 8.5%, turnover 4.4x/yr |
| no trend filter (hold all sectors) | 4.98% | 1.07% | 4.54 | 7.63 | 0.72% | 0.994 | 0.36 | 95% | 5.53 | 0.57% | 0.72% | sleeve avg 8.7%, turnover 1.9x/yr |
| sleeve alone (cash reserve) | 0.42% | 0.99% | 0.43 | 0.57 | 1.62% | 0.438 | -3.83 | 64% | 1.02 | 0.72% | 1.18% | sleeve avg 8.4%, turnover 2.5x/yr |
| reserve alone | 4.60% | 0.40% | 11.35 | 24.04 | 0.26% | 0.997 |  | 100% | 12.87 | 0.12% | 0.26% |  |
| SPY, price only | 17.55% | 15.40% | 1.13 | 1.67 | 19.00% | 0.961 | 0.83 | 70% | 1.82 | 8.64% | 16.44% |  |

### 2017-01-03 to 2022-12-30 (BIL total return as the reserve)

| Variant | CAGR | Vol | Sharpe | Sortino | Max DD | R2 | Sharpe vs reserve | 30d gain | 30d median Sharpe | 30d DD p95 | 30d DD worst | Notes |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Defensive Carry (as configured) | 1.53% | 0.97% | 1.58 | 2.15 | 1.21% | 0.932 | 0.54 | 76% | 2.11 | 0.84% | 1.04% | sleeve avg 7.9%, turnover 3.5x/yr |
| 2% vol target, 25% cap | 2.12% | 1.69% | 1.25 | 1.67 | 2.62% | 0.927 | 0.66 | 73% | 1.91 | 1.44% | 1.91% | sleeve avg 14.2%, turnover 6.1x/yr |
| no ex-dividend step-aside | 1.44% | 0.97% | 1.47 | 2.01 | 1.20% | 0.929 | 0.45 | 75% | 2.04 | 0.83% | 1.05% | sleeve avg 8.1%, turnover 2.3x/yr |
| no drawdown governor | 1.53% | 0.97% | 1.57 | 2.14 | 1.21% | 0.932 | 0.54 | 75% | 2.11 | 0.84% | 1.07% | sleeve avg 7.9%, turnover 3.4x/yr |
| no trend filter (hold all sectors) | 1.54% | 1.00% | 1.52 | 2.09 | 1.41% | 0.945 | 0.52 | 75% | 2.30 | 0.90% | 1.33% | sleeve avg 7.9%, turnover 1.9x/yr |
| sleeve alone (cash reserve) | 0.62% | 0.93% | 0.66 | 0.87 | 1.48% | 0.821 | -0.42 | 68% | 1.36 | 0.88% | 1.14% | sleeve avg 7.9%, turnover 1.9x/yr |
| reserve alone | 1.03% | 0.22% | 4.66 | 8.90 | 0.21% | 0.864 |  | 73% | 2.97 | 0.04% | 0.08% |  |
| SPY, price only | 9.38% | 19.53% | 0.56 | 0.76 | 34.18% | 0.846 | 0.50 | 69% | 1.55 | 13.24% | 34.18% |  |

How to read this:

- **Lower risk targets do better on every scored measure.** The 2% variant has
  half the Sharpe ratio and nearly three times the drawdown of the 1% one. The
  volatility target was moved from 2% to 1% after the first backtest for this
  reason; it is the only parameter that was changed after seeing results.
- **The drawdown governor is a backstop.** At this risk level it never fired
  in 2023 to 2026 and almost never before. It is kept because a control that
  has not been needed yet is not the same as one that is not needed.
- **The trend filter did not earn its place in these samples.** Holding all
  eleven sectors did better from 2023 and about the same before. It is kept as
  specified, because choosing between two variants after seeing both is how
  backtests get overfitted, and its purpose is a long bear market, which
  neither sample contains.
- **The sleeve alone is weak.** With cash instead of the reserve the Sharpe
  ratio is 0.4 to 0.7. The reserve is the strategy.

## Execution and safety

`live.py trade` runs each session at 10:05 New York time. It loads prices
through the previous close, reads the account, computes target weights and
places market day orders: sells first, then buys sized to the cash that has
actually arrived.

| Property | How it is enforced |
|---|---|
| Paper only | The broker host must be exactly `paper-api.alpaca.markets` |
| No leverage | Weights sum to at most 1; buys are sized against cash, not buying power; a cash buffer stays uninvested |
| No shorting | A sell is capped at the quantity held |
| Allow-list | Orders exist only for the twelve configured symbols; an unexpected position stops the run |
| One decision per session | A finished journal for the session, or that session's order ids at the broker, stops any later attempt |
| No duplicate orders | Each order carries a deterministic `client_order_id`, which the broker refuses to accept twice |
| Bad data never trades | Stale, incomplete, unadjusted or implausible prices raise an error and positions are held |
| Kill switch | If `live/HALT` exists the run places nothing |

A failed run exits non-zero, records the reason in that day's journal, and is
retried by the next scheduled attempt. A session with no successful run is
harmless: positions are held and the next session catches up.

## Automation

Three GitHub Actions workflows in [`.github/workflows/`](../.github/workflows/):

| Workflow | When (New York) | What |
|---|---|---|
| `paper-trade` | 10:05, retried 11:05 and 12:05, weekdays | The trading run; commits `live/runs/<date>.json` |
| `paper-record` | 16:30 and 21:30, weekdays | Rebuilds the public records from the broker and commits them |
| `ci` | every push | Lint and the test suite, coverage gate at 90% |

Nobody starts, approves or edits a run. The commits under `live/` are made by
the workflow, so the repository history is the audit trail.

## The public record

Apart from the run journals, every file under [`live/`](../live/) is rebuilt
from the broker on each run rather than appended to, so it cannot drift from
the account.

| File | Contents |
|---|---|
| `equity_curve.csv` | Closing equity, daily return and drawdown per session |
| `trades.csv` | Every order: time, symbol, side, quantity, fill price, status, ids |
| `runs/<date>.json` | The decision journal: signals, weights, plan, fills, config fingerprint, code revision |
| `metrics.json`, `STATUS.md` | Sharpe, Sortino, volatility, drawdown, stability |
| `equity_curve.png` | The chart |

## Reproducibility

- `requirements.txt` pins exact versions; the workflows install from it.
- The strategy draws no random numbers. `seed` in the configuration pins the
  library generators anyway, and a test asserts identical output for identical
  input.
- The parameters live in one file. Their SHA-256 fingerprint is written into
  every run journal, so a silent parameter change would be visible.
- `pytest` runs 191 tests: invariants on random markets, a no-lookahead test
  for the strategy and for the backtest, hand-computed metrics, a fake broker
  for order handling, and end-to-end runs of both scheduled jobs.

## Known limits

- Thirty sessions is a short window. The standard error of an annualised
  Sharpe ratio over 30 days is about 2.9, for any strategy.
- The backtest's reserve before 2023 is a proxy.
- BOXX holds option box spreads rather than bills. Its record is short and it
  could make a distribution, which a paper account would not be paid.
- GitHub's scheduler is best-effort; that is why there are three attempts. It
  dropped the first scheduled run on the day of installation (2026-11-27), so
  a second clock on a separate machine starts the same workflow if GitHub
  does not: see `deploy/backup_trigger/`. It holds no broker keys and makes
  no decision.
- The live run trades at about 10:05 on prices the backtest takes at the close.
