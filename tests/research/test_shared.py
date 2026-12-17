"""What the two studies share: their pinned settings, their keys and their bar download."""

from __future__ import annotations

import dataclasses
from datetime import date

import pytest

from research import shared


def test_both_studies_use_the_pinned_settings(compare, study, monkeypatch):
    assert compare.study_config is study.study_config is shared.study_config
    assert shared.study_config().fingerprint().startswith("71b014db16d8")
    changed = dataclasses.replace(shared.load_config(None), trend_window=150)
    monkeypatch.setattr(shared, "load_config", lambda _path: changed)
    with pytest.raises(SystemExit, match="no longer match"):
        shared.study_config()


def test_downloading_needs_keys(monkeypatch):
    for name in ("APCA_API_KEY_ID", "APCA_API_KEY", "APCA_API_SECRET_KEY", "APCA_API_SECRET"):
        monkeypatch.delenv(name, raising=False)
    with pytest.raises(SystemExit, match="APCA_API_KEY_ID"):
        shared.market_data_client()


def test_daily_bars_reads_every_page_and_survives_empty_ones():
    pages = [
        {"bars": {"AAA": [{"c": 1}, {"c": 2}], "BBB": None}, "next_page_token": "p2"},
        {"bars": None, "next_page_token": "p3"},
        {"bars": {"BBB": [{"c": 3}]}, "next_page_token": None},
    ]
    asked = []

    class Client:
        def _get(self, path, params):
            asked.append((path, dict(params)))
            return pages[len(asked) - 1]

    bars = list(shared.daily_bars(Client(), ["AAA", "BBB"], date(2024, 1, 2), date(2024, 1, 5)))
    assert bars == [("AAA", {"c": 1}), ("AAA", {"c": 2}), ("BBB", {"c": 3})]
    assert [params.get("page_token") for _, params in asked] == [None, "p2", "p3"]
    assert asked[0][1]["symbols"] == "AAA,BBB" and asked[0][1]["adjustment"] == "raw"
