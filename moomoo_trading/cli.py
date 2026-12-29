"""コマンドの受け付けと表示。各層の部品もここで組み立てる。"""

import argparse
import sys
from pathlib import Path

from .application.holdings import collect_holdings
from .application.orders import OrderService
from .domain.account import Environment
from .domain.errors import TradeError
from .infrastructure.config import load_config
from .infrastructure.csv_files import CsvOrderSource, CsvSendLog
from .infrastructure.opend import open_broker


def main(argv: list[str] | None, base_dir: Path, open_broker=open_broker) -> int:
    # 省略形（--sen など）を許すと、発注の確認ルールをすり抜けられる。
    parser = argparse.ArgumentParser(description="moomoo証券の保有確認と、米国株のデモ発注", allow_abbrev=False)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("positions", help="保有銘柄を見る（本番とデモの両方）", allow_abbrev=False)
    order = commands.add_parser("order", help="注文内容を確認する（発注しない）", allow_abbrev=False)
    order.add_argument("--send", action="store_true", help="デモ口座に発注する")
    args = parser.parse_args(argv)
    try:
        config = load_config(base_dir / "config.toml")
        if args.command == "positions":
            with open_broker(config, "NONE") as broker:
                return show_holdings(collect_holdings(broker))
        stop_file = base_dir / "STOP"
        service = OrderService(
            limits=config.limits,
            order_source=CsvOrderSource(base_dir / "orders.csv"),
            send_log=CsvSendLog(base_dir / "sent_orders.csv"),
            is_stopped=stop_file.exists,
            open_broker=lambda: open_broker(config, "US"),
        )
        if args.send:
            service.send(ConsoleObserver())
            return 0
        show_plan(service.preview())
        if stop_file.exists():
            print("STOP ファイルがあるため、--send を付けても発注しません")
        print("確認だけです。発注していません")
        return 0
    except TradeError as e:
        print(f"エラー: {e}", file=sys.stderr)
        return 1


class ConsoleObserver:
    def planned(self, plan):
        show_plan(plan)
        if not plan.new_orders:
            print("送る注文はありません")

    def account_selected(self, account):
        print(f"デモ口座 {account.masked_id} に送ります")

    def accepted(self, order, order_id):
        print(f"  {order.id}: 受付済み（注文番号 {order_id}）。約定したかは確認していません")


def show_plan(plan):
    print("発注先: デモ口座（米国株、指値、当日限り）")
    for order in plan.orders:
        note = "" if order in plan.new_orders else "  ※送信済みのため送らない"
        print(f"  {order.id}  {order.side} {order.code}  {order.qty}株 × {order.price}ドル"
              f" = {order.amount:,.2f}ドル{note}")
    print(f"今日の買い合計: {plan.daily_buy_usd:,.2f} / {plan.limits.max_daily_buy_usd:,}ドル（今回の分を含む）")


def show_holdings(holdings):
    for environment in Environment:
        group = [h for h in holdings if h.account.environment is environment]
        if not group:
            print(f"\n■ {environment.value}: 口座が見つかりません")
        for h in group:
            markets = "/".join(h.account.markets) or "取引できる市場なし"
            print(f"\n■ {environment.value} {h.account.masked_id}（{markets}）")
            if h.error:
                print(f"  {h.error}")
            elif not h.positions:
                print("  保有なし")
            for p in h.positions:
                print(f"  {p.code} {p.name}  数量 {fmt(p.qty)}  平均取得単価 {fmt(p.average_cost)}"
                      f"  現在値 {fmt(p.price)}  評価額 {fmt(p.market_value)}"
                      f"  含み損益 {fmt(p.unrealized_pl)}  通貨 {p.currency}")
    return 1 if any(h.error for h in holdings) else 0


def fmt(value):
    return "-" if value is None else f"{value:,.2f}".rstrip("0").rstrip(".")
