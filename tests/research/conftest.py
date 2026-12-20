"""Load the research scripts, which are run as files and are not an importable package."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

RESEARCH = Path(__file__).resolve().parents[2] / "research"


def load_script(relative: str):
    path = RESEARCH / relative
    spec = importlib.util.spec_from_file_location(f"research_{path.stem}", path)
    module = importlib.util.module_from_spec(spec)
    saved_path, saved_flag = list(sys.path), sys.dont_write_bytecode
    try:
        spec.loader.exec_module(module)
    finally:
        sys.path[:], sys.dont_write_bytecode = saved_path, saved_flag
    return module


@pytest.fixture(scope="session")
def compare():
    return load_script("comparison/compare.py")


@pytest.fixture(scope="session")
def study():
    return load_script("trade_data/study.py")


@pytest.fixture(scope="session")
def ml_drl():
    return load_script("ml_drl_benchmark/benchmark.py")
