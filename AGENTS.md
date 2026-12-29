# AGENTS.md

moomoo証券のAPIで、保有銘柄の確認と米国株のデモ発注をするPythonスクリプト。
お金に関わるコードなので、便利さより「間違って発注しないこと」を優先する。

## 必ず守ること

- **`python trade.py order --send` は、注文内容をユーザーに見せて了解を得てから実行する。** デモ口座でも同じ。了解はその回限り
- `python trade.py cancel ID --send` も、取り消す注文を見せて了解を得てから実行する
- MCPの `send_orders`、`cancel_order`、`list_positions` にも、同じ決まりを当てはめる。コマンドの制限をMCPで避けない（逆も同じ）
- **本番口座には発注しない。** 本番発注のコードは、ユーザーに求められるまで足さない。足す場合も `order` に引数を足さず、別のコマンドにして、注文内容の表示と確認の入力を求める。そのコマンドはAIが実行せず、ユーザーが自分で動かす
- `--env real` や `--account real` のような、口座を切り替える引数や設定を作らない
- `positions` は引数なしで、本番とデモの両方を表示する。実際の資産が見えるので、ユーザーに頼まれたときだけ実行する
- `sent_orders.csv` を消したり書き換えたりしない。二重発注を防ぐ唯一の記録
- `STOP` ファイルを勝手に消さない
- `config.toml` の上限額は、ユーザーの指示なしに変えない
- パスワード、認証情報、口座番号を、聞かない、表示しない、コミットしない。OpenDへのログインはユーザーが行う
- GitHubのリポジトリは公開設定。実際の注文、上限額、保有銘柄を、コード、文書、テスト、コミットメッセージに書かない

## コマンド

```sh
uv venv --python 3.12 && uv pip install -r requirements-dev.txt   # 環境を作る
.venv/bin/python -m pytest          # テスト。口座にもOpenDにも接続しない
.venv/bin/python trade.py order     # 注文内容の確認だけ。発注も接続もしない
```

変更したら、終える前にテストをすべて通す。

## 構成

DDDの考え方で層を分けている。依存は内側（domain）に向けるだけで、逆は禁止。`tests/test_architecture.py` が検査する。

```
trade.py、mcp_server.py     入口。ファイルの置き場所を決めるだけ
moomoo_trading/
  cli.py                    コマンドの引数と表示
  mcp_server.py             MCPのツールと返す値
  bootstrap.py              部品の組み立て。コマンドとMCPで共通
  application/              処理の手順
    orders.py               OrderService: 確認と発注
    cancel.py               CancelService: 状態の確認と取り消し
    holdings.py             保有銘柄の収集
    ports.py                外側に求める機能（Broker、SendLog など）
  domain/                   取引のルール。SDKもファイルも知らない
    order.py                Order: 正しくない注文は作れない
    sending.py              上限額、二重発注の防止、送信記録
    placed_order.py         送った注文の状態、取り消せる条件
    account.py              口座、保有銘柄、デモ口座の選び方
  infrastructure/           外側とのやり取り
    opend.py                moomooのSDK。SDKの型や値はここから出さない
    csv_files.py            orders.csv と sent_orders.csv
    config.py               config.toml
```

どこに書くか:

- 発注してよいかの判断 → `domain`
- 順番や中止の条件 → `application`
- SDK、CSV、TOMLの都合 → `infrastructure`。moomoo独自の値や名前は `opend.py` から出さない
- 画面の文言や書式 → `cli.py`、AIに返す値やツールの説明 → `mcp_server.py`

機能を足すときは `application` に置き、コマンドとMCPの両方から同じものを呼ぶ。

## 設計の考え方

**取引のルールを、証券会社の都合から切り離す。** 「いくらまで買ってよいか」「二度送らない」はこのツールのルールで、「SDKの初期値が本番」「デモ口座の種類が `STOCK`」はmoomooの都合。前者は `domain`、後者は `opend.py` に置く。混ざると、SDKの変更で取引のルールが壊れても気づきにくい。

**内側は、外側に求める機能だけを決める。** `application` は `ports.py` の `Broker` を相手にし、moomooの名前も値も知らない。SDKの値は `opend.py` で、自分たちの言葉（`OrderState`、`can_order_us_stock` など）に置き換えてから渡す。知らない値が来たら、都合よく解釈せず `UNKNOWN` にする。

**今つなぐのはmoomooだけ。証券会社の切り替え機能は、2社目が決まるまで作らない。** デモ環境の有無、注文の種類、口座の仕組みは会社ごとに違い、想像で共通にすると作り直しになる。境界だけを守っておき、足すときは次の順で進める。

1. デモ環境があるかを確かめる。なければ「デモ口座にしか発注しない」という前提が崩れるので、実装の前にユーザーと設計を決める
2. `Broker` がその会社にも合うかを見直す
3. `infrastructure` に実装を足し、`bootstrap.py` で選ぶ
4. `sent_orders.csv` に、どの会社へ送った注文かを残せるようにする。今の記録にはその列がない

**型は必要になってから足す。** 小さなツールなので、リポジトリ、ファクトリー、ドメインイベントなどを形だけ入れない。DDDは、ルールの置き場所をはっきりさせるために使う。

## 言葉

| 言葉 | コード | 意味 |
|---|---|---|
| 注文 | `Order` | 米国株の指値注文。`id` で同じ注文かを見分ける |
| 注文計画 | `OrderPlan` | 上限額と送信記録を調べ、今回送ると決めた注文 |
| 送信記録 | `SendRecord` | 1件の注文につき `SENDING` と、`SENT` か `ERROR` |
| 受付済み | `SENT` | 注文が受け付けられた状態。**約定ではない** |
| 送った注文 | `PlacedOrder` | 受け付けられた注文の、いまの状態と約定した株数 |
| 上限額 | `OrderLimits` | 1注文の金額と、1日の買い合計 |

## 発注処理で変えてはいけない性質

- `place_order` と `modify_order` には `trd_env=SIMULATE` を直接書く。SDKの初期値は本番
- 送る**前**に `SENDING` を記録し、ディスクに書き終えてから送る
- 記録がある `id` は、結果に関係なく再送しない。`ERROR` でも届いている可能性がある
- `ERROR` になった買い注文も、1日の買い合計に入れる
- 取り消しは `STOP` があっても動く。求めただけで「取り消した」と表示せず、状態を見直して伝える
- MCPの発注は `confirmation_code` を必須にし、確認した内容と違えば送らない
- MCPのツールは注文を引数で受け取らない。`orders.csv` からだけ読む
- 1件でもエラーになれば残りを中止する
- 設定、注文ファイル、送信記録に不備があれば、補わずに止まる

## 書き方

- 金額は `Decimal`。`float` にするのはSDKに渡すときだけ
- 利用者に見せるエラーは `TradeError`。文言、コメント、文書は日本語
- コメントには、コードから読み取れない理由を書く
- 依存パッケージを足す前にユーザーに確認する

## 関連文書

- [README.md](README.md): 人間向けの準備と使い方
- [docs/moomoo-api.md](docs/moomoo-api.md): APIの注意点、実機で未確認のこと、次にやること。**SDKを触る前に読む**
