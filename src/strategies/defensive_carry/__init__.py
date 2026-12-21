"""Defensive Carry: a volatility-targeted sector sleeve over a T-bill-like reserve.

The strategy follows the FinRL-X weight-centric contract
``w_t = R(T(A(S(X))))``: selection, allocation, timing and a risk overlay are
separate pure functions, and the only thing handed to execution is a vector
of target weights.

Modules
-------
config               typed, validated configuration loaded from ``config.yaml``
market_data          Alpaca daily bars with authoritative split adjustment
published_dividends  issuer-published ex-dividend dates merged with broker feed
signals              S, A and T: trend eligibility, inverse-volatility weights
risk                 R: volatility target, drawdown governor, ex-dividend step-aside
strategy             ``DefensiveCarryStrategy`` (a ``BaseStrategy``)
backtest             the same strategy object replayed day by day
metrics              Sharpe, Sortino, drawdown and stability figures
execution            target weights -> orders, with hard paper-only safety checks
journal              trade log, equity curve and daily status written from broker records
live                 command line entry point used by the scheduled jobs
research             reproduces the published backtest tables and charts
"""

from .config import DefensiveCarryConfig, load_config
from .strategy import DefensiveCarryStrategy

__all__ = ["DefensiveCarryConfig", "DefensiveCarryStrategy", "load_config"]
__version__ = "1.1.0"
