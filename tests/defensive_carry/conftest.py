"""Shared fixtures: a small configuration and synthetic, seeded price histories."""

from __future__ import annotations

import dataclasses

import numpy as np
import pandas as pd
import pytest

from src.strategies.defensive_carry.config import DefensiveCarryConfig, load_config

SLEEVE = ("AAA", "BBB", "CCC", "DDD")


@pytest.fixture
def config() -> DefensiveCarryConfig:
    """A four-sector configuration with short lookbacks so tests stay fast."""
    return DefensiveCarryConfig(
        sleeve_symbols=SLEEVE,
        reserve_symbol="RSV",
        trend_window=50,
        vol_window_short=10,
        vol_window_long=30,
        max_weight_in_sleeve=0.40,
        history_sessions=120,
        # Pinned so the scenarios below do not move when the packaged settings do.
        target_vol=0.01,
        rebalance_band=0.0025,
        start_date="2026-11-30",
    )


@pytest.fixture
def default_config() -> DefensiveCarryConfig:
    return load_config()


def make_prices(
    symbols=SLEEVE + ("RSV",),
    sessions: int = 300,
    seed: int = 7,
    drift: float = 0.0006,
    vol: float = 0.01,
    end: str = "2026-11-25",
) -> pd.DataFrame:
    """Geometric random-walk closes on business days; the last symbol is a smooth reserve."""
    rng = np.random.default_rng(seed)
    index = pd.bdate_range(end=end, periods=sessions)
    data = {}
    for position, symbol in enumerate(symbols):
        if symbol == "RSV":
            data[symbol] = 100.0 * np.cumprod(np.full(sessions, 1.0 + 0.04 / 252))
        else:
            steps = rng.normal(drift, vol * (1 + 0.3 * position), sessions)
            data[symbol] = 50.0 * (1 + position) * np.cumprod(1.0 + steps)
    frame = pd.DataFrame(data, index=index)
    frame.index.name = "date"
    return frame


@pytest.fixture
def prices() -> pd.DataFrame:
    return make_prices()


def replace(config: DefensiveCarryConfig, **changes) -> DefensiveCarryConfig:
    return dataclasses.replace(config, **changes)
