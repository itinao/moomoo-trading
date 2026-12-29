"""テスト共通の部品。擬似的な接続を使い、OpenDにも口座にも接続しない。"""

import csv
import inspect
from contextlib import contextmanager

import moomoo as mm
import pandas as pd
import pytest

from moomoo_trading import cli
from moomoo_trading.bootstrap import App
from moomoo_trading.infrastructure.opend import MoomooBroker

HEADER = "id,code,side,qty,price\n"
CONFIG = """
[limits]
max_order_usd = 500
max_daily_buy_usd = 1000
[opend]
host = "127.0.0.1"
port = 11111
"""


def account(acc_id, env=mm.TrdEnv.SIMULATE, sim="STOCK", markets=("US",), status="ACTIVE"):
    return {"acc_id": acc_id, "trd_env": env, "sim_acc_type": sim,
            "trdmarket_auth": list(markets), "acc_status": status}


class FakeContext:
    def __init__(self):
        self.accounts = [account(11110001, mm.TrdEnv.REAL, "N/A"), account(22220002)]
        self.calls = []
        self.position_calls = []
        self.positions = {}
        self.on_place = lambda kwargs: None
        self.status, self.dealt_qty = "SUBMITTED", 0.0
        self.cancels = []
        self.on_cancel = self.mark_cancelled

    def mark_cancelled(self):
        self.status = "CANCELLED_ALL"

    def order_list_query(self, **kwargs):
        inspect.signature(mm.OpenSecTradeContext.order_list_query).bind(None, **kwargs)
        assert kwargs["trd_env"] == mm.TrdEnv.SIMULATE
        rows = [{"order_id": "X1", "order_status": self.status, "dealt_qty": self.dealt_qty}]
        return mm.RET_OK, pd.DataFrame(rows if self.status else [])

    def modify_order(self, **kwargs):
        inspect.signature(mm.OpenSecTradeContext.modify_order).bind(None, **kwargs)
        self.cancels.append(kwargs)
        return self.on_cancel() or (mm.RET_OK, pd.DataFrame([{"order_id": kwargs["order_id"]}]))

    def get_acc_list(self):
        return mm.RET_OK, pd.DataFrame(self.accounts)

    def place_order(self, **kwargs):
        inspect.signature(mm.OpenSecTradeContext.place_order).bind(None, **kwargs)
        self.calls.append(kwargs)
        result = self.on_place(kwargs)
        return result or (mm.RET_OK, pd.DataFrame([{"order_id": f"X{len(self.calls)}"}]))

    def position_list_query(self, **kwargs):
        inspect.signature(mm.OpenSecTradeContext.position_list_query).bind(None, **kwargs)
        self.position_calls.append(kwargs)
        return self.positions.get(kwargs["acc_id"], (mm.RET_OK, pd.DataFrame()))


@pytest.fixture
def ctx():
    return FakeContext()


class Workspace:
    """一時フォルダーの中でコマンドを動かす。"""

    def __init__(self, base_dir, ctx):
        self.base_dir, self.ctx, self.connections = base_dir, ctx, 0
        self.config_file = base_dir / "config.toml"
        self.orders_file = base_dir / "orders.csv"
        self.sent_file = base_dir / "sent_orders.csv"
        self.stop_file = base_dir / "STOP"
        self.config_file.write_text(CONFIG)
        self.app = App(base_dir, self.fake_broker)

    @contextmanager
    def fake_broker(self, config, market):
        self.connections += 1
        yield MoomooBroker(mm, self.ctx)

    def main(self, args):
        return cli.main(args, self.app)

    def write_orders(self, *lines):
        self.orders_file.write_text(HEADER + "".join(line + "\n" for line in lines))

    def events(self):
        with self.sent_file.open(newline="") as f:
            return [(row["event"], row["id"]) for row in csv.DictReader(f)]


@pytest.fixture
def trade(tmp_path, ctx):
    return Workspace(tmp_path, ctx)


@pytest.fixture
def sent(trade):
    trade.write_orders("a,US.AAPL,BUY,2,100")
    assert trade.main(["order", "--send"]) == 0
    return trade
