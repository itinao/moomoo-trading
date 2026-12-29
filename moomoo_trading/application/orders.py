"""注文の確認と、デモ口座への発注。"""

from collections.abc import Callable
from contextlib import AbstractContextManager
from dataclasses import dataclass
from datetime import datetime

from ..domain.account import Account, pick_demo_account
from ..domain.errors import TradeError
from ..domain.order import Order
from ..domain.sending import OrderLimits, OrderPlan, SendEvent, plan_orders
from .ports import Broker, OrderSource, SendLog, SendObserver


@dataclass(frozen=True)
class OrderService:
    limits: OrderLimits
    order_source: OrderSource
    send_log: SendLog
    is_stopped: Callable[[], bool]
    open_broker: Callable[[], AbstractContextManager[Broker]]

    def preview(self) -> OrderPlan:
        """発注せずに内容を確かめる。OpenDにもつながない。"""
        return plan_orders(self.limits, self.order_source.load(), self.send_log.load(), datetime.now().date())

    def send(self, observer: SendObserver, confirmation_code: str | None = None) -> None:
        """confirmation_code を渡すと、確認したときと注文が違えば送らない。"""
        self._check_stop()
        with self.send_log.lock():
            # 送信記録は、ほかの発注処理が動いていない状態で読む。
            plan = self.preview()
            if confirmation_code is not None and confirmation_code != plan.confirmation_code:
                raise TradeError("確認したときと注文の内容が違うため発注しません。もう一度内容を確かめてください")
            observer.planned(plan)
            if not plan.new_orders:
                return
            with self.open_broker() as broker:
                account = pick_demo_account(broker.accounts())
                observer.account_selected(account)
                for order in plan.new_orders:
                    observer.accepted(order, self._send_one(broker, account, order))

    def _send_one(self, broker: Broker, account: Account, order: Order) -> str:
        self._check_stop()
        # 記録してから送る。逆にすると、途中で落ちたときに二重発注になる。
        self.send_log.append(SendEvent.SENDING, order)
        try:
            order_id = broker.place_demo_order(account, order)
        except Exception as e:
            reason = str(e) if isinstance(e, TradeError) else f"{type(e).__name__}: {e}"
            self.send_log.append(SendEvent.ERROR, order, message=reason)
            raise TradeError(
                f"{order.id}: {reason}\n残りの注文を中止しました。この注文は届いている可能性があります。"
                "moomooアプリで確認し、送り直すなら新しい id を付けてください"
            ) from e
        self.send_log.append(SendEvent.SENT, order, order_id=order_id)
        return order_id

    def _check_stop(self):
        if self.is_stopped():
            raise TradeError("STOP ファイルがあるため発注しません")
