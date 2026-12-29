"""本番とデモの保有銘柄を集める。"""

from dataclasses import dataclass

from ..domain.account import Account, Position
from ..domain.errors import TradeError
from .ports import Broker


@dataclass(frozen=True)
class Holdings:
    account: Account
    positions: tuple[Position, ...] = ()
    error: str = ""


def collect_holdings(broker: Broker) -> list[Holdings]:
    """1つの口座で失敗しても、残りの口座は続ける。"""
    result = []
    for account in broker.accounts():
        try:
            positions = tuple(broker.positions(account)) if account.markets else ()
            result.append(Holdings(account, positions))
        except TradeError as e:
            result.append(Holdings(account, error=str(e)))
    return result
