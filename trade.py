"""実行用の入口。中身は moomoo_trading にある。

python trade.py positions      保有銘柄を見る（本番とデモの両方）
python trade.py order          注文内容の確認だけ（発注しない）
python trade.py order --send   デモ口座に発注する
python trade.py cancel ID           送った注文の状態を見る（取り消さない）
python trade.py cancel ID --send    デモ口座の注文を取り消す
"""

import sys
from pathlib import Path

from moomoo_trading.bootstrap import App
from moomoo_trading.cli import main

if __name__ == "__main__":
    # 実行した場所によって送信記録が分かれないよう、このファイルの隣に固定する。
    sys.exit(main(sys.argv[1:], App(Path(__file__).resolve().parent)))
