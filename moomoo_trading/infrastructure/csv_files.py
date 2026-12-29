"""注文ファイル（orders.csv）と送信記録（sent_orders.csv）。"""

import csv
import fcntl
import os
import re
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path

from ..domain.errors import TradeError
from ..domain.order import Order, Side
from ..domain.sending import SendEvent, SendRecord

ORDER_FIELDS = ["id", "code", "side", "qty", "price"]
SENT_FIELDS = ["time", "event", *ORDER_FIELDS, "order_id", "message"]


def _parse_order(row):
    if None in row or None in row.values():
        raise TradeError("列の数が合いません")
    row = {key: value.strip() for key, value in row.items()}
    if row["side"] not in list(Side):
        raise TradeError(f"side は BUY か SELL です: {row['side']}")
    if not re.fullmatch(r"[0-9]+", row["qty"]):
        raise TradeError(f"qty は1以上の整数です: {row['qty']}")
    try:
        price = Decimal(row["price"])
    except InvalidOperation:
        raise TradeError(f"price が数値ではありません: {row['price']}") from None
    return Order(row["id"], row["code"], Side(row["side"]), int(row["qty"]), price)


@dataclass(frozen=True)
class CsvOrderSource:
    path: Path

    def load(self) -> list[Order]:
        name = self.path.name
        if not self.path.exists():
            raise TradeError(f"{name} がありません。orders.example.csv を写して作ってください")
        with self.path.open(newline="", encoding="utf-8-sig") as f:
            reader = csv.DictReader(f)
            if reader.fieldnames != ORDER_FIELDS:
                raise TradeError(f"{name} の1行目は {','.join(ORDER_FIELDS)} にしてください")
            orders = []
            for row in reader:
                try:
                    orders.append(_parse_order(row))
                except TradeError as e:
                    raise TradeError(f"{name} の{reader.line_num}行目: {e}") from None
        if not orders:
            raise TradeError(f"{name} に注文がありません")
        return orders


@dataclass(frozen=True)
class CsvSendLog:
    path: Path

    @contextmanager
    def lock(self):
        with self.path.with_suffix(".lock").open("w") as f:
            try:
                fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise TradeError("別の発注処理が動いています") from None
            yield

    def load(self) -> list[SendRecord]:
        """壊れていれば、二重発注を避けるために止まる。"""
        if self._is_empty():
            return []
        broken = TradeError(f"{self.path.name} が壊れています。直すまで発注できません")
        text = self.path.read_text(encoding="utf-8")
        reader = csv.DictReader(text.splitlines(keepends=True))
        if not text.endswith("\n") or reader.fieldnames != SENT_FIELDS:
            raise broken
        try:
            return [
                SendRecord(
                    order=_parse_order(row), time=datetime.fromisoformat(row["time"]),
                    event=SendEvent(row["event"]), order_id=row["order_id"], message=row["message"],
                )
                for row in reader
            ]
        except (ValueError, TradeError):
            raise broken from None

    def append(self, event: SendEvent, order: Order, order_id: str = "", message: str = "") -> None:
        is_new = self._is_empty()
        with self.path.open("a", newline="", encoding="utf-8") as f:
            writer = csv.writer(f, lineterminator="\n")
            if is_new:
                writer.writerow(SENT_FIELDS)
            writer.writerow([
                datetime.now().isoformat(timespec="seconds"), event,
                order.id, order.code, order.side, order.qty, order.price,
                order_id, " ".join(message.split()),
            ])
            f.flush()
            os.fsync(f.fileno())

    def _is_empty(self):
        return not self.path.exists() or self.path.stat().st_size == 0
