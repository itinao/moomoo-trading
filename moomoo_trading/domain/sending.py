"""発注してよいかを決めるルール。上限額と、二重発注の防止。"""

import hashlib
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum

from .errors import TradeError
from .order import Order, Side


@dataclass(frozen=True)
class OrderLimits:
    max_order_usd: Decimal
    max_daily_buy_usd: Decimal

    def __post_init__(self):
        for name in ("max_order_usd", "max_daily_buy_usd"):
            value = getattr(self, name)
            if type(value) is not Decimal or not value.is_finite() or value <= 0:
                raise TradeError(f"{name} は0より大きい数値です: {value}")


class SendEvent(StrEnum):
    SENDING = "SENDING"  # これから送る。送信の前に必ず記録する
    SENT = "SENT"        # 受け付けられた。約定したとは限らない
    ERROR = "ERROR"      # エラーが返った。届いている可能性は残る


@dataclass(frozen=True)
class SendRecord:
    time: datetime
    event: SendEvent
    order: Order
    order_id: str = ""
    message: str = ""


@dataclass(frozen=True)
class OrderPlan:
    orders: tuple[Order, ...]
    new_orders: tuple[Order, ...]
    daily_buy_usd: Decimal  # 今回の分を含む、今日の買い合計
    limits: OrderLimits

    @property
    def confirmation_code(self) -> str:
        """送る注文が、確認したときと同じかを見分ける値。"""
        text = repr([(o.id, o.code, str(o.side), o.qty, str(o.price)) for o in self.new_orders])
        return hashlib.sha256(text.encode()).hexdigest()[:12]


def plan_orders(limits: OrderLimits, orders: list[Order], records: list[SendRecord], today: date) -> OrderPlan:
    """まだ送っていない注文を選ぶ。1件でもルールに反すれば、全体を止める。"""
    ids = [order.id for order in orders]
    duplicated = sorted({i for i in ids if ids.count(i) > 1})
    if duplicated:
        raise TradeError(f"id が重複しています: {', '.join(duplicated)}")

    recorded_ids = {record.order.id for record in records}
    new_orders = tuple(order for order in orders if order.id not in recorded_ids)
    for order in new_orders:
        if order.amount > limits.max_order_usd:
            raise TradeError(
                f"{order.id}: {order.amount:,.2f}ドルは、1注文の上限{limits.max_order_usd:,}ドルを超えています"
            )

    # エラーになった注文も、届いている可能性があるので合計に入れる。
    sent_today = [r.order for r in records if r.event is SendEvent.SENDING and r.time.date() == today]
    new_buys = [order for order in new_orders if order.side is Side.BUY]
    buys = [order for order in sent_today if order.side is Side.BUY] + new_buys
    total = sum((order.amount for order in buys), Decimal(0))
    if new_buys and total > limits.max_daily_buy_usd:
        raise TradeError(
            f"今日の買い合計が{total:,.2f}ドルになり、上限{limits.max_daily_buy_usd:,}ドルを超えます"
        )
    return OrderPlan(tuple(orders), new_orders, total, limits)
