"""The Defensive Carry strategy as a FinRL-X ``BaseStrategy``.

``generate_weights`` composes the four stages of the weight-centric pipeline

    w_t = R( T( A( S( X_<t ) ) ) )

and returns a ``StrategyResult`` whose weight table is the only thing the
backtest or the broker ever sees.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Any, Dict, Iterable, Mapping, Optional, Union

import pandas as pd

from ..base_strategy import BaseStrategy, StrategyConfig, StrategyResult
from .config import DefensiveCarryConfig
from .risk import drawdown_governor, ex_dividend_blocked, volatility_target_fraction
from .signals import history_complete, inverse_volatility_weights, portfolio_volatility, trend_eligible

DateLike = Union[str, date, pd.Timestamp]


@dataclass(frozen=True)
class Decision:
    """Everything one run of the pipeline decided, for the audit journal."""

    as_of: date                    # last completed session the decision is based on
    eligible: Dict[str, bool]      # T: trend filter outcome per sector
    blocked: tuple                 # R: symbols stepped aside for an ex-dividend date
    sleeve_weights: Dict[str, float]  # A: weights inside the sleeve (sum <= 1)
    estimated_vol: float           # annualised volatility of the sleeve
    vol_fraction: float            # R: sleeve size from the volatility target
    drawdown: float                # R: account drawdown from the rolling peak
    drawdown_level: str            # "normal", "soft" or "hard"
    sleeve_fraction: float         # final sleeve size as a fraction of equity
    weights: Dict[str, float]      # final target weights, reserve included

    def to_dict(self) -> Dict[str, Any]:
        return {
            "as_of": self.as_of.isoformat(),
            "eligible": dict(self.eligible),
            "blocked": list(self.blocked),
            "sleeve_weights": {k: round(v, 6) for k, v in self.sleeve_weights.items()},
            "estimated_vol": round(self.estimated_vol, 6),
            "vol_fraction": round(self.vol_fraction, 6),
            "drawdown": round(self.drawdown, 6),
            "drawdown_level": self.drawdown_level,
            "sleeve_fraction": round(self.sleeve_fraction, 6),
            "weights": {k: round(v, 6) for k, v in self.weights.items()},
        }


class DefensiveCarryStrategy(BaseStrategy):
    """Volatility-targeted, trend-filtered sector sleeve over a T-bill-like reserve."""

    def __init__(self, config: DefensiveCarryConfig) -> None:
        super().__init__(StrategyConfig(name=config.name))
        self.params = config

    # ------------------------------------------------------------------ #
    # Core decision
    # ------------------------------------------------------------------ #
    def decide(
        self,
        closes: pd.DataFrame,
        equity: Optional[pd.Series] = None,
        ex_dates: Optional[Mapping[str, Iterable[date]]] = None,
        next_session: Optional[date] = None,
    ) -> Decision:
        """Target weights from prices whose last row is the last completed session.

        Args:
            closes: split-adjusted daily closes, one column per symbol.
            equity: daily account equity, oldest first (may end with a live value).
            ex_dates: cash-dividend ex-dates per symbol.
            next_session: the session after the one being traded.
        """
        params = self.params
        sleeve = list(params.sleeve_symbols)
        missing = [symbol for symbol in sleeve if symbol not in closes.columns]
        if missing:
            raise ValueError(f"prices are missing sleeve symbols: {missing}")
        if len(closes) < params.min_history:
            raise ValueError(f"need {params.min_history} sessions of prices, got {len(closes)}")
        if not closes.index.is_monotonic_increasing:
            raise ValueError("prices must be sorted by date, oldest first")

        prices = closes[sleeve]
        returns = prices.pct_change()

        # S + T: the universe is fixed; a sector is selected only in an uptrend.
        if params.use_trend_filter:
            eligible = trend_eligible(prices, sleeve, params.trend_window)
        else:
            eligible = history_complete(prices, sleeve, params.vol_window_long + 1)

        # R (venue): do not hold through an ex-dividend date the venue will not pay.
        blocked = ex_dividend_blocked(ex_dates, next_session) if params.skip_ex_dividend else set()

        # A: inverse-volatility weights inside the sleeve. A blocked name's share
        # is parked in the reserve for the night rather than spread over the
        # others, so stepping aside never makes the rest of the sleeve trade.
        sleeve_weights = inverse_volatility_weights(
            returns, eligible, params.vol_window_long, params.max_weight_in_sleeve
        )
        sleeve_weights.loc[sleeve_weights.index.isin(blocked)] = 0.0

        # R: size the sleeve to the volatility target, then apply the drawdown governor.
        estimated_vol = portfolio_volatility(
            returns, sleeve_weights, params.vol_window_short, params.vol_window_long
        )
        allocated = float(sleeve_weights.sum())
        vol_fraction = volatility_target_fraction(estimated_vol, params.target_vol, params.max_sleeve)
        governor = drawdown_governor(
            equity, params.dd_window, params.dd_soft, params.dd_hard, params.dd_soft_multiplier
        )
        sleeve_fraction = vol_fraction * allocated * governor.multiplier

        weights = {symbol: float(sleeve_weights[symbol] * vol_fraction * governor.multiplier) for symbol in sleeve}
        if params.reserve_symbol:
            reserve_blocked = params.reserve_symbol in blocked
            weights[params.reserve_symbol] = (
                0.0 if reserve_blocked else max(0.0, 1.0 - params.cash_buffer - sleeve_fraction)
            )
        self._check_weights(weights)

        return Decision(
            as_of=closes.index[-1].date(),
            eligible={symbol: bool(eligible[symbol]) for symbol in sleeve},
            blocked=tuple(sorted(blocked & set(params.all_symbols))),
            sleeve_weights={symbol: float(sleeve_weights[symbol]) for symbol in sleeve},
            estimated_vol=estimated_vol,
            vol_fraction=vol_fraction,
            drawdown=governor.drawdown,
            drawdown_level=governor.level,
            sleeve_fraction=sleeve_fraction,
            weights=weights,
        )

    def _check_weights(self, weights: Mapping[str, float]) -> None:
        """Invariants that must hold for any input: long-only, unlevered, allow-listed."""
        allowed = set(self.params.all_symbols)
        for symbol, weight in weights.items():
            if symbol not in allowed:
                raise AssertionError(f"weight produced for a symbol outside the universe: {symbol}")
            if not (weight >= 0.0) or weight != weight:
                raise AssertionError(f"negative or non-finite weight for {symbol}: {weight}")
        sleeve_total = sum(weights[s] for s in self.params.sleeve_symbols)
        if sleeve_total > self.params.max_sleeve + 1e-9:
            raise AssertionError(f"sleeve {sleeve_total:.4f} exceeds the cap {self.params.max_sleeve}")
        if sum(weights.values()) > 1.0 + 1e-9:
            raise AssertionError("weights sum above 1: the strategy must never use leverage")

    # ------------------------------------------------------------------ #
    # FinRL-X BaseStrategy contract
    # ------------------------------------------------------------------ #
    def generate_weights(
        self,
        data: Dict[str, Any],
        target_date: Optional[DateLike] = None,
    ) -> StrategyResult:
        """Target weights for the session ``target_date``.

        ``data`` keys:
            ``prices``        (required) split-adjusted daily closes, wide.
            ``equity``        (optional) daily account equity series.
            ``ex_dividends``  (optional) mapping symbol -> iterable of ex-dates.
            ``next_session``  (optional) the session after ``target_date``.

        Only prices dated strictly before ``target_date`` are used, so passing
        a frame that already contains the target session cannot leak it. With
        ``target_date=None`` the whole frame is treated as history.
        """
        if "prices" not in data:
            raise KeyError("data['prices'] is required")
        closes: pd.DataFrame = data["prices"]
        equity: Optional[pd.Series] = data.get("equity")
        if target_date is not None:
            cutoff = pd.Timestamp(target_date).normalize()
            closes = closes.loc[closes.index < cutoff]
            if equity is not None and isinstance(equity.index, pd.DatetimeIndex):
                equity = equity.loc[equity.index <= cutoff]

        decision = self.decide(
            closes,
            equity=equity,
            ex_dates=data.get("ex_dividends"),
            next_session=data.get("next_session"),
        )
        symbols = list(decision.weights)
        table = pd.DataFrame(
            {
                "gvkey": symbols,  # FinRL-X executors key the weight table on this column
                "symbol": symbols,
                "weight": [decision.weights[symbol] for symbol in symbols],
            }
        )
        metadata = {
            "target_date": None if target_date is None else pd.Timestamp(target_date).date().isoformat(),
            "config_fingerprint": self.params.fingerprint(),
            "decision": decision,
        }
        return StrategyResult(strategy_name=self.params.name, weights=table, metadata=metadata)
