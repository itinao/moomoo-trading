"""実行用の入口。中身は moomoo_trading にある。

python trade.py positions      保有銘柄を見る（本番とデモの両方）
python trade.py order          注文内容の確認だけ（発注しない）
python trade.py order --send   デモ口座に発注する
"""

import sys
from pathlib import Path

from moomoo_trading.cli import main

if __name__ == "__main__":
    # 実行した場所によって送信記録が分かれないよう、このファイルの隣に固定する。
    sys.exit(main(sys.argv[1:], Path(__file__).resolve().parent))
