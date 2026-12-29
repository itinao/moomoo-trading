"""ドメインのルールのテスト。ファイルにもSDKにも依存しない。"""

from datetime import date, datetime
from decimal import Decimal

import pytest

from moomoo_trading.domain.account import Account, Environment, pick_demo_account
from moomoo_trading.domain.errors import TradeError
from moomoo_trading.domain.order import Order, Side
from moomoo_trading.domain.sending import OrderLimits, SendEvent, SendRecord, plan_orders

TODAY = date(2026, 12, 29)
LIMITS = OrderLimits(Decimal(500), Decimal(1000))


def order(id="a", code="US.AAPL", side=Side.BUY, qty=1, price="100"):
    return Order(id, code, side, qty, Decimal(price))


@pytest.mark.parametrize("bad", [
    {"id": ""}, {"code": "JP.7203"}, {"qty": 0}, {"price": "0"}, {"price": "NaN"}, {"price": "1.001"},
])
def test_invalid_order_cannot_exist(bad):
    with pytest.raises(TradeError):
        order(**bad)


def test_sub_dollar_tick():
    assert order(price="0.1234").amount == Decimal("0.1234")
    with pytest.raises(TradeError):
        order(price="0.12345")


def test_plan_skips_recorded_ids_and_counts_failed_buys():
    old = order("old", qty=5)
    records = [SendRecord(datetime(2026, 12, 29, 9), event, old) for event in (SendEvent.SENDING, SendEvent.ERROR)]
    plan = plan_orders(LIMITS, [old, order("new")], records, TODAY)
    assert [o.id for o in plan.new_orders] == ["new"]
    assert plan.daily_buy_usd == 600


def test_sell_is_allowed_after_daily_buy_limit():
    records = [SendRecord(datetime(2026, 12, 29, 9), SendEvent.SENDING, order(str(i), qty=5)) for i in range(2)]
    assert plan_orders(LIMITS, [order("s", side=Side.SELL)], records, TODAY).new_orders
    with pytest.raises(TradeError):
        plan_orders(LIMITS, [order("b", price="0.01")], records, TODAY)


def test_pick_demo_account_prefers_stock_and_never_real():
    real = Account(1, Environment.REAL, "STOCK", ("US",))
    both = Account(2, Environment.DEMO, "STOCK_AND_OPTION", ("US",))
    stock = Account(3, Environment.DEMO, "STOCK", ("US",))
    assert pick_demo_account([real, both, stock]) is stock
    assert pick_demo_account([real, both]) is both
    with pytest.raises(TradeError):
        pick_demo_account([real])
