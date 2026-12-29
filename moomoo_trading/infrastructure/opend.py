"""OpenDを通してmoomoo証券につなぐ。SDKの型や値は、ここから外に出さない。"""

import socket
from contextlib import contextmanager

from ..domain.account import Account, Environment, Position
from ..domain.errors import TradeError
from ..domain.order import Order, Side
from .config import Config


@contextmanager
def open_broker(config: Config, market: str):
    """market は口座の絞り込み。"NONE" なら、すべての市場の口座を対象にする。"""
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
        filter_trdmarket=getattr(mm.TrdMarket, market),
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
        return [
            Account(row["acc_id"], environments[row["trd_env"]], row["sim_acc_type"], tuple(row["trdmarket_auth"]))
            for row in rows
            if row["trd_env"] in environments and row["acc_status"] != mm.TrdAccStatus.DISABLED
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
        if account.environment is not Environment.DEMO:
            raise TradeError("デモ口座ではないため発注しません")
        mm = self._mm
        rows = self._rows(self._ctx.place_order(
            price=float(order.price), qty=order.qty, code=order.code,
            trd_side=mm.TrdSide.BUY if order.side is Side.BUY else mm.TrdSide.SELL,
            order_type=mm.OrderType.NORMAL, time_in_force=mm.TimeInForce.DAY,
            # SDKの初期値は本番（REAL）。省略してはいけない。
            trd_env=mm.TrdEnv.SIMULATE, acc_id=account.id,
        ), "発注エラー")
        return str(rows[0]["order_id"])

    def _rows(self, response, error):
        ret, data = response
        if ret != self._mm.RET_OK:
            raise TradeError(f"{error}: {data}")
        return data.to_dict("records")


def _number(value):
    """SDKは値がないとき "N/A" を返す。NaN も値なしとして扱う。"""
    return value if isinstance(value, (int, float)) and value == value else None
