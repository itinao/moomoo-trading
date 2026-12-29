"""OpenDを通してmoomoo証券につなぐ。SDKの型や値は、ここから外に出さない。"""

import socket
from contextlib import contextmanager

from ..domain.account import Account, Environment, Position
from ..domain.errors import TradeError
from ..domain.order import Order, Side
from ..domain.placed_order import OrderState
from .config import Config

# 米国株を発注できるデモ口座の種類（SDKの SimAccType）。前にあるものを優先する。
DEMO_STOCK_KINDS = ("STOCK", "STOCK_AND_OPTION")

# SDKの OrderStatus との対応。ここにない値は UNKNOWN にする。
ORDER_STATES = {
    "UNSUBMITTED": OrderState.WORKING,
    "WAITING_SUBMIT": OrderState.WORKING,
    "SUBMITTING": OrderState.WORKING,
    "SUBMITTED": OrderState.WORKING,
    "FILLED_PART": OrderState.PARTIALLY_FILLED,
    "FILLED_ALL": OrderState.FILLED,
    "CANCELLING_PART": OrderState.CANCELLING,
    "CANCELLING_ALL": OrderState.CANCELLING,
    "CANCELLED_PART": OrderState.CANCELLED,
    "CANCELLED_ALL": OrderState.CANCELLED,
    "SUBMIT_FAILED": OrderState.FAILED,
    "FAILED": OrderState.FAILED,
    "DISABLED": OrderState.FAILED,
    "DELETED": OrderState.FAILED,
    "FILL_CANCELLED": OrderState.FAILED,
}


@contextmanager
def open_broker(config: Config):
    # OpenDがないと、SDKは接続を無限に試し続ける。先に確かめる。
    try:
        socket.create_connection((config.host, config.port), timeout=3).close()
    except OSError:
        raise TradeError(
            f"OpenDに接続できません（{config.host}:{config.port}）。起動してログインしてください"
        ) from None

    # 読み込むだけでログの書き出しが始まるので、使うときまで遅らせる。
    import moomoo as mm

    ctx = mm.OpenSecTradeContext(
        # NONE は絞り込みなし。初期値の HK だと、米国株の口座が一覧から漏れる。
        filter_trdmarket=mm.TrdMarket.NONE,
        host=config.host, port=config.port, security_firm=mm.SecurityFirm.FUTUJP,
    )
    try:
        yield MoomooBroker(mm, ctx)
    finally:
        ctx.close()


class MoomooBroker:
    def __init__(self, mm, ctx):
        self._mm = mm
        self._ctx = ctx

    def accounts(self) -> list[Account]:
        mm = self._mm
        environments = {mm.TrdEnv.REAL: Environment.REAL, mm.TrdEnv.SIMULATE: Environment.DEMO}
        rows = self._rows(self._ctx.get_acc_list(), "口座の一覧を取得できません")
        rows = [
            row for row in rows
            if row["trd_env"] in environments and row["acc_status"] != mm.TrdAccStatus.DISABLED
        ]
        rows.sort(key=lambda row: (row["trd_env"] != mm.TrdEnv.REAL, _demo_priority(row)))
        return [
            Account(
                id=row["acc_id"], environment=environments[row["trd_env"]], markets=tuple(row["trdmarket_auth"]),
                can_order_us_stock=mm.TrdMarket.US in row["trdmarket_auth"]
                and (row["trd_env"] == mm.TrdEnv.REAL or row["sim_acc_type"] in DEMO_STOCK_KINDS),
            )
            for row in rows
        ]

    def positions(self, account: Account) -> list[Position]:
        env = self._mm.TrdEnv.REAL if account.environment is Environment.REAL else self._mm.TrdEnv.SIMULATE
        rows = self._rows(self._ctx.position_list_query(trd_env=env, acc_id=account.id), "取得できません")
        return [
            Position(
                code=row["code"], name=row["stock_name"], currency=row["currency"],
                qty=_number(row["qty"]), average_cost=_number(row["average_cost"]),
                price=_number(row["nominal_price"]), market_value=_number(row["market_val"]),
                unrealized_pl=_number(row["unrealized_pl"]),
            )
            for row in rows
        ]

    def place_demo_order(self, account: Account, order: Order) -> str:
        _check_demo(account)
        mm = self._mm
        rows = self._rows(self._ctx.place_order(
            price=float(order.price), qty=order.qty, code=order.code,
            trd_side=mm.TrdSide.BUY if order.side is Side.BUY else mm.TrdSide.SELL,
            order_type=mm.OrderType.NORMAL, time_in_force=mm.TimeInForce.DAY,
            # SDKの初期値は本番（REAL）。省略してはいけない。
            trd_env=mm.TrdEnv.SIMULATE, acc_id=account.id,
        ), "発注エラー")
        return str(rows[0]["order_id"])

    def demo_order_state(self, account: Account, order_id: str) -> tuple[OrderState, float]:
        _check_demo(account)
        rows = self._rows(self._ctx.order_list_query(
            order_id=order_id, trd_env=self._mm.TrdEnv.SIMULATE, acc_id=account.id, refresh_cache=True,
        ), "注文の状態を取得できません")
        for row in rows:
            if str(row["order_id"]) == order_id:
                return ORDER_STATES.get(row["order_status"], OrderState.UNKNOWN), row["dealt_qty"]
        raise TradeError(f"注文番号 {order_id} がデモ口座に見つかりません。moomooアプリで確認してください")

    def cancel_demo_order(self, account: Account, order_id: str) -> None:
        _check_demo(account)
        mm = self._mm
        # 取り消しでは数量と価格は使われないが、SDKの引数としては必須。
        self._rows(self._ctx.modify_order(
            modify_order_op=mm.ModifyOrderOp.CANCEL, order_id=order_id, qty=0, price=0,
            trd_env=mm.TrdEnv.SIMULATE, acc_id=account.id,
        ), "取り消しエラー")

    def _rows(self, response, error):
        ret, data = response
        if ret != self._mm.RET_OK:
            raise TradeError(f"{error}: {data}")
        return data.to_dict("records")


def _demo_priority(row):
    kind = row["sim_acc_type"]
    return DEMO_STOCK_KINDS.index(kind) if kind in DEMO_STOCK_KINDS else len(DEMO_STOCK_KINDS)


def _check_demo(account):
    if account.environment is not Environment.DEMO:
        raise TradeError("デモ口座ではないため中止しました")


def _number(value):
    """SDKは値がないとき "N/A" を返す。NaN も値なしとして扱う。"""
    return value if isinstance(value, (int, float)) and value == value else None
