# 乗りつぶしマップ

全国の鉄道（JR・私鉄・地下鉄・路面電車など）の乗車区間と訪問駅を地図に記録する、自分用の Web アプリです。
iPhone でも PC でも同じ画面で使えます（ホーム画面に追加するとアプリのように使えます）。

## できること

- **乗車登録**：事業者 → 路線 → 乗った駅・降りた駅を選ぶと、その間の線路が赤く塗られます
- **乗り継ぎ登録**：乗った駅・降りた駅（必要なら経由駅）を駅名で選ぶと、複数路線にまたがる経路を自動で探して路線ごとにまとめて登録（例：博多→ハウステンボス）。新幹線を使うかは切り替え可能。経路は最大3つの候補から選べ、環状線などは区間ごとに「反対回り」に切り替えられる
- **地図から登録**：線をタップすると「◯◯〜◯◯を乗車済みに」、駅をタップすると「訪問済み」・メモ
- **一括入力**：事業者ごとに路線を開いて「全線乗車済み」、区間の追加、訪問駅のまとめてチェック
- **記録**：乗車区間・訪問駅の一覧、メモの編集、削除。乗り継ぎで登録したものは旅行ごとにまとめて表示・まとめて削除
- **取り消し**：登録直後に出るメッセージの「取り消す」で、いま登録した分を元に戻せる
- **駅名検索**：駅名（漢字）で探して地図で開く
- **写真**：駅や乗車記録に写真を添付（長辺1600pxに縮小して記録用リポジトリの `photos/` に保存。同期の設定が必要）
- **達成率**：全国・種別（新幹線／JR在来線／公営／民営／第三セクター）・都道府県・事業者ごとの乗車率と訪問駅数。都道府県は「北から／達成率順」で並べ替え、タップでその都道府県へ移動
- **都道府県の色分け地図**：地図右上の「県」ボタン（または達成率タブのボタン）で、都道府県を乗車率で色分け。県をタップすると達成率を表示
- **端末間の同期**：自分のプライベートリポジトリにある JSON ファイルに記録を保存（下記）
- **バックアップ**：JSON の書き出し・読み込み

## 構成

```
docs/                 GitHub Pages で公開するサイト本体
  index.html
  css/style.css
  js/app.js           画面・地図
  js/graph.js         路線グラフと乗車区間の計算
  js/store.js         記録の保存・同期
  data/               scripts/build_data.py が生成するデータ
scripts/build_data.py 国土数値情報から data/ を作る前処理（標準ライブラリのみ）
```

- 地図：MapLibre GL JS ＋ 地理院タイル（淡色地図）
- 記録はまずブラウザ内（localStorage）に保存され、同期を設定するとGitHubにも保存されます
- 記録は「路線名＋駅コード」で持っているので、鉄道データを新しい年度版に更新しても記録はそのまま使えます

## 公開（GitHub Pages）

1. リポジトリの **Settings → Pages → Build and deployment → Source** を **GitHub Actions** にする
2. `main` に push すると `.github/workflows/pages.yml` が `docs/` を公開します
3. `https://<ユーザー名>.github.io/railway-map/` で開けます

## iPhone と PC の同期を設定する

記録を置くための**プライベート**リポジトリを別に作ります（このリポジトリは Public なので記録を置かない）。

1. GitHub で Private リポジトリを作る（例：`railway-map-data`）。中身は空でよい
2. **Settings → Developer settings → Personal access tokens → Fine-grained tokens → Generate new token**
   - Repository access：**Only select repositories** で `railway-map-data` だけを選ぶ
   - Permissions：**Contents** を **Read and write**
   - 有効期限は好みで（切れたら作り直して入れ直す）
3. アプリの「設定」タブで、リポジトリ（`<ユーザー名>/railway-map-data`）・ファイルパス（`records.json`）・トークンを入れて「保存して同期」
4. もう一方の端末でも同じ設定をする

記録を変更すると数秒後に自動で同期されます。アプリを開いたとき・画面に戻ったときにも同期します。
両方の端末で別々に記録しても、項目ごとに新しい方を採用して統合します。

> トークンはその端末のブラウザ内にだけ保存されます。トークンの権限は記録用リポジトリの Contents だけに絞ってください。

## データの更新

国土数値情報の新しい年度版が出たら：

```bash
# https://nlftp.mlit.go.jp/ksj/gml/datalist/KsjTmplt-N02-2025.html などから N02-xx_GML.zip を取得
unzip N02-25_GML.zip -d raw
python scripts/build_data.py raw/N02-25_GML/UTF-8

# 都道府県の割り当て（行政区域 N03 の都道府県別ファイルを 01.geojson〜47.geojson として置く）
# https://nlftp.mlit.go.jp/ksj/gml/data/N03/N03-2025/N03-20250101_01_GML.zip 〜 _47_GML.zip
pip install shapely
python scripts/build_pref.py raw/n03
```

`build_data.py` を実行し直したら、続けて `build_pref.py` も実行すること（都道府県の情報が消えるため）。

## 出典

- 「国土数値情報（鉄道データ）」「国土数値情報（行政区域データ）」（国土交通省）を加工して作成
- 背景地図：[地理院タイル](https://maps.gsi.go.jp/development/ichiran.html)
- 距離は線形データから計算した概算で、営業キロとは一致しません。並行する線（貨物線など）を含むため、やや長めに出ます

## 今後の予定

- 駅名検索
- Obsidian への書き出し
