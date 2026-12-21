"""Shared helpers for the studies under research/: the pinned 0.5% configuration and the Alpaca bar download."""

from __future__ import annotations

import dataclasses
import os
from datetime import date
from typing import Any, Dict, Iterator, Sequence, Tuple

from src.strategies.defensive_carry.config import DefensiveCarryConfig, load_config
from src.strategies.defensive_carry.market_data import AlpacaDataClient

STUDY_FINGERPRINT = "71b014db16d8"


def study_config() -> DefensiveCarryConfig:
    """The settings the pinned comparison and trade-data studies were run on (live from 1 to 11 December 2026).

    The live configuration has changed since, and pinning these settings keeps the
    published results reproducible.
    """
    config = dataclasses.replace(
        load_config(None), target_vol=0.005, rebalance_band=0.00125, start_date="2026-12-01", version="1.0.0"
    )
    if not config.fingerprint().startswith(STUDY_FINGERPRINT):
        raise SystemExit(f"the studies' pinned settings no longer match fingerprint {STUDY_FINGERPRINT}")
    return config


def market_data_client() -> AlpacaDataClient:
    """A read-only market-data client; any free Alpaca paper key will do."""
    key = os.environ.get("APCA_API_KEY_ID") or os.environ.get("APCA_API_KEY")
    secret = os.environ.get("APCA_API_SECRET_KEY") or os.environ.get("APCA_API_SECRET")
    if not key or not secret:
        raise SystemExit("Set APCA_API_KEY_ID and APCA_API_SECRET_KEY to download market data.")
    return AlpacaDataClient(key, secret, feed="sip")


def daily_bars(
    client: AlpacaDataClient, symbols: Sequence[str], start: date, end: date
) -> Iterator[Tuple[str, Dict[str, Any]]]:
    """``(symbol, bar)`` for every unadjusted daily bar in ``[start, end]``, across all pages."""
    params: Dict[str, Any] = {
        "symbols": ",".join(symbols),
        "timeframe": "1Day",
        "start": start.isoformat(),
        "end": end.isoformat(),
        "adjustment": "raw",
        "feed": "sip",
        "limit": 10000,
    }
    while True:
        payload = client._get("/v2/stocks/bars", params)
        for symbol, bars in (payload.get("bars") or {}).items():
            for bar in bars or []:
                yield symbol, bar
        token = payload.get("next_page_token")
        if not token:
            return
        params["page_token"] = token
