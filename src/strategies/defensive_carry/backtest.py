"""Day-by-day replay of the strategy on historical prices.

The backtest calls the same ``DefensiveCarryStrategy.decide`` the live runner
calls, with the same information the live runner would have had:

* the decision for session ``D`` sees closes up to ``D-1`` only;
* the resulting weights are assumed to be in place from the close of ``D`` and
  earn the close-to-close return of ``D+1``. The live run trades in the morning
  of ``D``, so this is one part-day slower than reality: the conservative side;
* a name is only traded when it is off target by more than the rebalance band,
  exactly as in live execution, and every trade pays ``cost_bps``;
* the drawdown governor reads the backtest's own equity curve.

Prices are split-adjusted but not dividend-adjusted, because that is what an
Alpaca paper account earns.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Dict, Iterable, List, Mapping, Optional

import pandas as pd

from .strategy import DefensiveCarryStrategy


@dataclass(frozen=True)
class BacktestResult:
    equity: pd.Series          # equity at each close, starting at 1.0
    weights: pd.DataFrame      # weights held over each close (after trading)
    turnover: pd.Series        # traded notional per session, fraction of equity
    sleeve_fraction: pd.Series  # equity sleeve held over each close

    @property
    def annual_turnover(self) -> float:
        years = max(len(self.turnover) / 252.0, 1e-9)
        return float(self.turnover.sum() / years)


def run_backtest(
    strategy: DefensiveCarryStrategy,
    closes: pd.DataFrame,
    ex_dates: Optional[Mapping[str, Iterable[date]]] = None,
    cost_bps: float = 2.0,
    start: Optional[date] = None,
) -> BacktestResult:
    """Replay ``strategy`` over ``closes`` (split-adjusted, wide, oldest first)."""
    params = strategy.params
    symbols = list(params.all_symbols)
    sleeve = list(params.sleeve_symbols)
    reserve = params.reserve_symbol
    missing = [symbol for symbol in symbols if symbol not in closes.columns]
    if missing:
        raise ValueError(f"prices are missing symbols: {missing}")
    if cost_bps < 0:
        raise ValueError("cost_bps must be non-negative")

    lookback = params.history_sessions
    first = params.min_history
    if start is not None:
        first = max(first, int(closes.index.searchsorted(pd.Timestamp(start))))
    if first >= len(closes) - 1:
        raise ValueError("not enough price history for a backtest")

    asset_returns = closes[symbols].pct_change()
    ex_lookup: Dict[str, set] = {s: set(d) for s, d in (ex_dates or {}).items()}

    held = pd.Series(0.0, index=symbols)   # weights held; the remainder is cash
    equity_value = 1.0
    equity_points: Dict[pd.Timestamp, float] = {closes.index[first - 1]: 1.0}
    weight_rows: List[pd.Series] = []
    turnover_points: Dict[pd.Timestamp, float] = {}
    sleeve_points: Dict[pd.Timestamp, float] = {}

    for i in range(first, len(closes) - 1):
        session = closes.index[i]
        next_session = closes.index[i + 1]

        # Positions set on the previous session earn this session's return.
        day_returns = asset_returns.iloc[i].reindex(symbols).fillna(0.0)
        growth = 1.0 + float((held * day_returns).sum())
        equity_value *= growth
        held = held * (1.0 + day_returns) / growth
        equity_points[session] = equity_value

        # Decide with closes through the previous session, as the live run does.
        history = closes.iloc[max(0, i - lookback):i]
        equity_history = pd.Series(equity_points).iloc[:-1]
        decision = strategy.decide(
            history,
            equity=equity_history,
            ex_dates=ex_lookup,
            next_session=next_session.date(),
        )

        target = pd.Series(decision.weights).reindex(symbols).fillna(0.0)
        new_held = held.copy()
        for symbol in sleeve:
            gap = target[symbol] - held[symbol]
            exiting = target[symbol] == 0.0 and held[symbol] > 0.0
            if exiting or abs(gap) >= params.rebalance_band:
                new_held[symbol] = target[symbol]
        if reserve:
            # As in the live planner: the reserve is the residual, except on a
            # session where the decision steps aside from it altogether.
            if target[reserve] == 0.0:
                new_held[reserve] = 0.0
            else:
                new_held[reserve] = max(0.0, 1.0 - params.cash_buffer - float(new_held[sleeve].sum()))

        traded = float((new_held - held).abs().sum())
        equity_value *= 1.0 - traded * cost_bps / 1e4
        equity_points[session] = equity_value
        held = new_held

        turnover_points[session] = traded
        sleeve_points[session] = float(held[sleeve].sum())
        weight_rows.append(held.rename(session))

    return BacktestResult(
        equity=pd.Series(equity_points, name="equity"),
        weights=pd.DataFrame(weight_rows),
        turnover=pd.Series(turnover_points, name="turnover"),
        sleeve_fraction=pd.Series(sleeve_points, name="sleeve_fraction"),
    )
