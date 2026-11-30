from __future__ import annotations

import dataclasses

import pytest

from src.strategies.defensive_carry.config import (
    ConfigError,
    DefensiveCarryConfig,
    load_config,
    set_global_seeds,
)


def test_packaged_config_loads_and_is_unlevered(default_config):
    assert len(default_config.sleeve_symbols) == 11
    assert default_config.reserve_symbol == "BOXX"
    assert default_config.max_sleeve + default_config.cash_buffer <= 1.0
    assert default_config.all_symbols[-1] == "BOXX"
    assert default_config.start.isoformat() == default_config.start_date


def test_fingerprint_is_stable_and_sensitive(default_config):
    assert default_config.fingerprint() == load_config().fingerprint()
    changed = dataclasses.replace(default_config, target_vol=0.011)
    assert changed.fingerprint() != default_config.fingerprint()
    assert len(default_config.fingerprint()) == 64


def test_config_is_immutable(default_config):
    with pytest.raises(dataclasses.FrozenInstanceError):
        default_config.target_vol = 0.5  # type: ignore[misc]


@pytest.mark.parametrize(
    "changes",
    [
        {"sleeve_symbols": ()},
        {"sleeve_symbols": ("AAA", "AAA")},
        {"sleeve_symbols": ("aaa",)},
        {"sleeve_symbols": ("AAA; DROP",)},
        {"reserve_symbol": "AAA"},
        {"trend_window": 1},
        {"trend_window": 50.5},
        {"vol_window_short": 40},
        {"history_sessions": 50},
        {"target_vol": 0.0},
        {"target_vol": float("nan")},
        {"target_vol": "0.01"},
        {"max_sleeve": 1.5},
        {"max_sleeve": 0.999, "cash_buffer": 0.01},
        {"dd_soft": 0.02, "dd_hard": 0.01},
        {"dd_soft_multiplier": -0.1},
        {"max_weight_in_sleeve": 0.0},
        {"min_order_notional": 0.5},
        {"skip_ex_dividend": "yes"},
        {"use_trend_filter": 1},
        {"data_feed": "otc"},
        {"seed": -1},
        {"start_date": "30/11/2026"},
        {"price_tolerance": 0.0},
    ],
)
def test_invalid_values_are_rejected(config, changes):
    with pytest.raises(ConfigError):
        dataclasses.replace(config, **changes)


def test_unknown_keys_and_bad_files_are_rejected(tmp_path):
    path = tmp_path / "c.yaml"
    path.write_text("sleeve_symbols: [AAA]\nleverage: 3\n")
    with pytest.raises(ConfigError, match="unknown configuration keys"):
        load_config(path)
    path.write_text("- just\n- a list\n")
    with pytest.raises(ConfigError, match="mapping"):
        load_config(path)
    path.write_text("sleeve_symbols: AAA\n")
    with pytest.raises(ConfigError, match="list of tickers"):
        load_config(path)
    path.write_text("sleeve_symbols: [AAA\n")
    with pytest.raises(ConfigError, match="not valid YAML"):
        load_config(path)
    with pytest.raises(ConfigError, match="cannot read"):
        load_config(tmp_path / "missing.yaml")


def test_yaml_date_is_accepted(tmp_path):
    path = tmp_path / "c.yaml"
    path.write_text("sleeve_symbols: [AAA]\nstart_date: 2026-11-30\n")
    assert load_config(path).start_date == "2026-11-30"


def test_set_global_seeds_makes_library_rngs_repeatable():
    import random

    import numpy as np

    set_global_seeds(123)
    first = (random.random(), float(np.random.rand()))
    set_global_seeds(123)
    assert (random.random(), float(np.random.rand())) == first


def test_direct_construction_validates():
    with pytest.raises(ConfigError):
        DefensiveCarryConfig(sleeve_symbols=("AAA",), max_sleeve=2.0)


def test_code_defaults_and_the_packaged_file_cannot_drift_apart(default_config):
    """Two sources of the same settings drift unless something pins them together."""
    from_code = DefensiveCarryConfig(sleeve_symbols=default_config.sleeve_symbols)   # the universe has no default
    assert default_config == from_code
    assert default_config.fingerprint() == from_code.fingerprint()
