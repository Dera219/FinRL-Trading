"""The risk overlay: the R stage of the pipeline.

Three independent controls, each of which can only shrink the equity sleeve:

* a volatility target that sizes the sleeve to a fixed account-level risk,
* a drawdown governor that halves and then closes the sleeve,
* an ex-dividend step-aside for a venue that does not pay dividends.

None of them keeps state. Each reads its inputs fresh on every run, so a
restart, a missed day or a re-run produces the same answer.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Iterable, Mapping, Optional, Set

import numpy as np
import pandas as pd


@dataclass(frozen=True)
class DrawdownState:
    """Result of the drawdown governor."""

    drawdown: float      # current fall from the rolling peak, as a positive fraction
    multiplier: float    # factor applied to the sleeve: 1.0, the soft multiplier, or 0.0
    level: str           # "normal", "soft" or "hard"


def volatility_target_fraction(estimated_vol: float, target_vol: float, max_fraction: float) -> float:
    """Fraction of equity to put in the sleeve so the account runs at ``target_vol``.

    The reserve is treated as riskless, so account volatility is the sleeve
    fraction times the sleeve's volatility. The result is capped at
    ``max_fraction`` and is zero when there is nothing to hold.
    """
    if target_vol <= 0 or max_fraction < 0:
        raise ValueError("target_vol must be positive and max_fraction non-negative")
    if not np.isfinite(estimated_vol) or estimated_vol < 0:
        raise ValueError(f"estimated volatility is invalid: {estimated_vol!r}")
    if estimated_vol == 0:
        return 0.0
    return float(min(max_fraction, target_vol / estimated_vol))


def drawdown_governor(
    equity: Optional[pd.Series],
    window: int,
    soft: float,
    hard: float,
    soft_multiplier: float,
) -> DrawdownState:
    """Scale the sleeve down as the account falls from its rolling peak.

    ``equity`` is the account's daily closing equity, oldest first, optionally
    ending with the current intraday value. The peak is taken over the last
    ``window`` observations so the governor re-arms on its own after a quiet
    period instead of staying shut forever. With no history there is no
    drawdown and the governor is open.
    """
    if equity is None or len(equity) == 0:
        return DrawdownState(0.0, 1.0, "normal")
    values = pd.Series(equity, dtype="float64").dropna()
    if values.empty:
        return DrawdownState(0.0, 1.0, "normal")
    if (values <= 0).any():
        raise ValueError("equity must be strictly positive")
    tail = values.iloc[-window:]
    drawdown = float(1.0 - tail.iloc[-1] / tail.max())
    if drawdown >= hard:
        return DrawdownState(drawdown, 0.0, "hard")
    if drawdown >= soft:
        return DrawdownState(drawdown, float(soft_multiplier), "soft")
    return DrawdownState(drawdown, 1.0, "normal")


def ex_dividend_blocked(
    ex_dates: Optional[Mapping[str, Iterable[date]]],
    next_session: Optional[date],
) -> Set[str]:
    """Symbols that go ex-dividend on the session after the trading session.

    A position held over tonight's close takes tomorrow's ex-dividend price
    drop. A live account is paid the dividend a few days later; an Alpaca
    paper account is not, so there the drop is a pure loss. Stepping aside for
    that one night removes a simulation artefact and nothing else.
    """
    if not ex_dates or next_session is None:
        return set()
    return {symbol for symbol, dates in ex_dates.items() if next_session in set(dates)}
