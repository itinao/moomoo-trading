# moomoo APIのメモ

2026年12月時点。SDKは `moomoo-api==10.14.7408`。

「SDKのコードで確認」は、インストールしたSDKの中身を読んで確かめたこと。それ以外は文書や利用者の報告によるもので、**実際のOpenDではまだ何も確かめていない**。

## 対応状況

| 市場 | 本番発注 | デモ発注 |
|---|---|---|
| 米国株 | ○ | ○ |
| 日本株 | ○ | × |

- 日本株は「非対応」と書いた古い公式ページが残っているが、その後の告知と開発者向け文書では対応
- 日本株をデモで発注すると `the type of environment param is wrong` になる（SDKのコードで確認。日本市場とデモの組み合わせが無効になっている）

## 注意点（SDKのコードで確認）

- `place_order`、`modify_order`、`order_list_query` の `trd_env` の初期値は `REAL`。必ず明示する
- `place_order` の `jp_acc_type` の初期値は `JP_GENERAL`（一般口座）。本番で特定口座を使うなら `JP_TOKUTEI` を明示する
- OpenDが動いていないと、接続クラスの作成が終わらない（6秒おきに試し続ける）。先にポートを確かめる
- OpenDが動いていてもログインしていないと、同じ理由で止まる可能性がある。その場合は Ctrl+C で抜ける
- 値がないとき、数値の列に文字列の `"N/A"` が入る
- 関数は例外ではなく `(ret, data)` を返す。失敗すると `data` はエラー文になる
- SDKを読み込むと、`~/.com.moomoo.OpenD/Log` にログを書く

日本の口座は `SecurityFirm.FUTUJP` を指定する。

## 実機で確かめること

- [ ] `TrdMarket.NONE` と `FUTUJP` の組み合わせで、本番とデモの両方の口座が一覧に出るか
- [ ] 米国株のデモ口座を正しく選べるか（`sim_acc_type` が `STOCK` か `STOCK_AND_OPTION`、`trdmarket_auth` に `US`）
- [ ] `average_cost` と `unrealized_pl` に値が入るか。空なら `cost_price` や `pl_val` を検討する
- [ ] 含み損益と評価額が、`currency` 列の通貨と合っているか
- [ ] デモ口座の注文を取り消せるか。取り消し直後の状態は `CANCELLED_ALL` か `CANCELLING_ALL` か

## 次にやること

1. ユーザーがOpenDを起動してログインする
2. `positions` を動かし、上の項目を確かめる
3. ユーザーが上限額を決める（見本の500ドルと1,000ドルは仮の値）
4. ユーザーの了解を得て、少額のデモ発注をする
5. 注文状況と約定の一覧を足す（`cancel ID` で1件ずつ見ることはできる）
6. 損切り注文を足す。デモ口座が対応する注文種別を先に確かめる

## 参考

- 開発者向け文書: https://openapi.moomoo.com/moomoo-api-doc/en/
- 日本株対応の告知: https://www.moomoo.com/ja/community/feed/moomoo-api-skill-now-supports-japanese-stocks-you-can-perform-116696831033350
- 日本語ガイド（日本株の記載は古い）: https://www.moomoo.com/jp/learn/python-openapi-guide-for-us-stocks
