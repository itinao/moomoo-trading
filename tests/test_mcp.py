"""MCPのクライアントからサーバーを呼ぶテスト。"""

import asyncio
import sys
from pathlib import Path

import moomoo as mm
import pytest
from conftest import CONFIG
from mcp import Client, StdioServerParameters

from moomoo_trading.mcp_server import create_server

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture
def call(trade):
    def run(name, **arguments):
        async def inner():
            async with Client(create_server(trade.app)) as client:
                return await client.call_tool(name, arguments)
        result = asyncio.run(inner())
        return result.is_error, result.content[0].text if result.is_error else result.structured_content
    return run


def test_write_tools_are_marked(trade):
    async def inner():
        async with Client(create_server(trade.app)) as client:
            return (await client.list_tools()).tools
    tools = {tool.name: tool.annotations for tool in asyncio.run(inner())}
    assert {name for name, a in tools.items() if a.destructive_hint} == {"send_orders", "cancel_order"}
    assert {name for name, a in tools.items() if a.read_only_hint} == {"list_positions", "preview_orders", "get_order"}


def test_preview_then_send_then_cancel(trade, ctx, call):
    trade.write_orders("a,US.AAPL,BUY,2,100.50")
    _, plan = call("preview_orders")
    assert ctx.calls == [] and plan["orders"][0]["will_send"]
    assert plan["daily_buy_usd"] == "201.00"

    error, sent = call("send_orders", confirmation_code=plan["confirmation_code"])
    assert not error and sent["accepted"][0]["order_id"] == "X1"
    assert ctx.calls[0]["trd_env"] == mm.TrdEnv.SIMULATE

    assert call("get_order", id="a")[1]["state"] == "約定待ち"
    assert ctx.cancels == []
    assert call("cancel_order", id="a")[1]["state"] == "取り消し済み"
    assert len(ctx.cancels) == 1


def test_changed_orders_are_not_sent(trade, ctx, call):
    trade.write_orders("a,US.AAPL,BUY,1,100")
    code = call("preview_orders")[1]["confirmation_code"]
    trade.write_orders("a,US.AAPL,BUY,2,100")
    error, message = call("send_orders", confirmation_code=code)
    assert error and "確認したときと注文の内容が違う" in message
    assert ctx.calls == [] and not trade.sent_file.exists()


def test_same_code_does_not_send_twice(trade, ctx, call):
    trade.write_orders("a,US.AAPL,BUY,1,100")
    code = call("preview_orders")[1]["confirmation_code"]
    call("send_orders", confirmation_code=code)
    assert call("send_orders", confirmation_code=code)[0]
    assert len(ctx.calls) == 1


def test_partial_failure_reports_what_was_accepted(trade, ctx, call):
    trade.write_orders("a,US.AAPL,BUY,1,100", "b,US.KO,BUY,1,50")
    ctx.on_place = lambda kwargs: (mm.RET_ERROR, "timeout") if kwargs["code"] == "US.KO" else None
    error, message = call("send_orders", confirmation_code=call("preview_orders")[1]["confirmation_code"])
    assert error and "timeout" in message and "受付済みの注文: a" in message


def test_stop_file_blocks_send(trade, ctx, call):
    trade.write_orders("a,US.AAPL,BUY,1,100")
    trade.stop_file.touch()
    plan = call("preview_orders")[1]
    assert plan["stopped"]
    assert call("send_orders", confirmation_code=plan["confirmation_code"])[0]
    assert ctx.calls == []


def test_positions_hide_account_number(call):
    error, result = call("list_positions")
    assert not error and "11110001" not in str(result)
    assert [a["account"] for a in result["accounts"]] == ["****0001", "****0002"]


def test_real_process_over_stdio(tmp_path):
    """SDKが標準出力に書いても、通信が壊れないことを確かめる。"""
    (tmp_path / "config.toml").write_text(CONFIG)
    script = tmp_path / "server.py"
    script.write_text(f"""
import sys
from pathlib import Path
sys.path.insert(0, {str(ROOT)!r})
from moomoo_trading.bootstrap import App
from moomoo_trading.domain.errors import TradeError
from moomoo_trading.mcp_server import create_server

def noisy_broker(config, market):
    from moomoo.common.ft_logger import logger
    logger.console_logger.info("noise")
    print("noise", flush=True)
    raise TradeError("接続エラー")

create_server(App(Path({str(tmp_path)!r}), noisy_broker)).run()
""")

    async def inner():
        async with Client(StdioServerParameters(command=sys.executable, args=[str(script)])) as client:
            return [await client.call_tool("list_positions", {}) for _ in range(2)]
    for result in asyncio.run(asyncio.wait_for(inner(), 30)):
        assert result.is_error and "接続エラー" in result.content[0].text
