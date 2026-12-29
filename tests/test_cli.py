"""コマンドを通したテスト。"""

import socket
from datetime import datetime, timedelta
from pathlib import Path

import moomoo as mm
import pandas as pd
import pytest

from conftest import CONFIG, account
from moomoo_trading import cli
from moomoo_trading.bootstrap import App
from moomoo_trading.infrastructure.config import load_config
from moomoo_trading.infrastructure.csv_files import SENT_FIELDS, CsvSendLog

ROOT = Path(__file__).resolve().parent.parent

def test_preview_does_not_connect_or_record(trade, capsys):
    trade.write_orders("a,US.AAPL,BUY,1,100")
    assert trade.main(["order"]) == 0
    assert "発注していません" in capsys.readouterr().out
    assert not trade.sent_file.exists()
    assert trade.connections == 0


def test_send_uses_demo_account_and_limit_day_order(trade, ctx):
    trade.write_orders("a,US.AAPL,BUY,2,100.50", "b,US.KO,SELL,1,50")
    assert trade.main(["order", "--send"]) == 0
    assert [c["trd_env"] for c in ctx.calls] == [mm.TrdEnv.SIMULATE] * 2
    assert [c["acc_id"] for c in ctx.calls] == [22220002] * 2
    assert [c["trd_side"] for c in ctx.calls] == [mm.TrdSide.BUY, mm.TrdSide.SELL]
    first = ctx.calls[0]
    assert (first["code"], first["qty"], first["price"]) == ("US.AAPL", 2, 100.5)
    assert first["order_type"] == mm.OrderType.NORMAL
    assert first["time_in_force"] == mm.TimeInForce.DAY
    assert trade.events() == [("SENDING", "a"), ("SENT", "a"), ("SENDING", "b"), ("SENT", "b")]


def test_recorded_before_sending(trade, ctx):
    trade.write_orders("a,US.AAPL,BUY,1,100")
    seen = []
    ctx.on_place = lambda kwargs: seen.extend(trade.events())
    trade.main(["order", "--send"])
    assert seen == [("SENDING", "a")]


def test_same_id_is_not_sent_twice(trade, ctx):
    trade.write_orders("a,US.AAPL,BUY,1,100")
    trade.main(["order", "--send"])
    trade.write_orders("a,US.AAPL,BUY,1,100", "b,US.KO,BUY,1,50")
    assert trade.main(["order", "--send"]) == 0
    assert [c["code"] for c in ctx.calls] == ["US.AAPL", "US.KO"]


def raise_error(kwargs):
    raise RuntimeError("切断")


@pytest.mark.parametrize("failure", [lambda kwargs: (mm.RET_ERROR, "timeout\nretry"), raise_error])
def test_error_stops_the_rest_and_is_not_resent(trade, ctx, failure):
    trade.write_orders("a,US.AAPL,BUY,1,100", "b,US.KO,BUY,1,50")
    ctx.on_place = failure
    assert trade.main(["order", "--send"]) == 1
    assert trade.events() == [("SENDING", "a"), ("ERROR", "a")]
    ctx.on_place = lambda kwargs: None
    assert trade.main(["order", "--send"]) == 0
    assert [c["code"] for c in ctx.calls] == ["US.AAPL", "US.KO"]


def test_stop_file_blocks_sending(trade, ctx):
    trade.write_orders("a,US.AAPL,BUY,1,100")
    trade.stop_file.touch()
    assert trade.main(["order", "--send"]) == 1
    assert ctx.calls == []


def test_stop_file_created_midway(trade, ctx):
    trade.write_orders("a,US.AAPL,BUY,1,100", "b,US.KO,BUY,1,50")
    ctx.on_place = lambda kwargs: trade.stop_file.touch()
    assert trade.main(["order", "--send"]) == 1
    assert trade.events() == [("SENDING", "a"), ("SENT", "a")]


@pytest.mark.parametrize("lines, ok", [
    (["a,US.X,BUY,5,100"], True),
    (["a,US.X,BUY,1,500.01"], False),
    (["a,US.X,SELL,1,500.01"], False),
    (["a,US.X,BUY,1,500", "b,US.X,BUY,1,500"], True),
    (["a,US.X,BUY,1,500", "b,US.X,BUY,1,500", "c,US.X,BUY,1,0.01"], False),
    (["a,US.X,BUY,1,500", "b,US.X,BUY,1,500", "c,US.X,SELL,1,500"], True),
])
def test_limits(trade, ctx, lines, ok):
    trade.write_orders(*lines)
    assert trade.main(["order", "--send"]) == (0 if ok else 1)
    assert len(ctx.calls) == (len(lines) if ok else 0)


def test_limits_come_from_config(trade, ctx):
    trade.config_file.write_text(CONFIG.replace("= 500", "= 99.99"))
    trade.write_orders("a,US.AAPL,BUY,1,100")
    assert trade.main(["order", "--send"]) == 1
    trade.config_file.write_text(CONFIG.replace("= 500", "= 100.00"))
    assert trade.main(["order", "--send"]) == 0
    assert len(ctx.calls) == 1


@pytest.mark.parametrize("old, new", [
    ("max_order_usd = 500", ""), ("max_daily_buy_usd", "max_daily_usd"), ("= 500", "= 0"),
    ("= 500", "= -1"), ("= 500", "= nan"), ("= 500", "= inf"), ("= 500", '= "500"'),
    ("= 500", "= true"), ("= 500", "="), ("[opend]", "[other]"), ("11111", "0"), (CONFIG, "limits = 1"),
])
def test_bad_config_blocks_sending(trade, ctx, old, new):
    trade.config_file.write_text(CONFIG.replace(old, new))
    trade.write_orders("a,US.AAPL,BUY,1,100")
    assert trade.main(["order", "--send"]) == 1
    assert ctx.calls == []


def test_missing_config_blocks_sending(trade, ctx, capsys):
    trade.config_file.unlink()
    trade.write_orders("a,US.AAPL,BUY,1,100")
    assert trade.main(["order", "--send"]) == 1
    assert ctx.calls == []
    assert "config.example.toml" in capsys.readouterr().err


def test_example_config_is_valid():
    load_config(ROOT / "config.example.toml")


@pytest.mark.parametrize("days_ago, expected", [(0, 1), (1, 0)])
def test_daily_total_counts_errors_of_today_only(trade, ctx, days_ago, expected):
    time = (datetime.now() - timedelta(days=days_ago)).isoformat(timespec="seconds")
    trade.sent_file.write_text(
        ",".join(SENT_FIELDS) + "\n"
        + f"{time},SENDING,old,US.X,BUY,10,100,,\n{time},ERROR,old,US.X,BUY,10,100,,timeout\n"
    )
    trade.write_orders("a,US.AAPL,BUY,1,100")
    assert trade.main(["order", "--send"]) == expected
    assert len(ctx.calls) == 1 - expected


@pytest.mark.parametrize("line", [
    ",US.AAPL,BUY,1,100", "a,JP.7203,BUY,1,100", "a,AAPL,BUY,1,100", "a,US.AAPL,buy,1,100",
    "a,US.AAPL,BUY,0,100", "a,US.AAPL,BUY,-1,100", "a,US.AAPL,BUY,1.5,100", "a,US.AAPL,BUY,1,0",
    "a,US.AAPL,BUY,1,-5", "a,US.AAPL,BUY,1,NaN", "a,US.AAPL,BUY,1,Infinity", "a,US.AAPL,BUY,1,abc",
    "a,US.AAPL,BUY,1,100.001", "a,US.AAPL,BUY,1", "a,US.AAPL,BUY,1,100,extra",
])
def test_one_bad_line_blocks_everything(trade, ctx, line):
    trade.write_orders("ok,US.KO,BUY,1,50", line)
    assert trade.main(["order", "--send"]) == 1
    assert ctx.calls == []


def test_duplicate_id_in_orders(trade, ctx):
    trade.write_orders("a,US.AAPL,BUY,1,100", "a,US.KO,BUY,1,50")
    assert trade.main(["order", "--send"]) == 1
    assert ctx.calls == []


@pytest.mark.parametrize("text", [
    "garbage\n",
    ",".join(SENT_FIELDS) + "\n2026-12-28T10:00:00,SENDING,a,US.X",
    ",".join(SENT_FIELDS) + "\n2026-12-28T10:00:00,SENDING,a,US.X\n",
])
def test_broken_record_blocks_sending(trade, ctx, text):
    trade.sent_file.write_text(text)
    trade.write_orders("b,US.AAPL,BUY,1,100")
    assert trade.main(["order", "--send"]) == 1
    assert ctx.calls == []


def test_concurrent_send_is_blocked(trade, ctx):
    trade.write_orders("a,US.AAPL,BUY,1,100")
    with CsvSendLog(trade.sent_file).lock():
        assert trade.main(["order", "--send"]) == 1
    assert ctx.calls == []


@pytest.mark.parametrize("accounts", [
    [account(1, mm.TrdEnv.REAL, "STOCK")],
    [account(2, sim="OPTION")],
    [account(3, markets=["HK"])],
    [account(4, status="DISABLED")],
])
def test_no_suitable_demo_account(trade, ctx, accounts):
    ctx.accounts = accounts
    trade.write_orders("a,US.AAPL,BUY,1,100")
    assert trade.main(["order", "--send"]) == 1
    assert ctx.calls == []
    assert not trade.sent_file.exists()


@pytest.mark.parametrize("kinds, expected", [
    (["STOCK_AND_OPTION", "STOCK"], 2), (["OPTION", "STOCK_AND_OPTION"], 2), (["STOCK", "STOCK"], 1),
])
def test_demo_account_priority(trade, ctx, kinds, expected):
    ctx.accounts = [account(i, sim=kind) for i, kind in enumerate(kinds, 1)]
    trade.write_orders("a,US.AAPL,BUY,1,100")
    assert trade.main(["order", "--send"]) == 0
    assert ctx.calls[0]["acc_id"] == expected


def test_positions_shows_both_and_continues_after_error(trade, ctx, capsys):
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
    ["order", "--env", "real"], ["order", "--account", "real"], ["positions", "--env", "real"], ["order", "--sen"],
])
def test_unknown_arguments_are_rejected(trade, args):
    with pytest.raises(SystemExit):
        trade.main(args)


def test_opend_not_running(trade, capsys):
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        trade.config_file.write_text(CONFIG.replace("11111", str(s.getsockname()[1])))
        assert cli.main(["positions"], App(trade.base_dir)) == 1
    assert "OpenDに接続できません" in capsys.readouterr().err


def test_sdk_accepts_the_markets_we_use():
    for market in (mm.TrdMarket.NONE, mm.TrdMarket.US):
        assert mm.common.constant.TRADE.check_mkt_envtype(market, mm.TrdEnv.SIMULATE)
    assert mm.common.constant.TRADE.check_mkt_envtype(mm.TrdMarket.NONE, mm.TrdEnv.REAL)


def test_cancel_preview_does_not_cancel(sent, ctx, capsys):
    assert sent.main(["cancel", "a"]) == 0
    out = capsys.readouterr().out
    assert "約定待ち" in out and "取り消していません" in out
    assert ctx.cancels == []


def test_cancel_only_demo_even_when_stopped(sent, ctx, capsys):
    sent.stop_file.touch()
    assert sent.main(["cancel", "a", "--send"]) == 0
    [call] = ctx.cancels
    assert call["modify_order_op"] == mm.ModifyOrderOp.CANCEL
    assert (call["order_id"], call["acc_id"], call["trd_env"]) == ("X1", 22220002, mm.TrdEnv.SIMULATE)
    assert "取り消しました" in capsys.readouterr().out


@pytest.mark.parametrize("status", ["FILLED_PART", "TIMEOUT", "NEW_STATUS"])
def test_cancel_is_tried_when_shares_may_remain(sent, ctx, status):
    ctx.status = status
    assert sent.main(["cancel", "a", "--send"]) == 0
    assert len(ctx.cancels) == 1


@pytest.mark.parametrize("status", ["FILLED_ALL", "CANCELLED_ALL", "CANCELLING_ALL", "FAILED", None])
def test_cancel_refused_when_nothing_to_cancel(sent, ctx, status):
    ctx.status = status
    assert sent.main(["cancel", "a", "--send"]) == 1
    assert ctx.cancels == []


@pytest.mark.parametrize("status", ["CANCELLING_ALL", "FILLED_ALL"])
def test_cancel_does_not_claim_success_early(sent, ctx, capsys, status):
    ctx.on_cancel = lambda: setattr(ctx, "status", status)
    assert sent.main(["cancel", "a", "--send"]) == 0
    out = capsys.readouterr().out
    assert "まだ完了を確認できていません" in out and "取り消しました" not in out


def test_cancel_error_is_reported(sent, ctx, capsys):
    ctx.on_cancel = lambda: (mm.RET_ERROR, "拒否")
    assert sent.main(["cancel", "a", "--send"]) == 1
    assert "拒否" in capsys.readouterr().err


def test_cancel_unknown_id_does_not_connect(trade, capsys):
    assert trade.main(["cancel", "x", "--send"]) == 1
    assert trade.connections == 0
    assert "送信記録にありません" in capsys.readouterr().err


def test_cancel_errored_order_points_to_app(trade, ctx, capsys):
    trade.write_orders("a,US.AAPL,BUY,1,100")
    ctx.on_place = raise_error
    trade.main(["order", "--send"])
    assert trade.main(["cancel", "a", "--send"]) == 1
    assert ctx.cancels == []
    assert "証券会社のアプリで確認" in capsys.readouterr().err


def test_cancelled_order_is_not_resent(sent, ctx):
    sent.main(["cancel", "a", "--send"])
    assert sent.main(["order", "--send"]) == 0
    assert len(ctx.calls) == 1
