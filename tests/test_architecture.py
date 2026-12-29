"""AGENTS.md に書いた構成のルールを守っているかのテスト。"""

import ast
from pathlib import Path
from unittest.mock import Mock

import moomoo as mm
import pytest

from moomoo_trading.domain.account import Account, Environment
from moomoo_trading.domain.errors import TradeError
from moomoo_trading.infrastructure.opend import ORDER_STATES, MoomooBroker

PACKAGE = Path(__file__).resolve().parent.parent / "moomoo_trading"
FILES = sorted(PACKAGE.rglob("*.py"))
# 各層から import してはいけないもの。
FORBIDDEN = {
    "domain": {"application", "infrastructure", "cli", "bootstrap", "mcp_server", "mcp", "moomoo", "csv", "tomllib", "socket", "pathlib"},
    "application": {"infrastructure", "cli", "bootstrap", "mcp_server", "mcp", "moomoo", "csv", "tomllib", "socket", "pathlib"},
    "infrastructure": {"application", "cli", "bootstrap", "mcp_server", "mcp"},
}


def imported_names(path):
    for node in ast.walk(ast.parse(path.read_text())):
        if isinstance(node, ast.Import):
            yield from (part for alias in node.names for part in alias.name.split("."))
        elif isinstance(node, ast.ImportFrom):
            yield from (node.module or "").split(".")
            yield from (alias.name for alias in node.names)


@pytest.mark.parametrize("layer", FORBIDDEN)
def test_layers_depend_inward_only(layer):
    files = sorted((PACKAGE / layer).glob("*.py"))
    assert len(files) > 1
    for path in files:
        assert not FORBIDDEN[layer] & set(imported_names(path)), path.name


@pytest.mark.parametrize("layer", ["domain", "application"])
def test_inner_layers_do_not_know_the_broker(layer):
    for path in (PACKAGE / layer).glob("*.py"):
        text = path.read_text().lower()
        for word in ("moomoo", "opend", "sim_acc_type", "stock_and_option", "simulate"):
            assert word not in text, f"{path.name}: {word}"


@pytest.mark.parametrize("method", ["place_order", "modify_order"])
def test_order_calls_are_fixed_to_demo(method):
    calls = [
        node for path in FILES for node in ast.walk(ast.parse(path.read_text()))
        if isinstance(node, ast.Call) and getattr(node.func, "attr", "") == method
    ]
    assert len(calls) == 1
    env = next(k.value for k in calls[0].keywords if k.arg == "trd_env")
    assert ast.unparse(env) == "mm.TrdEnv.SIMULATE"


def test_broker_refuses_real_account():
    ctx, real = Mock(), Account(1, Environment.REAL, ("US",), True)
    broker = MoomooBroker(mm, ctx)
    for call in (broker.place_demo_order, broker.demo_order_state, broker.cancel_demo_order):
        with pytest.raises(TradeError):
            call(real, Mock())
    assert ctx.mock_calls == []


def test_every_sdk_order_status_is_mapped():
    statuses = {v for k, v in vars(mm.OrderStatus).items() if k.isupper() and isinstance(v, str)}
    assert statuses - set(ORDER_STATES) == {"N/A", "TIMEOUT"}
    assert set(ORDER_STATES) <= statuses
