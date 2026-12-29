"""送った注文の、いまの状態。取り消せるかもここで決める。"""

from dataclasses import dataclass
from enum import Enum

from .errors import TradeError
from .order import Order
from .sending import SendEvent, SendRecord


class OrderState(Enum):
    WORKING = "約定待ち"
    PARTIALLY_FILLED = "一部約定"
    FILLED = "全部約定"
    CANCELLING = "取り消し中"
    CANCELLED = "取り消し済み"
    FAILED = "失効または失敗"
    UNKNOWN = "不明"


# 状態が不明な注文は、残っている可能性があるので取り消しを試せるようにする。
CANCELABLE = {OrderState.WORKING, OrderState.PARTIALLY_FILLED, OrderState.UNKNOWN}


@dataclass(frozen=True)
class PlacedOrder:
    order: Order
    order_id: str
    state: OrderState
    filled_qty: float

    def check_cancelable(self):
        if self.state not in CANCELABLE:
            raise TradeError(f"{self.order.id}: 状態が「{self.state.value}」のため取り消せません")


def find_sent(records: list[SendRecord], id: str) -> SendRecord:
    """受け付けられた注文の記録を探す。"""
    found = [record for record in records if record.order.id == id]
    if not found:
        raise TradeError(f"{id}: 送信記録にありません")
    for record in found:
        if record.event is SendEvent.SENT and record.order_id:
            return record
    raise TradeError(f"{id}: 注文番号が記録されていません。届いている可能性があるので、moomooアプリで確認してください")
