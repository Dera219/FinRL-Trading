# Defensive Carry

A competition entry for the AI4Finance Open Trading Challenge, built on FinRL-X.
Code: [`src/strategies/defensive_carry/`](../src/strategies/defensive_carry/). Live records: [`live/`](../live/).
Backtest evidence: [`docs/backtest/`](backtest/).

## The strategy in one paragraph

About 97% or more of the account is held in a reserve that earns the Treasury
bill rate (BOXX, a US-listed ETF). The rest is a small sleeve of the eleven
Select Sector SPDR ETFs. A sector is held only while it is above its 200-day
average; the sectors held are weighted by inverse volatility; and the sleeve as
a whole is sized to add 0.25% of annualised volatility to the account, never
above 15% of equity. A drawdown governor halves the sleeve's target when the account is
1.0% below its recent peak and sets it to zero at 1.5%; at the present sleeve
size that is a backstop that market moves alone are very unlikely to reach. The strategy runs once per
session and trades a name only when it is more than 0.0625% of equity away from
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
any answer will be recorded here. There has been none so far. If the answer is
no, there is no switch to flip: with `reserve_symbol: null` the run would treat
the BOXX it already holds as a position it does not manage and refuse to trade,
so a cash-reserve version would need a new account and a new run.

**The spirit.** The page says the challenge exists because "backtests look
impressive, yet few strategies survive real market conditions", and that
"risk-adjusted performance matters". This entry takes that literally. It does
not claim to predict anything. It asks what a careful allocator would hold on
this venue for these 30 days under this scoring, and the answer is mostly the
risk-free asset, with a small, risk-budgeted equity position.

**Why the sleeve is there at all.** The tables below show that the reserve
alone has the higher Sharpe ratio in both periods (the strategy has the smaller
drawdown from 2023 only because it steps aside from the reserve's one
distribution). The sleeve is not there to improve the score. It is there because this is a trading
challenge about equities: the sleeve is a real, fully specified equity strategy
(selection, timing, allocation, two risk overlays) run at a risk level where its
lack of proven edge cannot do damage. Its cost is published: compare the
`Defensive Carry` and `reserve alone` rows. Holding only BOXX would have had the
higher Sharpe ratio and would have been a savings account, not an entry.

## What is claimed, and what is not

The source of return is carry: being paid the short-term interest rate. It is
not prediction. The tables below include the strategy's Sharpe ratio measured
against its own reserve, which is what is left after subtracting what holding
only the reserve would have earned. That figure is 0.16 for 2023 to 2026 and
0.51 for 2017 to 2022. The sector sleeve has no demonstrated edge, and nothing
in this repository claims one.

The headline Sharpe ratio is computed against a 0% risk-free rate. Measured
against the 13-week Treasury bill it is slightly negative: **-0.15** over 2023 to
2026 (-0.11 if the yield is accrued per session and not per calendar day),
because the reserve earns slightly less than bills. The earlier 0.5% setting
scored -0.10 on the same calculation and the reserve alone -0.26. These come
from the committed equity curves and the Treasury's daily bill rates in
[`research/comparison/data/tbill/`](../research/comparison/data/tbill/). On that
measure SPY (price only) scored 0.83 over the same period, and the framework's
own Adaptive Rotation strategy 0.89 to 0.97 (see the comparison below). [`live/STATUS.md`](../live/STATUS.md)
publishes two figures every day: the Sharpe ratio at 0%, and the Sharpe ratio
net of the reserve's own return.

## Results so far

The scored run began on **14 December 2026**. Its thirtieth session is **27
January 2027**. [`live/STATUS.md`](../live/STATUS.md) has the current figures,
rebuilt from the broker after every session.

Two earlier starts are not part of it and are published in full: one day of
trading on 30 November, and a first run of nine sessions from 1 to 11 December
that returned -0.010% with a 0.039% maximum drawdown. Each ended with a cut in
the risk target and a fresh count of 30 sessions. The reasons, including that the
second cut was a reaction to a live result, are under
[History of the run](#history-of-the-run).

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
| A, allocation | Inverse 60-day volatility, each name capped at 30% of the sleeve. When 1 to 3 sectors qualify, the unallocated shortfall stays in the reserve | `signals.inverse_volatility_weights` |
| R, risk overlay | Sleeve fraction = min(15%, 0.25% / unit-sleeve volatility), where unit-sleeve volatility (`signals.portfolio_volatility`, normalised by held sleeve weight `allocated`) is the larger of the 20-day and 60-day estimates, scaling added account volatility to `allocated * 0.25%` | `risk.volatility_target_fraction` |
| R, risk overlay | Drawdown from the 63-session peak: at 1.0% the sleeve target is halved and at 1.5% it is zero, while a cut smaller than the rebalance band is not traded | `risk.drawdown_governor` |
| R, venue | A name that goes ex-dividend on the next session is not held overnight | `risk.ex_dividend_blocked` |
| Reserve | Everything not in the sleeve, less a 0.2% cash buffer | `strategy.decide` |

The target weights are a pure function of three inputs: closes up to the
previous session, the account's daily equity (for the drawdown governor) and
the published ex-dividend dates. No stage keeps state between runs. Because
`signals.portfolio_volatility` normalises by the sum of held sleeve weights
(`allocated`), when 1 to 3 sectors qualify under the 30% per-sector cap (or
when an ex-dividend step-aside removes part of the sleeve for a session) the
effective annualised volatility added by the sleeve scales down proportionally
to `allocated * 0.25%`. The orders then depend on the positions actually held.
Each risk control can only make the sleeve smaller.

Two execution thresholds keep small orders out: a sleeve name trades only when
it is 0.0625% of equity off target, idle cash is swept into the reserve only
when cash exceeds the 0.2% buffer by at least 0.1% of equity, and no
rebalancing or sweep order is smaller than $25 (a name leaving the sleeve is
always sold). Conversely, whenever cash after planned sleeve trades sits below
the 0.2% buffer, the planner sells enough of the reserve to restore the buffer
plus 0.05% of equity (about $50 on a $100,000 account), even on a session with
no sleeve trades.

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
in live trading, where it would be pointless. It depends on knowing the
ex-date a session ahead, and the backtest ablation shows what is lost if it is
not. The broker's feed lists a distribution only once it is declared, which can
be after the morning run of the session before, so since 2026-12-10 the run
also reads the issuer's published schedule
([`published_ex_dates.json`](../src/strategies/defensive_carry/published_ex_dates.json),
from State Street's 2026 distribution calendar) and steps aside if either
source lists the date. When the feed lists a distribution near a published
date, the feed's date is used.

## Data

| Input | Source | Checks before it is used |
|---|---|---|
| Daily closes for the twelve funds, about 320 sessions | Alpaca, consolidated tape, unadjusted | The last bar must be the last completed session and no close may be missing in the lookback |
| Splits | Alpaca corporate actions, applied by this code | Any one-day sector move above 30% after adjustment stops the run as an unhandled split or bad print |
| Ex-dividend dates | Alpaca corporate actions, plus State Street's published 2026 calendar | If both list a distribution, the broker's date is used |
| Live prices, positions, equity | Alpaca paper account | A live price more than 5% from the last close stops the run |

Prices are deliberately not adjusted for dividends, because the paper account is
not paid them. The backtest reads the same source through the same functions.

## Risk management

In the order they act:

1. **Trend filter:** a sector below its 200-day average is not held.
2. **Concentration:** no fund may exceed 30% of the sleeve.
3. **Volatility target:** the sleeve is sized to 0.25% annualised account
   volatility, using the larger of two volatility estimates.
4. **Hard cap:** the sleeve never exceeds 15% of equity.
5. **Drawdown governor:** the sleeve target is halved at a 1.0% drawdown and set
   to zero at 1.5%.
6. **Order limits:** paper account only, no borrowing, no short sales, no fund
   outside the list. These are in the table under "Execution and safety".

The largest remaining risk is the reserve itself: about 98% of the account is in
one fund, and a distribution by it that is not announced in time would be lost.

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
- Three things differ from live and are not modelled. The live run trades in
  the morning (about 10:20 in practice) on live prices. Its drawdown governor
  also sees the account's equity at that moment; the backtest's sees equity up
  to D-1. And the live run buys or tops up from the reserve only when cash
  crosses its buffer thresholds, while the backtest resets the reserve to the
  exact residual daily.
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
| Defensive Carry (as configured) | 4.65% | 0.45% | 10.19 | 24.38 | 0.19% | 0.995 | 0.16 | 100% | 11.11 | 0.14% | 0.19% | sleeve avg 2.1%, turnover 1.8x/yr |
| 2% vol target, 25% cap, 0.25% band (the first setting) | 4.49% | 1.99% | 2.22 | 3.21 | 2.41% | 0.944 | -0.04 | 82% | 3.24 | 1.22% | 2.17% | sleeve avg 16.5%, turnover 9.2x/yr |
| 1% vol target, 0.25% band (traded on 2026-11-30) | 4.67% | 1.06% | 4.30 | 6.85 | 0.88% | 0.986 | 0.07 | 92% | 5.32 | 0.47% | 0.85% | sleeve avg 8.5%, turnover 4.8x/yr |
| 1% vol target only (band unchanged) | 4.72% | 1.06% | 4.37 | 7.02 | 0.86% | 0.986 | 0.12 | 92% | 5.36 | 0.49% | 0.84% | sleeve avg 8.5%, turnover 5.2x/yr |
| 0.5% vol target, 0.125% band (traded 2026-12-01 to 12-11) | 4.66% | 0.62% | 7.35 | 14.07 | 0.39% | 0.993 | 0.10 | 99% | 8.54 | 0.23% | 0.39% | sleeve avg 4.2%, turnover 2.8x/yr |
| no ex-dividend step-aside | 4.60% | 0.46% | 9.67 | 20.24 | 0.24% | 0.996 | -0.03 | 100% | 11.15 | 0.19% | 0.24% | sleeve avg 2.2%, turnover 1.0x/yr |
| no drawdown governor | 4.65% | 0.45% | 10.19 | 24.38 | 0.19% | 0.995 | 0.16 | 100% | 11.11 | 0.14% | 0.19% | sleeve avg 2.1%, turnover 1.8x/yr |
| no trend filter (hold all sectors) | 4.74% | 0.45% | 10.37 | 25.96 | 0.15% | 0.997 | 0.48 | 100% | 11.53 | 0.14% | 0.15% | sleeve avg 2.2%, turnover 1.2x/yr |
| sleeve alone (cash reserve) | 0.11% | 0.25% | 0.45 | 0.60 | 0.41% | 0.505 | -9.43 | 64% | 1.04 | 0.18% | 0.30% | sleeve avg 2.1%, turnover 0.6x/yr |
| reserve alone | 4.60% | 0.40% | 11.35 | 24.04 | 0.26% | 0.997 |  | 100% | 12.87 | 0.12% | 0.26% |  |
| SPY, price only | 17.55% | 15.40% | 1.13 | 1.67 | 19.00% | 0.961 | 0.83 | 70% | 1.82 | 8.64% | 16.44% |  |

### 2017-01-03 to 2022-12-30 (BIL total return as the reserve)

| Variant | CAGR | Vol | Sharpe | Sortino | Max DD | R2 | Sharpe vs reserve | 30d gain | 30d median Sharpe | 30d DD p95 | 30d DD worst | Notes |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Defensive Carry (as configured) | 1.15% | 0.33% | 3.48 | 5.52 | 0.27% | 0.899 | 0.51 | 84% | 3.14 | 0.18% | 0.27% | sleeve avg 2.0%, turnover 1.0x/yr |
| 2% vol target, 25% cap, 0.25% band (the first setting) | 2.12% | 1.69% | 1.25 | 1.67 | 2.62% | 0.927 | 0.66 | 73% | 1.91 | 1.44% | 1.91% | sleeve avg 14.2%, turnover 6.1x/yr |
| 1% vol target, 0.25% band (traded on 2026-11-30) | 1.53% | 0.97% | 1.58 | 2.15 | 1.21% | 0.932 | 0.54 | 76% | 2.11 | 0.84% | 1.04% | sleeve avg 7.9%, turnover 3.5x/yr |
| 1% vol target only (band unchanged) | 1.57% | 0.97% | 1.61 | 2.21 | 1.27% | 0.931 | 0.58 | 76% | 2.09 | 0.84% | 1.05% | sleeve avg 8.0%, turnover 3.7x/yr |
| 0.5% vol target, 0.125% band (traded 2026-12-01 to 12-11) | 1.28% | 0.53% | 2.40 | 3.45 | 0.56% | 0.918 | 0.54 | 81% | 2.52 | 0.42% | 0.55% | sleeve avg 4.1%, turnover 1.9x/yr |
| no ex-dividend step-aside | 1.12% | 0.33% | 3.41 | 5.38 | 0.28% | 0.897 | 0.42 | 83% | 3.16 | 0.19% | 0.27% | sleeve avg 2.1%, turnover 0.7x/yr |
| no drawdown governor | 1.15% | 0.33% | 3.48 | 5.52 | 0.27% | 0.899 | 0.51 | 84% | 3.14 | 0.18% | 0.27% | sleeve avg 2.0%, turnover 1.0x/yr |
| no trend filter (hold all sectors) | 1.16% | 0.34% | 3.39 | 5.43 | 0.30% | 0.896 | 0.53 | 84% | 3.19 | 0.17% | 0.29% | sleeve avg 2.1%, turnover 0.6x/yr |
| sleeve alone (cash reserve) | 0.16% | 0.24% | 0.68 | 0.90 | 0.38% | 0.819 | -2.66 | 69% | 1.44 | 0.24% | 0.29% | sleeve avg 2.0%, turnover 0.5x/yr |
| reserve alone | 1.03% | 0.22% | 4.66 | 8.90 | 0.21% | 0.864 |  | 73% | 2.97 | 0.04% | 0.08% |  |
| SPY, price only | 9.38% | 19.53% | 0.56 | 0.76 | 34.18% | 0.846 | 0.50 | 69% | 1.55 | 13.24% | 34.18% |  |

How to read this:

- **Lower risk targets do better on Sharpe, Sortino and drawdown.** Stability (R2)
  improves too from 2023, but falls slightly in 2017 to 2022. The first row is
  the strategy as configured, at a 0.25% volatility target; the rows marked
  2%, 1% and 0.5% are the same strategy at the targets it has used before.
  From 2023 the Sharpe ratio goes 2.22, 4.30, 7.35, 10.19 as the target falls
  from 2% to 0.25%, and the maximum drawdown 2.41%, 0.88%, 0.39%, 0.19%.
- **Which settings were chosen after seeing a backtest.** Two, both in the
  same direction and for the reason above. After the first backtest the
  target went from 2% to 1% and the sleeve cap from 25% to 15%. On 30 November
  the target went from 1% to 0.5% and the rebalance band was halved to match
  (see "Restart on 1 December"). The row that changes the target alone shows
  the band is not what moves the result. A third change, from 0.5% to 0.25%
  on 13 December, was made after nine live sessions and not after a backtest
  (see "Restart on 14 December"). Nothing else was tuned.
- **The drawdown governor is a backstop.** At this risk level it did not fire
  in either sample: the rows with and without it are identical. It is kept
  because a control that has not been needed yet is not the same as one that
  is not needed.
- **The trend filter did not earn its place in these samples.** Holding all
  eleven sectors did better from 2023 and about the same before. It is kept as
  specified, because choosing between two variants after seeing both is how
  backtests get overfitted, and its purpose is a long bear market, which
  neither sample contains.
- **The ex-dividend step-aside is worth little.** It added 0.05% a year from
  2023 and 0.03% a year before, for about one and a half to two times the turnover.
  It is kept because its reason is a fact about the venue, not a fitted result.
- **The sleeve alone is weak.** With cash instead of the reserve the Sharpe
  ratio is 0.4 to 0.7. The reserve is the strategy.

### Trade-data filters

[`research/trade_data/`](../research/trade_data/results.md) adds four filters
built from daily trade data (dollar volume, trade count, VWAP) to the trend
filter, one at a time. None passed a bar written before the results were seen.
Three of the four scored below a plain sleeve of the same size, so their
apparent gains came from holding less; the fourth was within noise of it. That is
a finding about these four filters at one setting each, not about trade data in
general. The strategy does not use trade data.

### Against the strategies the framework ships

[`research/comparison/`](../research/comparison/results.md) backtests this
strategy beside the framework's own Adaptive Rotation v1.2.2 (shipped
configuration, unmodified, run through the framework's own backtest), a
momentum portfolio on the framework's TSMOM signal, and four plain references,
over 2023-01-03 to 2026-11-27 with the same 2 bp cost and one-session execution
lag. One command reproduces it offline from committed data. It was run on the
settings in force until 11 December (0.5% target, fingerprint `71b014db16d8`)
and is pinned to them; at the present 0.25% target the Defensive Carry row
moves toward the BOXX row.

| Strategy | Return a year | Sharpe at 0% | Sharpe above 13-week bills | Max drawdown | 30-session windows up |
|---|---|---|---|---|---|
| Defensive Carry | 4.66% | 7.36 | -0.10 | 0.39% | 98.9% |
| Adaptive Rotation v1.2.2 | 22.62% to 25.05% | 1.12 to 1.20 | 0.89 to 0.97 | 17.87% to 19.42% | 64.5% to 65.0% |
| TSMOM on sector funds | 4.81% | 0.77 | 0.04 | 9.27% | 66.4% |
| SPY buy-and-hold | 18.14% | 1.16 | 0.86 | 19.00% | 70.0% |
| 60/40 SPY/BOXX | 12.73% | 1.35 | 0.85 | 11.51% | 73.5% |
| BOXX alone | 4.59% | 11.31 | -0.29 | 0.26% | 100.0% |

What it shows, in both directions:

- Over the 951 overlapping 30-session windows, Adaptive Rotation had the higher
  Sharpe ratio at 0% in 2.2% to 3.3% of them and never the smaller drawdown.
  SPY and 60/40 had the higher Sharpe in 0.3%.
- The equity strategies made more money: a higher 30-session return than this
  strategy in 60% to 68% of windows, and four to five times the annual return.
- Above the bill rate every equity row scores higher than this strategy.
- In this comparison (the 0.5% setting) holding only the reserve scores higher
  than this strategy on every 0% measure. The sector sleeve costs score on those
  measures; it is kept small for that
  reason and it is the only part that makes trading decisions.
- At a 10 bp cost the rotation's return falls to 16.3% to 18.6% and its Sharpe to
  0.86 to 0.94, leaving the conclusions above unchanged.

The two Adaptive Rotation figures are with and without its stop-loss exits,
which its own report does not apply.

[`research/ml_drl_benchmark/`](../research/ml_drl_benchmark/results.md) extends
the exact same 980-session simulator (`2023-01-03` to `2026-11-27`, 2 bp and 10
bp transaction costs, one-session execution lag, zero dividends, 0% idle-cash
return) to all four machine-learning and deep-reinforcement-learning modules in
`src/strategies/` (`ml_strategy.py`, `ml_bucket_selection.py`, `rl_model.py`,
and `fundamental_portfolio_drl.py`), alongside the live `0.25%` Defensive Carry
configuration (`v1.1.0`, fingerprint `cb0ab0eaf890`), an unconfounded `1/25`
equal-weight baseline on the same 25 single stocks, and a modular risk-overlay
control that wraps the ML and DRL sleeves inside the identical `BOXX + 0.25%`
daily volatility-target overlay:

| Strategy (2 bps cost) | Return a year | Sharpe at 0% | Sharpe above 13-week bills | Max drawdown | 30-session windows up |
|---|---|---|---|---|---|
| Defensive Carry v1.1.0 (live 0.25% target, 11 SPDRs) | 4.65% | 10.20 | -0.15 | 0.19% | 100.0% |
| FinRL DRL Ensemble (A2C / PPO / DDPG) | 20.97% | 1.48 | 1.14 | 16.89% | 77.1% |
| FinRL DRL Portfolio (PPO, walk-forward) | 21.27% | 1.47 | 1.13 | 16.67% | 77.2% |
| FinRL DRL Portfolio (A2C, walk-forward) | 20.04% | 1.43 | 1.08 | 16.31% | 76.8% |
| Equal-weight 25 single stocks (monthly rebalance) | 21.29% | 1.47 | 1.14 | 16.83% | 76.8% |
| FinRL-X ML Stock Selection (equal weight, PIT) | 20.12% | 1.42 | 1.08 | 14.35% | 70.8% |
| FinRL-X ML Stock Selection (min-variance, PIT) | 22.88% | 1.07 | 0.85 | 23.98% | 67.2% |
| FinRL-X Sector-Neutral ML (per-sector, PIT) | 17.52% | 1.09 | 0.80 | 18.62% | 71.5% |
| FinRL-X ML Bucket Selection (Stacking, PIT) | 11.51% | 0.69 | 0.44 | 23.68% | 65.8% |
| BOXX + 0.25% vol FinRL DRL Ensemble | 4.87% | 10.80 | 0.28 | 0.14% | 100.0% |
| BOXX + 0.25% vol Equal-weight 25 single stocks | 4.87% | 10.81 | 0.28 | 0.14% | 100.0% |

Across the 951 overlapping 30-session windows, none of the seven unscaled ML and
DRL rows ever posted a smaller drawdown than `Defensive Carry v1.1.0` (`0.0%`),
and their 30-session 0%-rf Sharpe exceeded `v1.1.0` in `0.0%` to `0.3%` of
windows. Controlling for the 25-stock universe shows that plain `Equal-weight 25
single stocks (monthly rebalance)` (`21.29%` CAGR, `1.47` Sharpe at 0% rf,
`1.14` above 13-week bills, `0.9x/yr` turnover) matches `FinRL DRL Ensemble`
(`1.48` / `1.14`) and `FinRL DRL PPO` (`1.47` / `1.13`, mean L1 distance `0.0028`
from uniform `1/25` under `StockPortfolioEnv`'s bounded softmax action mapping)
and beats `FinRL DRL A2C` and all four ML rows, both at 100% equity and inside
the matched `BOXX + 0.25%` daily volatility overlay (`10.81` vs `10.80` Sharpe
at 0% rf, `0.14%` max drawdown). Live `v1.1.0` trades the 11 GICS sector SPDRs
rather than the upstream config's 25 single stocks so the universe carries zero
ex-post single-stock selection bias and a single issuer-published dividend
calendar. The study also documents three upstream bugs in the ML and DRL modules
and how they were shimmed without altering framework files.

## Execution and safety

`live.py trade` runs each session in the morning, New York time: 10:05 by
GitHub's scheduler, or 10:20 when the backup clock starts it, which so far has
been every session. It loads prices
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
| `paper-trade` | 10:05, retried 11:05 and 12:05, weekdays (backup clock: 10:20, 11:20, 12:20) | The trading run; commits `live/runs/<date>.json` |
| `paper-record` | 16:30 and 21:30, weekdays (backup clock: 16:45, 21:45) | Rebuilds the public records from the broker and commits them; then fails, which notifies the owner, if the report lists a problem it did not list before |
| `ci` | pushes and pull requests that change code | Lint and the test suite, coverage gate at 90% |

GitHub's scheduler is best-effort: on this fork it has dropped slots and run
others between about 1 and 24 hours late. A second clock on a separate machine
([`deploy/backup_trigger/`](../deploy/backup_trigger/)) therefore starts the
same workflow fifteen minutes after a slot if GitHub has not. It holds no
broker keys and makes no decision. In the run so far the backup clock has
started every run that traded. Because GitHub's late starts can land in the next
session, a GitHub-scheduled run that begins before 10:05 New York time (15:05
UTC) stands down without trading, so the strategy never trades at the open.

### How to check that nobody intervened

The rules require "no manual intervention during execution". A repository
cannot prove a negative, but it can make intervention visible:

- Every run of the trading job while the market is open and on or after the
  start date, including the ones that stand down because the session is
  already done, appends
  a line to `live/runs/<date>.attempts.jsonl` with its time, outcome, the
  commit it ran and how it was started: `github-schedule`, `backup-timer` or
  `manual`, with the GitHub run id. A run id can be opened at
  `github.com/Dera219/FinRL-Trading/actions/runs/<id>`.
- Backup starts appear in GitHub as started by the repository owner, because
  the timer uses the owner's token. They are told apart by the `backup-timer`
  origin and by their time: 10:20, 11:20 or 12:20 New York time, on a slot
  where no usable scheduled or backup run has covered the session yet.
  A start outside those times with the origin `manual` would be a person.
  Dry runs, and starts that stop because the market is closed, the start date
  has not arrived or the start was a stray (see above), are not logged there;
  they are in the Actions history.
- Starts made by hand, all of them listed: on 30 November, after the
  parameter change, one dry run of the trading job at 10:55 New York time
  (run 46455820820: orders planned, none placed) and one record job at 11:02
  (run 46457311206). The backup clock's 11:20 and 12:20 starts that day (runs
  46460740587 and 46472196747) stopped because the restarted run had not
  begun. On 2 December one record job was started by hand at 12:25 (run
  46933266444) to republish the report after the reporting fix in `72b4bc2`.
  The record job reads the broker and rewrites `live/`; it places no orders.
  No trading run that placed an order was started by hand.
- A finished session's journal is never rewritten by a later attempt.
- The parameters' SHA-256 fingerprint is in every journal, so a changed
  parameter shows.
- The orders themselves are in the broker's record, rebuilt into
  `live/trades.csv` on every run. Each carries the id
  `dc-<date>-<symbol>-<side>`; an order without one is reported as a problem.
- Runs before 2026-11-30 were dry runs and installation tests; they placed no
  orders. The orders of 30 November are in the first run's
  [trade log](../live/first_run_2026-12-01_to_2026-12-11/trades.csv) and are
  explained under "Restart on 1 December".

## The public record

Apart from the run journals and the frozen copy of the first run, every file
under [`live/`](../live/) is rebuilt
from the broker on each run rather than appended to, so it cannot drift from
the account.

| File | Contents |
|---|---|
| `equity_curve.csv` | Closing equity, daily return and drawdown per session |
| `trades.csv` | Every order: time, symbol, side, quantity, fill price, status, ids |
| `runs/<date>.json` | The decision journal: signals, weights, plan, fills, config fingerprint, code revision, how the run was started |
| `runs/<date>.attempts.jsonl` | One line per start of the trading job that day while the market was open |
| `metrics.json`, `STATUS.md` | Sharpe, Sortino, volatility, drawdown, stability, and any problems found |
| `equity_curve.png` | The chart |

The curve starts from the account's equity at the close of 2026-12-11
($99,854.64), the session before the scored run, and returns are measured from
that baseline.
The account began 30 November with $99,848.56 in cash. It was not $100,000
because the paper account had been used for earlier experiments.

## Reproducibility

- `requirements.txt` pins the exact version of every direct dependency;
  `requirements-lock.txt` pins every transitive one with hashes, and the
  workflows install from the lock.
- The strategy draws no random numbers. `seed` in the configuration pins the
  library generators anyway, and a test asserts identical output for identical
  input.
- The parameters live in one file. Their SHA-256 fingerprint is written into
  every run journal, so a silent parameter change would be visible.
- `pytest` runs 286 tests and needs no keys and no network: invariants on
  random markets, no-lookahead tests for the strategy and for the backtest,
  hand-computed metrics, a fake broker for order handling, end-to-end runs of
  both scheduled jobs, the script that produces the tables above, and the three
  research scripts, including point-in-time filing-lag and vol-matched
  risk-overlay checks for the ML and DRL benchmark and a check that the
  trade-data study can find a planted signal.

## Known limits

- Thirty sessions is a short window. The standard error of an annualised
  Sharpe ratio over 30 days is about 2.9, for any strategy.
- The backtest's reserve before 2023 is a proxy.
- BOXX's record is short, and it could make a distribution. The strategy steps
  aside if the ex-date is published a session ahead; if it is not, the account
  takes the drop.
- State Street's calendar also marks 2026-12-31 as a *possible* extra
  distribution by the sector funds. It may not be paid, so it is not in the
  published-dates file; if it is declared, the run relies on the broker's feed
  listing it in time.
- The drawdown governor's 63-session peak starts at the scored run's baseline,
  so each restart also cleared the drawdown history (0.039% at the last one).
- A run refuses to trade if any symbol's live price is more than 5% from its
  last close, treating that as bad data. On a day with a genuine 5% gap in a
  sector fund that run places no orders at all; the two later slots try again,
  and if the gap persists the strategy holds its positions and cannot cut risk
  until the next session. The sleeve's size bounds the cost: at a 15% sleeve a
  5% gap in every sector at once is 0.75% of equity.
- GitHub's scheduler is best-effort; that is why there are three attempts and
  a backup clock.
- The live run trades in the morning (about 10:20) on prices the backtest takes at the close.

## History of the run

### Restart on 1 December

*This restart was itself superseded by the one on 14 December, below.* The 30
sessions were first due to run from 1 December, not 30 November. This is the
whole story, so that nobody has to reconstruct it from the commit history.

- On 30 November the strategy made its first trades with a 1% volatility
  target: about 5% of the account in seven sector funds, the rest in BOXX. The
  journal is [`live/runs/2026-11-30.json`](../live/runs/2026-11-30.json).
- The same day, before that session closed, the target was lowered to 0.5% and
  the rebalance band was halved with it (0.25% to 0.125% of equity), so that
  positions half the size are still kept on target. Nothing else changed.
- The reason was not the day's result: when the decision was made the account
  had moved about one hundredth of a percent. It was a second look at the argument already made above: Sharpe,
  Sortino and drawdown all improve as the sleeve shrinks, so the first choice
  of 1% had been arbitrary. The backtest table shows the 2%, 1%, 0.5% and 0.25% settings
  side by side. 0.5% was chosen over 0.25% by judgement: at 0.25% the equity
  position would be about 1.5% of the account, too small to call a strategy.
- Changing a parameter during a run would break the rule against intervention,
  so the 30 sessions were restarted instead. The equity curve's baseline is the
  close of 30 November, with the positions bought that day. The first run of
  the new period sells about half the sleeve into the reserve by itself; no
  order is placed by hand.
- The configuration fingerprint was `f53e8404a927` on 30 November and is
  `71b014db16d8` from 1 December. Any later change would show the same way.

### Restart on 14 December

The scored run starts on **2026-12-14**. The nine sessions from 1 to 11
December are a first run that is published in full and is not the scored run.

- **What happened.** Over those nine sessions the account went from
  $99,864.61 to $99,854.64 (-0.010%), with a maximum drawdown of 0.039%. The
  reserve earned about $97. The sector sleeve, about 3.5% of the account, lost
  about $107 while the market fell about 3% (SPY -3.2% from 27 November to 11
  December, with a 2.9% fall on 10 December). The sleeve gave back what the
  reserve earned.
- **What changed.** On 13 December, a Sunday, the volatility target was
  halved from 0.5% to 0.25% and the rebalance band with it (0.125% to 0.0625%
  of equity). The sleeve is now about 1.5% of the account. Nothing else
  changed: the same funds, the same trend filter, the same weighting, the same
  governor.
- **This is a reaction to a result, and it should be read as one.** On 30
  November the same change was considered and turned down by judgement, as
  written above: a 1.5% sleeve looked too small to call a strategy. Nine live
  sessions showed what the backtest table had said all along, that at 0.5% the
  sleeve's swings were as large as everything the reserve earns. The 0.25%
  setting is not new: its row was added to the published backtest table on 30
  November, about 25 minutes after that day's first orders and before the run
  that began on 1 December. Sharpe, Sortino and drawdown are better at 0.25% in
  both periods. Stability (R2) is better from 2023 and worse in 2017 to 2022
  (0.899 against 0.918).
- **Why a restart.** For the same reason as on 1 December: changing a
  parameter during a run would break the rule against intervention. The 30
  sessions start again, and the first run's result is not carried into the
  scored one in either direction. The equity curve's baseline is the close of
  11 December, with the positions held then; the first run of the new period
  sells about half the sleeve into the reserve by itself, and no order is
  placed by hand.
- **Where the first run is.** Its equity curve, trade log, metrics and last
  status report are in
  [`live/first_run_2026-12-01_to_2026-12-11/`](../live/first_run_2026-12-01_to_2026-12-11/),
  copied before the restart and not touched since. Its decision journals stay
  in `live/runs/`.
- **Fingerprints.** `f53e8404a927` on 30 November, `71b014db16d8` from 1 to 11
  December, `cb0ab0eaf890` from 14 December. Version 1.1.0.
- **A reader is entitled to discount a run that was restarted twice.** Both
  restarts moved in the same direction, toward less risk, and both are on the
  record with the results that preceded them.
