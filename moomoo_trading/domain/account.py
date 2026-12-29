"""口座と保有銘柄。"""

from dataclasses import dataclass
from enum import Enum

from .errors import TradeError


class Environment(Enum):
    REAL = "本番"
    DEMO = "デモ"


@dataclass(frozen=True)
class Account:
    id: int
    environment: Environment
    markets: tuple[str, ...]
    can_order_us_stock: bool

    @property
    def masked_id(self):
        return "****" + str(self.id)[-4:]


@dataclass(frozen=True)
class Position:
    """保有銘柄。None は、値が返ってこなかったことを表す。"""

    code: str
    name: str
    currency: str
    qty: float | None
    average_cost: float | None
    price: float | None
    market_value: float | None
    unrealized_pl: float | None


def pick_demo_account(accounts: list[Account]) -> Account:
    """当てはまる口座が複数あれば、先にあるものを使う。"""
    for account in accounts:
        if account.environment is Environment.DEMO and account.can_order_us_stock:
            return account
    raise TradeError("米国株のデモ口座が見つかりません")
