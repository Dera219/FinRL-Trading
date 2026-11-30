from __future__ import annotations

from datetime import date

import numpy as np
import pandas as pd
import pytest
import requests

from src.strategies.defensive_carry.market_data import (
    AlpacaDataClient,
    DataError,
    Split,
    assert_fresh_and_complete,
    assert_no_price_cliffs,
    back_adjust_splits,
    load_adjusted_closes,
)


class FakeResponse:
    def __init__(self, status_code=200, payload=None, text=""):
        self.status_code = status_code
        self._payload = payload
        self.text = text

    def json(self):
        if self._payload is None:
            raise ValueError("no json")
        return self._payload


class FakeSession:
    """Replays queued responses and records every request."""

    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def get(self, url, headers=None, params=None, timeout=None):
        self.calls.append({"url": url, "params": dict(params or {}), "headers": dict(headers or {})})
        item = self.responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


def client_with(responses, **kwargs):
    session = FakeSession(responses)
    sleeps = []
    client = AlpacaDataClient("key", "secret", session=session, sleep=sleeps.append, **kwargs)
    return client, session, sleeps


def bar(day, close):
    return {"t": f"{day}T05:00:00Z", "c": close}


def test_fetch_raw_closes_follows_pagination_and_requests_raw_bars():
    page1 = {"bars": {"AAA": [bar("2026-11-23", 10.0)], "BBB": [bar("2026-11-23", 20.0)]}, "next_page_token": "tok"}
    page2 = {"bars": {"AAA": [bar("2026-11-24", 11.0)], "BBB": [bar("2026-11-24", 21.0)]}, "next_page_token": None}
    client, session, _ = client_with([FakeResponse(payload=page1), FakeResponse(payload=page2)])
    frame = client.fetch_raw_closes(["AAA", "BBB"], date(2026, 11, 23), date(2026, 11, 24))
    assert frame.to_dict("list") == {"AAA": [10.0, 11.0], "BBB": [20.0, 21.0]}
    assert list(frame.index) == [pd.Timestamp("2026-11-23"), pd.Timestamp("2026-11-24")]
    assert session.calls[0]["params"]["adjustment"] == "raw"
    assert session.calls[0]["params"]["feed"] == "sip"
    assert "page_token" not in session.calls[0]["params"]
    assert session.calls[1]["params"]["page_token"] == "tok"


def test_feed_can_be_overridden_per_request():
    client, session, _ = client_with([FakeResponse(payload={"bars": None})])
    client.fetch_raw_closes(["AAA"], date(2026, 11, 23), date(2026, 11, 24), feed="iex")
    assert session.calls[0]["params"]["feed"] == "iex"


def test_null_bars_give_an_empty_frame_not_a_crash():
    client, _, _ = client_with([FakeResponse(payload={"bars": None, "next_page_token": None})])
    frame = client.fetch_raw_closes(["AAA"], date(2026, 11, 23), date(2026, 11, 24))
    assert frame.empty and list(frame.columns) == ["AAA"]


def test_transient_failures_are_retried_with_backoff():
    good = FakeResponse(payload={"bars": {"AAA": [bar("2026-11-24", 5.0)]}})
    client, session, sleeps = client_with(
        [requests.ConnectionError("reset"), FakeResponse(status_code=503), FakeResponse(status_code=429), good]
    )
    frame = client.fetch_raw_closes(["AAA"], date(2026, 11, 24), date(2026, 11, 24))
    assert frame["AAA"].iloc[0] == 5.0
    assert len(session.calls) == 4 and sleeps == [2.0, 4.0, 8.0]


def test_persistent_failure_and_client_errors_raise_data_error():
    client, session, _ = client_with([FakeResponse(status_code=500)] * 3, max_attempts=3)
    with pytest.raises(DataError, match="after 3 attempts"):
        client.fetch_raw_closes(["AAA"], date(2026, 11, 24), date(2026, 11, 24))
    assert len(session.calls) == 3
    client, session, sleeps = client_with([FakeResponse(status_code=403, text="forbidden")])
    with pytest.raises(DataError, match="HTTP 403"):
        client.fetch_raw_closes(["AAA"], date(2026, 11, 24), date(2026, 11, 24))
    assert len(session.calls) == 1 and sleeps == []


def test_errors_never_contain_credentials():
    client, _, _ = client_with([FakeResponse(status_code=401, text="unauthorized")])
    with pytest.raises(DataError) as caught:
        client.fetch_raw_closes(["AAA"], date(2026, 11, 24), date(2026, 11, 24))
    assert "secret" not in str(caught.value) and "key" not in str(caught.value).lower().replace("api-key", "")


def test_malformed_payloads_and_arguments_are_rejected():
    client, _, _ = client_with([FakeResponse(payload=None)])
    with pytest.raises(DataError, match="non-JSON"):
        client.fetch_raw_closes(["AAA"], date(2026, 11, 24), date(2026, 11, 24))
    client, _, _ = client_with([FakeResponse(payload=[1, 2])])
    with pytest.raises(DataError, match="unexpected payload"):
        client.fetch_raw_closes(["AAA"], date(2026, 11, 24), date(2026, 11, 24))
    client, _, _ = client_with([FakeResponse(payload={"bars": {"AAA": [bar("2026-11-24", 0.0)]}})])
    with pytest.raises(DataError, match="non-positive"):
        client.fetch_raw_closes(["AAA"], date(2026, 11, 24), date(2026, 11, 24))
    with pytest.raises(ValueError):
        client.fetch_raw_closes([], date(2026, 11, 24), date(2026, 11, 24))
    with pytest.raises(ValueError):
        client.fetch_raw_closes(["AAA"], date(2026, 11, 25), date(2026, 11, 24))
    with pytest.raises(ValueError):
        AlpacaDataClient("", "secret")
    with pytest.raises(ValueError):
        AlpacaDataClient("key", "secret", max_attempts=0)


def test_corporate_actions_are_filtered_on_ex_date_not_the_api_window():
    payload = {
        "corporate_actions": {
            "forward_splits": [{"symbol": "AAA", "ex_date": "2025-12-05", "old_rate": 1, "new_rate": 2}],
            "reverse_splits": [{"symbol": "BBB", "ex_date": "2017-11-30", "old_rate": 2, "new_rate": 1}],
            "cash_dividends": [
                {"symbol": "AAA", "ex_date": "2026-11-06", "rate": 0.4},   # paid inside the window, ex before it
                {"symbol": "AAA", "ex_date": "2026-12-21", "rate": 0.4},
                {"symbol": "ZZZ", "ex_date": "2026-12-21", "rate": 0.1},
            ],
        },
        "next_page_token": None,
    }
    client, session, _ = client_with([FakeResponse(payload=payload), FakeResponse(payload=payload)])
    splits = client.fetch_splits(["AAA", "BBB"], date(2025, 1, 1), date(2026, 11, 27))
    assert splits == [Split("AAA", date(2025, 12, 5), 1.0, 2.0)]
    assert session.calls[0]["params"]["start"] < "2025-01-01"
    ex_dates = client.fetch_ex_dividend_dates(["AAA", "BBB"], date(2026, 11, 27), date(2026, 12, 31))
    assert ex_dates == {"AAA": [date(2026, 12, 21)], "BBB": []}


def test_invalid_split_rate_is_refused():
    payload = {"corporate_actions": {"forward_splits": [{"symbol": "AAA", "ex_date": "2026-01-05", "old_rate": 0, "new_rate": 2}]}}
    client, _, _ = client_with([FakeResponse(payload=payload)])
    with pytest.raises(DataError, match="invalid split"):
        client.fetch_splits(["AAA"], date(2026, 1, 1), date(2026, 2, 1))


def test_back_adjust_removes_forward_and_reverse_split_cliffs():
    index = pd.bdate_range("2025-12-01", periods=8)
    raw = pd.DataFrame({"FWD": [300.0, 302, 304, 306, 153.5, 154, 155, 156], "REV": [10.0, 10, 10, 10, 20, 20, 20, 20]}, index=index)
    splits = [Split("FWD", index[4].date(), 1, 2), Split("REV", index[4].date(), 2, 1), Split("OTHER", index[2].date(), 1, 3)]
    adjusted = back_adjust_splits(raw, splits)
    assert adjusted["FWD"].tolist() == [150.0, 151, 152, 153, 153.5, 154, 155, 156]
    assert adjusted["REV"].tolist() == [20.0] * 8
    assert raw["FWD"].iloc[0] == 300.0                      # input untouched
    assert_no_price_cliffs(adjusted, ["FWD", "REV"])
    with pytest.raises(DataError, match="FWD moved -49.8%"):
        assert_no_price_cliffs(raw, ["FWD"])


def test_a_real_twenty_percent_day_is_not_mistaken_for_a_split():
    index = pd.bdate_range("2020-03-02", periods=6)
    closes = pd.DataFrame({"XLE": [50.0, 49, 48, 47, 37.5, 38]}, index=index)   # -20.2%
    assert_no_price_cliffs(closes, ["XLE"])
    assert_no_price_cliffs(pd.DataFrame({"XLE": [np.nan]}, index=index[:1]), ["XLE"])


def test_freshness_and_completeness_checks():
    index = pd.bdate_range(end="2026-11-25", periods=30)
    closes = pd.DataFrame({"AAA": np.arange(1.0, 31.0), "BBB": np.arange(1.0, 31.0)}, index=index)
    assert_fresh_and_complete(closes, ["AAA", "BBB"], date(2026, 11, 25), 30)
    with pytest.raises(DataError, match="expected the last completed session"):
        assert_fresh_and_complete(closes, ["AAA"], date(2026, 11, 27), 30)
    with pytest.raises(DataError, match="need 40"):
        assert_fresh_and_complete(closes, ["AAA"], date(2026, 11, 25), 40)
    holed = closes.copy()
    holed.loc[index[20], "BBB"] = np.nan
    with pytest.raises(DataError, match="missing closes"):
        assert_fresh_and_complete(holed, ["AAA", "BBB"], date(2026, 11, 25), 30)
    with pytest.raises(DataError, match="no price data"):
        assert_fresh_and_complete(closes.iloc[:0], ["AAA"], date(2026, 11, 25), 30)


def test_load_adjusted_closes_applies_splits_end_to_end():
    bars = {"bars": {"AAA": [bar("2026-11-23", 100.0), bar("2026-11-24", 50.5), bar("2026-11-25", 51.0)]}}
    actions = {"corporate_actions": {"forward_splits": [{"symbol": "AAA", "ex_date": "2026-11-24", "old_rate": 1, "new_rate": 2}]}}
    client, _, _ = client_with([FakeResponse(payload=bars), FakeResponse(payload=actions)])
    frame = load_adjusted_closes(client, ["AAA"], date(2026, 11, 25), sessions=3, cliff_checked=["AAA"])
    assert frame["AAA"].tolist() == [50.0, 50.5, 51.0]


def test_cash_dividends_are_returned_oldest_first_for_the_requested_symbols_only():
    payload = {
        "corporate_actions": {
            "cash_dividends": [
                {"symbol": "AAA", "ex_date": "2026-06-01", "rate": "0.25"},
                {"symbol": "AAA", "ex_date": "2026-03-02", "rate": 0.2},
                {"symbol": "ZZZ", "ex_date": "2026-03-02", "rate": 0.9},
            ],
        },
        "next_page_token": None,
    }
    client, _, _ = client_with([FakeResponse(payload=payload)])
    rows = client.fetch_cash_dividends(["AAA"], date(2026, 1, 1), date(2026, 12, 31))
    assert rows == [("AAA", date(2026, 3, 2), 0.2), ("AAA", date(2026, 6, 1), 0.25)]
