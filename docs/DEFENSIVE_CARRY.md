# Defensive Carry

A competition entry for the AI4Finance Open Trading Challenge, built on FinRL-X.
Code: [`src/strategies/defensive_carry/`](../src/strategies/defensive_carry/). Live records: [`live/`](../live/).
Backtest evidence: [`docs/backtest/`](backtest/).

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
performance stability (20%). Raw return is not scored. The
[competition page](https://ai4finance.org/competition) adds: "High absolute
returns without risk control will not score well." The design follows from two
facts about the venue, both of which can be checked.

**An Alpaca paper account is not paid dividends.** Alpaca's
[paper trading documentation](https://docs.alpaca.markets/docs/paper-trading)
says the paper account does not simulate dividends. That is why this code never
adjusts prices for dividends: the price-only series is what the account earns.
A dividend payer silently loses its yield on this venue, and idle cash earns
nothing.

**BOXX accrues the bill rate in its price.** It holds box spreads: pairs of
option positions whose combined payoff is fixed, so they behave like a
short-term loan and earn about the Treasury bill rate. It has made one
distribution since it was listed (August 2024). In the backtest data it grew
4.60% a year from 2023 with 0.40% volatility (the `reserve alone` row below,
and the `reserve alone` column of
[`equity_real_reserve.csv`](backtest/equity_real_reserve.csv)). On this venue
it is the one cash-like holding whose interest actually shows up in the equity
curve.

So the reserve earns roughly 1.8 basis points a day with almost no variance,
and each unit of equity risk added on top of it dilutes that. The sleeve is
kept small on purpose. This is a capital-preservation strategy, and it says so.

## Is this within the rules, and in their spirit?

A reader will ask this, so it is answered here and not left to be found.

**The rules.** The competition page gives the asset universe as "U.S.
Equities", the broker as "Alpaca (Paper)" and the framework as "FinRL-Trading".
Every instrument this strategy trades is a US exchange-listed ETF that Alpaca
classes as `us_equity`: eleven sector funds on NYSE Arca and BOXX on Cboe BZX.
The framework's own reference strategy trades ETFs too, including gold and
silver funds. Whether a cash-like ETF such as BOXX is welcome was put to the
organisers before the first trade
([issue #98](https://github.com/AI4Finance-Foundation/FinRL-Trading/issues/98));
any answer will be recorded here. If the answer is no, setting
`reserve_symbol: null` runs the same code with a cash reserve.

**The spirit.** The page says the challenge exists because "backtests look
impressive, yet few strategies survive real market conditions", and that
"risk-adjusted performance matters". This entry takes that literally. It does
not claim to predict anything. It asks what a careful allocator would hold on
this venue for these 30 days under this scoring, and the answer is mostly the
risk-free asset, with a small, risk-budgeted equity position.

**Why the sleeve is there at all.** The tables below show that the reserve
alone scores better than the reserve plus the sleeve on every measure. The
sleeve is not there to improve the score. It is there because this is a trading
challenge about equities: the sleeve is a real, fully specified equity strategy
(selection, timing, allocation, two risk overlays) run at a risk level where its
lack of proven edge cannot do damage. Its cost is published: compare the
`Defensive Carry` and `reserve alone` rows. Holding only BOXX would have scored
higher and would have been a savings account, not an entry.

## What is claimed, and what is not

The source of return is carry: being paid the short-term interest rate. It is
not prediction. The tables below include the strategy's Sharpe ratio measured
against its own reserve, which is what is left after subtracting what holding
only the reserve would have earned. That figure is 0.07 for 2023 to 2026 and
0.54 for 2017 to 2022. The sector sleeve has no demonstrated edge, and nothing
in this repository claims one.

The headline Sharpe ratio is computed against a 0% risk-free rate. Measured
against the bill rate it is close to zero. Both figures are published every day
in [`live/STATUS.md`](../live/STATUS.md).

## The pipeline

The strategy implements the FinRL-X weight-centric contract,
`w_t = R(T(A(S(X))))`: selection S, then allocation A, with timing T and the
risk overlay R able to reduce what was allocated. Here timing is applied as an
eligibility filter before allocation, which gives the same weights as zeroing
ineligible names afterwards and renormalising.

| Stage | What it does | Where |
|---|---|---|
| S, selection | Fixed universe: XLB XLC XLE XLF XLI XLK XLP XLRE XLU XLV XLY | `config.yaml` |
| T, timing | A sector is eligible only if its last close is above its 200-day average | `signals.trend_eligible` |
| A, allocation | Inverse 60-day volatility, each name capped at 30% of the sleeve; when few sectors qualify the shortfall is left in the reserve | `signals.inverse_volatility_weights` |
| R, risk overlay | Sleeve fraction = min(15%, 1% / sleeve volatility), where sleeve volatility is the larger of the 20-day and 60-day estimates | `risk.volatility_target_fraction` |
| R, risk overlay | Drawdown from the 63-session peak: at 1.0% the sleeve is halved, at 1.5% it is closed | `risk.drawdown_governor` |
| R, venue | A name that goes ex-dividend on the next session is not held overnight | `risk.ex_dividend_blocked` |
| Reserve | Everything not in the sleeve, less a 0.2% cash buffer | `strategy.decide` |

The target weights are a pure function of three inputs: closes up to the
previous session, the account's daily equity (for the drawdown governor) and
the published ex-dividend dates. No stage keeps state between runs. The orders
then depend on the positions actually held. Each risk control can only make the
sleeve smaller.

Two execution thresholds keep small orders out: a sleeve name trades only when
it is 0.25% of equity off target, the reserve only when 0.1% of equity is
waiting to be swept, and no order is smaller than $25.

### What of FinRL-X is used

| FinRL-X part | Used? | Why |
|---|---|---|
| `BaseStrategy`, `StrategyConfig`, `StrategyResult` (`src/strategies/base_strategy.py`) | Yes | `DefensiveCarryStrategy` is a `BaseStrategy`; `generate_weights` returns the framework's weight table |
| `AlpacaManager`, `OrderRequest` (`src/trading/alpaca_manager.py`) | Yes | Every broker call: account, positions, clock, calendar, prices, orders |
| Data layer (`src/data/`) | No | It builds adjusted prices (`adj_close`) from Yahoo, FMP or WRDS. This venue pays no dividends, so those prices overstate what the account earns, and Alpaca's own adjusted bars skip some splits. The strategy reads raw Alpaca bars and applies splits from the corporate-actions record (`market_data.py`) |
| Backtest engine (`src/backtest/`) | No | It assumes total-return prices and has no notion of an ex-dividend step-aside or a rebalance band. The backtest here calls the live decision function directly, so the two cannot drift apart |
| `TradeExecutor` (`src/trading/trade_executor.py`) | No | It has no idempotency: a retried job would place every order twice. Execution here adds deterministic order ids, cash-only sizing and sells-before-buys on top of `AlpacaManager` |

Five small fixes were made to the framework files that are used; they are
listed in [`FORK_CHANGES.md`](../FORK_CHANGES.md).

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

The tables below, every variant's daily equity and a chart are committed in
[`docs/backtest/`](backtest/), so the figures can be checked without any
account: each row can be recomputed from the matching column of the CSV. To
regenerate them from market data (any Alpaca paper key can read it):

    python -m src.strategies.defensive_carry.research --ablations --output-dir docs/backtest

![Backtest: the strategy against its own reserve](backtest/equity_curves.png)

Method, so the numbers can be judged:

- The backtest calls the same `decide` function as the live runner and applies
  its weights by the same rules: the rebalance band, exits never skipped, the
  reserve as the residual, and the reserve sold for a night when it goes
  ex-dividend.
- The decision for session D sees closes up to D-1 and is assumed to take
  effect at the close of D, one part-day later than the live run trades.
- Two things differ from live and are not modelled: the live run trades at
  about 10:05 on live prices, and its drawdown governor also sees the account's
  equity at that moment; the backtest's governor sees equity up to D-1.
- Every trade pays 2 basis points.
- Prices are split-adjusted from the corporate-actions record and are not
  dividend-adjusted.
- `R2` is the stability measure: the R-squared of a straight line fitted to
  the logarithm of equity. 1.0 is perfectly steady growth.
- `Sharpe vs reserve` is the Sharpe ratio of the return in excess of the
  reserve asset. The `30d` columns describe rolling 30-session windows, the
  length of the competition.
- Before 2023 BOXX did not exist. That period uses the total return of BIL as
  the reserve. Rates were near zero for most of it, so it shows the strategy
  without its tailwind.

### 2023-01-03 to 2026-11-25 (real BOXX)

| Variant | CAGR | Vol | Sharpe | Sortino | Max DD | R2 | Sharpe vs reserve | 30d gain | 30d median Sharpe | 30d DD p95 | 30d DD worst | Notes |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Defensive Carry (as configured) | 4.67% | 1.06% | 4.30 | 6.85 | 0.88% | 0.986 | 0.07 | 92% | 5.32 | 0.47% | 0.85% | sleeve avg 8.5%, turnover 4.8x/yr |
| 2% vol target, 25% cap (the first setting) | 4.49% | 1.99% | 2.22 | 3.21 | 2.41% | 0.944 | -0.04 | 82% | 3.24 | 1.22% | 2.17% | sleeve avg 16.5%, turnover 9.2x/yr |
| 2% vol target only (cap unchanged) | 4.81% | 1.65% | 2.85 | 4.24 | 1.97% | 0.963 | 0.13 | 88% | 3.66 | 0.97% | 1.86% | sleeve avg 13.6%, turnover 7.2x/yr |
| 25% cap only (vol target unchanged) | 4.67% | 1.06% | 4.30 | 6.85 | 0.88% | 0.986 | 0.07 | 92% | 5.32 | 0.47% | 0.85% | sleeve avg 8.5%, turnover 4.8x/yr |
| no ex-dividend step-aside | 4.62% | 1.07% | 4.22 | 6.68 | 0.85% | 0.988 | 0.02 | 92% | 5.35 | 0.48% | 0.81% | sleeve avg 8.7%, turnover 3.1x/yr |
| no drawdown governor | 4.67% | 1.06% | 4.30 | 6.85 | 0.88% | 0.986 | 0.07 | 92% | 5.32 | 0.47% | 0.85% | sleeve avg 8.5%, turnover 4.8x/yr |
| no trend filter (hold all sectors) | 5.03% | 1.07% | 4.61 | 7.78 | 0.72% | 0.994 | 0.41 | 95% | 5.53 | 0.57% | 0.72% | sleeve avg 8.7%, turnover 2.4x/yr |
| sleeve alone (cash reserve) | 0.42% | 0.99% | 0.43 | 0.57 | 1.62% | 0.438 | -3.83 | 64% | 1.02 | 0.72% | 1.18% | sleeve avg 8.4%, turnover 2.5x/yr |
| reserve alone | 4.60% | 0.40% | 11.35 | 24.04 | 0.26% | 0.997 |  | 100% | 12.87 | 0.12% | 0.26% |  |
| SPY, price only | 17.55% | 15.40% | 1.13 | 1.67 | 19.00% | 0.961 | 0.83 | 70% | 1.82 | 8.64% | 16.44% |  |

### 2017-01-03 to 2022-12-30 (BIL total return as the reserve)

| Variant | CAGR | Vol | Sharpe | Sortino | Max DD | R2 | Sharpe vs reserve | 30d gain | 30d median Sharpe | 30d DD p95 | 30d DD worst | Notes |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Defensive Carry (as configured) | 1.53% | 0.97% | 1.58 | 2.15 | 1.21% | 0.932 | 0.54 | 76% | 2.11 | 0.84% | 1.04% | sleeve avg 7.9%, turnover 3.5x/yr |
| 2% vol target, 25% cap (the first setting) | 2.12% | 1.69% | 1.25 | 1.67 | 2.62% | 0.927 | 0.66 | 73% | 1.91 | 1.44% | 1.91% | sleeve avg 14.2%, turnover 6.1x/yr |
| 2% vol target only (cap unchanged) | 1.82% | 1.44% | 1.26 | 1.69 | 2.58% | 0.939 | 0.56 | 73% | 1.88 | 1.05% | 1.69% | sleeve avg 11.4%, turnover 5.2x/yr |
| 25% cap only (vol target unchanged) | 1.55% | 0.99% | 1.56 | 2.13 | 1.21% | 0.931 | 0.55 | 75% | 2.05 | 0.90% | 1.08% | sleeve avg 8.1%, turnover 3.6x/yr |
| no ex-dividend step-aside | 1.44% | 0.97% | 1.47 | 2.01 | 1.20% | 0.929 | 0.45 | 75% | 2.04 | 0.83% | 1.05% | sleeve avg 8.1%, turnover 2.3x/yr |
| no drawdown governor | 1.53% | 0.97% | 1.57 | 2.14 | 1.21% | 0.932 | 0.54 | 75% | 2.11 | 0.84% | 1.07% | sleeve avg 7.9%, turnover 3.4x/yr |
| no trend filter (hold all sectors) | 1.54% | 1.00% | 1.52 | 2.09 | 1.41% | 0.945 | 0.52 | 75% | 2.30 | 0.90% | 1.33% | sleeve avg 7.9%, turnover 1.9x/yr |
| sleeve alone (cash reserve) | 0.62% | 0.93% | 0.66 | 0.87 | 1.48% | 0.821 | -0.42 | 68% | 1.36 | 0.88% | 1.14% | sleeve avg 7.9%, turnover 1.9x/yr |
| reserve alone | 1.03% | 0.22% | 4.66 | 8.90 | 0.21% | 0.864 |  | 73% | 2.97 | 0.04% | 0.08% |  |
| SPY, price only | 9.38% | 19.53% | 0.56 | 0.76 | 34.18% | 0.846 | 0.50 | 69% | 1.55 | 13.24% | 34.18% |  |

How to read this:

- **Lower risk targets do better on every scored measure.** After the first
  backtest two linked settings were lowered together: the volatility target
  from 2% to 1% and the sleeve cap from 25% to 15%. Nothing else was changed
  after seeing results. The rows that change one at a time show that the
  volatility target is what matters: at 2% the Sharpe ratio falls from 4.30 to
  2.85 and the drawdown more than doubles, while raising the cap alone changes
  nothing from 2023, because at a 1% target the cap is never reached.
- **The drawdown governor is a backstop.** At this risk level it never fired
  in 2023 to 2026 and almost never before. It is kept because a control that
  has not been needed yet is not the same as one that is not needed.
- **The trend filter did not earn its place in these samples.** Holding all
  eleven sectors did better from 2023 and about the same before. It is kept as
  specified, because choosing between two variants after seeing both is how
  backtests get overfitted, and its purpose is a long bear market, which
  neither sample contains.
- **The ex-dividend step-aside is worth little.** It added 0.05% a year from
  2023 and 0.09% a year before, for about one and a half times the turnover.
  It is kept because its reason is a fact about the venue, not a fitted result.
- **The sleeve alone is weak.** With cash instead of the reserve the Sharpe
  ratio is 0.4 to 0.7. The reserve is the strategy.

## Execution and safety

`live.py trade` runs each session at about 10:05 New York time. It loads prices
through the previous close, reads the account, computes target weights and
places market day orders: sells first, then buys sized to the cash that has
actually arrived. All twelve symbols were checked as tradable and fractionable
on the paper account before the first session.

| Property | How it is enforced |
|---|---|
| Paper only | The broker host must be exactly `paper-api.alpaca.markets` |
| No leverage | Weights sum to at most 1; buys are sized against cash, not buying power; a cash buffer stays uninvested |
| No shorting | A sell is capped at the quantity held |
| Allow-list | Orders exist only for the twelve configured symbols; an unexpected position stops the run |
| One decision per session | A finished journal for the session, or that session's order ids at the broker, stops any later attempt |
| No duplicate orders | Each order carries a deterministic `client_order_id`, which the broker refuses to accept twice |
| Bad data never trades | Stale, incomplete, unadjusted or implausible prices raise an error and positions are held |
| Kill switch | If `live/HALT` exists the run places nothing, and the status report lists the halt as a problem |

What happens when a run goes wrong:

- **Nothing was placed** (data outage, broker unreachable): the run exits
  non-zero, records the reason, and the next attempt that day trades normally.
- **Some orders were placed and some were not filled**: the session is
  finished (`traded_with_errors`). The missing orders are not re-sent that day,
  because that would mean a second decision on intraday prices. The next
  session plans from the positions actually held, so the gap closes then.
- **No attempt succeeds all day**: positions are held and the next session
  catches up.

## Automation

Three GitHub Actions workflows in [`.github/workflows/`](../.github/workflows/):

| Workflow | When (New York) | What |
|---|---|---|
| `paper-trade` | 10:05, retried 11:05 and 12:05, weekdays | The trading run; commits `live/runs/<date>.json` |
| `paper-record` | 16:30 and 21:30, weekdays | Rebuilds the public records from the broker and commits them |
| `ci` | pushes and pull requests that change code | Lint and the test suite, coverage gate at 90% |

GitHub's scheduler is best-effort: on this fork it has dropped one slot and run
another 57 minutes late. A second clock on a separate machine
([`deploy/backup_trigger/`](../deploy/backup_trigger/)) therefore starts the
same workflow fifteen minutes after a slot if GitHub has not. It holds no
broker keys and makes no decision.

### How to check that nobody intervened

The rules require "no manual intervention during execution". A repository
cannot prove a negative, but it can make intervention visible:

- Every start of the trading job, including the ones that stand down, appends
  a line to `live/runs/<date>.attempts.jsonl` with its time, outcome, the
  commit it ran and how it was started: `github-schedule`, `backup-timer` or
  `manual`, with the GitHub run id. A run id can be opened at
  `github.com/Dera219/FinRL-Trading/actions/runs/<id>`.
- Backup starts appear in GitHub as started by the repository owner, because
  the timer uses the owner's token. They are told apart by the `backup-timer`
  origin and by their time: 10:20, 11:20 or 12:20 New York time, only on a
  slot where no scheduled run exists.
- A finished session's journal is never rewritten by a later attempt.
- The parameters' SHA-256 fingerprint is in every journal, so a changed
  parameter shows.
- The orders themselves are in the broker's record, rebuilt into
  `live/trades.csv` on every run. Each carries the id
  `dc-<date>-<symbol>-<side>`; an order without one is reported as a problem.
- Runs before the first session (2026-11-30) were dry runs and installation
  tests; they placed no orders.

## The public record

Apart from the run journals, every file under [`live/`](../live/) is rebuilt
from the broker on each run rather than appended to, so it cannot drift from
the account.

| File | Contents |
|---|---|
| `equity_curve.csv` | Closing equity, daily return and drawdown per session |
| `trades.csv` | Every order: time, symbol, side, quantity, fill price, status, ids |
| `runs/<date>.json` | The decision journal: signals, weights, plan, fills, config fingerprint, code revision, how the run was started |
| `runs/<date>.attempts.jsonl` | One line per start of the trading job that day |
| `metrics.json`, `STATUS.md` | Sharpe, Sortino, volatility, drawdown, stability, and any problems found |
| `equity_curve.png` | The chart |

The curve starts from the account's equity at the close before the first
session: $99,848.56, all in cash. It is not $100,000 because the paper account
was used for earlier experiments. Returns are measured from that baseline.

## Reproducibility

- `requirements.txt` pins the exact version of every direct dependency;
  `requirements-lock.txt` pins every transitive one with hashes, and the
  workflows install from the lock.
- The strategy draws no random numbers. `seed` in the configuration pins the
  library generators anyway, and a test asserts identical output for identical
  input.
- The parameters live in one file. Their SHA-256 fingerprint is written into
  every run journal, so a silent parameter change would be visible.
- `pytest` runs 212 tests and needs no keys and no network: invariants on
  random markets, no-lookahead tests for the strategy and for the backtest,
  hand-computed metrics, a fake broker for order handling, end-to-end runs of
  both scheduled jobs, and the script that produces the tables above.

## Known limits

- Thirty sessions is a short window. The standard error of an annualised
  Sharpe ratio over 30 days is about 2.9, for any strategy.
- The backtest's reserve before 2023 is a proxy.
- BOXX's record is short, and it could make a distribution. The strategy steps
  aside if the ex-date is published a session ahead; if it is not, the account
  takes the drop.
- A run refuses to trade if any symbol's live price is more than 5% from its
  last close, treating that as bad data. On a day with a genuine 5% gap in a
  sector fund the strategy therefore holds its positions and cannot cut risk
  until the next session. The sleeve's size bounds the cost: at a 15% sleeve a
  5% gap in every sector at once is 0.75% of equity.
- GitHub's scheduler is best-effort; that is why there are three attempts and
  a backup clock.
- The live run trades at about 10:05 on prices the backtest takes at the close.
