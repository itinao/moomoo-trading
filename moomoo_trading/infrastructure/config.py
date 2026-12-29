"""config.toml を読む。"""

import tomllib
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path

from ..domain.errors import TradeError
from ..domain.sending import OrderLimits


@dataclass(frozen=True)
class Config:
    limits: OrderLimits
    host: str
    port: int


def load_config(path: Path) -> Config:
    """上限額が分からないまま発注しないよう、不備があれば既定値で補わず止まる。"""
    if not path.exists():
        raise TradeError(f"{path.name} がありません。config.example.toml を写して作ってください")
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"), parse_float=Decimal)
        limits, opend = data["limits"], data["opend"]
        max_order, max_daily_buy = limits["max_order_usd"], limits["max_daily_buy_usd"]
        host, port = opend["host"], opend["port"]
    except (tomllib.TOMLDecodeError, UnicodeDecodeError, TypeError) as e:
        raise TradeError(f"{path.name} を読めません: {e}") from None
    except KeyError as e:
        raise TradeError(f"{path.name} に {e.args[0]} がありません") from None
    if type(host) is not str or not host:
        raise TradeError(f"{path.name} の host は文字列です: {host}")
    if type(port) is not int or not 1 <= port <= 65535:
        raise TradeError(f"{path.name} の port は1から65535の整数です: {port}")
    try:
        return Config(OrderLimits(_decimal(max_order), _decimal(max_daily_buy)), host, port)
    except TradeError as e:
        raise TradeError(f"{path.name} の {e}") from None


def _decimal(value):
    # true や文字列は変換せず、OrderLimits の検査で落とす。
    return Decimal(value) if type(value) is int else value
