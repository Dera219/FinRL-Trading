from __future__ import annotations

import csv
import json
from datetime import date, datetime
from zoneinfo import ZoneInfo

import pandas as pd
import pytest

from src.strategies.defensive_carry.journal import (
    build_equity_curve,
    build_trade_log,
    carry_adjusted,
    foreign_orders,
    history_window_start,
    latest_run,
    parse_portfolio_history,
    plot_equity_curve,
    render_status,
    summarise_curve,
    write_equity_curve,
    write_json,
    write_trade_log,
)

NY = ZoneInfo("America/New_York")
SESSIONS = [date(2026, 11, 25), date(2026, 11, 27), date(2026, 11, 30), date(2026, 12, 1), date(2026, 12, 2)]


def stamp(day: date) -> int:
    """Alpaca's daily point: 8 pm New York on the session it describes."""
    return int(datetime(day.year, day.month, day.day, 20, tzinfo=NY).timestamp())


def history(values: dict) -> pd.Series:
    return parse_portfolio_history({"timestamp": [stamp(d) for d in values], "equity": list(values.values())})


def test_portfolio_history_timestamps_map_to_the_session_they_describe():
    winter, summer = date(2026, 11, 25), date(2026, 8, 6)
    assert datetime.fromtimestamp(stamp(winter), ZoneInfo("UTC")).date() == date(2026, 11, 26)   # next day in UTC
    parsed = history({summer: 99_986.71, winter: 99_848.56})
    assert list(parsed.index) == [pd.Timestamp(summer), pd.Timestamp(winter)]
    assert parsed.loc[pd.Timestamp(winter)] == 99_848.56


def test_portfolio_history_drops_empty_points_and_rejects_ragged_payloads():
    parsed = parse_portfolio_history({"timestamp": [stamp(SESSIONS[0]), stamp(SESSIONS[1])], "equity": [None, 100.0]})
    assert len(parsed) == 1
    assert parse_portfolio_history({}).empty
    with pytest.raises(ValueError):
        parse_portfolio_history({"timestamp": [1, 2], "equity": [1.0]})


def test_equity_curve_starts_at_the_baseline_and_computes_returns_and_drawdown():
    hist = history({SESSIONS[0]: 100_000.0, SESSIONS[1]: 100_000.0, SESSIONS[2]: 100_100.0, SESSIONS[3]: 100_000.0})
    curve = build_equity_curve(hist, SESSIONS[:4], start=date(2026, 11, 30))
    assert list(curve["date"]) == SESSIONS[1:4]                       # baseline is the session before start
    assert curve["equity"].tolist() == [100_000.0, 100_100.0, 100_000.0]
    assert pd.isna(curve["daily_return"].iloc[0])
    assert curve["daily_return"].iloc[1:].tolist() == pytest.approx([0.001, -100 / 100_100])
    assert curve["drawdown"].tolist() == pytest.approx([0.0, 0.0, 100 / 100_100])
    assert set(curve["source"]) == {"broker"}


def test_equity_curve_uses_a_provisional_value_only_when_the_broker_has_none():
    hist = history({SESSIONS[1]: 100_000.0, SESSIONS[2]: 100_050.0})
    curve = build_equity_curve(hist, SESSIONS[:4], date(2026, 11, 30), provisional={SESSIONS[3]: 100_075.0, SESSIONS[2]: 1.0})
    assert curve["equity"].tolist() == [100_000.0, 100_050.0, 100_075.0]
    assert curve["source"].tolist() == ["broker", "broker", "provisional"]


def test_equity_curve_ignores_non_sessions_and_needs_a_baseline():
    holiday = date(2026, 11, 26)
    hist = history({SESSIONS[1]: 100_000.0, holiday: 5.0, SESSIONS[2]: 100_010.0})
    curve = build_equity_curve(hist, SESSIONS[:3], date(2026, 11, 30))
    assert holiday not in set(curve["date"])
    with pytest.raises(ValueError, match="baseline"):
        build_equity_curve(history({SESSIONS[2]: 1.0}), SESSIONS[:3], date(2026, 11, 30))
    with pytest.raises(ValueError, match="session before the start"):
        build_equity_curve(hist, [date(2026, 11, 30)], date(2026, 11, 30))


ORDERS = [
    {"id": "o2", "client_order_id": "dc-20261130-BOXX-buy", "symbol": "BOXX", "side": "buy", "qty": "794.2",
     "filled_qty": "794.2", "filled_avg_price": "119.23", "status": "filled",
     "submitted_at": "2026-11-30T15:05:09Z", "filled_at": "2026-11-30T15:05:10Z"},
    {"id": "o1", "client_order_id": "dc-20261130-XLP-buy", "symbol": "XLP", "side": "buy", "qty": "8.2",
     "filled_qty": "0", "filled_avg_price": None, "status": "canceled",
     "submitted_at": "2026-11-30T15:05:08Z", "filled_at": None},
    {"id": "m1", "client_order_id": "0b1c-manual", "symbol": "TSLA", "side": "buy", "qty": "1",
     "filled_qty": "1", "filled_avg_price": "400", "status": "filled",
     "submitted_at": "2026-12-01T03:30:00Z", "filled_at": "2026-12-01T03:30:00Z"},
]


def test_trade_log_keeps_only_strategy_orders_in_time_order():
    rows = build_trade_log(ORDERS)
    assert [r["order_id"] for r in rows] == ["o1", "o2"]
    assert rows[1]["notional"] == pytest.approx(794.2 * 119.23, abs=0.01)
    assert rows[0]["notional"] is None and rows[0]["filled_avg_price"] is None
    assert rows[0]["session"] == "2026-11-30"
    assert foreign_orders(ORDERS) == ["m1"]


def test_trade_session_is_the_new_york_date():
    late = dict(ORDERS[0], submitted_at="2026-12-01T00:30:00Z")       # 7:30 pm on Nov 30 in New York
    assert build_trade_log([late])[0]["session"] == "2026-11-30"


def test_writers_round_trip(tmp_path):
    hist = history({SESSIONS[1]: 100_000.0, SESSIONS[2]: 100_100.0})
    curve = build_equity_curve(hist, SESSIONS[:3], date(2026, 11, 30))
    write_equity_curve(tmp_path / "live" / "equity_curve.csv", curve)
    lines = (tmp_path / "live" / "equity_curve.csv").read_text().splitlines()
    assert lines[0] == "date,equity,daily_return,drawdown,source"
    assert lines[1] == "2026-11-27,100000.00,,0.00000000,broker"
    assert lines[2] == "2026-11-30,100100.00,0.00100000,0.00000000,broker"

    write_trade_log(tmp_path / "live" / "trades.csv", build_trade_log(ORDERS))
    with (tmp_path / "live" / "trades.csv").open() as handle:
        rows = list(csv.DictReader(handle))
    assert [r["symbol"] for r in rows] == ["XLP", "BOXX"] and rows[0]["filled_avg_price"] == ""

    write_json(tmp_path / "live" / "runs" / "2026-11-30.json", {"session": "2026-11-30", "status": "traded"})
    write_json(tmp_path / "live" / "runs" / "2026-12-01.json", {"session": "2026-12-01", "status": "error"})
    assert latest_run(tmp_path / "live" / "runs")["session"] == "2026-12-01"
    assert latest_run(tmp_path / "nope") is None
    (tmp_path / "live" / "runs" / "2026-12-02.json").write_text("{broken")
    assert latest_run(tmp_path / "live" / "runs") is None
    assert not list((tmp_path / "live").rglob("*.tmp"))

    plot_equity_curve(tmp_path / "live" / "equity_curve.png", curve, "test")
    assert (tmp_path / "live" / "equity_curve.png").stat().st_size > 5_000


def test_status_report_contains_the_numbers_a_reader_needs(config):
    hist = history({SESSIONS[1]: 100_000.0, SESSIONS[2]: 100_100.0, SESSIONS[3]: 100_050.0, SESSIONS[4]: 100_200.0})
    curve = build_equity_curve(hist, SESSIONS, date(2026, 11, 30))
    summary = summarise_curve(curve, 0.0)
    positions = [{"symbol": "BOXX", "qty": "794.2", "market_value": "94700"}, {"symbol": "XLP", "qty": "8.2", "market_value": "760"}]
    last_run = {"session": "2026-12-02", "status": "traded", "message": "2 orders filled",
                "decision": {"sleeve_fraction": 0.05, "estimated_vol": 0.2, "drawdown_level": "normal"}}
    trades = [{"session": "2026-12-02", "symbol": "XLP", "side": "buy", "filled_qty": 8.2, "filled_avg_price": 92.7, "status": "filled"}]
    text = render_status(curve, summary, 0.4, positions, trades, last_run, ["something broke"], config)
    for expected in ["# Daily status: 2026-12-02", "Session 3 of 30", "$100,200.00", "+0.200%", "+0.150%",
                     "0.000% / 0.050%", "- something broke", "**traded**", "| BOXX | 794.2000 | $94,700.00 | 94.51% |",
                     "| XLP | buy | 8.2000 | $92.7000 | filled |", "fewer than five sessions"]:
        assert expected in text, expected
    quiet = render_status(curve, summary, None, [], [], None, [], config)
    assert "None." in quiet and "Flat." in quiet and "No trading run recorded yet." in quiet


def test_carry_adjusted_sharpe_subtracts_the_reserves_own_return():
    hist = history({SESSIONS[1]: 100_000.0, SESSIONS[2]: 100_100.0, SESSIONS[3]: 100_050.0, SESSIONS[4]: 100_200.0})
    curve = build_equity_curve(hist, SESSIONS, date(2026, 11, 30))
    index = pd.to_datetime(SESSIONS[1:])
    flat = pd.Series([100.0, 100.0, 100.0, 100.0], index=index)
    plain = summarise_curve(curve, 0.0).sharpe
    assert carry_adjusted(curve, flat) == pytest.approx(plain)
    rising = pd.Series([100.0, 100.2, 100.4, 100.6], index=index)
    assert carry_adjusted(curve, rising) < plain
    assert carry_adjusted(curve, None) is None
    assert carry_adjusted(curve.iloc[:2], flat) is None
    assert carry_adjusted(curve, flat.iloc[:2]) is None
    same = pd.Series(curve["equity"].to_numpy(), index=index)
    assert carry_adjusted(curve, same) is None                      # zero excess, zero variance
    no_source = curve.drop(columns=["source"])
    assert carry_adjusted(no_source, flat) == pytest.approx(plain)


def test_carry_adjusted_excludes_provisional_marks_and_unrecorded_session_gaps():
    settled_hist = history({SESSIONS[1]: 100_000.0, SESSIONS[2]: 100_100.0, SESSIONS[3]: 100_050.0})
    settled_only = build_equity_curve(settled_hist, SESSIONS[:4], date(2026, 11, 30))
    with_provisional = build_equity_curve(
        settled_hist, SESSIONS, date(2026, 11, 30), provisional={SESSIONS[4]: 100_999.0}
    )
    reserves = pd.Series([100.0, 100.02, 100.04, 100.06], index=pd.to_datetime(SESSIONS[1:]))
    # An after-hours provisional equity mark must not be subtracted against a 4 pm reserve close.
    assert carry_adjusted(with_provisional, reserves) == pytest.approx(carry_adjusted(settled_only, reserves))
    # Fewer than three settled broker closes leaves fewer than two settled returns.
    two_settled = build_equity_curve(
        history({SESSIONS[1]: 100_000.0, SESSIONS[2]: 100_100.0}),
        SESSIONS[:4],
        date(2026, 11, 30),
        provisional={SESSIONS[3]: 100_200.0},
    )
    assert carry_adjusted(two_settled, reserves) is None
    # A missing middle session in the curve must not bridge a 2-session account return against a 1-session reserve bar.
    gapped_hist = history({SESSIONS[1]: 100_000.0, SESSIONS[2]: 100_100.0, SESSIONS[4]: 100_200.0})
    gapped_curve = build_equity_curve(gapped_hist, SESSIONS, date(2026, 11, 30))
    assert len(gapped_curve) == 3
    assert carry_adjusted(gapped_curve, reserves) is None


def test_history_window_starts_before_the_baseline():
    assert history_window_start(date(2026, 11, 30)) == "2026-11-20T00:00:00Z"


def test_json_writer_is_sorted_and_serialises_dates(tmp_path):
    write_json(tmp_path / "x.json", {"b": date(2026, 1, 2), "a": 1})
    assert (tmp_path / "x.json").read_text() == '{\n  "a": 1,\n  "b": "2026-01-02"\n}\n'
    assert json.loads((tmp_path / "x.json").read_text())["b"] == "2026-01-02"


def test_baseline_falls_back_to_the_last_broker_point_before_the_start():
    hist = history({SESSIONS[0]: 99_848.56, SESSIONS[2]: 99_900.0})                # no point for the half day
    curve = build_equity_curve(hist, SESSIONS[:3], date(2026, 11, 30))
    assert list(curve["date"]) == [SESSIONS[1], SESSIONS[2]]
    assert curve["equity"].tolist() == [99_848.56, 99_900.0]
