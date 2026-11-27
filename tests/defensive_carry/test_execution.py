from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Optional

import pytest

from src.strategies.defensive_carry.execution import (
    AccountSnapshot,
    ExecutionError,
    PlannedOrder,
    assert_paper_account,
    client_order_id,
    execute_plan,
    plan_orders,
    read_account,
    scale_buys_to_cash,
    session_order_ids,
)
from src.trading.alpaca_manager import OrderRequest

PRICES = {"AAA": 50.0, "BBB": 100.0, "CCC": 25.0, "DDD": 200.0, "RSV": 100.0}
SESSION = date(2026, 11, 30)


def by_symbol(orders):
    return {(o.symbol, o.side): o for o in orders}


def test_first_day_buys_the_sleeve_and_sweeps_the_rest_into_the_reserve(config):
    account = AccountSnapshot(equity=100_000.0, cash=100_000.0, positions={})
    targets = {"AAA": 0.02, "BBB": 0.03, "CCC": 0.0, "DDD": 0.0, "RSV": 0.948}
    orders = plan_orders(targets, account, PRICES, config)
    plan = by_symbol(orders)
    assert plan[("AAA", "buy")].qty == pytest.approx(40.0)
    assert plan[("BBB", "buy")].qty == pytest.approx(30.0)
    assert plan[("RSV", "buy")].est_notional == pytest.approx(100_000 - 2_000 - 3_000 - 200, abs=0.01)
    assert plan[("RSV", "buy")].reason == "sweep"
    spent = sum(o.est_notional for o in orders)
    assert spent <= account.cash - config.cash_buffer * account.equity + 1e-6


def test_positions_inside_the_band_are_left_alone(config):
    account = AccountSnapshot(100_000.0, 200.0, {"AAA": 40.0, "RSV": 978.0})
    targets = {"AAA": 0.0215, "BBB": 0.0, "CCC": 0.0, "DDD": 0.0, "RSV": 0.9765}   # 0.15% away
    assert plan_orders(targets, account, PRICES, config) == []


def test_drift_beyond_the_band_is_trimmed_and_the_cash_swept(config):
    account = AccountSnapshot(100_000.0, 200.0, {"AAA": 60.0, "RSV": 968.0})       # AAA at 3%
    targets = {"AAA": 0.02, "BBB": 0.0, "CCC": 0.0, "DDD": 0.0, "RSV": 0.978}
    plan = by_symbol(plan_orders(targets, account, PRICES, config))
    assert plan[("AAA", "sell")].qty == pytest.approx(20.0)
    assert plan[("RSV", "buy")].est_notional == pytest.approx(1_000.0, abs=0.01)


def test_an_exit_is_never_skipped_even_when_tiny(config):
    account = AccountSnapshot(100_000.0, 200.0, {"AAA": 0.3, "RSV": 998.0})        # a 15 dollar stub
    targets = {"AAA": 0.0, "BBB": 0.0, "CCC": 0.0, "DDD": 0.0, "RSV": 0.998}
    orders = plan_orders(targets, account, PRICES, config)
    assert [(o.symbol, o.side, o.qty, o.reason) for o in orders] == [("AAA", "sell", 0.3, "exit")]


def test_buys_are_funded_by_selling_just_enough_reserve(config):
    account = AccountSnapshot(100_000.0, 200.0, {"RSV": 998.0})
    targets = {"AAA": 0.03, "BBB": 0.0, "CCC": 0.0, "DDD": 0.0, "RSV": 0.968}
    orders = plan_orders(targets, account, PRICES, config)
    assert [o.side for o in orders] == ["sell", "buy"]                             # sells first
    plan = by_symbol(orders)
    assert plan[("RSV", "sell")].reason == "fund"
    assert 3_000.0 <= plan[("RSV", "sell")].est_notional <= 3_000.0 + 0.001 * 100_000
    assert plan[("AAA", "buy")].est_notional == pytest.approx(3_000.0)


def test_reserve_step_aside_sells_all_of_it(config):
    account = AccountSnapshot(100_000.0, 200.0, {"RSV": 998.0})
    targets = {"AAA": 0.0, "BBB": 0.0, "CCC": 0.0, "DDD": 0.0, "RSV": 0.0}
    orders = plan_orders(targets, account, PRICES, config)
    assert [(o.symbol, o.side, o.qty, o.reason) for o in orders] == [("RSV", "sell", 998.0, "step_aside")]


def test_buys_shrink_to_cash_when_there_is_no_reserve_to_sell(config):
    # AAA is already on target, so nothing is sold: only 1,000 of cash exists for a 5,000 buy.
    account = AccountSnapshot(100_000.0, 1_000.0, {"AAA": 100.0})
    targets = {"AAA": 0.05, "BBB": 0.05, "CCC": 0.0, "DDD": 0.0, "RSV": 0.898}
    orders = plan_orders(targets, account, PRICES, config)
    assert [(o.symbol, o.side) for o in orders] == [("BBB", "buy")]
    assert orders[0].est_notional == pytest.approx(1_000.0 - 200.0, abs=0.01)


@pytest.mark.parametrize(
    "targets, positions, message",
    [
        ({"ZZZ": 0.1}, {}, "outside the universe"),
        ({"AAA": 0.1}, {"TSLA": 3.0}, "does not manage"),
        ({"AAA": 0.1}, {"AAA": -5.0}, "short position"),
        ({"AAA": 0.6, "RSV": 0.6}, {}, "sum to at most 1"),
        ({"AAA": -0.1}, {}, "non-negative"),
    ],
)
def test_unsafe_states_stop_the_run(config, targets, positions, message):
    with pytest.raises(ExecutionError, match=message):
        plan_orders(targets, AccountSnapshot(100_000.0, 100_000.0, positions), PRICES, config)


def test_missing_price_and_bad_equity_stop_the_run(config):
    account = AccountSnapshot(100_000.0, 100_000.0, {})
    with pytest.raises(ExecutionError, match="no usable price"):
        plan_orders({"AAA": 0.02, "RSV": 0.9}, account, {"RSV": 100.0}, config)
    with pytest.raises(ExecutionError, match="equity"):
        plan_orders({"AAA": 0.02}, AccountSnapshot(0.0, 0.0, {}), PRICES, config)


def test_plans_never_spend_more_than_cash_or_sell_more_than_held(config):
    import numpy as np

    rng = np.random.default_rng(3)
    for _ in range(300):
        weights = rng.dirichlet(np.ones(5)) * rng.uniform(0.2, 0.998)
        weights[rng.random(5) < 0.3] = 0.0
        targets = dict(zip(["AAA", "BBB", "CCC", "DDD", "RSV"], weights))
        held = {s: float(rng.uniform(0, 300)) for s in targets if rng.random() < 0.6}
        value = sum(q * PRICES[s] for s, q in held.items())
        cash = float(rng.uniform(0, 50_000))
        account = AccountSnapshot(value + cash, cash, held)
        orders = plan_orders(targets, account, PRICES, config)
        sells = sum(o.est_notional for o in orders if o.side == "sell")
        buys = sum(o.est_notional for o in orders if o.side == "buy")
        assert buys <= cash + sells + 1e-6
        for order in orders:
            assert order.qty > 0
            if order.side == "sell":
                assert order.qty <= held[order.symbol] + 1e-9


def test_scale_buys_to_cash(config):
    buys = [PlannedOrder("AAA", "buy", 100.0, 50.0, "rebalance"), PlannedOrder("BBB", "buy", 50.0, 100.0, "rebalance")]
    assert scale_buys_to_cash(buys, 20_000.0, 100_000.0, config) == buys
    scaled = scale_buys_to_cash(buys, 5_200.0, 100_000.0, config)
    assert sum(o.est_notional for o in scaled) <= 5_000.0 + 1e-6
    assert scaled[0].qty / scaled[1].qty == pytest.approx(2.0, rel=1e-4)
    assert scale_buys_to_cash(buys, 100.0, 100_000.0, config) == []


def test_only_the_paper_endpoint_is_accepted():
    assert_paper_account("https://paper-api.alpaca.markets")
    assert_paper_account("https://paper-api.alpaca.markets/v2")
    for url in ("https://api.alpaca.markets", "https://paper-api.alpaca.markets.evil.example", "http://localhost:8080", "https://example.com/paper-api.alpaca.markets"):
        with pytest.raises(ExecutionError, match="not the Alpaca paper endpoint"):
            assert_paper_account(url)


def test_client_order_ids_are_deterministic_and_distinct():
    assert client_order_id(SESSION, "XLP", "buy") == "dc-20261130-XLP-buy"
    assert client_order_id(SESSION, "XLP", "buy") != client_order_id(SESSION, "XLP", "sell")
    assert client_order_id(SESSION, "XLP", "buy") != client_order_id(date(2026, 12, 1), "XLP", "buy")


# ------------------------------------------------------------------ #
# Broker interaction through a fake AlpacaManager
# ------------------------------------------------------------------ #
@dataclass
class FakeOrder:
    order_id: str
    status: str
    filled_quantity: float = 0.0
    average_fill_price: Optional[float] = None


class FakeManager:
    def __init__(self, cash=100_000.0, equity=100_000.0, positions=None, fill_after=1, refuse=(), never_fill=()):
        self.cash, self.equity = cash, equity
        self.positions = dict(positions or {})
        self.fill_after, self.refuse, self.never_fill = fill_after, set(refuse), set(never_fill)
        self.requests, self.polls, self.cancelled, self.events = [], {}, [], []
        self.status = "ACTIVE"
        self.orders_listing = []

    def get_account_info(self):
        return {"status": self.status, "equity": str(self.equity), "cash": str(self.cash)}

    def get_positions(self):
        return [{"symbol": s, "qty": str(q)} for s, q in self.positions.items()]

    def get_orders(self, **kwargs):
        self.last_orders_query = kwargs
        return self.orders_listing

    def place_order(self, request):
        self.events.append(("place", request.symbol, request.side))
        if request.symbol in self.refuse:
            raise RuntimeError("Alpaca API error 422: client_order_id must be unique")
        self.requests.append(request)
        self.polls[request.client_order_id] = 0
        if request.side == "sell":
            self.cash += request.quantity * PRICES[request.symbol]
        else:
            self.cash -= request.quantity * PRICES[request.symbol]
        return FakeOrder(request.client_order_id, "accepted")

    def get_order_status(self, order_id):
        self.polls[order_id] += 1
        symbol = order_id.split("-")[2]
        if symbol in self.never_fill or self.polls[order_id] < self.fill_after:
            return FakeOrder(order_id, "partially_filled", 1.0, PRICES[symbol])
        request = next(r for r in self.requests if r.client_order_id == order_id)
        return FakeOrder(order_id, "filled", request.quantity, PRICES[symbol])

    def cancel_order(self, order_id):
        self.cancelled.append(order_id)
        return True


class Clock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds


def run(manager, plan, config, **kwargs):
    clock = Clock()
    return execute_plan(manager, plan, SESSION, config, order_factory=OrderRequest, sleep=clock.sleep, clock=clock, **kwargs)


def test_execute_places_sells_before_buys_as_market_day_orders(config):
    manager = FakeManager(cash=200.0, positions={"RSV": 998.0})
    plan = [PlannedOrder("RSV", "sell", 30.5, 100.0, "fund"), PlannedOrder("AAA", "buy", 60.0, 50.0, "rebalance")]
    results = run(manager, plan, config, fill_timeout=30.0)
    assert manager.events == [("place", "RSV", "sell"), ("place", "AAA", "buy")]
    assert [r["status"] for r in results] == ["filled", "filled"]
    assert results[1]["filled_qty"] == 60.0 and results[1]["filled_avg_price"] == 50.0
    for request in manager.requests:
        assert (request.order_type, request.time_in_force) == ("market", "day")
        assert request.client_order_id == client_order_id(SESSION, request.symbol, request.side)


def test_execute_resizes_buys_to_the_cash_that_actually_arrived(config):
    manager = FakeManager(cash=1_000.0, positions={})
    results = run(manager, [PlannedOrder("AAA", "buy", 100.0, 50.0, "rebalance")], config)
    assert results[0]["qty"] * 50.0 <= 1_000.0 - config.cash_buffer * 100_000.0 + 1e-6
    assert manager.cash >= config.cash_buffer * 100_000.0 - 1e-6


def test_an_unfilled_order_is_cancelled_and_reported(config):
    manager = FakeManager(never_fill={"AAA"})
    results = run(manager, [PlannedOrder("AAA", "buy", 10.0, 50.0, "rebalance")], config, fill_timeout=10.0)
    assert results[0]["status"] == "cancel_requested"
    assert manager.cancelled == ["dc-20261130-AAA-buy"]


def test_a_refused_order_does_not_stop_the_others(config):
    manager = FakeManager(refuse={"AAA"})
    plan = [PlannedOrder("AAA", "buy", 10.0, 50.0, "rebalance"), PlannedOrder("BBB", "buy", 10.0, 100.0, "rebalance")]
    results = run(manager, plan, config)
    assert [(r["symbol"], r["status"]) for r in results] == [("AAA", "refused"), ("BBB", "filled")]


def test_read_account_validates_status(config):
    manager = FakeManager(positions={"AAA": 2.5})
    snapshot = read_account(manager)
    assert (snapshot.equity, snapshot.cash, dict(snapshot.positions)) == (100_000.0, 100_000.0, {"AAA": 2.5})
    manager.status = "ACCOUNT_CLOSED"
    with pytest.raises(ExecutionError, match="not ACTIVE"):
        read_account(manager)


def test_session_order_ids_only_reports_this_strategys_orders_for_the_session():
    manager = FakeManager()
    manager.orders_listing = [
        {"client_order_id": "dc-20261130-XLP-buy"},
        {"client_order_id": "dc-20261127-XLP-buy"},
        {"client_order_id": "manual-1"},
        {"client_order_id": None},
    ]
    assert session_order_ids(manager, SESSION, "2026-11-30T05:00:00Z") == ["dc-20261130-XLP-buy"]
    assert manager.last_orders_query["after"] == "2026-11-30T05:00:00Z"


# ------------------------------------------------------------------ #
# Robustness found by review
# ------------------------------------------------------------------ #
def test_every_planned_quantity_has_at_most_six_decimals(config):
    import numpy as np

    rng = np.random.default_rng(11)
    for _ in range(2_000):
        held_reserve = float(rng.uniform(100, 1_000))
        cash = float(rng.uniform(0, 500))
        prices = dict(PRICES, RSV=float(rng.uniform(90, 130)), AAA=float(rng.uniform(20, 200)))
        equity = cash + held_reserve * prices["RSV"]
        targets = {"AAA": float(rng.uniform(0.01, 0.1)), "BBB": 0.0, "CCC": 0.0, "DDD": 0.0, "RSV": 0.85}
        for order in plan_orders(targets, AccountSnapshot(equity, cash, {"RSV": held_reserve}), prices, config):
            if order.reason != "step_aside":
                assert len(repr(order.qty).split(".")[-1]) <= 6, order


def test_with_retries_retries_reads_then_gives_up():
    from src.strategies.defensive_carry.execution import with_retries

    calls, waits = [], []

    def flaky():
        calls.append(1)
        if len(calls) < 3:
            raise RuntimeError("Alpaca API error 503")
        return "ok"

    assert with_retries(flaky, sleep=waits.append) == "ok"
    assert len(calls) == 3 and waits == [3.0, 6.0]

    def dead():
        raise RuntimeError("Request failed: timeout")

    with pytest.raises(RuntimeError, match="timeout"):
        with_retries(dead, attempts=2, sleep=waits.append)


def test_one_failed_account_read_between_sells_and_buys_does_not_strand_the_buys(config):
    manager = FakeManager(cash=200.0, positions={"RSV": 998.0})
    real, failures = manager.get_account_info, [RuntimeError("Alpaca API error 502")]

    def flaky_account():
        if failures:
            raise failures.pop()
        return real()

    manager.get_account_info = flaky_account
    plan = [PlannedOrder("RSV", "sell", 30.5, 100.0, "fund"), PlannedOrder("AAA", "buy", 60.0, 50.0, "rebalance")]
    results = run(manager, plan, config)
    assert [(r["symbol"], r["status"]) for r in results] == [("RSV", "filled"), ("AAA", "filled")]


def test_a_buy_dropped_for_lack_of_cash_is_recorded_not_hidden(config):
    manager = FakeManager(cash=210.0, positions={})                                # 10 dollars above the buffer
    recorded: list = []
    results = run(manager, [PlannedOrder("AAA", "buy", 10.0, 50.0, "rebalance")], config, results=recorded)
    assert results is recorded
    assert [(r["symbol"], r["status"], r["order_id"]) for r in recorded] == [("AAA", "dropped", "")]
    assert manager.requests == []


def test_orders_already_placed_survive_a_later_failure(config):
    manager = FakeManager(cash=200.0, positions={"RSV": 998.0})

    def always_down():
        raise RuntimeError("Alpaca API error 503")

    plan = [PlannedOrder("RSV", "sell", 30.5, 100.0, "fund"), PlannedOrder("AAA", "buy", 60.0, 50.0, "rebalance")]
    recorded: list = []
    manager.get_account_info = always_down
    with pytest.raises(RuntimeError):
        run(manager, plan, config, results=recorded)
    assert [(r["symbol"], r["status"]) for r in recorded] == [("RSV", "filled")]
