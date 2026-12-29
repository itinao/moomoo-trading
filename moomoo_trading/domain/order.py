"""注文。正しくない注文は作れない。"""

import re
from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum

from .errors import TradeError

CODE_PATTERN = re.compile(r"US\.[A-Z][A-Z0-9.\-]*")


class Side(StrEnum):
    BUY = "BUY"
    SELL = "SELL"


@dataclass(frozen=True)
class Order:
    """米国株の指値注文（当日限り）。id が同じなら同じ注文とみなす。"""

    id: str
    code: str
    side: Side
    qty: int
    price: Decimal

    def __post_init__(self):
        if not self.id:
            raise TradeError("id が空です")
        if not CODE_PATTERN.fullmatch(self.code):
            raise TradeError(f"code は US.AAPL の形で書いてください: {self.code}")
        if self.qty <= 0:
            raise TradeError(f"qty は1以上の整数です: {self.qty}")
        if not self.price.is_finite() or self.price <= 0:
            raise TradeError(f"price は0より大きい数値です: {self.price}")
        # 米国株の呼値は、1ドル以上なら0.01ドル、1ドル未満なら0.0001ドル。
        tick = Decimal("0.01") if self.price >= 1 else Decimal("0.0001")
        if self.price % tick != 0:
            raise TradeError(f"price は {tick} ドル単位で書いてください: {self.price}")

    @property
    def amount(self):
        return self.qty * self.price
