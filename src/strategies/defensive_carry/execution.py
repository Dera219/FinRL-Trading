"""Turn target weights into orders, and place them through FinRL-X's ``AlpacaManager``.

Planning (``plan_orders``) is a pure function of the account snapshot and is
where every sizing rule lives. Placing (``execute_plan``) talks to the broker.

Safety properties, each enforced here and covered by tests:

* paper only: any base URL that is not Alpaca's paper endpoint is refused;
* no leverage: buys are sized against settled cash, never buying power, and a
  cash buffer stays uninvested;
* no shorting: a sell can never exceed the quantity held;
* allow-list: an order for a symbol outside the configured universe cannot be
  built, and an unexpected position stops the run instead of being traded;
* idempotent: each order carries a deterministic ``client_order_id`` for the
  session, which the broker refuses to accept twice.
"""

from __future__ import annotations

import logging
import math
import time
from dataclasses import asdict, dataclass
from datetime import date
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence

from .config import DefensiveCarryConfig

logger = logging.getLogger(__name__)

PAPER_HOST = "paper-api.alpaca.markets"
ORDER_PREFIX = "dc"
QTY_DECIMALS = 6
_TERMINAL = frozenset({"filled", "canceled", "rejected", "expired", "failed"})


class ExecutionError(RuntimeError):
    """The account or an order is in a state the strategy must not trade through."""


@dataclass(frozen=True)
class AccountSnapshot:
    equity: float
    cash: float
    positions: Mapping[str, float]   # symbol -> quantity held


@dataclass(frozen=True)
class PlannedOrder:
    symbol: str
    side: str            # "buy" or "sell"
    qty: float
    est_price: float
    reason: str          # "rebalance", "exit", "fund", "sweep" or "step_aside"

    @property
    def est_notional(self) -> float:
        return self.qty * self.est_price

    def to_dict(self) -> Dict[str, Any]:
        payload = asdict(self)
        payload["est_notional"] = round(self.est_notional, 2)
        return payload


def client_order_id(session: date, symbol: str, side: str) -> str:
    """Deterministic id: one buy and one sell per symbol per session, at most."""
    return f"{ORDER_PREFIX}-{session:%Y%m%d}-{symbol}-{side}"


def assert_paper_account(base_url: str) -> None:
    """Refuse to run against anything but the Alpaca paper endpoint."""
    host = base_url.split("://", 1)[-1].split("/", 1)[0].lower()
    if host != PAPER_HOST:
        raise ExecutionError(f"refusing to trade: {host!r} is not the Alpaca paper endpoint")


def assert_account_is_manageable(account: AccountSnapshot, config: DefensiveCarryConfig) -> None:
    """Stop if the account holds anything this strategy did not put there.

    An unknown or short position means something else has traded the account.
    The safe response is to place no orders at all and report it.
    """
    allowed = set(config.all_symbols)
    foreign = sorted(s for s, q in account.positions.items() if s not in allowed and abs(q) > 0)
    if foreign:
        raise ExecutionError(f"account holds positions the strategy does not manage: {foreign}")
    if any(q < 0 for q in account.positions.values()):
        raise ExecutionError("account holds a short position; the strategy is long-only")
    if not account.equity > 0:
        raise ExecutionError("account equity is not positive")


def _floor(value: float, decimals: int = QTY_DECIMALS) -> float:
    """Round down to ``decimals`` places, returning a value with no float noise beyond them."""
    scale = 10**decimals
    return round(math.floor(value * scale + 1e-9) / scale, decimals)


def with_retries(
    call: Callable[[], Any],
    attempts: int = 4,
    wait: float = 3.0,
    sleep: Optional[Callable[[float], None]] = None,
) -> Any:
    """Run a read-only broker call, retrying transient failures.

    Only ever used for reads. An order placement is never retried here: its
    idempotency comes from the client order id, not from repetition.
    """
    pause = sleep or time.sleep
    for attempt in range(1, attempts + 1):
        try:
            return call()
        except RuntimeError as exc:
            if attempt == attempts:
                raise
            logger.warning("broker read failed (attempt %d of %d): %s", attempt, attempts, exc)
            pause(wait * attempt)
    raise AssertionError("unreachable")


# ---------------------------------------------------------------------- #
# Planning (pure)
# ---------------------------------------------------------------------- #
def plan_orders(
    targets: Mapping[str, float],
    account: AccountSnapshot,
    prices: Mapping[str, float],
    config: DefensiveCarryConfig,
) -> List[PlannedOrder]:
    """Orders that move the account to ``targets``. Sells are listed before buys.

    Sleeve names trade only when they are off target by more than the
    rebalance band, or when the target is zero (an exit is never skipped).
    The reserve is not driven by its weight: it absorbs whatever cash the
    sleeve trades leave over, and is sold only as far as needed to fund them.
    """
    allowed = set(config.all_symbols)
    unknown = sorted(set(targets) - allowed)
    if unknown:
        raise ExecutionError(f"targets contain symbols outside the universe: {unknown}")
    assert_account_is_manageable(account, config)
    total = sum(targets.values())
    if total > 1.0 + 1e-9 or any(w < 0 for w in targets.values()):
        raise ExecutionError("target weights must be non-negative and sum to at most 1")

    equity = account.equity
    sells: List[PlannedOrder] = []
    buys: List[PlannedOrder] = []

    def price_of(symbol: str) -> float:
        price = prices.get(symbol)
        if price is None or not price > 0:
            raise ExecutionError(f"no usable price for {symbol}")
        return float(price)

    # Sleeve names.
    for symbol in config.sleeve_symbols:
        held = float(account.positions.get(symbol, 0.0))
        target_weight = float(targets.get(symbol, 0.0))
        if held == 0.0 and target_weight == 0.0:
            continue
        price = price_of(symbol)
        if target_weight == 0.0:
            sells.append(PlannedOrder(symbol, "sell", held, price, "exit"))
            continue
        gap = target_weight * equity - held * price
        if abs(gap) < max(config.rebalance_band * equity, config.min_order_notional):
            continue
        if gap > 0:
            buys.append(PlannedOrder(symbol, "buy", _floor(gap / price), price, "rebalance"))
        else:
            qty = min(held, _floor(-gap / price))
            sells.append(PlannedOrder(symbol, "sell", qty, price, "rebalance"))

    # Reserve: the residual.
    reserve = config.reserve_symbol
    if reserve:
        held = float(account.positions.get(reserve, 0.0))
        cash_after = account.cash + sum(o.est_notional for o in sells) - sum(o.est_notional for o in buys)
        surplus = cash_after - config.cash_buffer * equity
        if float(targets.get(reserve, 0.0)) == 0.0:
            if held > 0:
                sells.append(PlannedOrder(reserve, "sell", held, price_of(reserve), "step_aside"))
        elif surplus < 0 and held > 0:
            price = price_of(reserve)
            # Sell a little extra so the buys are still covered if prices tick up.
            needed = -surplus + 0.0005 * equity
            qty = min(held, round(_floor(needed / price) + 10**-QTY_DECIMALS, QTY_DECIMALS))
            sells.append(PlannedOrder(reserve, "sell", qty, price, "fund"))
        elif surplus >= max(config.reserve_band * equity, config.min_order_notional):
            price = price_of(reserve)
            buys.append(PlannedOrder(reserve, "buy", _floor(surplus / price), price, "sweep"))

    # Whatever happens above, buys must fit in the cash the sells release.
    cash_available = account.cash + sum(o.est_notional for o in sells)
    buys = scale_buys_to_cash(buys, cash_available, equity, config)

    orders = [order for order in sells + buys if order.qty > 0]
    _check_plan(orders, account, config)
    return orders


def _check_plan(orders: Sequence[PlannedOrder], account: AccountSnapshot, config: DefensiveCarryConfig) -> None:
    allowed = set(config.all_symbols)
    seen = set()
    for order in orders:
        key = (order.symbol, order.side)
        if order.symbol not in allowed or order.side not in ("buy", "sell") or key in seen:
            raise ExecutionError(f"invalid or duplicate order in plan: {order}")
        seen.add(key)
        if order.est_notional > config.max_order_fraction * account.equity + 1e-6:
            raise ExecutionError(f"order exceeds the per-order limit: {order}")
        if order.side == "sell" and order.qty > account.positions.get(order.symbol, 0.0) + 1e-9:
            raise ExecutionError(f"sell exceeds the quantity held: {order}")
    cash_after = (
        account.cash
        + sum(o.est_notional for o in orders if o.side == "sell")
        - sum(o.est_notional for o in orders if o.side == "buy")
    )
    if cash_after < -1e-6:
        raise ExecutionError("plan would spend more cash than the account has")


def scale_buys_to_cash(
    buys: Sequence[PlannedOrder],
    cash: float,
    equity: float,
    config: DefensiveCarryConfig,
) -> List[PlannedOrder]:
    """Shrink buys pro rata so their total fits in settled cash minus the buffer."""
    budget = max(0.0, cash - config.cash_buffer * equity)
    wanted = sum(order.est_notional for order in buys)
    if wanted <= budget or wanted <= 0:
        return list(buys)
    ratio = budget / wanted
    scaled = [
        PlannedOrder(o.symbol, o.side, _floor(o.qty * ratio), o.est_price, o.reason) for o in buys
    ]
    return [order for order in scaled if order.est_notional >= config.min_order_notional]


# ---------------------------------------------------------------------- #
# Placing (broker)
# ---------------------------------------------------------------------- #
def read_account(manager: Any) -> AccountSnapshot:
    """Equity, cash and positions from the broker, validated."""
    info = manager.get_account_info()
    status = str(info.get("status", "")).upper()
    if status != "ACTIVE":
        raise ExecutionError(f"account status is {status or 'unknown'}, not ACTIVE")
    if info.get("trading_blocked") or info.get("account_blocked"):
        raise ExecutionError("account is blocked from trading")
    positions = {str(p["symbol"]): float(p["qty"]) for p in manager.get_positions()}
    return AccountSnapshot(equity=float(info["equity"]), cash=float(info["cash"]), positions=positions)


def session_order_ids(manager: Any, session: date, after_iso: str) -> List[str]:
    """Client order ids this strategy has already submitted for ``session``."""
    prefix = f"{ORDER_PREFIX}-{session:%Y%m%d}-"
    orders = manager.get_orders(status="all", limit=500, direction="desc", after=after_iso)
    return [o["client_order_id"] for o in orders if str(o.get("client_order_id", "")).startswith(prefix)]


def _order_to_dict(order: PlannedOrder, order_id: str, status: str, response: Any = None) -> Dict[str, Any]:
    record = order.to_dict()
    record.update(
        order_id=order_id,
        status=status,
        filled_qty=float(getattr(response, "filled_quantity", 0.0) or 0.0),
        filled_avg_price=getattr(response, "average_fill_price", None),
    )
    return record


def _place_and_wait(
    manager: Any,
    orders: Sequence[PlannedOrder],
    session: date,
    order_factory: Callable[..., Any],
    fill_timeout: float,
    poll_seconds: float,
    sleep: Callable[[float], None],
    clock: Callable[[], float],
) -> List[Dict[str, Any]]:
    placed = []
    for order in orders:
        request = order_factory(
            symbol=order.symbol,
            quantity=order.qty,
            side=order.side,
            order_type="market",
            time_in_force="day",
            client_order_id=client_order_id(session, order.symbol, order.side),
        )
        try:
            response = manager.place_order(request)
        except Exception as exc:  # the broker refused: record it and carry on with the rest
            logger.error("order refused: %s %s %s: %s", order.side, order.qty, order.symbol, exc)
            placed.append((order, "", "refused", None))
            continue
        logger.info("placed %s %.6f %s (%s)", order.side, order.qty, order.symbol, order.reason)
        placed.append((order, response.order_id, response.status, response))

    results = []
    deadline = clock() + fill_timeout
    for order, order_id, status, response in placed:
        while order_id and status not in _TERMINAL and clock() < deadline:
            sleep(poll_seconds)
            latest = manager.get_order_status(order_id)
            if latest is not None:
                status, response = latest.status, latest
        if order_id and status not in _TERMINAL:
            logger.error("%s %s not filled within %.0fs; cancelling", order.side, order.symbol, fill_timeout)
            manager.cancel_order(order_id)
            status = "cancel_requested"
        results.append(_order_to_dict(order, order_id, status, response))
    return results


def execute_plan(
    manager: Any,
    plan: Sequence[PlannedOrder],
    session: date,
    config: DefensiveCarryConfig,
    order_factory: Callable[..., Any],
    fill_timeout: float = 180.0,
    poll_seconds: float = 2.0,
    sleep: Optional[Callable[[float], None]] = None,
    clock: Callable[[], float] = time.monotonic,
    results: Optional[List[Dict[str, Any]]] = None,
) -> List[Dict[str, Any]]:
    """Place the plan: all sells, wait for them, then buys sized to the cash that arrived.

    Results are appended to ``results`` (the caller's list, if given) as each
    phase completes, so a failure part-way through still leaves a record of
    every order that reached the broker. A buy that had to be dropped because
    the cash did not arrive is recorded with status ``dropped``.
    """
    sells = [order for order in plan if order.side == "sell"]
    buys = [order for order in plan if order.side == "buy"]
    if results is None:
        results = []
    sleep = sleep or time.sleep
    if sells:
        results += _place_and_wait(manager, sells, session, order_factory, fill_timeout, poll_seconds, sleep, clock)
    if buys:
        account = with_retries(lambda: read_account(manager), sleep=sleep)
        sized = scale_buys_to_cash(buys, account.cash, account.equity, config)
        kept = {order.symbol for order in sized}
        results += _place_and_wait(manager, sized, session, order_factory, fill_timeout, poll_seconds, sleep, clock)
        results += [_order_to_dict(order, "", "dropped") for order in buys if order.symbol not in kept]
    return results
