"""日本地図あてゲームの問題（docs/quiz/data/places.json）を作る。お城は castles.json をそのまま使う。

- 山：日本語版ウィキペディア「日本百名山」の一覧表にある100座
- 観光地・島：下の一覧（手で選んだもの）
- 主な駅：docs/data の鉄道データから、新幹線の駅・乗り入れ路線の多い駅・県庁所在地の代表駅を選ぶ

山・観光地・島の座標と読みはウィキペディアの記事から取り、座標が一覧に書いた都道府県の中にあるかを
docs/data/prefs.geojson で確かめる。合わないものは警告を出す。

使い方:
    python scripts/build_quiz.py            # 取得して作る（取得結果は raw/quiz/ に保存して使い回す）
    python scripts/build_quiz.py --refresh  # 取り直して作る

標準ライブラリだけで動く。
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
from collections import Counter

from buildlib import (
    PREFS, ROOT, Cache, PrefIndex, distance_km, fetch_pages, fetch_wikidata_coords, load_prefs, nearest_pref,
)

RAW_DIR = ROOT / "raw" / "quiz"
OUT_PATH = ROOT / "docs" / "quiz" / "data" / "places.json"
DATA_DIR = ROOT / "docs" / "data"
USER_AGENT = "map-data-build/1.0"

# 都道府県コード → 「記事名」または「表示名=記事名」を「、」でつないだもの
SIGHTS: dict[int, str] = {
    1: "函館山、札幌市時計台、小樽運河、旭山動物園=旭川市旭山動物園、知床五湖、摩周湖、洞爺湖、青い池、宗谷岬、襟裳岬、神威岬、登別温泉、阿寒湖",
    2: "恐山、三内丸山遺跡、龍飛崎、仏ヶ浦、十和田湖",
    3: "中尊寺、龍泉洞、浄土ヶ浜、猊鼻渓、小岩井農場",
    4: "松島、鳴子温泉",
    5: "田沢湖、乳頭温泉郷、入道崎",
    6: "山寺（立石寺）=立石寺、銀山温泉、蔵王温泉",
    7: "大内宿、あぶくま洞、猪苗代湖、スパリゾートハワイアンズ",
    8: "袋田の滝、国営ひたち海浜公園、偕楽園、鹿島神宮、牛久大仏",
    9: "日光東照宮、華厳の滝=華厳滝、鬼怒川温泉、足尾銅山",
    10: "草津温泉、伊香保温泉、富岡製糸場、吹割の滝",
    11: "鉄道博物館=鉄道博物館 (さいたま市)、長瀞渓谷、三峯神社",
    12: "東京ディズニーランド、成田山新勝寺、犬吠埼、鋸山=鋸山 (千葉県)、鴨川シーワールド",
    13: "浅草寺、東京タワー、東京スカイツリー、明治神宮、高尾山、奥多摩湖",
    14: "鎌倉大仏=高徳院、芦ノ湖、大涌谷、横浜赤レンガ倉庫",
    15: "清津峡、佐渡金山、弥彦神社",
    16: "黒部ダム、五箇山、雨晴海岸",
    17: "兼六園、白米千枚田、千里浜なぎさドライブウェイ、和倉温泉、那谷寺",
    18: "東尋坊、永平寺、福井県立恐竜博物館、三方五湖、氣比神宮",
    19: "河口湖、忍野八海、昇仙峡、富士急ハイランド、久遠寺",
    20: "善光寺、上高地、諏訪湖、地獄谷野猿公苑、妻籠宿、寝覚の床",
    21: "白川郷、下呂温泉、養老の滝、馬籠宿",
    22: "浄蓮の滝、三保の松原、久能山東照宮、石廊崎、浜名湖、寸又峡",
    23: "熱田神宮、伊良湖岬、明治村=博物館明治村、香嵐渓",
    24: "伊勢神宮（内宮）=皇大神宮、夫婦岩（二見興玉神社）=二見興玉神社、鈴鹿サーキット、赤目四十八滝",
    25: "比叡山延暦寺=延暦寺、白鬚神社、黒壁スクエア",
    26: "清水寺、金閣寺=鹿苑寺、伏見稲荷大社、平等院、天橋立",
    27: "通天閣、大仙陵古墳（仁徳天皇陵）=大仙陵古墳、太陽の塔、ユニバーサル・スタジオ・ジャパン",
    28: "有馬温泉、城崎温泉、明石海峡大橋、甲子園球場=阪神甲子園球場、余部鉄橋=余部橋梁",
    29: "東大寺、法隆寺、吉野山、室生寺、谷瀬の吊り橋",
    30: "那智の滝=那智滝、高野山金剛峯寺=金剛峯寺、南紀白浜温泉、潮岬、橋杭岩、熊野本宮大社",
    31: "鳥取砂丘、投入堂（三佛寺）=三仏寺、水木しげるロード、三朝温泉",
    32: "出雲大社、石見銀山、足立美術館、玉造温泉",
    33: "岡山後楽園=後楽園、倉敷美観地区、満奇洞、湯原温泉",
    34: "厳島神社、原爆ドーム、鞆の浦、千光寺=千光寺 (尾道市)、三段峡",
    35: "錦帯橋、秋芳洞、角島大橋、元乃隅神社、松下村塾",
    36: "祖谷のかずら橋、大歩危=大歩危小歩危、大鳴門橋",
    37: "金刀比羅宮、栗林公園、父母ヶ浜",
    38: "道後温泉、佐田岬、内子座、下灘駅",
    39: "桂浜、足摺岬、室戸岬、龍河洞",
    40: "太宰府天満宮、門司港レトロ、宗像大社、平尾台",
    41: "嬉野温泉、祐徳稲荷神社、虹の松原",
    42: "グラバー園、ハウステンボス、雲仙温泉",
    43: "黒川温泉、通潤橋、水前寺成趣園、阿蘇神社",
    44: "由布院温泉、宇佐神宮、九重“夢”大吊橋、臼杵石仏=臼杵磨崖仏、原尻の滝、別府温泉",
    45: "高千穂峡、鵜戸神宮、都井岬",
    46: "仙巌園、指宿温泉、佐多岬、霧島神宮、知覧特攻平和会館",
    47: "美ら海水族館=沖縄美ら海水族館、斎場御嶽、万座毛、国際通り、川平湾",
}
ISLANDS: dict[int, str] = {
    1: "礼文島、利尻島、奥尻島、焼尻島、天売島",
    4: "金華山=金華山 (宮城県)、田代島",
    6: "飛島=飛島 (山形県)",
    13: "伊豆大島、利島、新島、式根島、神津島、三宅島、御蔵島、八丈島、青ヶ島、父島、母島",
    14: "江の島、猿島",
    15: "佐渡島、粟島=粟島 (新潟県)",
    17: "舳倉島、能登島",
    22: "初島",
    23: "日間賀島、篠島、佐久島",
    24: "神島=神島 (三重県)、答志島",
    25: "竹生島、沖島",
    28: "淡路島、沼島、家島",
    30: "友ヶ島",
    32: "島後、西ノ島",
    33: "犬島",
    34: "宮島（厳島）=厳島、大久野島、因島、江田島",
    35: "周防大島（屋代島）=屋代島、祝島、見島、角島",
    37: "小豆島、直島、豊島=豊島 (香川県)",
    38: "大三島、伯方島",
    40: "能古島、志賀島、沖ノ島",
    42: "壱岐島、対馬、平戸島、福江島、中通島、軍艦島（端島）=端島 (長崎県)",
    43: "天草下島=下島 (天草諸島)、天草上島=上島 (天草諸島)",
    44: "姫島=姫島 (大分県)",
    45: "青島=青島 (宮崎県)",
    46: "桜島、種子島、屋久島、口永良部島、諏訪之瀬島、上甑島、奄美大島、喜界島、徳之島、沖永良部島、与論島",
    47: "伊江島、伊平屋島、久米島、渡嘉敷島、宮古島、伊良部島、多良間島、石垣島、竹富島、西表島、波照間島、与那国島、南大東島",
}

# 記事の座標では位置が合わないもの → [経度, 緯度]
COORD_OVERRIDES: dict[str, list[float]] = {
    "門司港レトロ": [130.96356, 33.94769],  # 記事に座標がない。区域の中の「旧門司税関」の座標
    "西ノ島": [132.995, 36.094],  # 記事に座標がない。島の中心部（西ノ島町浦郷・別府のあたり）
}
# 記事から読みが取れない・違うもの → 読み
YOMI_OVERRIDES: dict[str, str] = {
    "旭山動物園": "あさひやまどうぶつえん", "青い池": "あおいいけ",
    "山寺（立石寺）": "やまでら・りっしゃくじ", "鴨川シーワールド": "かもがわシーワールド", "鎌倉大仏": "かまくらだいぶつ",
    "横浜赤レンガ倉庫": "よこはまあかレンガそうこ", "黒部ダム": "くろべダム", "明治村": "めいじむら",
    "千里浜なぎさドライブウェイ": "ちりはまなぎさドライブウェイ", "富士急ハイランド": "ふじきゅうハイランド",
    "伊勢神宮（内宮）": "いせじんぐう・ないくう", "夫婦岩（二見興玉神社）": "めおといわ・ふたみおきたまじんじゃ",
    "鈴鹿サーキット": "すずかサーキット", "比叡山延暦寺": "ひえいざんえんりゃくじ", "白鬚神社": "しらひげじんじゃ",
    "黒壁スクエア": "くろかべスクエア", "金閣寺": "きんかくじ", "甲子園球場": "こうしえんきゅうじょう",
    "余部鉄橋": "あまるべてっきょう", "高野山金剛峯寺": "こうやさんこんごうぶじ", "投入堂（三佛寺）": "なげいれどう・さんぶつじ",
    "水木しげるロード": "みずきしげるロード", "出雲大社": "いずもたいしゃ・いずもおおやしろ", "岡山後楽園": "おかやまこうらくえん",
    "原爆ドーム": "げんばくドーム", "祖谷のかずら橋": "いやのかずらばし", "門司港レトロ": "もじこうレトロ",
    "グラバー園": "グラバーえん", "九重“夢”大吊橋": "ここのえゆめおおつりはし", "臼杵石仏": "うすきせきぶつ",
    "都井岬": "といみさき", "美ら海水族館": "ちゅらうみすいぞくかん", "斎場御嶽": "せーふぁうたき", "国際通り": "こくさいどおり",
    "東京タワー": "とうきょうタワー", "東京スカイツリー": "とうきょうスカイツリー", "東京ディズニーランド": "とうきょうディズニーランド",
    "猿島": "さるしま", "沖島": "おきしま", "西ノ島": "にしのしま", "宮島（厳島）": "みやじま・いつくしま",
    "周防大島（屋代島）": "すおうおおしま・やしろじま", "軍艦島（端島）": "ぐんかんじま・はしま",
    "天草下島": "あまくさしもしま", "天草上島": "あまくさかみしま", "青島": "あおしま",
}
# 読みのいらないもの（カタカナだけの名前）
KATAKANA_RE = re.compile(r"[ァ-ヶー・]+")
# 同じ名前がほかにもあって迷うもの → 問題に添える一言（県名は書かない）
HINTS: dict[str, str] = {
    "朝日岳": "東北にある、朝日連峰の主峰", "薬師岳": "北アルプスの山", "黒岳": "水晶岳とも呼ばれる、北アルプスの山",
    "千光寺": "坂と文学の町を見下ろす寺", "白鬚神社": "湖の中に立つ大鳥居で知られる",
    "青島": "「鬼の洗濯岩」に囲まれた島", "沖ノ島": "世界遺産「神宿る島」", "神島": "三島由紀夫『潮騒』の舞台",
    "沖島": "湖に浮かぶ、人の住む島", "西ノ島": "隠岐諸島の島", "豊島": "棚田と美術館の島", "飛島": "日本海の島",
    "粟島": "日本海の島", "猿島": "要塞の跡が残る無人島", "見島": "天然記念物の牛がいる島", "姫島": "1つの島で1つの村",
}

# 県庁所在地の代表駅のうち、下の選び方（新幹線・乗り入れの多さ）から漏れやすいもの：駅名 → 都道府県コード
CAPITAL_STATIONS = {
    "札幌": 1, "秋田": 5, "山形": 6, "前橋": 10, "浦和": 11, "金沢": 17, "甲府": 19, "岐阜": 21, "静岡": 22,
    "大津": 25, "大阪": 27, "神戸": 28, "奈良": 29, "鳥取": 31, "松江": 32, "山口": 35, "徳島": 36, "高松": 37,
    "松山": 38, "高知": 39, "佐賀": 41, "長崎": 42, "宮崎": 45, "那覇空港": 47,
}
# 乗り入れ路線がこれ以上の駅を「主な駅」に入れる。東京・大阪は多すぎるので厳しくする
MIN_LINES = 3
MIN_LINES_BIG_CITY = 4
BIG_CITY_PREFS = {13, 27}
# 同じ名前の駅がこれより近ければ、同じ場所の駅とみなす
SAME_PLACE_KM = 3


def parse_list(table: dict[int, str]) -> list[dict]:
    """「表示名=記事名」の一覧を [{n, w, pf}] にする。"""
    out = []
    for pf, text in table.items():
        for entry in text.split("、"):
            name, _, title = entry.partition("=")
            out.append({"n": name, "w": title or name, "pf": pf})
    return out


def fetch_mountains(cache: Cache) -> list[dict]:
    """「日本百名山」の一覧表から、山の名前と記事名を読む。"""
    data = cache.json("hyakumeizan", {"action": "parse", "page": "日本百名山", "prop": "wikitext"})
    return parse_mountains(data["parse"]["wikitext"])


def parse_mountains(wikitext: str) -> list[dict]:
    """一覧表の行から [{n, w, y, pf, pt?}] を取り出す（県境の山は pt に「秋田県・山形県」）。"""
    out = []
    for row in wikitext.split("\n|-"):
        cells = [c.strip() for c in row.strip().lstrip("|").split("||")]
        if len(cells) < 6 or not cells[0].strip().isdigit():
            continue
        m = re.search(r"\[\[([^\]|]+)(?:\|([^\]]+))?\]\]", cells[1])
        codes = [i for i, name in enumerate(PREFS) if name and name in cells[5]]
        if not m or not codes:
            continue
        yomi = re.sub(r"\{\{smaller\|([^}]*)\}\}", r"\1", cells[2]).strip()
        item = {"n": m.group(2) or m.group(1), "w": m.group(1), "y": yomi, "pf": codes[0]}
        if len(codes) > 1:
            item["pt"] = "・".join(PREFS[c] for c in codes)
        out.append(item)
    return out


def main_stations() -> list[dict]:
    """鉄道データから「主な駅」を選ぶ。同じ名前で近くにある駅は1つにまとめる。"""
    stations = json.loads((DATA_DIR / "stations.json").read_text(encoding="utf-8"))
    lines = json.loads((DATA_DIR / "lines.json").read_text(encoding="utf-8"))["lines"]
    shinkansen = {x["id"] for x in lines if "新幹線" in x["name"]}
    out: dict[tuple[str, int], dict] = {}
    for code, s in sorted(stations.items()):
        need = MIN_LINES_BIG_CITY if s["pf"] in BIG_CITY_PREFS else MIN_LINES
        if len(s["l"]) >= need or shinkansen & set(s["l"]) or CAPITAL_STATIONS.get(s["n"]) == s["pf"]:
            key = (s["n"], s["pf"])
            if key not in out or len(s["l"]) > out[key]["_l"]:
                out[key] = {"id": code, "n": s["n"], "pf": s["pf"], "p": s["p"], "_l": len(s["l"])}
    result = []
    for x in out.values():
        item = {k: v for k, v in x.items() if k != "_l"}
        alt = [{"p": s["p"], "pf": s["pf"]} for s in stations.values()
               if s["n"] == x["n"] and distance_km(s["p"], x["p"]) > SAME_PLACE_KM]
        if alt:  # 離れた所にある同じ名前の駅。そちらを答えても正解にする
            item["alt"] = alt
        result.append(item)
    return result


def locate(places: list[dict], cache: Cache, prefs: dict) -> list[str]:
    """記事から座標と読みを入れ、県の中にあるかを確かめる。

    Args:
        places: [{n, w, pf, pt?, y?}]。p（座標）と y（読み）を書き足す。
        cache: 取得結果の保存先。
        prefs: prefs.geojson。

    Returns:
        直す必要のあるもの（記事や座標がない・県が違う）の説明。
    """
    pages = fetch_pages([x["w"] for x in places], cache, ppprop="wikibase_item|disambiguation")
    need = [v["qid"] for v in pages.values() if not v["p"] and v["qid"]]
    coords = fetch_wikidata_coords(sorted(set(need)), cache) if need else {}
    index = PrefIndex(prefs)
    problems = []
    for x in places:
        page = pages[x["w"]]
        x["p"] = COORD_OVERRIDES.get(x["n"]) or page["p"] or coords.get(page["qid"])
        yomi = YOMI_OVERRIDES.get(x["n"]) or x.get("y") or page["y"]
        x["w"] = page["title"]
        if yomi:
            x["y"] = yomi
        if page["missing"] or page["disambig"] or not x["p"]:
            problems.append(f"{x['n']}（{x['w']}）：{'記事がない' if page['missing'] else '曖昧さ回避' if page['disambig'] else '座標がない'}")
            continue
        allowed = [i for i, name in enumerate(PREFS) if name and name in x.get("pt", PREFS[x["pf"]])]
        found = index.of(*x["p"])
        if found is None:  # 小さな島や海沿いは、簡略化した境界からはみ出す
            found = nearest_pref(*x["p"], prefs, allowed, max_km=40)
        if found not in allowed:
            problems.append(f"{x['n']}：一覧では{PREFS[x['pf']]}、座標{x['p']}は{PREFS[found] if found else '海の上'}")
        if x["n"] in HINTS:
            x["h"] = HINTS[x["n"]]
        if not yomi and not KATAKANA_RE.fullmatch(x["n"]):
            problems.append(f"{x['n']}：読みがない")
    return problems


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--refresh", action="store_true", help="保存済みの取得結果を使わずに取り直す")
    cache = Cache(RAW_DIR, ap.parse_args().refresh, USER_AGENT)
    prefs = load_prefs()
    genres = {"mountains": fetch_mountains(cache), "sights": parse_list(SIGHTS), "islands": parse_list(ISLANDS)}
    problems = [f"百名山が{len(genres['mountains'])}座しか読めない"] if len(genres["mountains"]) != 100 else []
    problems += locate([x for xs in genres.values() for x in xs], cache, prefs)
    genres["stations"] = main_stations()
    for key, xs in genres.items():
        for x in xs:
            if "id" not in x:  # 駅は駅コードが入っている
                x["id"] = x["w"]
        twice = [k for k, c in Counter(x["id"] for x in xs).items() if c > 1]
        if twice:
            problems.append(f"{key}：同じものが2回ある {twice}")
    for text in problems:
        print("要確認：", text)
    if any(not x.get("p") for xs in genres.values() for x in xs):
        print("座標のないものがあるので、書き出しませんでした")
        return 1
    data = {
        "source": "ウィキペディア日本語版の「日本百名山」と各記事（CC BY-SA 4.0）、国土数値情報（鉄道データ）",
        "built": time.strftime("%Y-%m-%d"),
        **genres,
    }
    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUT_PATH.write_bytes(json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
    print("、".join(f"{k} {len(v)}" for k, v in genres.items()), f"→ {OUT_PATH.stat().st_size:,}バイト")
    return 0


if __name__ == "__main__":
    sys.exit(main())
