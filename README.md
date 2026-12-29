# moomoo-trading

moomoo証券の公式APIを使い、保有銘柄の確認と米国株のデモ発注をするスクリプト。
**発注できるのはデモ口座だけです。** 本番口座に発注する処理はありません。

## 準備

macOS で使う想定です（Windows では動きません）。

1. [OpenD](https://openapi.moomoo.com/moomoo-api-doc/en/) を入れて起動し、自分でログインする。接続先の初期値は `127.0.0.1:11111`
2. Python の環境を作る

```sh
uv venv --python 3.12
uv pip install -r requirements.txt
source .venv/bin/activate
```

3. 設定ファイルを作り、上限額を決める（`config.toml` はコミットされない）

```sh
cp config.example.toml config.toml
```

## 使い方

```sh
python trade.py positions      # 保有銘柄を見る（本番とデモの両方）
python trade.py order          # 注文内容の確認だけ（発注しない。OpenDも不要）
python trade.py order --send   # デモ口座に発注する
python trade.py cancel ID          # 送った注文の状態を見る（取り消さない）
python trade.py cancel ID --send   # デモ口座の注文を取り消す
```

`ID` は `orders.csv` に書いた `id` です。

注文は `orders.csv` に書きます。`orders.example.csv` を写して作ってください（見本の価格は架空です）。

| 列 | 内容 |
|---|---|
| `id` | 注文ごとに違う名前。一度送った `id` は二度と送らない |
| `code` | `US.` で始まる銘柄コード |
| `side` | `BUY` か `SELL` |
| `qty` | 株数（整数） |
| `price` | 指値（ドル） |

## 発注のルール

- 指値、当日限り
- 1注文の金額と1日の買い合計に上限がある。金額は `config.toml` で決める（見本の500ドルと1,000ドルは**仮の値**）
- `config.toml` がないか、値に不備があれば発注しない
- 1日の区切りはPCの日付。米国市場の取引日とは一致しない
- 送る前に `sent_orders.csv` へ記録する。エラーになった注文も届いている可能性があるため、再送せず、買い合計にも含める
- 送り直すときは、moomooアプリで注文の状況を確かめてから新しい `id` を付ける
- 1件でもエラーになれば、残りの注文を中止する
- `STOP` という名前のファイルを置くと発注しない（`touch STOP`）。送信済みの注文は取り消されない
- `sent_orders.csv` を消すと、二重発注を防げなくなる
- 売り注文が保有数を超えていないかは確かめない

## AIから使う（MCP）

同じ機能を、MCPに対応したAIのアプリからも使えます。注文は `orders.csv` に書いたものだけで、AIが会話の中で作った注文を直接送ることはできません。

| ツール | できること |
|---|---|
| `list_positions` | 保有銘柄を見る。**実際の資産がAIに渡る** |
| `preview_orders` | 注文内容を確認する（発注しない） |
| `send_orders` | 確認した注文をデモ口座に送る。確認後に注文が変わっていれば送らない |
| `get_order` | 送った注文の状態を見る |
| `cancel_order` | デモ口座の注文を取り消す |

- **Claude Code**: このフォルダーで開くと、`.mcp.json` のサーバーを使うか聞かれるので許可する
- **Claude デスクトップアプリのチャットなど**: MCPの設定に次を足し、アプリを再起動する。`/path/to` は置き場所に変える

```json
{
  "mcpServers": {
    "moomoo-trading": {
      "command": "/path/to/moomoo-trading/.venv/bin/python",
      "args": ["/path/to/moomoo-trading/mcp_server.py"]
    }
  }
}
```

発注の前に人が確認できるよう、アプリ側で `send_orders` と `cancel_order` を「常に許可」にしないでください。

## 取り消しのルール

- 取り消せるのは、このスクリプトで送り、受け付けられた注文だけ。エラーになった注文は注文番号が分からないため、moomooアプリで取り消す
- 一部約定した注文は、残りの株数だけが取り消される
- 取り消しが間に合わず約定することもある。最後に表示される状態を確かめる
- `STOP` ファイルがあっても取り消せる
- 取り消した注文も1日の買い合計に残る。同じ `id` は再送できない

## 開発

コードの構成と、変更するときの決まりは [AGENTS.md](AGENTS.md)、APIの注意点は [docs/moomoo-api.md](docs/moomoo-api.md) にあります。

## テスト

OpenDの代わりに擬似的な接続を使います。実際の口座には接続しません。

```sh
uv pip install -r requirements-dev.txt
python -m pytest
```
