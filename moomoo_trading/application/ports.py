"""アプリケーション層が外側に求める機能。実装はインフラ層と画面にある。"""

from contextlib import AbstractContextManager
from typing import Protocol

from ..domain.account import Account, Position
from ..domain.order import Order
from ..domain.sending import OrderPlan, SendEvent, SendRecord


class Broker(Protocol):
    def accounts(self) -> list[Account]: ...

    def positions(self, account: Account) -> list[Position]: ...

    def place_demo_order(self, account: Account, order: Order) -> str:
        """デモ口座に発注し、注文番号を返す。失敗すれば例外を投げる。"""


class OrderSource(Protocol):
    def load(self) -> list[Order]: ...


class SendLog(Protocol):
    def lock(self) -> AbstractContextManager[None]:
        """同時に2つの発注処理が動かないようにする。"""

    def load(self) -> list[SendRecord]: ...

    def append(self, event: SendEvent, order: Order, order_id: str = "", message: str = "") -> None:
        """書き終えてから戻る。"""


class SendObserver(Protocol):
    def planned(self, plan: OrderPlan) -> None: ...

    def account_selected(self, account: Account) -> None: ...

    def accepted(self, order: Order, order_id: str) -> None: ...
