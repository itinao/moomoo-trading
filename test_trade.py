"""擬似的な接続を使うテスト。OpenDにも口座にも接続しない。"""

import csv
import inspect
import socket
from contextlib import contextmanager
from datetime import datetime, timedelta

import moomoo as mm
import pandas as pd
import pytest

import trade

HEADER = "id,code,side,qty,price\n"
CONFIG = """
[limits]
max_order_usd = 500
max_daily_buy_usd = 1000
[opend]
host = "127.0.0.1"
port = 11111
"""
REAL_OPEN_CONTEXT = trade.open_context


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


@pytest.fixture(autouse=True)
def ctx(tmp_path, monkeypatch):
    fake = FakeContext()

    @contextmanager
    def fake_open(config, market_name):
        yield mm, fake

    monkeypatch.setattr(trade, "open_context", fake_open)
    for name, file in (("CONFIG_FILE", "config.toml"), ("ORDERS_FILE", "orders.csv"), ("SENT_FILE", "sent_orders.csv"), ("STOP_FILE", "STOP")):
        monkeypatch.setattr(trade, name, tmp_path / file)
    trade.CONFIG_FILE.write_text(CONFIG)
    return fake


def write_orders(*lines):
    trade.ORDERS_FILE.write_text(HEADER + "".join(line + "\n" for line in lines))


def events():
    with trade.SENT_FILE.open(newline="") as f:
        return [(row["event"], row["id"]) for row in csv.DictReader(f)]


def test_preview_does_not_connect_or_record(monkeypatch, capsys):
    monkeypatch.setattr(trade, "open_context", lambda *_: pytest.fail("接続した"))
    write_orders("a,US.AAPL,BUY,1,100")
    assert trade.main(["order"]) == 0
    assert "発注していません" in capsys.readouterr().out
    assert not trade.SENT_FILE.exists()


def test_send_uses_demo_account_and_limit_day_order(ctx):
    write_orders("a,US.AAPL,BUY,2,100.50", "b,US.KO,SELL,1,50")
    assert trade.main(["order", "--send"]) == 0
    assert [c["trd_env"] for c in ctx.calls] == [mm.TrdEnv.SIMULATE] * 2
    assert [c["acc_id"] for c in ctx.calls] == [22220002] * 2
    assert [c["trd_side"] for c in ctx.calls] == [mm.TrdSide.BUY, mm.TrdSide.SELL]
    first = ctx.calls[0]
    assert (first["code"], first["qty"], first["price"]) == ("US.AAPL", 2, 100.5)
    assert first["order_type"] == mm.OrderType.NORMAL
    assert first["time_in_force"] == mm.TimeInForce.DAY
    assert events() == [("SENDING", "a"), ("SENT", "a"), ("SENDING", "b"), ("SENT", "b")]


def test_recorded_before_sending(ctx):
    write_orders("a,US.AAPL,BUY,1,100")
    seen = []
    ctx.on_place = lambda kwargs: seen.extend(events())
    trade.main(["order", "--send"])
    assert seen == [("SENDING", "a")]


def test_same_id_is_not_sent_twice(ctx):
    write_orders("a,US.AAPL,BUY,1,100")
    trade.main(["order", "--send"])
    write_orders("a,US.AAPL,BUY,1,100", "b,US.KO,BUY,1,50")
    assert trade.main(["order", "--send"]) == 0
    assert [c["code"] for c in ctx.calls] == ["US.AAPL", "US.KO"]


def raise_error(kwargs):
    raise RuntimeError("切断")


@pytest.mark.parametrize("failure", [lambda kwargs: (mm.RET_ERROR, "timeout\nretry"), raise_error])
def test_error_stops_the_rest_and_is_not_resent(ctx, failure):
    write_orders("a,US.AAPL,BUY,1,100", "b,US.KO,BUY,1,50")
    ctx.on_place = failure
    assert trade.main(["order", "--send"]) == 1
    assert events() == [("SENDING", "a"), ("ERROR", "a")]
    ctx.on_place = lambda kwargs: None
    assert trade.main(["order", "--send"]) == 0
    assert [c["code"] for c in ctx.calls] == ["US.AAPL", "US.KO"]


def test_stop_file_blocks_sending(ctx):
    write_orders("a,US.AAPL,BUY,1,100")
    trade.STOP_FILE.touch()
    assert trade.main(["order", "--send"]) == 1
    assert ctx.calls == []


def test_stop_file_created_midway(ctx):
    write_orders("a,US.AAPL,BUY,1,100", "b,US.KO,BUY,1,50")
    ctx.on_place = lambda kwargs: trade.STOP_FILE.touch()
    assert trade.main(["order", "--send"]) == 1
    assert events() == [("SENDING", "a"), ("SENT", "a")]


@pytest.mark.parametrize("lines, ok", [
    (["a,US.X,BUY,5,100"], True),
    (["a,US.X,BUY,1,500.01"], False),
    (["a,US.X,SELL,1,500.01"], False),
    (["a,US.X,BUY,1,500", "b,US.X,BUY,1,500"], True),
    (["a,US.X,BUY,1,500", "b,US.X,BUY,1,500", "c,US.X,BUY,1,0.01"], False),
    (["a,US.X,BUY,1,500", "b,US.X,BUY,1,500", "c,US.X,SELL,1,500"], True),
])
def test_limits(ctx, lines, ok):
    write_orders(*lines)
    assert trade.main(["order", "--send"]) == (0 if ok else 1)
    assert len(ctx.calls) == (len(lines) if ok else 0)


def test_limits_come_from_config(ctx):
    trade.CONFIG_FILE.write_text(CONFIG.replace("= 500", "= 99.99"))
    write_orders("a,US.AAPL,BUY,1,100")
    assert trade.main(["order", "--send"]) == 1
    trade.CONFIG_FILE.write_text(CONFIG.replace("= 500", "= 100.00"))
    assert trade.main(["order", "--send"]) == 0
    assert len(ctx.calls) == 1


@pytest.mark.parametrize("old, new", [
    ("max_order_usd = 500", ""), ("max_daily_buy_usd", "max_daily_usd"), ("= 500", "= 0"),
    ("= 500", "= -1"), ("= 500", "= nan"), ("= 500", "= inf"), ("= 500", '= "500"'),
    ("= 500", "= true"), ("= 500", "="), ("[opend]", "[other]"), ("11111", "0"), (CONFIG, "limits = 1"),
])
def test_bad_config_blocks_sending(ctx, old, new):
    trade.CONFIG_FILE.write_text(CONFIG.replace(old, new))
    write_orders("a,US.AAPL,BUY,1,100")
    assert trade.main(["order", "--send"]) == 1
    assert ctx.calls == []


def test_missing_config_blocks_sending(ctx, capsys):
    trade.CONFIG_FILE.unlink()
    write_orders("a,US.AAPL,BUY,1,100")
    assert trade.main(["order", "--send"]) == 1
    assert ctx.calls == []
    assert "config.example.toml" in capsys.readouterr().err


def test_example_config_is_valid():
    trade.load_config(trade.BASE_DIR / "config.example.toml")


@pytest.mark.parametrize("days_ago, expected", [(0, 1), (1, 0)])
def test_daily_total_counts_errors_of_today_only(ctx, days_ago, expected):
    time = (datetime.now() - timedelta(days=days_ago)).isoformat(timespec="seconds")
    trade.SENT_FILE.write_text(
        ",".join(trade.SENT_FIELDS) + "\n"
        + f"{time},SENDING,old,US.X,BUY,10,100,,\n{time},ERROR,old,US.X,BUY,10,100,,timeout\n"
    )
    write_orders("a,US.AAPL,BUY,1,100")
    assert trade.main(["order", "--send"]) == expected
    assert len(ctx.calls) == 1 - expected


@pytest.mark.parametrize("line", [
    ",US.AAPL,BUY,1,100", "a,JP.7203,BUY,1,100", "a,AAPL,BUY,1,100", "a,US.AAPL,buy,1,100",
    "a,US.AAPL,BUY,0,100", "a,US.AAPL,BUY,-1,100", "a,US.AAPL,BUY,1.5,100", "a,US.AAPL,BUY,1,0",
    "a,US.AAPL,BUY,1,-5", "a,US.AAPL,BUY,1,NaN", "a,US.AAPL,BUY,1,Infinity", "a,US.AAPL,BUY,1,abc",
    "a,US.AAPL,BUY,1,100.001", "a,US.AAPL,BUY,1", "a,US.AAPL,BUY,1,100,extra",
])
def test_one_bad_line_blocks_everything(ctx, line):
    write_orders("ok,US.KO,BUY,1,50", line)
    assert trade.main(["order", "--send"]) == 1
    assert ctx.calls == []


def test_duplicate_id_in_orders(ctx):
    write_orders("a,US.AAPL,BUY,1,100", "a,US.KO,BUY,1,50")
    assert trade.main(["order", "--send"]) == 1
    assert ctx.calls == []


@pytest.mark.parametrize("text", [
    "garbage\n",
    ",".join(trade.SENT_FIELDS) + "\n2026-12-28T10:00:00,SENDING,a,US.X",
    ",".join(trade.SENT_FIELDS) + "\n2026-12-28T10:00:00,SENDING,a,US.X\n",
])
def test_broken_record_blocks_sending(ctx, text):
    trade.SENT_FILE.write_text(text)
    write_orders("b,US.AAPL,BUY,1,100")
    assert trade.main(["order", "--send"]) == 1
    assert ctx.calls == []


def test_concurrent_send_is_blocked(ctx):
    write_orders("a,US.AAPL,BUY,1,100")
    with trade.sending_lock(trade.SENT_FILE):
        assert trade.main(["order", "--send"]) == 1
    assert ctx.calls == []


@pytest.mark.parametrize("accounts", [
    [account(1, mm.TrdEnv.REAL, "STOCK")],
    [account(2, sim="OPTION")],
    [account(3, markets=["HK"])],
    [account(4, status="DISABLED")],
])
def test_no_suitable_demo_account(ctx, accounts):
    ctx.accounts = accounts
    write_orders("a,US.AAPL,BUY,1,100")
    assert trade.main(["order", "--send"]) == 1
    assert ctx.calls == []
    assert not trade.SENT_FILE.exists()


def test_positions_shows_both_and_continues_after_error(ctx, capsys):
    ctx.positions = {
        11110001: (mm.RET_ERROR, "権限なし"),
        22220002: (mm.RET_OK, pd.DataFrame([{
            "code": "US.AAPL", "stock_name": "Apple", "qty": 1200.0, "average_cost": "N/A",
            "nominal_price": 110.5, "market_val": 1105.0, "unrealized_pl": -3.25, "currency": "USD",
        }])),
    }
    assert trade.main(["positions"]) == 1
    out = capsys.readouterr().out
    assert "本番 ****0001" in out and "権限なし" in out
    assert "デモ ****0002" in out and "11110001" not in out
    assert "数量 1,200  平均取得単価 -  現在値 110.5" in out and "含み損益 -3.25" in out
    assert [c["trd_env"] for c in ctx.position_calls] == [mm.TrdEnv.REAL, mm.TrdEnv.SIMULATE]


@pytest.mark.parametrize("args", [
    ["order", "--env", "real"], ["order", "--account", "real"], ["positions", "--env", "real"],
])
def test_no_account_switch(args):
    with pytest.raises(SystemExit):
        trade.main(args)


def test_opend_not_running(monkeypatch, capsys):
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        trade.CONFIG_FILE.write_text(CONFIG.replace("11111", str(s.getsockname()[1])))
        monkeypatch.setattr(trade, "open_context", REAL_OPEN_CONTEXT)
        assert trade.main(["positions"]) == 1
    assert "OpenDに接続できません" in capsys.readouterr().err


def test_sdk_accepts_the_markets_we_use():
    for market in (mm.TrdMarket.NONE, mm.TrdMarket.US):
        assert mm.common.constant.TRADE.check_mkt_envtype(market, mm.TrdEnv.SIMULATE)
    assert mm.common.constant.TRADE.check_mkt_envtype(mm.TrdMarket.NONE, mm.TrdEnv.REAL)
