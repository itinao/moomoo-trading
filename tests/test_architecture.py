"""AGENTS.md に書いた構成のルールを守っているかのテスト。"""

import ast
from pathlib import Path
from unittest.mock import Mock

import moomoo as mm
import pytest

from moomoo_trading.domain.account import Account, Environment
from moomoo_trading.domain.errors import TradeError
from moomoo_trading.infrastructure.opend import MoomooBroker

PACKAGE = Path(__file__).resolve().parent.parent / "moomoo_trading"
FILES = sorted(PACKAGE.rglob("*.py"))
# 各層から import してはいけないもの。
FORBIDDEN = {
    "domain": {"application", "infrastructure", "cli", "moomoo", "csv", "tomllib", "socket", "pathlib"},
    "application": {"infrastructure", "cli", "moomoo", "csv", "tomllib", "socket", "pathlib"},
    "infrastructure": {"application", "cli"},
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


def test_place_order_is_called_once_and_only_for_demo():
    calls = [
        node for path in FILES for node in ast.walk(ast.parse(path.read_text()))
        if isinstance(node, ast.Call) and getattr(node.func, "attr", "") == "place_order"
    ]
    assert len(calls) == 1
    env = next(k.value for k in calls[0].keywords if k.arg == "trd_env")
    assert ast.unparse(env) == "mm.TrdEnv.SIMULATE"


def test_broker_refuses_real_account():
    ctx = Mock()
    with pytest.raises(TradeError):
        MoomooBroker(mm, ctx).place_demo_order(Account(1, Environment.REAL, "STOCK", ("US",)), Mock())
    ctx.place_order.assert_not_called()
