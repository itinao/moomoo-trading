"""デモ口座に送った注文の取り消し。"""

from collections.abc import Callable
from contextlib import AbstractContextManager
from dataclasses import dataclass

from ..domain.account import Account, pick_demo_account
from ..domain.errors import TradeError
from ..domain.placed_order import PlacedOrder, find_sent
from ..domain.sending import SendRecord
from .ports import Broker, CancelObserver, SendLog


@dataclass(frozen=True)
class CancelService:
    """STOP ファイルがあっても動く。止めたいときほど取り消しが必要になるため。"""

    send_log: SendLog
    open_broker: Callable[[], AbstractContextManager[Broker]]

    def preview(self, id: str) -> PlacedOrder:
        record = find_sent(self.send_log.load(), id)
        with self.open_broker() as broker:
            return self._look_up(broker, pick_demo_account(broker.accounts()), record)

    def cancel(self, id: str, observer: CancelObserver) -> None:
        record = find_sent(self.send_log.load(), id)
        with self.open_broker() as broker:
            account = pick_demo_account(broker.accounts())
            placed = self._look_up(broker, account, record)
            observer.found(placed)
            placed.check_cancelable()
            broker.cancel_demo_order(account, record.order_id)
            # 取り消しより先に約定することがあるので、結果を見直す。
            try:
                observer.requested(self._look_up(broker, account, record))
            except TradeError as e:
                raise TradeError(f"取り消しは受け付けられましたが、結果を確認できません。{e}") from e

    def _look_up(self, broker: Broker, account: Account, record: SendRecord) -> PlacedOrder:
        state, filled_qty = broker.demo_order_state(account, record.order_id)
        return PlacedOrder(record.order, record.order_id, state, filled_qty)
