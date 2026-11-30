"""Daily prices from Alpaca Market Data, with authoritative split adjustment.

Two properties of the Alpaca data API shape this module (both measured against
the live API, neither is in the vendor documentation):

1. ``adjustment=all`` applies dividends but does not apply stock splits, so a
   2-for-1 split shows up as a one-day -50% return. Five of the eleven sector
   ETFs split 2-for-1 on 2025-12-05, inside the lookback this strategy needs.
2. An empty range comes back as ``"bars": null`` rather than an empty list.

So this module always requests raw bars, reads splits from the corporate
actions endpoint (which is correct), back-adjusts the prices itself, and then
refuses to return a series that still contains an implausible one-day move.
A split ratio is never inferred from the price: a 2-for-1 split and a real
-50% day look identical in prices alone.

Dividends are deliberately not adjusted for. Alpaca paper accounts are not
paid dividends, so the price-only series is exactly what the account earns.
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any, Callable, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

import pandas as pd
import requests

logger = logging.getLogger(__name__)

DATA_BASE_URL = "https://data.alpaca.markets"
_RETRY_STATUS = frozenset({429, 500, 502, 503, 504})


class DataError(RuntimeError):
    """Market data is missing, stale or fails a sanity check. Never trade on it."""


@dataclass(frozen=True)
class Split:
    """A stock split: ``old_rate`` old shares become ``new_rate`` new shares."""

    symbol: str
    ex_date: date
    old_rate: float
    new_rate: float

    @property
    def price_factor(self) -> float:
        """Multiplier that puts a pre-split price on the post-split scale."""
        return self.old_rate / self.new_rate


class AlpacaDataClient:
    """Minimal, retrying client for the Alpaca Market Data REST API."""

    def __init__(
        self,
        api_key: str,
        api_secret: str,
        feed: str = "sip",
        session: Optional[requests.Session] = None,
        max_attempts: int = 5,
        backoff_seconds: float = 2.0,
        timeout_seconds: float = 30.0,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        if not api_key or not api_secret:
            raise ValueError("Alpaca API credentials are required")
        if max_attempts < 1:
            raise ValueError("max_attempts must be at least 1")
        self._headers = {
            "APCA-API-KEY-ID": api_key,
            "APCA-API-SECRET-KEY": api_secret,
            "Accept": "application/json",
        }
        self._feed = feed
        self._session = session or requests.Session()
        self._max_attempts = max_attempts
        self._backoff = backoff_seconds
        self._timeout = timeout_seconds
        self._sleep = sleep

    # ------------------------------------------------------------------ #
    # HTTP
    # ------------------------------------------------------------------ #
    def _get(self, path: str, params: Mapping[str, Any]) -> Dict[str, Any]:
        url = f"{DATA_BASE_URL}{path}"
        last_error = "no attempt made"
        for attempt in range(1, self._max_attempts + 1):
            try:
                response = self._session.get(
                    url, headers=self._headers, params=dict(params), timeout=self._timeout
                )
            except requests.RequestException as exc:
                last_error = f"{type(exc).__name__}: {exc}"
            else:
                if response.status_code == 200:
                    try:
                        payload = response.json()
                    except ValueError as exc:
                        raise DataError(f"{path} returned a non-JSON body") from exc
                    if not isinstance(payload, dict):
                        raise DataError(f"{path} returned an unexpected payload type")
                    return payload
                last_error = f"HTTP {response.status_code}"
                if response.status_code not in _RETRY_STATUS:
                    # Never echo the response headers or request: they carry credentials.
                    raise DataError(f"{path} failed with {last_error}: {response.text[:200]}")
            if attempt < self._max_attempts:
                delay = self._backoff * (2 ** (attempt - 1))
                logger.warning("%s attempt %d failed (%s); retrying in %.0fs", path, attempt, last_error, delay)
                self._sleep(delay)
        raise DataError(f"{path} failed after {self._max_attempts} attempts: {last_error}")

    # ------------------------------------------------------------------ #
    # Bars
    # ------------------------------------------------------------------ #
    def fetch_raw_closes(
        self, symbols: Sequence[str], start: date, end: date, feed: Optional[str] = None
    ) -> pd.DataFrame:
        """Unadjusted daily closes, one column per symbol, indexed by session date.

        A free account may not query the consolidated (``sip``) feed for the
        current day: a request whose ``end`` is today is refused with HTTP 403.
        Pass ``feed="iex"`` when today's bar is wanted.
        """
        if not symbols:
            raise ValueError("at least one symbol is required")
        if start > end:
            raise ValueError("start must not be after end")
        rows: Dict[str, Dict[pd.Timestamp, float]] = {symbol: {} for symbol in symbols}
        params: Dict[str, Any] = {
            "symbols": ",".join(symbols),
            "timeframe": "1Day",
            "start": start.isoformat(),
            "end": end.isoformat(),
            "adjustment": "raw",
            "feed": feed or self._feed,
            "limit": 10000,
        }
        while True:
            payload = self._get("/v2/stocks/bars", params)
            for symbol, bars in (payload.get("bars") or {}).items():
                if symbol not in rows:
                    continue
                for bar in bars or []:
                    close = float(bar["c"])
                    if not close > 0:
                        raise DataError(f"{symbol} has a non-positive close on {bar['t']}")
                    rows[symbol][pd.Timestamp(str(bar["t"])[:10])] = close
            token = payload.get("next_page_token")
            if not token:
                break
            params["page_token"] = token

        frame = pd.DataFrame({symbol: pd.Series(values, dtype="float64") for symbol, values in rows.items()})
        frame = frame.sort_index()
        frame.index.name = "date"
        return frame[list(symbols)]

    # ------------------------------------------------------------------ #
    # Corporate actions
    # ------------------------------------------------------------------ #
    def _corporate_actions(self, symbols: Sequence[str], types: str, start: date, end: date) -> Dict[str, List[dict]]:
        """Corporate actions whose ex-date lies in ``[start, end]``.

        The endpoint filters on its own processing date, not the ex-date (a
        dividend that went ex three weeks ago is returned for a window starting
        today if it is paid today), so the request window is padded on both
        sides and the result is filtered on ``ex_date`` here.
        """
        collected: Dict[str, List[dict]] = {}
        params: Dict[str, Any] = {
            "symbols": ",".join(symbols),
            "types": types,
            "start": (start - timedelta(days=45)).isoformat(),
            "end": (end + timedelta(days=45)).isoformat(),
            "limit": 1000,
        }
        while True:
            payload = self._get("/v1/corporate-actions", params)
            for kind, items in (payload.get("corporate_actions") or {}).items():
                for item in items or []:
                    if start <= date.fromisoformat(item["ex_date"]) <= end:
                        collected.setdefault(kind, []).append(item)
            token = payload.get("next_page_token")
            if not token:
                return collected
            params["page_token"] = token

    def fetch_splits(self, symbols: Sequence[str], start: date, end: date) -> List[Split]:
        """Forward and reverse splits with an ex-date in ``[start, end]``."""
        actions = self._corporate_actions(symbols, "forward_split,reverse_split", start, end)
        splits: List[Split] = []
        for kind in ("forward_splits", "reverse_splits"):
            for item in actions.get(kind, []):
                old_rate, new_rate = float(item["old_rate"]), float(item["new_rate"])
                if not (old_rate > 0 and new_rate > 0):
                    raise DataError(f"invalid split rates for {item.get('symbol')}: {old_rate}:{new_rate}")
                splits.append(
                    Split(str(item["symbol"]), date.fromisoformat(item["ex_date"]), old_rate, new_rate)
                )
        return sorted(splits, key=lambda s: (s.symbol, s.ex_date))

    def fetch_ex_dividend_dates(self, symbols: Sequence[str], start: date, end: date) -> Dict[str, List[date]]:
        """Cash-dividend ex-dates per symbol in ``[start, end]`` (may include future dates)."""
        actions = self._corporate_actions(symbols, "cash_dividend", start, end)
        result: Dict[str, List[date]] = {symbol: [] for symbol in symbols}
        for item in actions.get("cash_dividends", []):
            symbol = str(item["symbol"])
            if symbol in result:
                result[symbol].append(date.fromisoformat(item["ex_date"]))
        return {symbol: sorted(set(dates)) for symbol, dates in result.items()}


    def fetch_cash_dividends(self, symbols: Sequence[str], start: date, end: date) -> List[Tuple[str, date, float]]:
        """``(symbol, ex_date, cash per share)`` for each cash dividend in ``[start, end]``, oldest first."""
        actions = self._corporate_actions(symbols, "cash_dividend", start, end)
        wanted = set(symbols)
        rows = [
            (str(item["symbol"]), date.fromisoformat(item["ex_date"]), float(item["rate"]))
            for item in actions.get("cash_dividends", [])
            if str(item["symbol"]) in wanted
        ]
        return sorted(rows, key=lambda row: (row[1], row[0]))

# ---------------------------------------------------------------------- #
# Pure transformations
# ---------------------------------------------------------------------- #
def back_adjust_splits(closes: pd.DataFrame, splits: Iterable[Split]) -> pd.DataFrame:
    """Put every pre-split close on the current share basis.

    Prices dated strictly before a split's ex-date are multiplied by
    ``old_rate / new_rate``. The input frame is not modified.
    """
    adjusted = closes.copy()
    for split in splits:
        if split.symbol not in adjusted.columns:
            continue
        before = adjusted.index < pd.Timestamp(split.ex_date)
        adjusted.loc[before, split.symbol] = adjusted.loc[before, split.symbol] * split.price_factor
    return adjusted


def assert_no_price_cliffs(closes: pd.DataFrame, symbols: Sequence[str], max_abs_return: float = 0.30) -> None:
    """Raise ``DataError`` if any listed symbol has a one-day move beyond the limit.

    The largest real one-day move of a sector ETF in the data is XLE's -20.2%
    on 2020-03-09; the smallest common split (3-for-2) is a -33% step. A move
    beyond the limit therefore means an unhandled corporate action or a bad
    print, and trading on it would be worse than not trading.
    """
    for symbol in symbols:
        returns = closes[symbol].dropna().pct_change().dropna()
        if returns.empty:
            continue
        worst = returns.abs().idxmax()
        if abs(returns.loc[worst]) > max_abs_return:
            raise DataError(
                f"{symbol} moved {returns.loc[worst]:+.1%} on {worst.date()}: "
                "unadjusted corporate action or bad print"
            )


def assert_fresh_and_complete(
    closes: pd.DataFrame,
    symbols: Sequence[str],
    expected_last_session: date,
    min_sessions: int,
) -> None:
    """Raise ``DataError`` unless every symbol has a full, current history."""
    if closes.empty:
        raise DataError("no price data returned")
    last = closes.index[-1].date()
    if last != expected_last_session:
        raise DataError(f"prices end on {last}, expected the last completed session {expected_last_session}")
    tail = closes[list(symbols)].iloc[-min_sessions:]
    if len(tail) < min_sessions:
        raise DataError(f"only {len(tail)} sessions of history, need {min_sessions}")
    missing = tail.isna().sum()
    missing = missing[missing > 0]
    if not missing.empty:
        raise DataError(f"missing closes in the lookback: {missing.to_dict()}")


def load_adjusted_closes(
    client: AlpacaDataClient,
    symbols: Sequence[str],
    end: date,
    sessions: int,
    cliff_checked: Sequence[str],
) -> pd.DataFrame:
    """Fetch, split-adjust and sanity-check roughly ``sessions`` daily closes ending at ``end``."""
    start = end - timedelta(days=int(sessions * 1.6) + 30)
    raw = client.fetch_raw_closes(symbols, start, end)
    splits = client.fetch_splits(symbols, start, end)
    adjusted = back_adjust_splits(raw, splits)
    assert_no_price_cliffs(adjusted, cliff_checked)
    return adjusted
