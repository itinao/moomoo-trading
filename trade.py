"""moomoo証券のAPIで、保有銘柄の確認と米国株のデモ発注をする。

python trade.py positions      保有銘柄を見る（本番とデモの両方）
python trade.py order          注文内容の確認だけ（発注しない）
python trade.py order --send   デモ口座に発注する

発注先はデモ口座だけ。本番口座に発注する処理は、このファイルに存在しない。
"""

import argparse
import csv
import fcntl
import os
import re
import socket
import sys
import tomllib
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path

# 実行した場所によって送信記録が分かれないよう、このファイルの隣に固定する。
BASE_DIR = Path(__file__).resolve().parent
CONFIG_FILE = BASE_DIR / "config.toml"
ORDERS_FILE = BASE_DIR / "orders.csv"
SENT_FILE = BASE_DIR / "sent_orders.csv"
STOP_FILE = BASE_DIR / "STOP"

ORDER_FIELDS = ["id", "code", "side", "qty", "price"]
SENT_FIELDS = ["time", "event", "id", "code", "side", "qty", "price", "order_id", "message"]
EVENTS = {"SENDING", "SENT", "ERROR"}
CODE_PATTERN = re.compile(r"US\.[A-Z][A-Z0-9.\-]*")


class TradeError(Exception):
    """利用者に理由を表示して終了するエラー。"""


@dataclass(frozen=True)
class Order:
    id: str
    code: str
    side: str
    qty: int
    price: Decimal

    @property
    def amount(self):
        return self.qty * self.price


@dataclass(frozen=True)
class Config:
    max_order_usd: Decimal
    max_daily_buy_usd: Decimal
    host: str
    port: int


# ---- 設定 ----


def load_config(path):
    """設定を読む。上限額が分からないまま発注しないよう、不備があれば既定値で補わず止まる。"""
    if not path.exists():
        raise TradeError(f"{path.name} がありません。config.example.toml を写して作ってください")
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"), parse_float=Decimal)
        limits, opend = data["limits"], data["opend"]
        config = Config(limits["max_order_usd"], limits["max_daily_buy_usd"], opend["host"], opend["port"])
    except (tomllib.TOMLDecodeError, UnicodeDecodeError, TypeError) as e:
        raise TradeError(f"{path.name} を読めません: {e}") from None
    except KeyError as e:
        raise TradeError(f"{path.name} に {e.args[0]} がありません") from None
    for name in ("max_order_usd", "max_daily_buy_usd"):
        value = getattr(config, name)
        if type(value) not in (int, Decimal) or not Decimal(value).is_finite() or value <= 0:
            raise TradeError(f"{path.name} の {name} は0より大きい数値です: {value}")
    if type(config.host) is not str or not config.host:
        raise TradeError(f"{path.name} の host は文字列です: {config.host}")
    if type(config.port) is not int or not 1 <= config.port <= 65535:
        raise TradeError(f"{path.name} の port は1から65535の整数です: {config.port}")
    return config


# ---- 注文ファイルと送信記録 ----


def parse_order(row):
    if None in row or None in row.values():
        raise TradeError("列の数が合いません")
    row = {key: value.strip() for key, value in row.items()}
    if not row["id"]:
        raise TradeError("id が空です")
    if not CODE_PATTERN.fullmatch(row["code"]):
        raise TradeError(f"code は US.AAPL の形で書いてください: {row['code']}")
    if row["side"] not in ("BUY", "SELL"):
        raise TradeError(f"side は BUY か SELL です: {row['side']}")
    if not re.fullmatch(r"[0-9]+", row["qty"]) or int(row["qty"]) == 0:
        raise TradeError(f"qty は1以上の整数です: {row['qty']}")
    try:
        price = Decimal(row["price"])
    except InvalidOperation:
        raise TradeError(f"price が数値ではありません: {row['price']}") from None
    if not price.is_finite() or price <= 0:
        raise TradeError(f"price は0より大きい数値です: {row['price']}")
    # 米国株の呼値は、1ドル以上なら0.01ドル、1ドル未満なら0.0001ドル。
    tick = Decimal("0.01") if price >= 1 else Decimal("0.0001")
    if price % tick != 0:
        raise TradeError(f"price は {tick} ドル単位で書いてください: {row['price']}")
    return Order(row["id"], row["code"], row["side"], int(row["qty"]), price)


def load_orders(path):
    if not path.exists():
        raise TradeError(f"{path.name} がありません。orders.example.csv を写して作ってください")
    with path.open(newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        if reader.fieldnames != ORDER_FIELDS:
            raise TradeError(f"{path.name} の1行目は {','.join(ORDER_FIELDS)} にしてください")
        orders = []
        for row in reader:
            try:
                orders.append(parse_order(row))
            except TradeError as e:
                raise TradeError(f"{path.name} の{reader.line_num}行目: {e}") from None
    if not orders:
        raise TradeError(f"{path.name} に注文がありません")
    ids = [order.id for order in orders]
    duplicated = sorted({i for i in ids if ids.count(i) > 1})
    if duplicated:
        raise TradeError(f"{path.name} で id が重複しています: {', '.join(duplicated)}")
    return orders


def load_sent(path):
    """送信記録を読む。壊れていれば、二重発注を避けるために止まる。"""
    if not path.exists() or path.stat().st_size == 0:
        return []
    broken = TradeError(f"{path.name} が壊れています。直すまで発注できません")
    text = path.read_text(encoding="utf-8")
    if not text.endswith("\n"):
        raise broken
    reader = csv.DictReader(text.splitlines(keepends=True))
    if reader.fieldnames != SENT_FIELDS:
        raise broken
    rows = []
    for row in reader:
        try:
            if None in row or None in row.values() or row["event"] not in EVENTS:
                raise broken
            datetime.fromisoformat(row["time"])
            parse_order({key: row[key] for key in ORDER_FIELDS})
        except (ValueError, TradeError):
            raise broken from None
        rows.append(row)
    return rows


def append_sent(path, event, order, order_id="", message=""):
    """送信記録に1行足し、ディスクに書き終えてから戻る。"""
    is_new = not path.exists() or path.stat().st_size == 0
    with path.open("a", newline="", encoding="utf-8") as f:
        writer = csv.writer(f, lineterminator="\n")
        if is_new:
            writer.writerow(SENT_FIELDS)
        writer.writerow([
            datetime.now().isoformat(timespec="seconds"), event,
            order.id, order.code, order.side, order.qty, order.price,
            order_id, " ".join(str(message).split()),
        ])
        f.flush()
        os.fsync(f.fileno())


@contextmanager
def sending_lock(path):
    """同時に2つの発注処理が動かないようにする。"""
    with path.with_suffix(".lock").open("w") as f:
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise TradeError("別の発注処理が動いています") from None
        yield


def plan_orders(config, orders, sent, today):
    """未送信の注文と、今日の買い合計（今回の分を含む）を返す。上限を超えたら止まる。"""
    sent_ids = {row["id"] for row in sent}
    new_orders = [order for order in orders if order.id not in sent_ids]
    for order in new_orders:
        if order.amount > config.max_order_usd:
            raise TradeError(
                f"{order.id}: {order.amount:,.2f}ドルは、1注文の上限{config.max_order_usd:,}ドルを超えています"
            )
    # エラーになった注文も、届いている可能性があるので合計に入れる。
    total = sum(
        (int(row["qty"]) * Decimal(row["price"]) for row in sent
         if row["event"] == "SENDING" and row["side"] == "BUY"
         and datetime.fromisoformat(row["time"]).date() == today),
        Decimal(0),
    )
    total += sum((order.amount for order in new_orders if order.side == "BUY"), Decimal(0))
    if any(order.side == "BUY" for order in new_orders) and total > config.max_daily_buy_usd:
        raise TradeError(
            f"今日の買い合計が{total:,.2f}ドルになり、上限{config.max_daily_buy_usd:,}ドルを超えます"
        )
    return new_orders, total


# ---- OpenD ----


@contextmanager
def open_context(config, market_name):
    # OpenDがないと、SDKは接続を無限に試し続ける。先に確かめる。
    try:
        socket.create_connection((config.host, config.port), timeout=3).close()
    except OSError:
        raise TradeError(f"OpenDに接続できません（{config.host}:{config.port}）。起動してログインしてください") from None

    import moomoo as mm

    ctx = mm.OpenSecTradeContext(
        filter_trdmarket=getattr(mm.TrdMarket, market_name),
        host=config.host, port=config.port, security_firm=mm.SecurityFirm.FUTUJP,
    )
    try:
        yield mm, ctx
    finally:
        ctx.close()


def get_accounts(mm, ctx):
    ret, data = ctx.get_acc_list()
    if ret != mm.RET_OK:
        raise TradeError(f"口座の一覧を取得できません: {data}")
    return [acc for acc in data.to_dict("records") if acc["acc_status"] != mm.TrdAccStatus.DISABLED]


def mask(acc_id):
    return "****" + str(acc_id)[-4:]


def pick_demo_account(mm, accounts):
    for sim_type in (mm.SimAccType.STOCK, mm.SimAccType.STOCK_AND_OPTION):
        for acc in accounts:
            if (acc["trd_env"] == mm.TrdEnv.SIMULATE and acc["sim_acc_type"] == sim_type
                    and mm.TrdMarket.US in acc["trdmarket_auth"]):
                return acc
    raise TradeError("米国株のデモ口座が見つかりません")


# ---- コマンド ----


def fmt(value):
    if isinstance(value, (int, float)) and value == value:
        return f"{value:,.2f}".rstrip("0").rstrip(".")
    return "-"


def cmd_positions(config):
    failed = False
    with open_context(config, "NONE") as (mm, ctx):
        accounts = get_accounts(mm, ctx)
        for env, label in ((mm.TrdEnv.REAL, "本番"), (mm.TrdEnv.SIMULATE, "デモ")):
            env_accounts = [acc for acc in accounts if acc["trd_env"] == env]
            if not env_accounts:
                print(f"\n■ {label}: 口座が見つかりません")
            for acc in env_accounts:
                markets = "/".join(acc["trdmarket_auth"])
                print(f"\n■ {label} {mask(acc['acc_id'])}（{markets or '取引できる市場なし'}）")
                if not markets:
                    continue
                ret, data = ctx.position_list_query(trd_env=env, acc_id=acc["acc_id"])
                if ret != mm.RET_OK:
                    print(f"  取得できません: {data}")
                    failed = True
                    continue
                if data.empty:
                    print("  保有なし")
                for row in data.to_dict("records"):
                    print(
                        f"  {row['code']} {row['stock_name']}  数量 {fmt(row['qty'])}"
                        f"  平均取得単価 {fmt(row['average_cost'])}  現在値 {fmt(row['nominal_price'])}"
                        f"  評価額 {fmt(row['market_val'])}  含み損益 {fmt(row['unrealized_pl'])}"
                        f"  通貨 {row['currency']}"
                    )
    return 1 if failed else 0


def show_plan(config, orders, new_orders, total):
    new_ids = {order.id for order in new_orders}
    print("発注先: デモ口座（米国株、指値、当日限り）")
    for order in orders:
        note = "" if order.id in new_ids else "  ※送信済みのため送らない"
        print(f"  {order.id}  {order.side} {order.code}  {order.qty}株 × {order.price}ドル"
              f" = {order.amount:,.2f}ドル{note}")
    print(f"今日の買い合計: {total:,.2f} / {config.max_daily_buy_usd:,}ドル（今回の分を含む）")


def check_stop():
    if STOP_FILE.exists():
        raise TradeError("STOP ファイルがあるため発注しません")


def cmd_order(config, send):
    if not send:
        orders = load_orders(ORDERS_FILE)
        new_orders, total = plan_orders(config, orders, load_sent(SENT_FILE), datetime.now().date())
        show_plan(config, orders, new_orders, total)
        if STOP_FILE.exists():
            print("STOP ファイルがあるため、--send を付けても発注しません")
        print("確認だけです。発注していません")
        return 0

    check_stop()
    with sending_lock(SENT_FILE):
        orders = load_orders(ORDERS_FILE)
        new_orders, total = plan_orders(config, orders, load_sent(SENT_FILE), datetime.now().date())
        show_plan(config, orders, new_orders, total)
        if not new_orders:
            print("送る注文はありません")
            return 0
        with open_context(config, "US") as (mm, ctx):
            acc = pick_demo_account(mm, get_accounts(mm, ctx))
            print(f"デモ口座 {mask(acc['acc_id'])} に送ります")
            for order in new_orders:
                send_order(mm, ctx, acc["acc_id"], order)
    return 0


def send_order(mm, ctx, acc_id, order):
    check_stop()
    append_sent(SENT_FILE, "SENDING", order)
    try:
        ret, data = ctx.place_order(
            price=float(order.price), qty=order.qty, code=order.code,
            trd_side=mm.TrdSide.BUY if order.side == "BUY" else mm.TrdSide.SELL,
            order_type=mm.OrderType.NORMAL, time_in_force=mm.TimeInForce.DAY,
            trd_env=mm.TrdEnv.SIMULATE, acc_id=acc_id,
        )
    except Exception as e:
        ret, data = mm.RET_ERROR, f"{type(e).__name__}: {e}"
    if ret != mm.RET_OK:
        append_sent(SENT_FILE, "ERROR", order, message=data)
        raise TradeError(
            f"{order.id}: {data}\n残りの注文を中止しました。この注文は届いている可能性があります。"
            "moomooアプリで確認し、送り直すなら新しい id を付けてください"
        )
    order_id = data["order_id"].iloc[0]
    append_sent(SENT_FILE, "SENT", order, order_id=order_id)
    print(f"  {order.id}: 受付済み（注文番号 {order_id}）。約定したかは確認していません")


def main(argv=None):
    parser = argparse.ArgumentParser(description="moomoo証券の保有確認と、米国株のデモ発注")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("positions", help="保有銘柄を見る（本番とデモの両方）")
    order = commands.add_parser("order", help="注文内容を確認する（発注しない）")
    order.add_argument("--send", action="store_true", help="デモ口座に発注する")
    args = parser.parse_args(argv)
    try:
        config = load_config(CONFIG_FILE)
        return cmd_positions(config) if args.command == "positions" else cmd_order(config, args.send)
    except TradeError as e:
        print(f"エラー: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
