"""Performance figures computed from a daily equity curve.

The definitions are the plain textbook ones, written out so a reader can check
every number in the status report by hand:

* daily return        r_t = E_t / E_{t-1} - 1
* Sharpe ratio        mean(r - rf) / std(r) * sqrt(252), sample std (ddof=1)
* Sortino ratio       mean(r - rf) / sqrt(mean(min(r - rf, 0)^2)) * sqrt(252)
* maximum drawdown    largest fall of E from its running peak
* stability           R^2 of a straight line fitted to log(E) against time
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Dict, Optional

import numpy as np
import pandas as pd

TRADING_DAYS_PER_YEAR = 252


@dataclass(frozen=True)
class PerformanceSummary:
    sessions: int                    # number of daily returns
    start_equity: float
    end_equity: float
    total_return: float
    annualised_volatility: Optional[float]
    sharpe: Optional[float]
    sortino: Optional[float]
    max_drawdown: float              # positive fraction
    current_drawdown: float          # positive fraction
    positive_days: Optional[float]   # share of sessions with a gain
    worst_day: Optional[float]
    best_day: Optional[float]
    stability_r2: Optional[float]

    def to_dict(self) -> Dict[str, Optional[float]]:
        return asdict(self)


def daily_returns(equity: pd.Series) -> pd.Series:
    """Simple daily returns of an equity curve."""
    values = pd.Series(equity, dtype="float64")
    if (values <= 0).any():
        raise ValueError("equity must be strictly positive")
    return values.pct_change().dropna()


def sharpe_ratio(returns: pd.Series, risk_free_rate: float = 0.0) -> Optional[float]:
    """Annualised Sharpe ratio. None when it is undefined (under 2 returns or zero variance)."""
    if len(returns) < 2:
        return None
    excess = returns - risk_free_rate / TRADING_DAYS_PER_YEAR
    deviation = float(excess.std(ddof=1))
    if not deviation > 1e-12:
        return None
    return float(excess.mean() / deviation * np.sqrt(TRADING_DAYS_PER_YEAR))


def sortino_ratio(returns: pd.Series, risk_free_rate: float = 0.0) -> Optional[float]:
    """Annualised Sortino ratio. None when there is no downside to divide by."""
    if len(returns) < 2:
        return None
    excess = returns - risk_free_rate / TRADING_DAYS_PER_YEAR
    downside = float(np.sqrt(np.mean(np.minimum(excess.to_numpy(), 0.0) ** 2)))
    if not downside > 1e-12:
        return None
    return float(excess.mean() / downside * np.sqrt(TRADING_DAYS_PER_YEAR))


def drawdown_series(equity: pd.Series) -> pd.Series:
    """Fall from the running peak at each point, as a positive fraction."""
    values = pd.Series(equity, dtype="float64")
    return 1.0 - values / values.cummax()


def max_drawdown(equity: pd.Series) -> float:
    if len(equity) == 0:
        return 0.0
    return float(drawdown_series(equity).max())


def stability_r2(equity: pd.Series) -> Optional[float]:
    """R^2 of a linear fit to log equity: 1.0 is a perfectly steady climb."""
    values = pd.Series(equity, dtype="float64").to_numpy()
    if len(values) < 3:
        return None
    log_equity = np.log(values)
    if np.ptp(log_equity) < 1e-15:
        return None
    time_axis = np.arange(len(values), dtype="float64")
    correlation = np.corrcoef(time_axis, log_equity)[0, 1]
    return float(correlation**2)


def summarise(equity: pd.Series, risk_free_rate: float = 0.0) -> PerformanceSummary:
    """All headline figures for an equity curve whose first point is the starting value."""
    values = pd.Series(equity, dtype="float64").dropna()
    if values.empty:
        raise ValueError("equity curve is empty")
    returns = daily_returns(values)
    has_returns = len(returns) > 0
    drawdowns = drawdown_series(values)
    return PerformanceSummary(
        sessions=int(len(returns)),
        start_equity=float(values.iloc[0]),
        end_equity=float(values.iloc[-1]),
        total_return=float(values.iloc[-1] / values.iloc[0] - 1.0),
        annualised_volatility=(
            float(returns.std(ddof=1) * np.sqrt(TRADING_DAYS_PER_YEAR)) if len(returns) >= 2 else None
        ),
        sharpe=sharpe_ratio(returns, risk_free_rate),
        sortino=sortino_ratio(returns, risk_free_rate),
        max_drawdown=float(drawdowns.max()),
        current_drawdown=float(drawdowns.iloc[-1]),
        positive_days=float((returns > 0).mean()) if has_returns else None,
        worst_day=float(returns.min()) if has_returns else None,
        best_day=float(returns.max()) if has_returns else None,
        stability_r2=stability_r2(values),
    )
