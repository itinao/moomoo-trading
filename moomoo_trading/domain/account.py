"""口座と保有銘柄。"""

from dataclasses import dataclass
from enum import Enum

from .errors import TradeError

# 米国株を発注できるデモ口座の種類。前にあるものを優先する。
DEMO_STOCK_KINDS = ("STOCK", "STOCK_AND_OPTION")


class Environment(Enum):
    REAL = "本番"
    DEMO = "デモ"


@dataclass(frozen=True)
class Account:
    id: int
    environment: Environment
    demo_kind: str
    markets: tuple[str, ...]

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
    for kind in DEMO_STOCK_KINDS:
        for account in accounts:
            if account.environment is Environment.DEMO and account.demo_kind == kind and "US" in account.markets:
                return account
    raise TradeError("米国株のデモ口座が見つかりません")
