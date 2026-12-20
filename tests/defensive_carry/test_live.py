"""End-to-end tests of the scheduled jobs against a fake broker and fake data feed."""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Optional
from zoneinfo import ZoneInfo

import pandas as pd
import pytest

from src.strategies.defensive_carry import live
from src.strategies.defensive_carry.execution import ExecutionError
from src.strategies.defensive_carry.market_data import DataError, Split

from .conftest import SLEEVE, make_prices, replace

NY = ZoneInfo("America/New_York")
CALENDAR = [
    ("2026-11-23", "16:00"), ("2026-11-24", "16:00"), ("2026-11-25", "16:00"), ("2026-11-27", "13:00"),
    ("2026-11-30", "16:00"), ("2026-12-01", "16:00"), ("2026-12-02", "16:00"),
]
SECRET = "s3cr3t-value-that-must-never-be-written"


@dataclass
class FakeOrder:
    order_id: str
    status: str
    filled_quantity: float = 0.0
    average_fill_price: Optional[float] = None


class FakeBroker:
    """Enough of AlpacaManager for the live runner: a cash account with instant fills."""

    def __init__(self, now: str, is_open: bool, prices: dict, cash: float = 100_000.0):
        self.now = datetime.fromisoformat(now).replace(tzinfo=NY)
        self.is_open = is_open
        self.prices = dict(prices)
        self.cash = cash
        self.positions: dict = {}
        self.orders: list = []
        self.history = {"2026-11-25": 100_000.0, "2026-11-27": 100_000.0}

    # clock and calendar
    def get_clock(self):
        return {"timestamp": self.now.isoformat(), "is_open": self.is_open}

    def get_calendar(self, start, end):
        return [{"date": d, "close": c} for d, c in CALENDAR if start <= d <= end]

    # account
    @property
    def equity(self):
        return self.cash + sum(q * self.prices[s] for s, q in self.positions.items())

    def get_account_info(self):
        return {"status": "ACTIVE", "equity": str(self.equity), "cash": str(self.cash), "account_number": "PA-PRIVATE"}

    def get_positions(self):
        return [
            {"symbol": s, "qty": str(q), "market_value": str(q * self.prices[s])}
            for s, q in self.positions.items() if q > 0
        ]

    def get_portfolio_history(self, **kwargs):
        # As the broker does: with a start and no end, one month from the start and nothing after it.
        start = datetime.fromisoformat(kwargs["start"].replace("Z", "+00:00")) if kwargs.get("start") else None
        end = datetime.fromisoformat(kwargs["end"].replace("Z", "+00:00")) if kwargs.get("end") else None
        if start is not None and end is None:
            end = start + timedelta(days=30)
        points = {
            d: e for d, e in self.history.items()
            if end is None or datetime.fromisoformat(d).replace(hour=16, tzinfo=NY) <= end
        }
        stamps = [int(datetime.fromisoformat(d).replace(hour=20, tzinfo=NY).timestamp()) for d in points]
        return {"timestamp": stamps, "equity": list(points.values())}

    def get_latest_price(self, symbol):
        return self.prices.get(symbol)

    # orders
    def get_orders(self, status="all", limit=500, direction="desc", after=None):
        return list(self.orders)

    def place_order(self, request):
        if any(o["client_order_id"] == request.client_order_id for o in self.orders):
            raise RuntimeError("Alpaca API error 422: client_order_id must be unique")
        price = self.prices[request.symbol]
        sign = 1 if request.side == "buy" else -1
        if sign == 1 and request.quantity * price > self.cash + 1e-6:
            raise RuntimeError("Alpaca API error 403: insufficient buying power")
        self.cash -= sign * request.quantity * price
        self.positions[request.symbol] = self.positions.get(request.symbol, 0.0) + sign * request.quantity
        order_id = f"id-{len(self.orders)}"
        self.orders.append({
            "id": order_id, "client_order_id": request.client_order_id, "symbol": request.symbol,
            "side": request.side, "qty": str(request.quantity), "filled_qty": str(request.quantity),
            "filled_avg_price": str(price), "status": "filled",
            "submitted_at": self.now.isoformat(), "filled_at": self.now.isoformat(),
        })
        return FakeOrder(order_id, "filled", request.quantity, price)

    def get_order_status(self, order_id):
        order = next(o for o in self.orders if o["id"] == order_id)
        return FakeOrder(order_id, order["status"], float(order["filled_qty"]), float(order["filled_avg_price"]))

    def cancel_order(self, order_id):
        return True


class FakeData:
    def __init__(self, closes, ex_dates=None, fail: Optional[Exception] = None, splits=None):
        self.closes, self.ex_dates, self.fail, self.splits = closes, ex_dates or {}, fail, list(splits or [])

    def fetch_raw_closes(self, symbols, start, end, feed=None):
        if self.fail:
            raise self.fail
        frame = self.closes[list(symbols)]
        return frame.loc[(frame.index.date >= start) & (frame.index.date <= end)]

    def fetch_splits(self, symbols, start, end):
        return [s for s in self.splits if s.symbol in symbols and start <= s.ex_date <= end]

    def fetch_ex_dividend_dates(self, symbols, start, end):
        return {s: list(self.ex_dates.get(s, [])) for s in symbols}


@pytest.fixture(autouse=True)
def no_published_ex_dates(monkeypatch):
    """Tests choose their own ex-dates; the committed issuer schedule is tested on its own."""
    monkeypatch.setattr(live, "load_published", dict)


@pytest.fixture
def world(config, monkeypatch, tmp_path):
    """A broker at 10:05 on the first session, a fresh data feed, and an output directory."""
    closes = make_prices(end="2026-11-27", sessions=200)
    closes = closes.drop(index=closes.index[closes.index == "2026-11-26"])          # Thanksgiving
    prices = {symbol: float(closes[symbol].iloc[-1]) * 1.001 for symbol in closes.columns}
    broker = FakeBroker("2026-11-30T10:05:00", True, prices)
    data = FakeData(closes)
    monkeypatch.setattr(live, "build_clients", lambda cfg: (broker, data))
    return broker, data, tmp_path / "live", config


def read_run(output, session="2026-11-30"):
    return json.loads((output / "runs" / f"{session}.json").read_text())


def test_first_session_trades_and_journals_everything(world):
    broker, _, output, config = world
    journal = live.run_trade(config, output)
    assert journal["status"] == "traded", journal["message"]
    assert all(o["client_order_id"].startswith("dc-20261130-") for o in broker.orders)
    assert broker.positions["RSV"] > 0 and broker.cash >= config.cash_buffer * broker.equity - 1.0
    assert broker.equity == pytest.approx(100_000.0)                               # nothing lost, nothing borrowed
    sleeve_value = sum(broker.positions.get(s, 0.0) * broker.prices[s] for s in SLEEVE)
    assert 0 < sleeve_value <= config.max_sleeve * broker.equity * 1.01
    saved = read_run(output)
    assert saved["status"] == "traded" and saved["config_fingerprint"] == config.fingerprint()
    assert saved["decision"]["as_of"] == "2026-11-27"
    assert saved["account_before"]["positions"] == {} and saved["account_after"]["positions"]
    assert len(saved["orders"]) == len(saved["plan"]) == len(broker.orders)


def test_a_second_run_the_same_session_places_nothing(world):
    broker, _, output, config = world
    live.run_trade(config, output)
    placed, first = len(broker.orders), read_run(output)
    again = live.run_trade(config, output)
    assert again["status"] == "already_ran"
    assert len(broker.orders) == placed
    assert read_run(output) == first                                               # the journal is not overwritten


def test_orders_at_the_broker_block_a_rerun_even_if_the_journal_was_lost(world):
    broker, _, output, config = world
    live.run_trade(config, output)
    placed = len(broker.orders)
    (output / "runs" / "2026-11-30.json").unlink()                                 # e.g. the commit never landed
    again = live.run_trade(config, output)
    assert again["status"] == "already_traded"
    assert len(broker.orders) == placed
    assert read_run(output)["status"] == "already_traded"


def test_a_quiet_session_is_decided_once_not_three_times(world):
    broker, data, output, config = world
    live.run_trade(config, output)
    broker.now = broker.now.replace(month=12, day=1)
    monday = data.closes.iloc[[-1]].copy()
    monday.index = [pd.Timestamp("2026-11-30")]
    data.closes = pd.concat([data.closes, monday])
    broker.history["2026-11-30"] = broker.equity
    assert live.run_trade(config, output)["status"] == "no_trade_needed"
    placed = len(broker.orders)
    held = next(s for s in SLEEVE if broker.positions.get(s, 0) > 0)
    broker.prices[held] *= 1.04                                                    # drifts out of its band at noon
    assert live.run_trade(config, output)["status"] == "already_ran"
    assert len(broker.orders) == placed


def test_next_session_inside_the_band_needs_no_trade(world):
    broker, data, output, config = world
    live.run_trade(config, output)
    placed = len(broker.orders)
    # Move to 10:05 the next session; Monday closed exactly where Friday did.
    broker.now = broker.now.replace(month=12, day=1)
    monday = data.closes.iloc[[-1]].copy()
    monday.index = [pd.Timestamp("2026-11-30")]
    data.closes = pd.concat([data.closes, monday])
    broker.history["2026-11-30"] = broker.equity
    journal = live.run_trade(config, output)
    assert journal["status"] == "no_trade_needed", journal["message"]
    assert len(broker.orders) == placed
    assert read_run(output, "2026-12-01")["plan"] == []


def test_dry_run_plans_but_places_and_writes_nothing(world):
    broker, _, output, config = world
    journal = live.run_trade(config, output, dry_run=True)
    assert journal["status"] == "dry_run" and len(journal["plan"]) > 0
    assert broker.orders == [] and not output.exists()


def test_halt_file_holds_positions(world):
    broker, _, output, config = world
    output.mkdir()
    (output / "HALT").write_text("stop\n")
    journal = live.run_trade(config, output)
    assert journal["status"] == "halted" and broker.orders == []
    assert read_run(output)["status"] == "halted"


@pytest.mark.parametrize(
    "now, is_open, start, expected",
    [
        ("2026-11-30T08:00:00", False, "2026-11-30", "market_closed"),
        ("2026-11-28T10:05:00", False, "2026-11-23", "market_closed"),             # a Saturday
        ("2026-11-27T10:05:00", True, "2026-11-30", "before_start"),
    ],
)
def test_no_orders_outside_an_open_session_on_or_after_the_start(world, now, is_open, start, expected):
    broker, _, output, config = world
    broker.now, broker.is_open = datetime.fromisoformat(now).replace(tzinfo=NY), is_open
    journal = live.run_trade(replace(config, start_date=start), output)
    assert journal["status"] == expected and broker.orders == []
    assert not (output / "runs").exists()                                          # nothing to journal


def test_stale_prices_stop_the_run_before_any_order(world):
    broker, data, output, config = world
    data.closes = data.closes.iloc[:-1]                                            # feed is a session behind
    journal = live.run_trade(config, output)
    assert journal["status"] == "error" and "expected the last completed session" in journal["message"]
    assert broker.orders == [] and read_run(output)["status"] == "error"


def test_data_outage_and_wild_live_price_stop_the_run(world):
    broker, data, output, config = world
    data.fail = DataError("/v2/stocks/bars failed after 5 attempts: HTTP 503")
    assert live.run_trade(config, output)["status"] == "error" and broker.orders == []
    data.fail = None
    broker.prices["RSV"] *= 1.2
    journal = live.run_trade(config, output)
    assert journal["status"] == "error" and "from its last close" in journal["message"]
    assert broker.orders == []


def test_a_retry_after_a_failed_run_trades_normally(world):
    broker, data, output, config = world
    data.fail = DataError("temporary")
    assert live.run_trade(config, output)["status"] == "error"
    data.fail = None
    assert live.run_trade(config, output)["status"] == "traded"
    assert read_run(output)["status"] == "traded"


def test_foreign_position_stops_the_run(world):
    broker, _, output, config = world
    broker.positions["TSLA"] = 1.0
    broker.prices["TSLA"] = 400.0
    journal = live.run_trade(config, output)
    assert journal["status"] == "error" and "does not manage" in journal["message"] and broker.orders == []


def test_ex_dividend_date_keeps_the_name_out(world):
    broker, data, output, config = world
    base = live.run_trade(config, output, dry_run=True)
    held = next(o["symbol"] for o in base["plan"] if o["symbol"] in SLEEVE)
    data.ex_dates = {held: [date(2026, 12, 1)]}                                    # ex tomorrow
    journal = live.run_trade(config, output)
    assert journal["status"] == "traded"
    assert held in journal["decision"]["blocked"] and broker.positions.get(held, 0.0) == 0.0


def test_a_published_ex_date_keeps_the_name_out_before_the_feed_lists_it(world, monkeypatch):
    broker, data, output, config = world
    base = live.run_trade(config, output, dry_run=True)
    held = next(o["symbol"] for o in base["plan"] if o["symbol"] in SLEEVE)
    data.ex_dates = {}                                                             # not declared yet
    monkeypatch.setattr(live, "load_published", lambda: {held: [date(2026, 12, 1)]})
    journal = live.run_trade(config, output)
    assert journal["status"] == "traded"
    assert held in journal["decision"]["blocked"] and broker.positions.get(held, 0.0) == 0.0
    assert journal["published_ex_dates_used"] == {held: ["2026-12-01"]}


def test_the_feed_wins_when_it_lists_the_distribution_on_another_day(world, monkeypatch):
    broker, data, output, config = world
    base = live.run_trade(config, output, dry_run=True)
    held = next(o["symbol"] for o in base["plan"] if o["symbol"] in SLEEVE)
    data.ex_dates = {held: [date(2026, 12, 4)]}                                    # the issuer moved it
    monkeypatch.setattr(live, "load_published", lambda: {held: [date(2026, 12, 1)]})
    journal = live.run_trade(config, output)
    assert held not in journal["decision"]["blocked"] and broker.positions.get(held, 0.0) > 0.0
    assert "published_ex_dates_used" not in journal


def test_nothing_written_contains_credentials_or_the_account_number(world, monkeypatch):
    broker, _, output, config = world
    monkeypatch.setenv("APCA_API_KEY_ID", "AKIDEXAMPLE0000")
    monkeypatch.setenv("APCA_API_SECRET_KEY", SECRET)
    live.run_trade(config, output)
    broker.now, broker.is_open = broker.now.replace(hour=16, minute=30), False
    live.run_record(config, output)
    blob = "".join(p.read_text(errors="ignore") for p in output.rglob("*") if p.is_file() and p.suffix != ".png")
    assert SECRET not in blob and "AKIDEXAMPLE0000" not in blob and "PA-PRIVATE" not in blob


def test_record_rebuilds_all_public_files_from_the_broker(world, capsys):
    broker, _, output, config = world
    live.run_trade(config, output)
    broker.now, broker.is_open = broker.now.replace(hour=16, minute=30), False
    metrics = live.run_record(config, output)
    assert metrics["as_of"] == "2026-11-30" and metrics["sessions"] == 1 and metrics["problems"] == []
    curve = (output / "equity_curve.csv").read_text().splitlines()
    assert curve[1].startswith("2026-11-27,100000.00") and curve[2].startswith("2026-11-30,")
    assert curve[2].endswith(",provisional")                                       # broker point not published yet
    trades = (output / "trades.csv").read_text().splitlines()
    assert len(trades) == 1 + len(broker.orders)
    status = (output / "STATUS.md").read_text()
    assert "Session 1 of 30" in status and "**traded**" in status and "RSV" in status
    assert status in capsys.readouterr().out
    assert (output / "equity_curve.png").exists() and (output / "metrics.json").exists()
    # Once the broker publishes the day, the provisional row is replaced, not duplicated.
    broker.history["2026-11-30"] = 100_012.34
    live.run_record(config, output)
    curve = (output / "equity_curve.csv").read_text().splitlines()
    assert len(curve) == 3 and curve[2].startswith("2026-11-30,100012.34") and curve[2].endswith(",broker")


def test_record_after_midnight_keeps_the_last_session_until_the_broker_publishes_it(world):
    """A late record run after midnight New York must not drop the previous session.

    On 2026-12-09 a record run started at 01:00 found no broker point for 12-08
    yet, published a curve ending on 12-07 and reported 12-08 as missing.
    """
    broker, _, output, config = world
    live.run_trade(config, output)
    broker.now, broker.is_open = datetime(2026, 12, 1, 1, 0, tzinfo=NY), False      # 01:00, before the open
    metrics = live.run_record(config, output)
    curve = (output / "equity_curve.csv").read_text().splitlines()
    assert metrics["as_of"] == "2026-11-30" and metrics["problems"] == []
    assert curve[-1].startswith("2026-11-30,") and curve[-1].endswith(",provisional")
    # Once today's session has opened, the account no longer shows the previous close.
    broker.now, broker.is_open = datetime(2026, 12, 1, 11, 0, tzinfo=NY), True
    problems = live.run_record(config, output)["problems"]
    assert any("no equity recorded for: 2026-11-30" in p for p in problems)


def test_provisional_equity_covers_only_the_hours_the_account_shows_the_last_close():
    s1, s2 = date(2026, 12, 7), date(2026, 12, 8)
    ctx = {"today": s2, "is_open": False, "closed_for_day": True}
    assert live.provisional_equity(ctx, [s1, s2], 5.0) == {s2: 5.0}               # evening of a session
    ctx = {"today": date(2026, 12, 9), "is_open": False, "closed_for_day": False}
    assert live.provisional_equity(ctx, [s1, s2], 5.0) == {s2: 5.0}               # night, before the open
    ctx = {"today": date(2026, 12, 9), "is_open": True, "closed_for_day": False}
    assert live.provisional_equity(ctx, [s1, s2], 5.0) == {}                      # market open: not a close
    ctx = {"today": date(2026, 12, 12), "is_open": False, "closed_for_day": False}
    assert live.provisional_equity(ctx, [s1, s2], 5.0) == {s2: 5.0}               # weekend
    assert live.provisional_equity(ctx, [], 5.0) == {}


def test_record_reads_the_history_up_to_now_not_a_month_from_its_start(world):
    """Without an explicit end the broker stops one month after the start (about 12-20 for this run)."""
    broker, _, output, config = world
    live.run_trade(config, output)
    calls = []
    original = broker.get_portfolio_history
    broker.get_portfolio_history = lambda **kw: calls.append(kw) or original(**kw)
    broker.now, broker.is_open = datetime(2026, 12, 1, 1, 0, tzinfo=NY), False
    live.run_record(config, output)
    assert calls and all(kw.get("end") for kw in calls)
    assert calls[-1]["end"] == "2026-12-01T06:00:00Z"                                # the broker clock, in UTC


def test_halt_on_a_closed_day_writes_no_journal(world):
    broker, _, output, config = world
    (output / "HALT").parent.mkdir(parents=True, exist_ok=True)
    (output / "HALT").write_text("stop")
    broker.now, broker.is_open = datetime(2026, 12, 5, 10, 20, tzinfo=NY), False      # a Saturday
    assert live.run_trade(config, output)["status"] == "market_closed"
    assert not (output / "runs").exists() or not list((output / "runs").glob("2026-12-05*"))
    broker.now, broker.is_open = datetime(2026, 11, 30, 10, 20, tzinfo=NY), True
    assert live.run_trade(config, output)["status"] == "halted"


def test_record_reports_problems(world):
    broker, _, output, config = world
    broker.orders.append({"id": "m1", "client_order_id": "manual", "symbol": "RSV", "side": "buy", "qty": "1",
                          "filled_qty": "1", "filled_avg_price": "100", "status": "filled",
                          "submitted_at": broker.now.isoformat(), "filled_at": broker.now.isoformat()})
    broker.now, broker.is_open = broker.now.replace(hour=16, minute=30), False
    problems = live.run_record(config, output)["problems"]
    assert any("not placed by this strategy" in p for p in problems)
    assert any("no trading run was journalled for 2026-11-30" in p for p in problems)


def test_late_record_checks_the_journal_of_the_session_it_reports(world):
    """A record job that arrives after the next session has traded must not raise a false alarm."""
    broker, _, output, config = world
    assert live.run_trade(config, output)["status"] == "traded"
    broker.now, broker.is_open = broker.now.replace(hour=16, minute=30), False
    assert live.run_record(config, output)["problems"] == []
    runs = output / "runs"
    first = json.loads((runs / "2026-11-30.json").read_text())
    (runs / "2026-12-01.json").write_text(json.dumps({**first, "session": "2026-12-01"}))
    metrics = live.run_record(config, output)
    assert metrics["as_of"] == "2026-11-30" and metrics["problems"] == []
    (runs / "2026-11-30.json").unlink()
    assert any("journal for 2026-11-30 is missing" in p for p in live.run_record(config, output)["problems"])


def test_record_survives_a_transient_broker_error(world, monkeypatch):
    """One failed read must not fail the record job: every broker call in it is retried."""
    broker, _, output, config = world
    live.run_trade(config, output)
    broker.now, broker.is_open = broker.now.replace(hour=16, minute=30), False
    monkeypatch.setattr("src.strategies.defensive_carry.execution.time.sleep", lambda seconds: None)
    for name in ("get_clock", "get_calendar", "get_account_info", "get_portfolio_history", "get_orders",
                 "get_positions"):
        real = getattr(broker, name)
        calls = {"n": 0}

        def flaky(*args, _real=real, _calls=calls, **kwargs):
            _calls["n"] += 1
            if _calls["n"] == 1:
                raise RuntimeError("Alpaca API error 503")
            return _real(*args, **kwargs)

        monkeypatch.setattr(broker, name, flaky)
        assert live.run_record(config, output)["problems"] == [], name
        assert calls["n"] >= 2, name
        monkeypatch.setattr(broker, name, real)


def test_record_gives_up_after_repeated_broker_errors(world, monkeypatch):
    broker, _, output, config = world
    monkeypatch.setattr("src.strategies.defensive_carry.execution.time.sleep", lambda seconds: None)

    def down(*args, **kwargs):
        raise RuntimeError("Alpaca API error 503")

    monkeypatch.setattr(broker, "get_orders", down)
    with pytest.raises(RuntimeError, match="503"):
        live.run_record(config, output)


def test_a_traded_session_with_a_lost_journal_is_reported_as_exactly_that(world):
    """Orders in the trade log with no journal means a failed push, not a missing run."""
    broker, _, output, config = world
    live.run_trade(config, output)
    broker.now, broker.is_open = broker.now.replace(hour=16, minute=30), False
    (output / "runs" / "2026-11-30.json").unlink()
    problems = live.run_record(config, output)["problems"]
    assert not any("no trading run was journalled" in p for p in problems)
    assert any("journal for 2026-11-30 is missing" in p and "was not committed" in p for p in problems)


def test_record_before_the_first_session_shows_only_the_baseline(world):
    broker, _, output, config = world
    broker.now, broker.is_open = datetime.fromisoformat("2026-11-27T14:30:00").replace(tzinfo=NY), False
    metrics = live.run_record(config, output)
    assert metrics["sessions"] == 0 and metrics["sharpe"] is None and metrics["problems"] == []


def test_credentials_and_endpoint_guards(monkeypatch):
    assert live.credentials_from_env({"APCA_API_KEY_ID": "k", "APCA_API_SECRET_KEY": "s"}) == ("k", "s")
    assert live.credentials_from_env({"APCA_API_KEY": "k", "APCA_API_SECRET": "s"}) == ("k", "s")
    with pytest.raises(ExecutionError, match="not set"):
        live.credentials_from_env({"APCA_API_KEY_ID": "k"})


def test_build_clients_refuses_a_live_endpoint(monkeypatch, default_config):
    monkeypatch.setenv("APCA_API_KEY_ID", "k")
    monkeypatch.setenv("APCA_API_SECRET_KEY", "s")
    monkeypatch.setenv("APCA_BASE_URL", "https://api.alpaca.markets")
    with pytest.raises(ExecutionError, match="not the Alpaca paper endpoint"):
        live.build_clients(default_config)
    monkeypatch.setenv("APCA_BASE_URL", "https://paper-api.alpaca.markets/v2")
    manager, _ = live.build_clients(default_config)
    assert manager.current_account.base_url == "https://paper-api.alpaca.markets"
    assert manager.current_account.is_paper


def test_cli_exit_codes(world, monkeypatch):
    broker, data, output, config = world
    monkeypatch.setattr(live, "load_config", lambda path: config)
    data.fail = DataError("down")
    assert live.main(["trade", "--output-dir", str(output)]) == 1                 # a failed run exits non-zero
    data.fail = None
    assert live.main(["trade", "--output-dir", str(output)]) == 0
    assert live.main(["trade", "--output-dir", str(output)]) == 0                 # a stood-down retry is not a failure
    broker.now, broker.is_open = broker.now.replace(hour=16, minute=30), False
    assert live.main(["record", "--output-dir", str(output)]) == 0


# ------------------------------------------------------------------ #
# Robustness found by review
# ------------------------------------------------------------------ #
def test_a_broker_outage_after_the_sells_is_journalled_with_the_orders_that_went_out(world, monkeypatch):
    broker, data, output, config = world
    monkeypatch.setattr("src.strategies.defensive_carry.execution.time.sleep", lambda seconds: None)
    live.run_trade(config, output)                                                 # day one: sleeve and reserve bought
    broker.now = broker.now.replace(month=12, day=1)
    monday = data.closes.iloc[[-1]].copy()
    monday.index = [pd.Timestamp("2026-11-30")]
    data.closes = pd.concat([data.closes, monday])
    broker.history["2026-11-30"] = broker.equity
    held = next(s for s in SLEEVE if broker.positions.get(s, 0) > 0)
    data.ex_dates = {held: [date(2026, 12, 2)]}                                    # forces a sell today
    reads, real = [], broker.get_account_info

    def fails_after_the_first_read():
        reads.append(1)
        if len(reads) > 1:
            raise RuntimeError("Alpaca API error 503")
        return real()

    broker.get_account_info = fails_after_the_first_read
    journal = live.run_trade(config, output)
    assert journal["status"] == "traded_with_errors"
    saved = read_run(output, "2026-12-01")["orders"]
    assert saved == journal["orders"] and held in [o["symbol"] for o in saved]     # the sells are on record
    assert all(o["side"] == "sell" and o["status"] == "filled" for o in saved)


def test_an_unexpected_exception_type_is_still_journalled(world, monkeypatch):
    broker, _, output, config = world

    def broken(*args, **kwargs):
        raise AssertionError("weights sum above 1: the strategy must never use leverage")

    monkeypatch.setattr(live.DefensiveCarryStrategy, "decide", broken)
    journal = live.run_trade(config, output)
    assert journal["status"] == "error" and "AssertionError" in journal["message"]
    assert broker.orders == [] and read_run(output)["status"] == "error"


def test_the_governor_ignores_equity_from_before_the_baseline(world):
    broker, _, output, config = world
    broker.history = {"2026-11-23": 103_000.0, "2026-11-25": 100_000.0, "2026-11-27": 100_000.0}
    journal = live.run_trade(config, output)                                       # 3% above today, but pre-baseline
    assert journal["decision"]["drawdown_level"] == "normal"
    assert journal["decision"]["drawdown"] == pytest.approx(0.0, abs=1e-9)


def test_record_asks_the_feed_that_serves_todays_bar(world, monkeypatch):
    broker, data, output, config = world
    extra = pd.DataFrame(
        {s: [float(data.closes[s].iloc[-1])] * 2 for s in data.closes.columns},
        index=pd.to_datetime(["2026-11-30", "2026-12-01"]),
    )
    data.closes = pd.concat([data.closes, extra])
    seen = []
    original = data.fetch_raw_closes

    def spy(symbols, start, end, feed=None):
        seen.append((start, end, feed))
        return original(symbols, start, end, feed=feed)

    data.fetch_raw_closes = spy
    # While 2026-12-01 is still provisional, only settled prior sessions (< today) are read on consolidated SIP.
    broker.history.update({"2026-11-30": 100_010.0, "2026-12-01": 100_020.0})
    del broker.history["2026-12-01"]
    broker.history["2026-11-27"] = 100_000.0
    broker.now, broker.is_open = datetime.fromisoformat("2026-12-02T16:30:00").replace(tzinfo=NY), False
    broker.history["2026-12-01"] = 100_025.0
    live.run_record(config, output)
    assert seen == [(date(2026, 11, 27), date(2026, 12, 1), None)]

    # When today's own bar is already settled in broker history, prior sessions use SIP and today's bar uses IEX.
    seen.clear()
    broker.now, broker.is_open = datetime.fromisoformat("2026-12-01T16:30:00").replace(tzinfo=NY), False
    live.run_record(config, output)
    assert seen == [
        (date(2026, 11, 27), date(2026, 11, 30), None),
        (date(2026, 12, 1), date(2026, 12, 1), "iex"),
    ]


def test_record_split_adjusts_reserve_closes_and_handles_missing_reserve_data(world):
    broker, data, output, config = world
    reserve = config.reserve_symbol
    pre_split_price = float(data.closes[reserve].loc["2026-11-27"])
    # A 2-for-1 split on 2026-12-01 halves raw closes from that date onward while flat in split-adjusted terms.
    extra = pd.DataFrame(
        {s: [float(data.closes[s].iloc[-1]), float(data.closes[s].iloc[-1])] for s in data.closes.columns},
        index=pd.to_datetime(["2026-11-30", "2026-12-01"]),
    )
    extra.loc["2026-11-30", reserve] = pre_split_price
    extra.loc["2026-12-01", reserve] = pre_split_price / 2.0
    data.closes = pd.concat([data.closes, extra])
    data.splits = [Split(reserve, date(2026, 12, 1), 1.0, 2.0)]
    broker.history.update({"2026-11-27": 100_000.0, "2026-11-30": 100_100.0, "2026-12-01": 100_050.0})
    broker.now, broker.is_open = datetime.fromisoformat("2026-12-02T16:30:00").replace(tzinfo=NY), False
    metrics = live.run_record(config, output)
    # With a flat split-adjusted reserve, carry-adjusted Sharpe equals the plain 0%-rf Sharpe on the settled curve.
    settled_curve = pd.read_csv(output / "equity_curve.csv")
    settled_only = settled_curve[settled_curve["source"] == "broker"]
    expected = live.summarise_curve(settled_only, 0.0).sharpe
    assert metrics["sharpe_net_of_reserve_yield"] == pytest.approx(expected)

    # If reserve bars fail with DataError, record still succeeds and logs None for carry-adjusted Sharpe.
    data.fail = DataError("bars unavailable")
    degraded = live.run_record(config, output)
    assert degraded["sharpe_net_of_reserve_yield"] is None


# ---------------------------------------------------------------------- #
# The record of a finished session, and how each run says it was started
# ---------------------------------------------------------------------- #
def read_attempts(output, session="2026-11-30"):
    lines = (output / "runs" / f"{session}.attempts.jsonl").read_text().splitlines()
    return [json.loads(line) for line in lines]


def test_a_later_attempt_that_fails_early_does_not_erase_the_days_journal(world, monkeypatch):
    broker, _, output, config = world
    monkeypatch.setattr(live, "_wall_clock_session", lambda: "2026-11-30")
    monkeypatch.setattr("src.strategies.defensive_carry.execution.time.sleep", lambda seconds: None)
    assert live.run_trade(config, output)["status"] == "traded"
    first = read_run(output)

    def clock_down():
        raise RuntimeError("Alpaca API error 503")

    monkeypatch.setattr(broker, "get_clock", clock_down)
    failed = live.run_trade(config, output)
    assert failed["status"] == "error" and "503" in failed["message"]
    assert read_run(output) == first                      # the good journal stands
    assert [a["status"] for a in read_attempts(output)] == ["traded", "error"]


def test_every_attempt_is_logged_including_the_ones_that_stand_down(world, monkeypatch):
    _, _, output, config = world
    monkeypatch.delenv("GITHUB_RUN_ID", raising=False)     # this test itself may be running in GitHub Actions
    live.run_trade(config, output)
    live.run_trade(config, output)
    attempts = read_attempts(output)
    assert [a["status"] for a in attempts] == ["traded", "already_ran"]
    assert all(a["started_by"] == {"origin": "local"} and a["code_revision"] for a in attempts)


def test_a_dry_run_logs_no_attempt(world):
    _, _, output, config = world
    live.run_trade(config, output, dry_run=True)
    assert not (output / "runs").exists()


def test_a_partly_failed_session_is_final_for_the_day_and_the_next_session_catches_up(world, monkeypatch):
    broker, data, output, config = world
    reserve, place = config.reserve_symbol, broker.place_order

    def refuse_reserve(request):
        if request.symbol == reserve:
            raise RuntimeError("Alpaca API error 403: asset is not fractionable")
        return place(request)

    monkeypatch.setattr(broker, "place_order", refuse_reserve)
    first = live.run_trade(config, output)
    assert first["status"] == "traded_with_errors" and reserve in first["message"]
    monkeypatch.setattr(broker, "place_order", place)
    assert live.run_trade(config, output)["status"] == "already_ran"       # not re-sent the same day
    assert reserve not in broker.positions

    # The next session plans from what is actually held, so the reserve is bought then.
    broker.history["2026-11-30"] = broker.equity
    broker.now = datetime.fromisoformat("2026-12-01T10:05:00").replace(tzinfo=NY)
    extra = pd.DataFrame(
        {s: [float(data.closes[s].iloc[-1])] for s in data.closes.columns}, index=pd.DatetimeIndex(["2026-11-30"])
    )
    data.closes = pd.concat([data.closes, extra])
    second = live.run_trade(config, output)
    assert second["status"] == "traded"
    assert broker.positions.get(reserve, 0.0) > 0


def test_run_origin_reads_the_workflow_environment():
    assert live.run_origin({}) == {"origin": "local"}
    env = {
        "GITHUB_RUN_ID": "77", "GITHUB_RUN_ATTEMPT": "1", "GITHUB_EVENT_NAME": "workflow_dispatch",
        "GITHUB_WORKFLOW": "paper-trade", "GITHUB_ACTOR": "someone", "RUN_ORIGIN": "backup-timer",
    }
    assert live.run_origin(env) == {
        "origin": "backup-timer", "event": "workflow_dispatch", "workflow": "paper-trade",
        "run_id": "77", "run_attempt": "1", "actor": "someone",
    }
    assert live.run_origin({"GITHUB_RUN_ID": "77"})["origin"] == "unknown"


def test_code_revision_is_the_checked_out_commit(monkeypatch):
    revision = live.code_revision({"GITHUB_SHA": "queued-commit"})
    assert len(revision) == 40 and revision != "queued-commit"

    def no_git(*args, **kwargs):
        raise OSError("git not found")

    monkeypatch.setattr(live.subprocess, "run", no_git)
    assert live.code_revision({"GITHUB_SHA": "queued-commit"}) == "queued-commit"
    assert live.code_revision({}) == "local"


def test_record_flags_a_halted_session_and_a_full_order_page(world):
    broker, _, output, config = world
    output.mkdir(parents=True)
    (output / "HALT").write_text("stop")
    assert live.run_trade(config, output)["status"] == "halted"
    broker.now = datetime.fromisoformat("2026-11-30T16:30:00").replace(tzinfo=NY)
    broker.is_open = False
    broker.history["2026-11-30"] = broker.equity
    problems = live.run_record(config, output)["problems"]
    assert any("halted" in p and "kill switch" in p for p in problems)

    orders = [{"client_order_id": f"dc-20261130-{config.sleeve_symbols[0]}-buy"}] * live.ORDER_PAGE_LIMIT
    flagged = live._problems(pd.DataFrame({"date": []}), [], orders, [], None, date(2026, 11, 30), config)
    assert any("page limit" in p for p in flagged)


# ---------------------------------------------------------------------- #
# check: the record job fails once for each new problem, after saving
# ---------------------------------------------------------------------- #
def write_metrics(folder, problems):
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "metrics.json").write_text(json.dumps({"problems": problems}))
    return folder / "metrics.json"


def test_check_is_clean_when_the_report_lists_no_problem(tmp_path):
    write_metrics(tmp_path / "live", [])
    assert live.run_check(tmp_path / "live") == 0
    assert live.main(["check", "--output-dir", str(tmp_path / "live")]) == 0


def test_check_fails_on_a_new_problem_and_only_once(tmp_path):
    current = tmp_path / "live"
    write_metrics(current, ["no trading run was journalled for 2026-12-02"])
    assert live.run_check(current) == live.EXIT_NEW_PROBLEMS                       # nothing to compare with
    before = write_metrics(tmp_path / "before", [])
    assert live.run_check(current, before) == live.EXIT_NEW_PROBLEMS               # new since the last run
    same = write_metrics(tmp_path / "same", ["no trading run was journalled for 2026-12-02"])
    assert live.run_check(current, same) == 0                                      # already announced
    write_metrics(current, ["no trading run was journalled for 2026-12-02", "orders not filled: x"])
    assert live.main(["check", "--output-dir", str(current), "--previous", str(same)]) == live.EXIT_NEW_PROBLEMS


def test_check_treats_an_unreadable_report_as_a_failure_and_a_bad_previous_as_empty(tmp_path):
    current = tmp_path / "live"
    assert live.run_check(current) == 1                                            # no report at all
    write_metrics(current, ["a problem"])
    broken = tmp_path / "broken.json"
    broken.write_text("{not json")
    assert live.run_check(current, broken) == live.EXIT_NEW_PROBLEMS
    assert live.run_check(current, tmp_path / "missing.json") == live.EXIT_NEW_PROBLEMS
    (current / "metrics.json").write_text("{not json")
    assert live.run_check(current) == 1
