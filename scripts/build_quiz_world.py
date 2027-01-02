"""世界地図あてゲーム（国・首都）の問題と形を作る。

問題の一覧（docs/quiz/data/world.json）と、国の形（docs/quiz/data/world.geojson）を書く。

- 出す国：日本が承認している195か国に日本を足した196か国（下の COUNTRIES）。
  北朝鮮・台湾・パレスチナ・西サハラなどは、陸として描くが出題しない
- 国の形：Natural Earth「Admin 0 – Countries」の日本の見方の版（ne_10m_admin_0_countries_jpn、パブリックドメイン）。
  北方領土・竹島は日本に入っている。南極は入れない。香港・マカオは中国に、オーランド諸島はフィンランドに、
  グアンタナモ米軍基地はキューバにまとめる。隣の国と境界を共有したまま簡略化する
- 首都・都市の位置：Natural Earth「Populated Places」。見つからない都市は CITY_FIX の位置を使う
- 国名・首都名：外務省の表記をもとに手で書いたもの（イギリス・中国・韓国は、ふだんの呼び方にした）

使い方:
    pip install shapely
    python scripts/build_quiz_world.py            # Natural Earth のファイルは raw/world/ に保存して使い回す
    python scripts/build_quiz_world.py --refresh  # 取り直して作る
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import math
import sys
import unicodedata
from pathlib import Path

from buildlib import ROOT, distance_km, fetch_bytes

RAW_DIR = ROOT / "raw" / "world"
OUT_INDEX = ROOT / "docs" / "quiz" / "data" / "world.json"
OUT_SHAPES = ROOT / "docs" / "quiz" / "data" / "world.geojson"
NE_BASE = "https://raw.githubusercontent.com/nvkelso/natural-earth-vector/master/geojson/"
NE_COUNTRIES = "ne_10m_admin_0_countries_jpn"
NE_PLACES = "ne_10m_populated_places"
USER_AGENT = "map-data-build/1.0"

SIMPLIFY_DEG = 0.05   # 簡略化の許容（約5km）。縮尺5（1画素≒4.9km）で約1画素。ゲームで一番寄ったとき（縮尺6）で約2画素
PRECISION = 2         # 座標の小数の桁（約1km）
MIN_PART_KM2 = 200    # 大きな国では、これより小さい島や飛び地を形に入れない（カナダの北の島々などでファイルが重くなるため）
MIN_PART_KM2_BY = {"JPN": 20}  # 日本は宮古島・利尻島・歯舞群島なども残す
SMALL_KM2 = 25000     # これより小さい国は、代表点の近くをタップすれば選べるようにする（ふつうは出さない。FAMILIAR を除く）
TINY_PART_KM2 = 0.3   # 小さな国でも、これより小さい島は入れない（いちばん大きい形は必ず残す）
BOUNDS_SHARE = 0.1    # 国を見せる範囲に入れる島：いちばん大きい形の面積の1割以上で、
BOUNDS_KM = 3000      # いちばん大きい形から3000km以内のもの（フランス領ギアナなど遠くの海外領土は入れない）
SMALL_VIEW_DEG = 2    # 小さな国を見せる範囲は、代表点から上下左右にこの度数（まわりの国も見えるように）
BORDER_TOL_DEG = 0.001  # 海に面しているかの判定で、隣の国との境目のずれを許す幅（約100m）
COAST_MIN_DEG = 0.01    # 隣の国に接していない外周がこれより短ければ、海に面していないとみなす（約1km）

DROP = {"ATA"}  # 南極
PLACE_A3 = {"SDS": "SSD"}  # 国の形と都市とで記号が違う国（南スーダン）
MERGE = {"HKG": "CHN", "MAC": "CHN", "ALD": "FIN", "USG": "CUB"}  # まとめる先の国

# ADM0_A3（Natural Earth の国の記号）|国名|首都=英語名|ほかにも正解にする首都=英語名;…|ひっかけの都市=英語名;…
# 英語名は Natural Earth の都市の名前。首都が空の国は、首都のクイズに出さない（都市国家・イスラエル）
COUNTRIES = """
JPN|日本|東京=Tokyo||大阪=Osaka;京都=Kyoto
KOR|韓国|ソウル=Seoul||釜山=Busan
CHN|中国|北京=Beijing||上海=Shanghai;香港=Hong Kong
MNG|モンゴル|ウランバートル=Ulaanbaatar||
PHL|フィリピン|マニラ=Manila||セブ=Cebu
VNM|ベトナム|ハノイ=Hanoi||ホーチミン=Ho Chi Minh City
LAO|ラオス|ビエンチャン=Vientiane||ルアンパバーン=Luang Prabang
KHM|カンボジア|プノンペン=Phnom Penh||シェムリアップ=Siem Reap
THA|タイ|バンコク=Bangkok||チェンマイ=Chiang Mai
MMR|ミャンマー|ネーピードー=Naypyidaw||ヤンゴン=Rangoon
MYS|マレーシア|クアラルンプール=Kuala Lumpur|プトラジャヤ=Putrajaya|
SGP|シンガポール|||
IDN|インドネシア|ジャカルタ=Jakarta||スラバヤ=Surabaya
BRN|ブルネイ|バンダルスリブガワン=Bandar Seri Begawan||
TLS|東ティモール|ディリ=Dili||
IND|インド|ニューデリー=New Delhi||ムンバイ=Mumbai;コルカタ=Kolkata
PAK|パキスタン|イスラマバード=Islamabad||カラチ=Karachi
BGD|バングラデシュ|ダッカ=Dhaka||
LKA|スリランカ|スリジャヤワルダナプラコッテ=Sri Jayawardenepura Kotte|コロンボ=Colombo|
NPL|ネパール|カトマンズ=Kathmandu||
BTN|ブータン|ティンプー=Thimphu||
MDV|モルディブ|マレ=Malé||
AFG|アフガニスタン|カブール=Kabul||
KAZ|カザフスタン|アスタナ=Nur-Sultan||アルマトイ=Almaty
UZB|ウズベキスタン|タシケント=Tashkent||サマルカンド=Samarqand
KGZ|キルギス|ビシュケク=Bishkek||
TJK|タジキスタン|ドゥシャンベ=Dushanbe||
TKM|トルクメニスタン|アシガバット=Ashgabat||
IRN|イラン|テヘラン=Tehran||イスファハン=Esfahan
IRQ|イラク|バグダッド=Baghdad||バスラ=Basra
SAU|サウジアラビア|リヤド=Riyadh||ジッダ=Jeddah;メッカ=Mecca
ARE|アラブ首長国連邦|アブダビ=Abu Dhabi||ドバイ=Dubai
QAT|カタール|ドーハ=Doha||
BHR|バーレーン|マナーマ=Manama||
KWT|クウェート|クウェート=Kuwait City||
OMN|オマーン|マスカット=Muscat||
YEM|イエメン|サヌア=Sanaa||アデン=Aden
JOR|ヨルダン|アンマン=Amman||
SYR|シリア|ダマスカス=Damascus||アレッポ=Aleppo
LBN|レバノン|ベイルート=Beirut||
ISR|イスラエル|||
TUR|トルコ|アンカラ=Ankara||イスタンブール=Istanbul
CYP|キプロス|ニコシア=Nicosia||
GEO|ジョージア|トビリシ=Tbilisi||
ARM|アルメニア|エレバン=Yerevan||
AZE|アゼルバイジャン|バクー=Baku||
GBR|イギリス|ロンドン=London||マンチェスター=Manchester;エディンバラ=Edinburgh
IRL|アイルランド|ダブリン=Dublin||
FRA|フランス|パリ=Paris||マルセイユ=Marseille;リヨン=Lyon
DEU|ドイツ|ベルリン=Berlin||ミュンヘン=Munich;フランクフルト=Frankfurt
ITA|イタリア|ローマ=Rome||ミラノ=Milan;ベネチア=Venice
ESP|スペイン|マドリード=Madrid||バルセロナ=Barcelona
PRT|ポルトガル|リスボン=Lisbon||ポルト=Porto
NLD|オランダ|アムステルダム=Amsterdam|ハーグ=The Hague|ロッテルダム=Rotterdam
BEL|ベルギー|ブリュッセル=Brussels||アントワープ=Antwerpen
LUX|ルクセンブルク|ルクセンブルク=Luxembourg||
CHE|スイス|ベルン=Bern||チューリッヒ=Zürich;ジュネーブ=Geneva
AUT|オーストリア|ウィーン=Vienna||ザルツブルク=Salzburg
LIE|リヒテンシュタイン|ファドーツ=Vaduz||
MCO|モナコ|||
AND|アンドラ|アンドララベリャ=Andorra||
SMR|サンマリノ|サンマリノ=San Marino||
VAT|バチカン|||
MLT|マルタ|バレッタ=Valletta||
GRC|ギリシャ|アテネ=Athens||テッサロニキ=Thessaloniki
DNK|デンマーク|コペンハーゲン=København||
NOR|ノルウェー|オスロ=Oslo||ベルゲン=Bergen
SWE|スウェーデン|ストックホルム=Stockholm||ヨーテボリ=Göteborg
FIN|フィンランド|ヘルシンキ=Helsinki||
ISL|アイスランド|レイキャビク=Reykjavík||
EST|エストニア|タリン=Tallinn||
LVA|ラトビア|リガ=Riga||
LTU|リトアニア|ビリニュス=Vilnius||
POL|ポーランド|ワルシャワ=Warsaw||クラクフ=Kraków
CZE|チェコ|プラハ=Prague||
SVK|スロバキア|ブラチスラバ=Bratislava||
HUN|ハンガリー|ブダペスト=Budapest||
SVN|スロベニア|リュブリャナ=Ljubljana||
HRV|クロアチア|ザグレブ=Zagreb||ドブロブニク=Dubrovnik
BIH|ボスニア・ヘルツェゴビナ|サラエボ=Sarajevo||
SRB|セルビア|ベオグラード=Belgrade||
MNE|モンテネグロ|ポドゴリツァ=Podgorica||
KOS|コソボ|プリシュティナ=Pristina||
MKD|北マケドニア|スコピエ=Skopje||
ALB|アルバニア|ティラナ=Tirana||
BGR|ブルガリア|ソフィア=Sofia||
ROU|ルーマニア|ブカレスト=Bucharest||
MDA|モルドバ|キシナウ=Chișinău||
UKR|ウクライナ|キーウ=Kyiv||オデーサ=Odessa
BLR|ベラルーシ|ミンスク=Minsk||
RUS|ロシア|モスクワ=Moscow||サンクトペテルブルク=St. Petersburg
USA|アメリカ合衆国|ワシントンD.C.=Washington, D.C.||ニューヨーク=New York;ロサンゼルス=Los Angeles
CAN|カナダ|オタワ=Ottawa||トロント=Toronto;バンクーバー=Vancouver
MEX|メキシコ|メキシコシティ=Mexico City||グアダラハラ=Guadalajara
GTM|グアテマラ|グアテマラシティ=Guatemala City||
BLZ|ベリーズ|ベルモパン=Belmopan||ベリーズシティ=Belize City
SLV|エルサルバドル|サンサルバドル=San Salvador||
HND|ホンジュラス|テグシガルパ=Tegucigalpa||
NIC|ニカラグア|マナグア=Managua||
CRI|コスタリカ|サンホセ=San José||
PAN|パナマ|パナマシティ=Panama City||
CUB|キューバ|ハバナ=Havana||
JAM|ジャマイカ|キングストン=Kingston||モンテゴベイ=Montego Bay
HTI|ハイチ|ポルトープランス=Port-au-Prince||
DOM|ドミニカ共和国|サントドミンゴ=Santo Domingo||
BHS|バハマ|ナッソー=Nassau||
BRB|バルバドス|ブリッジタウン=Bridgetown||
TTO|トリニダード・トバゴ|ポートオブスペイン=Port-of-Spain||
GRD|グレナダ|セントジョージズ=Saint George's||
VCT|セントビンセント及びグレナディーン諸島|キングスタウン=Kingstown||
LCA|セントルシア|カストリーズ=Castries||
DMA|ドミニカ国|ロゾー=Roseau||
ATG|アンティグア・バーブーダ|セントジョンズ=Saint John's||
KNA|セントクリストファー・ネービス|バセテール=Basseterre||
COL|コロンビア|ボゴタ=Bogota||メデジン=Medellín
VEN|ベネズエラ|カラカス=Caracas||
GUY|ガイアナ|ジョージタウン=Georgetown||
SUR|スリナム|パラマリボ=Paramaribo||
ECU|エクアドル|キト=Quito||グアヤキル=Guayaquil
PER|ペルー|リマ=Lima||クスコ=Cusco
BOL|ボリビア|ラパス=La Paz|スクレ=Sucre|サンタクルス=Santa Cruz
BRA|ブラジル|ブラジリア=Brasília||リオデジャネイロ=Rio de Janeiro;サンパウロ=São Paulo
PRY|パラグアイ|アスンシオン=Asunción||
URY|ウルグアイ|モンテビデオ=Montevideo||
ARG|アルゼンチン|ブエノスアイレス=Buenos Aires||コルドバ=Córdoba
CHL|チリ|サンティアゴ=Santiago||バルパライソ=Valparaíso
AUS|オーストラリア|キャンベラ=Canberra||シドニー=Sydney;メルボルン=Melbourne
NZL|ニュージーランド|ウェリントン=Wellington||オークランド=Auckland
PNG|パプアニューギニア|ポートモレスビー=Port Moresby||
FJI|フィジー|スバ=Suva||ナンディ=Nadi
SLB|ソロモン諸島|ホニアラ=Honiara||
VUT|バヌアツ|ポートビラ=Port Vila||
WSM|サモア|アピア=Apia||
TON|トンガ|ヌクアロファ=Nuku'alofa||
KIR|キリバス|タラワ=Tarawa||
TUV|ツバル|フナフティ=Funafuti||
NRU|ナウル|ヤレン=Yaren||
MHL|マーシャル諸島|マジュロ=Majuro||
FSM|ミクロネシア|パリキール=Palikir||
PLW|パラオ|マルキョク=Melekeok||コロール=Koror
COK|クック諸島|アバルア=Avarua||
NIU|ニウエ|アロフィ=Alofi||
EGY|エジプト|カイロ=Cairo||アレクサンドリア=Alexandria
LBY|リビア|トリポリ=Tripoli||ベンガジ=Banghazi
TUN|チュニジア|チュニス=Tunis||
DZA|アルジェリア|アルジェ=Algiers||
MAR|モロッコ|ラバト=Rabat||カサブランカ=Casablanca;マラケシュ=Marrakesh
MRT|モーリタニア|ヌアクショット=Nouakchott||
MLI|マリ|バマコ=Bamako||トンブクトゥ=Timbuktu
NER|ニジェール|ニアメ=Niamey||
TCD|チャド|ンジャメナ=N'Djamena||
SDN|スーダン|ハルツーム=Khartoum||
SDS|南スーダン|ジュバ=Juba||
ETH|エチオピア|アディスアベバ=Addis Ababa||
ERI|エリトリア|アスマラ=Asmara||
DJI|ジブチ|ジブチ=Djibouti||
SOM|ソマリア|モガディシュ=Mogadishu||
KEN|ケニア|ナイロビ=Nairobi||モンバサ=Mombasa
UGA|ウガンダ|カンパラ=Kampala||
RWA|ルワンダ|キガリ=Kigali||
BDI|ブルンジ|ギテガ=Gitega||ブジュンブラ=Bujumbura
TZA|タンザニア|ドドマ=Dodoma|ダルエスサラーム=Dar es Salaam|
SEN|セネガル|ダカール=Dakar||
GMB|ガンビア|バンジュール=Banjul||
GNB|ギニアビサウ|ビサウ=Bissau||
GIN|ギニア|コナクリ=Conakry||
SLE|シエラレオネ|フリータウン=Freetown||
LBR|リベリア|モンロビア=Monrovia||
CIV|コートジボワール|ヤムスクロ=Yamoussoukro|アビジャン=Abidjan|
GHA|ガーナ|アクラ=Accra||
TGO|トーゴ|ロメ=Lomé||
BEN|ベナン|ポルトノボ=Porto-Novo|コトヌー=Cotonou|
BFA|ブルキナファソ|ワガドゥグ=Ouagadougou||
NGA|ナイジェリア|アブジャ=Abuja||ラゴス=Lagos
CMR|カメルーン|ヤウンデ=Yaoundé||ドゥアラ=Douala
CAF|中央アフリカ共和国|バンギ=Bangui||
GNQ|赤道ギニア|マラボ=Malabo||
GAB|ガボン|リーブルビル=Libreville||
COG|コンゴ共和国|ブラザビル=Brazzaville||
COD|コンゴ民主共和国|キンシャサ=Kinshasa||
AGO|アンゴラ|ルアンダ=Luanda||
ZMB|ザンビア|ルサカ=Lusaka||
MWI|マラウイ|リロングウェ=Lilongwe||ブランタイヤ=Blantyre
MOZ|モザンビーク|マプト=Maputo||
ZWE|ジンバブエ|ハラレ=Harare||
BWA|ボツワナ|ハボロネ=Gaborone||
NAM|ナミビア|ウィントフック=Windhoek||
ZAF|南アフリカ共和国|プレトリア=Pretoria|ケープタウン=Cape Town;ブルームフォンテーン=Bloemfontein|ヨハネスブルグ=Johannesburg
LSO|レソト|マセル=Maseru||
SWZ|エスワティニ|ムババーネ=Mbabane|ロバンバ=Lobamba|
MDG|マダガスカル|アンタナナリボ=Antananarivo||
MUS|モーリシャス|ポートルイス=Port Louis||
SYC|セーシェル|ビクトリア=Victoria||
COM|コモロ|モロニ=Moroni||
CPV|カーボベルデ|プライア=Praia||
STP|サントメ・プリンシペ|サントメ=São Tomé||
"""

# 小さくても、日本でよく知られていて「ふつう」でも出す国
FAMILIAR = {"SGP", "VAT", "MCO", "MLT", "LUX", "ISR", "LBN", "KWT", "QAT", "BHR", "CYP", "BRN", "TLS",
            "JAM", "FJI", "WSM", "TON", "PLW", "TUV", "MDV"}
# 首都のクイズに出さない理由（国のクイズには出す）
NO_CAPITAL = {
    "SGP": "都市国家", "MCO": "都市国家", "VAT": "都市国家",
    "ISR": "首都をどこと見るかで国際的な争いがあるため",
}
# ほかにも正解にした首都の説明（答えのあとに出す）
ALT_NOTES = {
    "MYS": "首都はクアラルンプール。政府の機関の多くはプトラジャヤに移っています",
    "LKA": "首都はスリジャヤワルダナプラコッテ。最大の都市で、以前の首都はコロンボです",
    "NLD": "憲法上の首都はアムステルダム。国会や政府はハーグにあります",
    "BOL": "政府はラパスにあり、憲法上の首都はスクレです",
    "TZA": "首都はドドマ。ダルエスサラームは最大の都市で、政府の機関も多く残っています",
    "CIV": "首都はヤムスクロ。政府の機関の多くは、最大の都市アビジャンにあります",
    "BEN": "憲法上の首都はポルトノボ。政府はコトヌーにあります",
    "ZAF": "首都の役目を3つの都市で分けています（行政：プレトリア、立法：ケープタウン、司法：ブルームフォンテーン）",
    "SWZ": "行政の首都はムババーネ、王室と国会はロバンバにあります",
}
# 入力で答えるときに、ほかにも正解にする書き方（ひらがな・カタカナ、長音、小さい「ッ」、「・」の違いは、ゲームの側でそろえる）
ALIASES = {
    "東京": ["トウキョウ"], "北京": ["ペキン"],
    "ネーピードー": ["ネピドー"], "タシケント": ["タシュケント"], "ビシュケク": ["ビシケク"],
    "アシガバット": ["アシガバード", "アシュハバード"], "バグダッド": ["バグダード"], "カブール": ["カーブル"],
    "ハボロネ": ["ガボローネ"], "ワガドゥグ": ["ワガドゥグー"], "ファドーツ": ["ファドゥーツ", "ファドゥツ"],
    "キーウ": ["キエフ"], "ワシントンD.C.": ["ワシントン", "ワシントンDC"], "メキシコシティ": ["メキシコ"],
    "パナマシティ": ["パナマ"], "グアテマラシティ": ["グアテマラ"], "サンティアゴ": ["サンチアゴ", "サンチャゴ"],
    "スリジャヤワルダナプラコッテ": ["コッテ", "スリジャヤワルダナプラ"],
    "アンドララベリャ": ["アンドララヴェリャ", "アンドラ"], "ポルトープランス": ["ポルトプランス"],
    "ビリニュス": ["ヴィリニュス"], "リュブリャナ": ["リュブリアナ"], "キシナウ": ["キシニョフ"],
    "レイキャビク": ["レイキャヴィーク", "レイキャビーク"], "ブラチスラバ": ["ブラチスラヴァ"], "サラエボ": ["サラエヴォ"],
    "ポドゴリツァ": ["ポドゴリッツァ"], "プリシュティナ": ["プリシティナ", "プリスティナ"],
    "ムババーネ": ["ンババーネ"], "ンジャメナ": ["ヌジャメナ", "エンジャメナ"],
    "ヤムスクロ": ["ヤムスクロー"], "ブラザビル": ["ブラザヴィル"], "リーブルビル": ["リーブルヴィル"],
    "ウィントフック": ["ヴィントフック", "ウィンドフック"], "ダルエスサラーム": ["ダルエスサラム"],
    "セントジョージズ": ["セントジョージ"], "セントジョンズ": ["セントジョン"],
    "アディスアベバ": ["アジスアベバ"], "モガディシュ": ["モガディシオ", "モガディシュー"],
    "ドゥシャンベ": ["ドシャンベ"], "プレトリア": ["ツワネ"],
    "マルキョク": ["メレケオク", "ガルマドウ", "マルキョク州"], "ヤレン": ["ヤレン地区"], "タラワ": ["南タラワ", "サウスタラワ"],
    "フナフティ": ["フナフティ島"],
    "サヌア": ["サナア"],
}
# Natural Earth にない、または名前で探せない都市の位置 [経度, 緯度]（アスタナは旧名の Nur-Sultan で載っているので、その位置を使う）
CITY_FIX = {
    ("BDI", "Gitega"): [29.925, -3.428],
    ("NRU", "Yaren"): [166.920, -0.547],
    ("COK", "Avarua"): [-159.775, -21.207],
    ("NIU", "Alofi"): [-169.918, -19.055],
    ("PLW", "Melekeok"): [134.624, 7.501],
    ("FJI", "Nadi"): [177.416, -17.800],
    ("KHM", "Siem Reap"): [103.860, 13.362],
}
# 国名のままだと別の記事になる、ウィキペディアの国の記事名（ほかは Natural Earth の日本語名を使う）
WIKI_COUNTRY = {"GEO": "ジョージア (国)", "KOS": "コソボ", "DMA": "ドミニカ国", "FSM": "ミクロネシア連邦"}
# 首都の記事名（ほかは Natural Earth の日本語名を使う）
WIKI_CAPITAL = {
    "KAZ": "アスタナ", "UKR": "キーウ", "BDI": "ギテガ", "GUY": "ジョージタウン (ガイアナ)", "JAM": "キングストン (ジャマイカ)",
    "SYC": "ヴィクトリア (セーシェル)", "CRI": "サンホセ (コスタリカ)", "LBY": "トリポリ", "CHL": "サンティアゴ",
    "NRU": "ヤレン地区", "COK": "アバルア", "NIU": "アロフィ", "PLW": "マルキョク州", "MDV": "マレ",
    "ATG": "セントジョンズ (アンティグア・バーブーダ)", "GRD": "セントジョージズ",
}
# 出題しない陸の名前（答えのあとに「選んだのは◯◯」と出す）。ほかは Natural Earth の日本語名に、属する国を添える
OTHER_NAMES = {
    "TWN": "台湾", "PRK": "北朝鮮", "PSX": "パレスチナ", "SAH": "西サハラ", "PGA": "南沙諸島", "SCR": "スカボロー礁",
    "BRT": "ビル・タウィール（どの国も領有を主張していない土地）", "BRI": "ブラジレイラ島",
    "ESB": "デケリア（イギリスの基地）", "WSB": "アクロティリ（イギリスの基地）", "GIB": "ジブラルタル（イギリス領）",
    "FLK": "フォークランド諸島（イギリス領）", "IOT": "イギリス領インド洋地域",
}
# 六大州（Natural Earth の CONTINENT から。大洋の島国は近い州にする）
REGIONS = {"Asia": "アジア州", "Europe": "ヨーロッパ州", "Africa": "アフリカ州", "North America": "北アメリカ州",
           "South America": "南アメリカ州", "Oceania": "オセアニア州"}
REGION_FIX = {"SYC": "アフリカ州", "MUS": "アフリカ州", "MDV": "アジア州"}
# 代表点（小さな国を選べる場所・丸で示す場所）を変える国。キリバスは東の遠い島ではなく、首都のあるタラワにする
LABEL_FIX = {"KIR": [173.0, 1.4]}


# ---------------------------------------------------------------- 国の一覧

def parse_pair(text: str) -> tuple[str, str]:
    """「名前=英語名」を (名前, 英語名) にする。"""
    name, _, english = text.partition("=")
    if not name or not english:
        raise ValueError(f"「名前=英語名」の形ではありません：{text}")
    return name.strip(), english.strip()


def parse_countries(text: str = COUNTRIES) -> list[dict]:
    """国の一覧の表を読む。各行は {a3, n, cap: (名前, 英語名) か None, alt: [...], traps: [...]}。"""
    rows = []
    for line in text.strip().splitlines():
        cols = line.split("|")
        if len(cols) != 5:
            raise ValueError(f"列の数が5ではありません：{line}")
        a3, name, cap, alt, traps = (c.strip() for c in cols)
        rows.append({
            "a3": a3, "n": name,
            "cap": parse_pair(cap) if cap else None,
            "alt": [parse_pair(x) for x in alt.split(";") if x],
            "traps": [parse_pair(x) for x in traps.split(";") if x],
        })
    return rows


def normalize(text: str) -> str:
    """入力の答え合わせに使う書き方のそろえ方（docs/quiz/js/world-game.js の normAnswer と同じ）。

    全角・半角をそろえ、ひらがなをカタカナに、ヴ行をバ行にし、長音・小さい「ッ」・「・」・空白・記号と、
    最後の「シティ」「市」を取る。
    """
    t = unicodedata.normalize("NFKC", text).upper()
    t = "".join(chr(ord(c) + 0x60) if "ぁ" <= c <= "ゖ" else c for c in t)
    for a, b in (("ヴァ", "バ"), ("ヴィ", "ビ"), ("ヴェ", "ベ"), ("ヴォ", "ボ"), ("ヴ", "ブ")):
        t = t.replace(a, b)
    t = "".join(c for c in t if c not in "ーッ・･=＝-‐–—.,，、。 '’()（）")
    for tail in ("シティ", "市"):
        if t.endswith(tail) and len(t) > len(tail):
            t = t[: -len(tail)]
    return t


def answers_of(row: dict) -> list[str]:
    """入力で正解にする書き方（そろえたあとの形、重なりなし）。"""
    names = [row["cap"][0], *(a[0] for a in row["alt"])]
    names += [x for n in names for x in ALIASES.get(n, [])]
    out = []
    for n in names:
        k = normalize(n)
        if k and k not in out:
            out.append(k)
    return out


# ---------------------------------------------------------------- 都市

def city_index(places: list[dict]) -> dict[tuple[str, str], dict]:
    """(国の記号, 英語名) → 都市。首都を先に入れる（同じ名前の都市が同じ国に2つあるとき首都を使う）。"""
    index: dict[tuple[str, str], dict] = {}
    order = sorted(places, key=lambda f: 0 if f["properties"]["FEATURECLA"].startswith("Admin-0 capital") else 1)
    for f in order:
        p = f["properties"]
        names = {p["NAME"], p["NAMEASCII"], p.get("NAME_EN") or "", *(p.get("NAMEALT") or "").split("|")}
        for a3 in {p["ADM0_A3"], p["SOV_A3"]}:
            for n in names:
                if n:
                    index.setdefault((a3, n.strip()), f)
    return index


def find_city(index: dict, a3: str, english: str) -> tuple[list[float], str | None] | None:
    """都市の位置と日本語名（記事名に使う）。CITY_FIX に位置があればそれを使う。見つからなければ None。"""
    fix = CITY_FIX.get((a3, english))
    if fix:
        return [round(fix[0], 3), round(fix[1], 3)], None
    f = index.get((a3, english)) or index.get((PLACE_A3.get(a3, a3), english))
    if not f:
        return None
    lon, lat = f["geometry"]["coordinates"][:2]
    return [round(lon, 3), round(lat, 3)], f["properties"].get("NAME_JA")


# ---------------------------------------------------------------- 形

def area_km2(geom) -> float:
    """経度・緯度の形の面積（km²）。形ごとに、その中心の緯度で近似して足す。"""
    return sum(p.area * 111.32 * math.cos(math.radians(p.centroid.y)) * 110.57 for p in polygons_of(geom))


def polygons_of(geom) -> list:
    """Polygon・MultiPolygon・GeometryCollection から Polygon だけを取り出す。"""
    if geom is None or geom.is_empty:
        return []
    if geom.geom_type == "Polygon":
        return [geom]
    if hasattr(geom, "geoms"):
        return [p for g in geom.geoms for p in polygons_of(g)]
    return []


def drop_small_parts(geom, min_km2: float):
    """min_km2 より小さい島や飛び地を除く。いちばん大きい形は必ず残す。"""
    import shapely

    polys = polygons_of(geom)
    if not polys:
        return geom
    main = max(polys, key=area_km2)
    keep = [p for p in polys if p is main or area_km2(p) >= min_km2]
    return shapely.union_all(keep) if len(keep) > 1 else keep[0]


def simplify_coverage(geoms: list, tolerance: float = SIMPLIFY_DEG) -> list:
    """隣どうしの境界を共有したまま簡略化し、座標を丸める。消えてしまう小さな形は、ふつうに簡略化して残す。"""
    import numpy as np
    import shapely

    simple = shapely.coverage_simplify(np.array(geoms, dtype=object), tolerance)
    out = []
    for g, s in zip(geoms, simple):
        polys = polygons_of(shapely.make_valid(shapely.set_precision(s, 10 ** -PRECISION)))
        if not polys:  # 小さな島国など
            polys = polygons_of(shapely.make_valid(shapely.set_precision(g.simplify(tolerance / 10), 10 ** -(PRECISION + 1))))
        out.append(shapely.union_all(polys) if polys else g)
    return out


def shift_lon(lon: float, near: float) -> float:
    """経度を、near から180度以内になるように360度ずらす（日付変更線をまたぐ国の範囲を、ひと続きにするため）。"""
    while lon - near > 180:
        lon -= 360
    while lon - near < -180:
        lon += 360
    return lon


def view_bounds(geom, near_lon: float) -> list[list[float]]:
    """国を見せる範囲 [[西, 南], [東, 北]]。いちばん大きい形と、大きめで近くにある島を入れる。
    経度は near_lon の近くにそろえる（日付変更線をまたぐと、180度を超えることがある）。"""
    polys = polygons_of(geom)
    main = max(polys, key=area_km2)
    main_area = area_km2(main)
    c = [main.centroid.x, main.centroid.y]
    parts = [p for p in polys if p is main or (area_km2(p) >= main_area * BOUNDS_SHARE
                                               and distance_km(c, [p.centroid.x, p.centroid.y]) <= BOUNDS_KM)]
    xs, ys = [], []
    for p in parts:
        for x, y in p.exterior.coords:
            xs.append(shift_lon(x, near_lon))
            ys.append(y)
    return [[round(min(xs), 2), round(min(ys), 2)], [round(max(xs), 2), round(max(ys), 2)]]


def around(p: list[float], deg: float) -> list[list[float]]:
    """点のまわり、上下左右に deg 度の範囲 [[西, 南], [東, 北]]。"""
    return [[round(p[0] - deg, 2), round(p[1] - deg, 2)], [round(p[0] + deg, 2), round(p[1] + deg, 2)]]


def rounded(coords, digits: int = PRECISION):
    """座標の入れ子のリストを、小数 digits 桁に丸める。"""
    if isinstance(coords, (int, float)):
        return round(coords, digits)
    return [rounded(c, digits) for c in coords]


def geometry_json(geom, digits: int = PRECISION) -> dict:
    """shapely の形を、座標を丸めた GeoJSON の geometry にする。"""
    from shapely.geometry import mapping

    g = mapping(geom)
    return {"type": g["type"], "coordinates": rounded(json.loads(json.dumps(g["coordinates"])), digits)}


# ---------------------------------------------------------------- まとめ

def load_ne(name: str, refresh: bool) -> dict:
    """Natural Earth の GeoJSON を読む（raw/world/ になければ取ってくる）。"""
    path = RAW_DIR / f"{name}.geojson"
    if refresh or not path.exists():
        RAW_DIR.mkdir(parents=True, exist_ok=True)
        path.write_bytes(fetch_bytes(NE_BASE + f"{name}.geojson", user_agent=USER_AGENT))
    return json.loads(path.read_text(encoding="utf-8"))


def country_shapes(features: list[dict]) -> tuple[dict[str, object], dict[str, dict]]:
    """国の記号 → 形（まとめる地域はまとめ、南極は除く）と、国の記号 → Natural Earth の属性。"""
    import shapely
    from shapely.geometry import shape

    parts: dict[str, list] = {}
    props: dict[str, dict] = {}
    for f in features:
        p = f["properties"]
        a3 = p["ADM0_A3"]
        if a3 in DROP or not f["geometry"]:
            continue
        key = MERGE.get(a3, a3)
        parts.setdefault(key, []).append(shapely.make_valid(shape(f["geometry"])))
        if a3 == key:
            props[a3] = p
    return {k: shapely.union_all(v) if len(v) > 1 else v[0] for k, v in parts.items()}, props


def write_json(path: Path, obj) -> None:
    """区切りの空白を入れずに UTF-8 で書く。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")


def is_inland(geom, neighbors: list) -> bool:
    """海に面していない（外周がすべて隣の国に接している）か。

    Args:
        geom: 調べる国の形（簡略化する前のもの）。
        neighbors: まわりの国や地域の形。

    Returns:
        隣の国に接していない外周が COAST_MIN_DEG より短ければ True。
    """
    import shapely

    if not neighbors:
        return False
    coast = geom.boundary.difference(shapely.union_all(neighbors).buffer(BORDER_TOL_DEG))
    return coast.length < COAST_MIN_DEG


def build(countries_fc: dict, places_fc: dict) -> tuple[dict, dict, list[str]]:
    """問題の一覧と形を作る。戻り値は (world.json の中身, world.geojson の中身, 警告)。"""
    rows = parse_countries()
    warns: list[str] = []
    shapes, props = country_shapes(countries_fc["features"])
    quiz = {r["a3"] for r in rows}
    for a3 in quiz - set(shapes):
        warns.append(f"形がありません：{a3}")

    areas = {a3: area_km2(g) for a3, g in shapes.items()}
    ids = sorted(shapes)
    trimmed = [drop_small_parts(shapes[a3], TINY_PART_KM2 if areas[a3] < SMALL_KM2 else MIN_PART_KM2_BY.get(a3, MIN_PART_KM2))
               for a3 in ids]
    simple = dict(zip(ids, simplify_coverage(trimmed)))

    index = city_index(places_fc["features"])

    def city(a3: str, pair: tuple[str, str], what: str) -> dict | None:
        found = find_city(index, a3, pair[1])
        if not found:
            warns.append(f"{what}の位置が見つかりません：{a3} {pair[0]}（{pair[1]}）")
            return None
        return {"n": pair[0], "p": found[0], "_w": found[1]}

    items = []
    for r in rows:
        a3 = r["a3"]
        if a3 not in shapes:
            continue
        p = props[a3]
        label = LABEL_FIX.get(a3) or [round(p["LABEL_X"], 2), round(p["LABEL_Y"], 2)]
        small = areas[a3] < SMALL_KM2
        item = {"id": a3, "n": r["n"], "r": REGION_FIX.get(a3) or REGIONS[p["CONTINENT"]], "p": label,
                "b": around(label, SMALL_VIEW_DEG) if small else view_bounds(simple[a3], label[0])}
        wiki = WIKI_COUNTRY.get(a3) or p.get("NAME_JA")
        if wiki and wiki != r["n"]:
            item["w"] = wiki
        if small:
            item["s"] = 1
            near = shapes[a3].buffer(BORDER_TOL_DEG * 10)
            if is_inland(shapes[a3], [g for k, g in shapes.items() if k != a3 and g.intersects(near)]):
                item["inland"] = 1  # 海の上をタップしても選ばない（バチカンなど）
            if a3 not in FAMILIAR:
                item["hard"] = 1
        if r["cap"]:
            cap = city(a3, r["cap"], "首都")
            if cap:
                w = WIKI_CAPITAL.get(a3) or cap.pop("_w")
                cap.pop("_w", None)
                if w and w != cap["n"]:
                    cap["w"] = w
                alts = [c for c in (city(a3, x, "ほかの首都") for x in r["alt"]) if c]
                for c in alts:
                    c.pop("_w", None)
                if alts:
                    cap["alt"] = alts
                    cap["note"] = ALT_NOTES[a3]
                cap["ok"] = answers_of(r)
                item["cap"] = cap
        else:
            item["noCap"] = NO_CAPITAL[a3]
        traps = [c for c in (city(a3, x, "ひっかけの都市") for x in r["traps"]) if c]
        for c in traps:
            c.pop("_w", None)
        if traps:
            item["traps"] = traps
        items.append(item)

    others = {}
    for a3 in ids:
        if a3 in quiz:
            continue
        p = props[a3]
        name = OTHER_NAMES.get(a3)
        if not name:
            sov = next((r["n"] for r in rows if props.get(r["a3"], {}).get("SOVEREIGNT") == p["SOVEREIGNT"]
                        and props[r["a3"]]["TYPE"] != "Dependency"), None)
            name = p["NAME_JA"]
            if sov and p["TYPE"] in ("Dependency", "Country", "Lease") and "領" not in name:
                name = f"{name}（{sov}領）"
        others[a3] = name

    features = [{"type": "Feature", "properties": {"id": a3, **({"q": 1} if a3 in quiz else {})},
                 "geometry": geometry_json(simple[a3])} for a3 in ids]
    index_json = {
        "source": "Natural Earth（Admin 0 – Countries の日本の見方の版、Populated Places）。国名・首都名は外務省の表記をもとに手で書いたもの",
        "built": dt.date.today().isoformat(),
        "countries": items,
        "others": others,
    }
    return index_json, {"type": "FeatureCollection", "features": features}, warns


def main(argv: list[str] | None = None) -> int:
    """問題の一覧と形を作る。"""
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--refresh", action="store_true", help="保存済みの Natural Earth のファイルを使わず取り直す")
    args = ap.parse_args(argv)

    index_json, shapes_json, warns = build(load_ne(NE_COUNTRIES, args.refresh), load_ne(NE_PLACES, args.refresh))
    write_json(OUT_INDEX, index_json)
    write_json(OUT_SHAPES, shapes_json)
    items = index_json["countries"]
    print(f"国 {len(items)}件（ふつう {sum(1 for c in items if not c.get('hard'))}・小さな国 {sum(1 for c in items if c.get('s'))}）、"
          f"首都のクイズ {sum(1 for c in items if c.get('cap'))}件、出題しない陸 {len(index_json['others'])}件")
    print(f"{OUT_INDEX.name} {OUT_INDEX.stat().st_size // 1024}KB、{OUT_SHAPES.name} {OUT_SHAPES.stat().st_size // 1024}KB")
    for w in warns:
        print("警告:", w)
    return 0


if __name__ == "__main__":
    sys.exit(main())
