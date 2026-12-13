"""Typed, validated configuration for the Defensive Carry strategy."""

from __future__ import annotations

import hashlib
import json
import os
import random
from dataclasses import asdict, dataclass, fields
from datetime import date
from pathlib import Path
from typing import Any, Dict, Optional, Tuple, Union

import numpy as np
import yaml

DEFAULT_CONFIG_PATH = Path(__file__).with_name("config.yaml")

_SYMBOL_CHARS = frozenset("ABCDEFGHIJKLMNOPQRSTUVWXYZ.")


class ConfigError(ValueError):
    """Raised when a configuration value is missing, mistyped or out of range."""


@dataclass(frozen=True)
class DefensiveCarryConfig:
    """All parameters of the strategy. Immutable once loaded."""

    sleeve_symbols: Tuple[str, ...]
    reserve_symbol: Optional[str] = "BOXX"
    name: str = "defensive_carry"
    version: str = "1.1.0"
    seed: int = 20261130

    use_trend_filter: bool = True
    trend_window: int = 200
    vol_window_short: int = 20
    vol_window_long: int = 60
    max_weight_in_sleeve: float = 0.30

    target_vol: float = 0.0025
    max_sleeve: float = 0.15
    dd_window: int = 63
    dd_soft: float = 0.010
    dd_soft_multiplier: float = 0.5
    dd_hard: float = 0.015
    skip_ex_dividend: bool = True

    rebalance_band: float = 0.000625
    reserve_band: float = 0.001
    cash_buffer: float = 0.002
    min_order_notional: float = 25.0
    max_order_fraction: float = 1.0
    price_tolerance: float = 0.05

    start_date: str = "2026-12-14"
    history_sessions: int = 320
    data_feed: str = "sip"
    risk_free_rate: float = 0.0

    def __post_init__(self) -> None:
        self._validate()

    # ------------------------------------------------------------------ #
    # Validation
    # ------------------------------------------------------------------ #
    def _validate(self) -> None:
        symbols = self.sleeve_symbols
        if not isinstance(symbols, tuple) or not symbols:
            raise ConfigError("sleeve_symbols must be a non-empty tuple of tickers")
        for symbol in symbols + ((self.reserve_symbol,) if self.reserve_symbol else ()):
            if not isinstance(symbol, str) or not symbol or not set(symbol) <= _SYMBOL_CHARS:
                raise ConfigError(f"invalid ticker: {symbol!r}")
        if len(set(symbols)) != len(symbols):
            raise ConfigError("sleeve_symbols contains duplicates")
        if self.reserve_symbol in symbols:
            raise ConfigError("reserve_symbol must not also be a sleeve symbol")

        for field_name in ("trend_window", "vol_window_short", "vol_window_long", "dd_window"):
            value = getattr(self, field_name)
            if not isinstance(value, int) or isinstance(value, bool) or value < 2:
                raise ConfigError(f"{field_name} must be an integer >= 2, got {value!r}")
        if self.vol_window_short > self.vol_window_long:
            raise ConfigError("vol_window_short must not exceed vol_window_long")
        needed = max(self.trend_window, self.vol_window_long + 1)
        if not isinstance(self.history_sessions, int) or self.history_sessions < needed + 5:
            raise ConfigError(
                f"history_sessions must be at least {needed + 5} to cover the lookbacks"
            )

        self._require_range("max_weight_in_sleeve", 0.0, 1.0, low_open=True)
        self._require_range("target_vol", 0.0, 1.0, low_open=True)
        self._require_range("max_sleeve", 0.0, 1.0)
        self._require_range("dd_soft", 0.0, 1.0, low_open=True)
        self._require_range("dd_hard", 0.0, 1.0, low_open=True)
        self._require_range("dd_soft_multiplier", 0.0, 1.0)
        self._require_range("rebalance_band", 0.0, 0.5)
        self._require_range("reserve_band", 0.0, 0.5)
        self._require_range("cash_buffer", 0.0, 0.5)
        self._require_range("max_order_fraction", 0.0, 1.0, low_open=True)
        self._require_range("price_tolerance", 0.0, 1.0, low_open=True)
        self._require_range("risk_free_rate", -0.05, 0.25)
        if self.dd_soft >= self.dd_hard:
            raise ConfigError("dd_soft must be smaller than dd_hard")
        if self.max_sleeve + self.cash_buffer > 1.0:
            raise ConfigError("max_sleeve + cash_buffer must not exceed 1: no leverage")
        if not isinstance(self.min_order_notional, (int, float)) or self.min_order_notional < 1.0:
            raise ConfigError("min_order_notional must be at least 1 dollar")
        for flag in ("skip_ex_dividend", "use_trend_filter"):
            if not isinstance(getattr(self, flag), bool):
                raise ConfigError(f"{flag} must be true or false")
        if self.data_feed not in ("sip", "iex"):
            raise ConfigError("data_feed must be 'sip' or 'iex'")
        if not isinstance(self.seed, int) or isinstance(self.seed, bool) or self.seed < 0:
            raise ConfigError("seed must be a non-negative integer")
        try:
            date.fromisoformat(self.start_date)
        except (TypeError, ValueError) as exc:
            raise ConfigError(f"start_date must be YYYY-MM-DD, got {self.start_date!r}") from exc

    def _require_range(self, field_name: str, low: float, high: float, low_open: bool = False) -> None:
        value = getattr(self, field_name)
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ConfigError(f"{field_name} must be a number, got {value!r}")
        if not np.isfinite(value) or value > high or value < low or (low_open and value == low):
            bracket = "(" if low_open else "["
            raise ConfigError(f"{field_name} must be in {bracket}{low}, {high}], got {value!r}")

    # ------------------------------------------------------------------ #
    # Derived values
    # ------------------------------------------------------------------ #
    @property
    def all_symbols(self) -> Tuple[str, ...]:
        """Every ticker the strategy is allowed to hold."""
        return self.sleeve_symbols + ((self.reserve_symbol,) if self.reserve_symbol else ())

    @property
    def start(self) -> date:
        return date.fromisoformat(self.start_date)

    @property
    def min_history(self) -> int:
        """Sessions of prices needed before a weight can be produced."""
        return max(self.trend_window, self.vol_window_long + 1)

    def to_dict(self) -> Dict[str, Any]:
        payload = asdict(self)
        payload["sleeve_symbols"] = list(self.sleeve_symbols)
        return payload

    def fingerprint(self) -> str:
        """SHA-256 of the parameter values, stamped into every run journal."""
        canonical = json.dumps(self.to_dict(), sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def load_config(path: Union[str, Path, None] = None) -> DefensiveCarryConfig:
    """Load and validate a configuration file. Unknown keys are rejected."""
    config_path = Path(path) if path is not None else DEFAULT_CONFIG_PATH
    try:
        with config_path.open("r", encoding="utf-8") as handle:
            raw = yaml.safe_load(handle)
    except OSError as exc:
        raise ConfigError(f"cannot read configuration file {config_path}: {exc}") from exc
    except yaml.YAMLError as exc:
        raise ConfigError(f"{config_path} is not valid YAML: {exc}") from exc
    if not isinstance(raw, dict):
        raise ConfigError(f"{config_path} must contain a mapping of settings")

    known = {f.name for f in fields(DefensiveCarryConfig)}
    unknown = sorted(set(raw) - known)
    if unknown:
        raise ConfigError(f"unknown configuration keys: {unknown}")
    if "sleeve_symbols" not in raw or not isinstance(raw["sleeve_symbols"], list):
        raise ConfigError("sleeve_symbols must be a list of tickers")

    values = dict(raw)
    values["sleeve_symbols"] = tuple(raw["sleeve_symbols"])
    if "start_date" in values and isinstance(values["start_date"], date):
        values["start_date"] = values["start_date"].isoformat()
    try:
        return DefensiveCarryConfig(**values)
    except TypeError as exc:
        raise ConfigError(str(exc)) from exc


def set_global_seeds(seed: int) -> None:
    """Pin every random number generator the process could touch.

    The strategy itself draws no random numbers; this makes that property
    robust to any library that does. ``PYTHONHASHSEED`` only takes effect for
    processes started afterwards (the workflows also set it before Python
    starts); it is exported here so any child process inherits it.
    """
    os.environ["PYTHONHASHSEED"] = str(seed)
    random.seed(seed)
    np.random.seed(seed % (2**32))
