"""Selection, timing and allocation: the S, T and A stages of the pipeline.

Every function is pure: it reads a price or return frame whose last row is the
last *completed* session and returns a value. Nothing here knows about dates,
brokers or state, which is what makes the backtest and the live run identical.
"""

from __future__ import annotations

from typing import Sequence

import numpy as np
import pandas as pd

TRADING_DAYS_PER_YEAR = 252


def trend_eligible(closes: pd.DataFrame, symbols: Sequence[str], window: int) -> pd.Series:
    """True for each symbol whose last close is above its ``window``-day average.

    A symbol with fewer than ``window`` observations, or any gap inside the
    window, is not eligible: missing data never produces a position.
    """
    if window < 2:
        raise ValueError("window must be at least 2")
    eligible = {}
    for symbol in symbols:
        tail = closes[symbol].iloc[-window:]
        complete = len(tail) == window and bool(tail.notna().all())
        eligible[symbol] = bool(complete and tail.iloc[-1] > tail.mean())
    return pd.Series(eligible, dtype=bool)


def history_complete(closes: pd.DataFrame, symbols: Sequence[str], window: int) -> pd.Series:
    """True for each symbol with ``window`` consecutive closes: the no-filter baseline."""
    complete = {}
    for symbol in symbols:
        tail = closes[symbol].iloc[-window:]
        complete[symbol] = bool(len(tail) == window and tail.notna().all())
    return pd.Series(complete, dtype=bool)


def inverse_volatility_weights(
    returns: pd.DataFrame,
    eligible: pd.Series,
    window: int,
    max_weight: float,
) -> pd.Series:
    """Weights proportional to 1/volatility over the eligible symbols, capped per name.

    The weights sum to at most 1. When the cap binds on every name (fewer than
    ``1/max_weight`` eligible symbols) the shortfall is left unallocated, so a
    narrow market automatically means a smaller equity sleeve rather than a
    concentrated one.
    """
    if not 0 < max_weight <= 1:
        raise ValueError("max_weight must be in (0, 1]")
    weights = pd.Series(0.0, index=eligible.index)
    names = [symbol for symbol in eligible.index if eligible[symbol]]
    if not names:
        return weights

    tail = returns[names].iloc[-window:]
    if len(tail) < window or tail.isna().any().any():
        raise ValueError("returns window is incomplete for an eligible symbol")
    volatility = tail.std(ddof=1)
    if (volatility <= 0).any() or not np.isfinite(volatility).all():
        raise ValueError("non-positive or non-finite volatility in the returns window")

    raw = 1.0 / volatility
    allocation = _cap_and_redistribute(raw / raw.sum(), max_weight)
    weights.loc[names] = allocation
    return weights


def _cap_and_redistribute(weights: pd.Series, cap: float) -> pd.Series:
    """Clip weights at ``cap`` and hand the excess to the uncapped names, pro rata."""
    result = weights.astype(float).copy()
    capped = pd.Series(False, index=result.index)
    for _ in range(len(result)):
        over = (result > cap + 1e-12) & ~capped
        if not over.any():
            break
        excess = float((result[over] - cap).sum())
        result[over] = cap
        capped |= over
        free = ~capped
        if not free.any() or result[free].sum() <= 0:
            break
        result[free] += excess * result[free] / result[free].sum()
    return result.clip(upper=cap)


def portfolio_volatility(
    returns: pd.DataFrame,
    weights: pd.Series,
    short_window: int,
    long_window: int,
) -> float:
    """Annualised volatility of the weighted portfolio: the larger of two windows.

    Taking the maximum of a short and a long window makes the estimate rise
    quickly when markets turn rough and fall slowly afterwards, which is the
    conservative direction for a volatility target.
    """
    held = weights[weights > 0]
    if held.empty:
        return 0.0
    tail = returns[list(held.index)].iloc[-long_window:]
    if len(tail) < long_window or tail.isna().any().any():
        raise ValueError("returns window is incomplete for a held symbol")
    portfolio = tail.to_numpy() @ (held / held.sum()).to_numpy()
    long_vol = float(np.std(portfolio, ddof=1))
    short_vol = float(np.std(portfolio[-short_window:], ddof=1))
    return max(short_vol, long_vol) * float(np.sqrt(TRADING_DAYS_PER_YEAR))
