"""コマンドの受け付けと表示。"""

import argparse
import sys

from .bootstrap import App
from .domain.account import Environment
from .domain.errors import TradeError
from .domain.placed_order import OrderState


def main(argv: list[str] | None, app: App) -> int:
    # 省略形（--sen など）を許すと、発注の確認ルールをすり抜けられる。
    parser = argparse.ArgumentParser(description="moomoo証券の保有確認と、米国株のデモ発注", allow_abbrev=False)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("positions", help="保有銘柄を見る（本番とデモの両方）", allow_abbrev=False)
    order = commands.add_parser("order", help="注文内容を確認する（発注しない）", allow_abbrev=False)
    order.add_argument("--send", action="store_true", help="デモ口座に発注する")
    cancel = commands.add_parser("cancel", help="送った注文の状態を見る（取り消さない）", allow_abbrev=False)
    cancel.add_argument("id", help="orders.csv に書いた注文の id")
    cancel.add_argument("--send", action="store_true", help="デモ口座の注文を取り消す")
    args = parser.parse_args(argv)
    try:
        if args.command == "positions":
            return show_holdings(app.holdings())
        if args.command == "cancel":
            return run_cancel(app.cancels(), args.id, args.send)
        return run_order(app, args.send)
    except TradeError as e:
        print(f"エラー: {e}", file=sys.stderr)
        return 1


def run_order(app, send):
    service = app.orders()
    if send:
        service.send(ConsoleObserver())
        return 0
    show_plan(service.preview())
    if app.is_stopped():
        print("STOP ファイルがあるため、--send を付けても発注しません")
    print("確認だけです。発注していません")
    return 0


def run_cancel(service, id, send):
    if send:
        service.cancel(id, ConsoleCancelObserver())
        return 0
    placed = service.preview(id)
    show_placed(placed)
    placed.check_cancelable()
    print("確認だけです。取り消していません")
    return 0


class ConsoleObserver:
    def planned(self, plan):
        show_plan(plan)
        if not plan.new_orders:
            print("送る注文はありません")

    def account_selected(self, account):
        print(f"デモ口座 {account.masked_id} に送ります")

    def accepted(self, order, order_id):
        print(f"  {order.id}: 受付済み（注文番号 {order_id}）。約定したかは確認していません")


class ConsoleCancelObserver:
    def found(self, placed):
        show_placed(placed)

    def requested(self, placed):
        if placed.state is OrderState.CANCELLED:
            print(f"取り消しました（約定済み {fmt(placed.filled_qty)}株）")
        else:
            print(f"取り消しを受け付けましたが、まだ完了を確認できていません。いまの状態: {placed.state.value}")


def show_placed(placed):
    order = placed.order
    print(f"デモ口座の注文 {order.id}（注文番号 {placed.order_id}）")
    print(f"  {order.side} {order.code}  {order.qty}株 × {order.price}ドル"
          f"  状態: {placed.state.value}  約定済み {fmt(placed.filled_qty)}株")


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
