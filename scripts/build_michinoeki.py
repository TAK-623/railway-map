"""道の駅のデータ（docs/michinoeki/data/stations.json）を作る。

駅の顔ぶれ（駅名・都道府県・市町村・登録回・登録年月・ホームページ）は、国土交通省「道の駅」一覧（Excel）を元にする。
位置はウィキデータ（P625）、なければウィキペディアの記事、それもなければ国土数値情報（道の駅データ、2019年1月時点）
から取る。読みはウィキペディアの記事の冒頭文から取る。国土数値情報の位置とは突き合わせて、離れていれば警告を出す。

使い方:
    python scripts/build_michinoeki.py            # 取得して作る（取得結果は raw/michinoeki/ に保存して使い回す）
    python scripts/build_michinoeki.py --refresh  # 保存済みの取得結果を使わず、取り直して作る

標準ライブラリだけで動く。
"""

from __future__ import annotations

import argparse
import io
import json
import re
import sys
import time
import unicodedata
import xml.etree.ElementTree as ET
import zipfile
from collections import defaultdict
from pathlib import Path

from buildlib import (
    PREFS, WIKIDATA_API, Cache, claim_coord, distance_km, fetch_pages, fetch_wikidata_coords, fetch_wikidata_entities,
    load_prefs, nearest_pref, pref_of,
)

ROOT = Path(__file__).resolve().parent.parent
RAW_DIR = ROOT / "raw" / "michinoeki"
OUT_PATH = ROOT / "docs" / "michinoeki" / "data" / "stations.json"

LIST_PAGE = "https://www.mlit.go.jp/road/Michi-no-Eki/list.html"
LIST_XLSX = "https://www.mlit.go.jp/road/Michi-no-Eki/file/list.xlsx"
P35_ZIP = "https://nlftp.mlit.go.jp/ksj/gml/data/P35/P35-18/P35-18_GML.zip"
P35_GEOJSON = "P35-18_GML/P35-18_Roadside_Station.geojson"
WD_CLASS = "Q1187691"  # ウィキデータの「道の駅」

# 地方（国土交通省の地方整備局の分け方。ただし国交省は長野県南部を中部に数えるが、ここでは県単位で関東にまとめる）
REGIONS: list[tuple[str, list[int]]] = [
    ("北海道", [1]),
    ("東北", [2, 3, 4, 5, 6, 7]),
    ("関東", [8, 9, 10, 11, 12, 13, 14, 19, 20]),
    ("北陸", [15, 16, 17]),
    ("中部", [21, 22, 23, 24]),
    ("近畿", [18, 25, 26, 27, 28, 29, 30]),
    ("中国", [31, 32, 33, 34, 35]),
    ("四国", [36, 37, 38, 39]),
    ("九州", [40, 41, 42, 43, 44, 45, 46]),
    ("沖縄", [47]),
]

COORD_GAP_KM = 2.0  # ウィキデータ・記事と国土数値情報の位置がこれ以上離れていたら警告する

# (都道府県, 一覧の駅名) → ウィキデータの ID（名前では見つからない・取り違えるもの）
MATCH_OVERRIDES: dict[tuple[str, str], str] = {}

# (都道府県, 一覧の駅名) → ([経度, 緯度], 出どころ)。どこにも位置がない駅（2026-12-20 に調べた）
COORD_OVERRIDES: dict[tuple[str, str], tuple[list[float], str]] = {
    ("北海道", "ふるびらたらこミュージアム"): ([140.63897, 43.26522], "OpenStreetMap"),
    ("山形県", "もがみ"): ([140.43144, 38.76013], "OpenStreetMap"),
    ("山形県", "新庄エコロジーガーデン原蚕の杜"): ([140.31209, 38.78128], "OpenStreetMap"),
    ("福島県", "石川"): ([140.42944, 37.16673], "地理院の住所検索：石川町字大橋58番地1（第64回登録の発表資料）"),
    ("埼玉県", "べに花の郷おけがわ"): ([139.52664, 35.99338], "地理院の住所検索：桶川市川田谷4324番地の1（関東の道の駅のページ）"),
    ("神奈川県", "やどりきテラス　清流の里"): ([139.12408, 35.40567], "地理院の住所検索：松田町寄（大字の位置）"),
    ("静岡県", "そらっと牧之原"): ([138.21271, 34.77714], "OpenStreetMap"),
    ("静岡県", "ゆとりえせとや"): ([138.20437, 34.92818], "OpenStreetMap"),
    ("兵庫県", "よかわ"): ([135.12276, 34.88504], "地理院の住所検索：三木市吉川町吉安222（近畿地方整備局のページ）"),
    ("兵庫県", "こんだ温泉ぬくもりの郷"): ([135.10617, 35.00134], "地理院の住所検索：丹波篠山市今田町今田新田21（こんだ薬師温泉ぬくもりの郷の住所）"),
    ("奈良県", "きなりの郷下北山"): ([135.94363, 34.06910], "地理院の住所検索：下北山村上池原（大字の位置。第63回登録の発表資料は上池原1026番地）"),
    ("長崎県", "２５１いいもりじゃがーロード"): ([130.04600, 32.78525], "OpenStreetMap"),
    ("熊本県", "﨑津"): ([130.02546, 32.31662], "OpenStreetMap"),
    ("熊本県", "ウェルネスあらお"): ([130.42791, 32.99115], "OpenStreetMap"),
    ("熊本県", "くらたけ天草戦国ミュージアム"): ([130.33389, 32.41443], "地理院の住所検索：天草市倉岳町棚底（大字の位置。住所は未確認）"),
}
# 位置がおおよそ（大字の位置など）の駅。地図のふきだしに「位置はおおよそ」と出す
APPROX: set[tuple[str, str]] = {
    ("神奈川県", "やどりきテラス　清流の里"),
    ("兵庫県", "こんだ温泉ぬくもりの郷"),
    ("奈良県", "きなりの郷下北山"),
    ("熊本県", "くらたけ天草戦国ミュージアム"),
}
# (都道府県, 一覧の駅名) → (使う位置の出どころ, 理由)。候補が食い違い、国土数値情報が古いもの
PREFER_SOURCE: dict[tuple[str, str], tuple[str, str]] = {
    ("北海道", "おとふけ"): ("ウィキデータ", "2022年に移転。地理院の住所検索（音更町なつぞら2番地）と合う"),
    ("岩手県", "たろう"): ("ウィキデータ", "移転。地理院の住所検索（宮古市田老二丁目5-1）と合う"),
    ("岩手県", "やまだ"): ("ウィキデータ", "移転。住所（山田町山田2-111-2）に近く、OpenStreetMap にも新旧の位置がある"),
    ("宮城県", "七ヶ宿"): ("ウィキデータ", "OpenStreetMap の位置と合う"),
}
# (都道府県, 一覧の駅名) → 読み（「みちのえき」を除く）
YOMI_OVERRIDES: dict[tuple[str, str], str] = {}
# (都道府県, 一覧の駅名) → 確認済みで警告を出さない理由
CHECKED_OK: dict[tuple[str, str], str] = {
    ("富山県", "利賀"): "国土数値情報の位置が OpenStreetMap と合う（ウィキデータは7km南）",
    ("沖縄県", "おおぎみ"): "国土数値情報の位置が OpenStreetMap と合う（ウィキデータは3km南）",
}

# 冒頭文「道の駅三笠（みちのえき みかさ）は…」の読み。カタカナや英字の混じる駅名もあるので許す
YOMI_RE = re.compile(r"（\s*(みちのえき[ぁ-ゖァ-ヺー・ 　A-Za-zＡ-Ｚａ-ｚ0-9０-９]*?)\s*[、，,）;；]")


# ---------------------------------------------------------------- 名前

def name_key(name: str) -> str:
    """駅名を突き合わせ用に正規化する（「道の駅」・かっこ書き・記号と空白を除く）。

    例: "道の駅 ほっと♡はぼろ" → "ほっとはぼろ"、"つど～る・プラザ・さわら" → "つどるプラザさわら"
    """
    s = unicodedata.normalize("NFKC", name or "").strip()
    s = re.sub(r"[（(][^（）()]*[）)]$", "", s).strip()
    s = re.sub(r"^道の駅", "", s)
    return re.sub(r"[\W_]", "", s)


def display_name(name: str) -> str:
    """一覧の駅名を表示用にする（全角空白を半角に、前後の空白を除く）。"""
    return re.sub(r"\s+", " ", name.replace("　", " ")).strip()


def parse_round(text: str) -> int | None:
    """"第12回" → 12"""
    m = re.search(r"(\d+)", unicodedata.normalize("NFKC", text or ""))
    return int(m.group(1)) if m else None


def parse_ym(text: str) -> str | None:
    """登録年月 "H5.4"・"R7.6"・"R元.8" → "1993-04"・"2025-06"・"2019-08"。読めなければ None。"""
    m = re.match(r"^\s*([HRhr])\s*(\d+|元)\s*[.．]\s*(\d+)", unicodedata.normalize("NFKC", text or ""))
    if not m:
        return None
    y = 1 if m.group(2) == "元" else int(m.group(2))
    year = (1988 if m.group(1).upper() == "H" else 2018) + y
    month = int(m.group(3))
    return f"{year}-{month:02d}" if 1 <= month <= 12 else None


def first_url(text: str) -> str:
    """ホームページの欄の最初の URL（「静岡側：https://…」のように2つ書かれた駅もある）。なければ ""。"""
    m = re.search(r"https?://[^\s　、，,]+", text or "")
    return m.group(0) if m else ""


def parse_asof(html: str) -> tuple[str | None, int | None]:
    """一覧のページの「令和8年9月4日現在で1,234駅」から (日付, 駅数) を読む。"""
    m = re.search(r"(令和|平成)(\d+|元)年(\d+)月(\d+)日現在で([\d,]+)駅", html)
    if not m:
        return None, None
    y = 1 if m.group(2) == "元" else int(m.group(2))
    year = (2018 if m.group(1) == "令和" else 1988) + y
    return f"{year}-{int(m.group(3)):02d}-{int(m.group(4)):02d}", int(m.group(5).replace(",", ""))


# ---------------------------------------------------------------- Excel

NS = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}


def _col(ref: str) -> int:
    """"C12" → 2（0から数える列番号）"""
    n = 0
    for ch in re.match(r"[A-Z]+", ref).group(0):
        n = n * 26 + ord(ch) - 64
    return n - 1


def read_xlsx_rows(data: bytes) -> list[list[str]]:
    """Excel ファイル（.xlsx）の最初のシートを、文字列の行のリストで返す。"""
    z = zipfile.ZipFile(io.BytesIO(data))
    shared: list[str] = []
    if "xl/sharedStrings.xml" in z.namelist():
        for si in ET.fromstring(z.read("xl/sharedStrings.xml")).findall("m:si", NS):
            # ふりがな（rPh）の中の t は含めない
            ts = si.findall("m:t", NS) + si.findall("m:r/m:t", NS)
            shared.append("".join(t.text or "" for t in ts))
    sheets = sorted(n for n in z.namelist() if re.fullmatch(r"xl/worksheets/sheet\d+\.xml", n))
    rows: list[list[str]] = []
    for row in ET.fromstring(z.read(sheets[0])).iter(f"{{{NS['m']}}}row"):
        cells: dict[int, str] = {}
        for c in row.findall("m:c", NS):
            t = c.get("t")
            if t == "inlineStr":
                val = "".join(x.text or "" for x in c.iter(f"{{{NS['m']}}}t"))
            else:
                v = c.find("m:v", NS)
                val = "" if v is None or v.text is None else v.text
                if t == "s" and val:
                    val = shared[int(val)]
            cells[_col(c.get("r"))] = val
        if cells:
            rows.append([cells.get(i, "") for i in range(max(cells) + 1)])
    return rows


def parse_official(rows: list[list[str]]) -> list[dict]:
    """国土交通省の一覧の行を駅のリストにする。

    Raises:
        ValueError: 見出しの行が見つからない、都道府県名が読めないとき。
    """
    head_i = next((i for i, r in enumerate(rows) if any(re.sub(r"\s", "", x) == "県名" for x in r)), None)
    if head_i is None:
        raise ValueError("一覧の見出しの行（県名）が見つかりません")
    head = [re.sub(r"\s", "", x) for x in rows[head_i]]

    def col(name: str) -> int:
        if name not in head:
            raise ValueError(f"一覧に「{name}」の列がありません（見出し: {head}）")
        return head.index(name)

    ci = {k: col(k) for k in ("県名", "駅名", "登録回", "登録年月", "所在地")}
    hp = head.index("ホームページアドレス") if "ホームページアドレス" in head else None
    out = []
    for r in rows[head_i + 1:]:
        cell = lambda i: (r[i] if i is not None and i < len(r) else "").strip()  # noqa: E731
        pref, name = cell(ci["県名"]), cell(ci["駅名"])
        if not pref and not name:
            continue
        if pref not in PREFS:
            raise ValueError(f"都道府県名「{pref}」が読めません（駅名: {name}）")
        out.append({
            "pref": pref, "pf": PREFS.index(pref), "name": name, "key": name_key(name),
            "round": parse_round(cell(ci["登録回"])), "ym": parse_ym(cell(ci["登録年月"])),
            "city": cell(ci["所在地"]), "hp": first_url(cell(hp)),
        })
    return out


# ---------------------------------------------------------------- ウィキデータ・国土数値情報

def fetch_wikidata_items(cache: Cache) -> list[dict]:
    """ウィキデータで「道の駅」とされている項目を集める。

    Returns:
        [{"q", "label", "kana", "p", "wiki", "dissolved"}]
    """
    qids: list[str] = []
    offset = 0
    for page in range(20):
        r = cache.json(f"wd_search_{page:02d}", {
            "action": "query", "list": "search", "srsearch": f"haswbstatement:P31={WD_CLASS}",
            "srnamespace": 0, "srlimit": 500, "sroffset": offset,
        }, WIKIDATA_API)
        qids += [x["title"] for x in r["query"]["search"]]
        if "continue" not in r:
            break
        offset = r["continue"]["sroffset"]
    ents = fetch_wikidata_entities(sorted(set(qids)), cache, props="labels|claims|sitelinks", name="wd_items",
                                   extra={"languages": "ja", "sitefilter": "jawiki"})
    out = []
    for q, e in ents.items():
        claims = e.get("claims", {})
        kana = None
        for c in claims.get("P1814", []):
            kana = c.get("mainsnak", {}).get("datavalue", {}).get("value") or kana
        out.append({
            "q": q,
            "label": (e.get("labels", {}).get("ja") or {}).get("value", ""),
            "kana": kana,
            "p": claim_coord(e),
            "wiki": (e.get("sitelinks", {}).get("jawiki") or {}).get("title"),
            "dissolved": bool(claims.get("P576")),
        })
    return out


def load_p35(data: bytes) -> list[dict]:
    """国土数値情報（道の駅データ）の駅。[{"pref", "city", "name", "key", "p"}]"""
    gj = json.loads(zipfile.ZipFile(io.BytesIO(data)).read(P35_GEOJSON).decode("utf-8"))
    out = []
    for f in gj["features"]:
        pr = f["properties"]
        lon, lat = f["geometry"]["coordinates"][:2]
        out.append({"pref": pr["P35_003"], "city": pr["P35_004"] or "", "name": pr["P35_006"] or "",
                    "key": name_key(pr["P35_006"]), "p": [round(lon, 5), round(lat, 5)]})
    return out


def in_pref(p: list[float] | None, pf: int, prefs: dict) -> bool | None:
    """座標が都道府県の中か（海沿いで簡略化した境界からはみ出すだけのものも中とみなす）。座標がなければ None。"""
    if not p:
        return None
    got = pref_of(p[0], p[1], prefs)
    if got is None:
        got = nearest_pref(p[0], p[1], prefs, [pf])
    return got == pf


def match_wikidata(stations: list[dict], items: list[dict], prefs: dict) -> tuple[dict[int, dict], list[str]]:
    """一覧の駅とウィキデータの項目を、名前と都道府県で結びつける。

    Returns:
        (一覧の行番号 → 項目, 警告)
    """
    by_key: dict[str, list[dict]] = defaultdict(list)
    by_q = {it["q"]: it for it in items}
    for it in items:
        for k in {name_key(it["label"]), name_key(it["wiki"] or "")} - {""}:
            by_key[k].append(it)
    matched: dict[int, dict] = {}
    warnings: list[str] = []
    for i, s in enumerate(stations):
        forced = MATCH_OVERRIDES.get((s["pref"], s["name"]))
        if forced:
            if forced in by_q:
                matched[i] = by_q[forced]
            else:
                warnings.append(f"{s['pref']} {s['name']}: MATCH_OVERRIDES の {forced} がウィキデータの道の駅にありません")
            continue
        cands = list({it["q"]: it for it in by_key.get(s["key"], [])}.values())
        # 同じ名前の駅が別の都道府県にもあるので、座標の都道府県で絞る（座標のない項目は残す）
        cands = [it for it in cands if in_pref(it["p"], s["pf"], prefs) is not False]
        if len(cands) > 1:  # 廃止していないもの、座標のあるものを選ぶ
            cands = [it for it in cands if not it["dissolved"]] or cands
            cands = [it for it in cands if it["p"]] or cands
        if len(cands) == 1:
            matched[i] = cands[0]
        elif len(cands) > 1:
            warnings.append(f"{s['pref']} {s['name']}: ウィキデータの候補が複数あります（{', '.join(it['q'] for it in cands)}）")
    used: dict[str, list[int]] = defaultdict(list)
    for i, it in matched.items():
        used[it["q"]].append(i)
    for q, idx in used.items():
        if len(idx) > 1:
            names = "、".join(f"{stations[i]['pref']} {stations[i]['name']}" for i in idx)
            warnings.append(f"ウィキデータの {q} が複数の駅に結びついています（{names}）")
    return matched, warnings


def guess_titles(s: dict) -> list[str]:
    """ウィキデータで見つからない駅の、ウィキペディアの記事名の候補。"""
    base = display_name(s["name"])
    nospace = base.replace(" ", "")
    out = [f"道の駅{nospace}", f"道の駅{base}", f"道の駅{nospace} ({s['pref']})"]
    return list(dict.fromkeys(out))


def match_by_title(stations: list[dict], idx: list[int], used_q: set[str], cache: Cache,
                   prefs: dict) -> dict[int, dict]:
    """ウィキデータで見つからない駅を、ウィキペディアの記事名を推測して探す。

    Returns:
        一覧の行番号 → 項目（{"q", "label", "kana", "p", "wiki", "dissolved"}、p は記事かウィキデータの座標）
    """
    titles = sorted({t for i in idx for t in guess_titles(stations[i])})
    pages = fetch_pages(titles, cache, YOMI_RE, ppprop="wikibase_item|disambiguation")
    found: dict[int, dict] = {}
    for i in idx:
        for t in guess_titles(stations[i]):
            pg = pages.get(t)
            if not pg or pg["missing"] or pg["disambig"] or not pg["qid"] or pg["qid"] in used_q:
                continue
            if not pg["title"].startswith("道の駅") or in_pref(pg["p"], stations[i]["pf"], prefs) is False:
                continue
            found[i] = {"q": pg["qid"], "label": pg["title"], "kana": None, "p": pg["p"], "wiki": pg["title"], "dissolved": False}
            used_q.add(pg["qid"])
            break
    wd = fetch_wikidata_coords(sorted({it["q"] for it in found.values() if not it["p"]}), cache)
    for it in found.values():
        it["p"] = it["p"] or wd.get(it["q"])
    return found


def match_p35(stations: list[dict], p35: list[dict]) -> dict[int, dict]:
    """一覧の駅と国土数値情報の駅を結びつける。

    名前が同じものを結び、残りは「同じ市町村に、結びついていない駅がどちらにも1つだけ」なら
    改名とみなして結ぶ（2019年1月以降の改名のため。結んだ駅には "renamed": True を付ける）。
    """
    by_key = {(p["pref"], p["key"]): p for p in p35}
    out: dict[int, dict] = {}
    for i, s in enumerate(stations):
        hit = by_key.get((s["pref"], s["key"]))
        if hit:
            out[i] = hit
    used = {id(p) for p in out.values()}
    left_s: dict[tuple[str, str], list[int]] = defaultdict(list)
    left_p: dict[tuple[str, str], list[dict]] = defaultdict(list)
    for i, s in enumerate(stations):
        if i not in out:
            left_s[(s["pref"], s["city"])].append(i)
    for p in p35:
        if id(p) not in used:
            left_p[(p["pref"], p["city"])].append(p)
    for k, idx in left_s.items():
        if len(idx) == 1 and len(left_p.get(k, [])) == 1:
            out[idx[0]] = {**left_p[k][0], "renamed": True}
    return out


# ---------------------------------------------------------------- 市町村の確認

REVGEO_URL = "https://mreversegeocoder.gsi.go.jp/reverse-geocoder/LonLatToAddress?lat={lat}&lon={lon}"
MUNI_JS = "https://maps.gsi.go.jp/js/muni.js"


def city_key(name: str) -> str:
    """市町村名を突き合わせ用にする（空白と、町村の前の郡名を除く）。"""
    s = re.sub(r"\s", "", unicodedata.normalize("NFKC", name or ""))
    s = s.translate(str.maketrans("ヶケヵ", "ケケカ"))  # 七ヶ宿町と七ケ宿町
    return re.sub(r"^\S+?郡(?=\S+[町村]$)", "", s)


def city_matches(official: str, muni: str) -> bool:
    """一覧の所在地（"空知郡南富良野町"・"札幌市"）と、地理院の市町村名（"南富良野町"・"札幌市中央区"）が同じか。"""
    m = city_key(muni)
    for o in (city_key(x) for x in re.split(r"[・、]", official) if x.strip()):
        if o and (m == o or m.startswith(o) or o.startswith(m)):
            return True
    return False


class CityChecker:
    """座標の市町村を、国土地理院の逆ジオコーダで調べる。"""

    def __init__(self, cache: Cache):
        self.cache = cache
        self._muni: dict[int, tuple[str, str]] | None = None

    def muni(self) -> dict[int, tuple[str, str]]:
        """市町村コード → (都道府県, 市町村名)"""
        if self._muni is None:
            js = self.cache.file("muni", MUNI_JS, ".js").decode("utf-8")
            self._muni = {int(c): (pf, name) for c, pf, name in
                          re.findall(r"\[\"(\d+)\"\]\s*=\s*'\d+,([^,]+),\d+,([^']+)'", js)}
        return self._muni

    def city_of(self, p: list[float]) -> tuple[str, str] | None:
        """座標の (都道府県, 市町村名)。海の上などで分からなければ None。"""
        r = self.cache.url_json("rev", REVGEO_URL.format(lat=p[1], lon=p[0]))
        code = (r.get("results") or {}).get("muniCd")
        return self.muni().get(int(code)) if code and str(code).isdigit() else None

    def matches(self, p: list[float], s: dict) -> bool | None:
        """座標が一覧の都道府県・市町村の中か。分からなければ None。"""
        got = self.city_of(p)
        if not got:
            return None
        return got[0] == s["pref"] and city_matches(s["city"], got[1])


# ---------------------------------------------------------------- 本体

def station_id(s: dict, item: dict | None) -> str:
    """記録に使う ID。ウィキデータの ID（改名しても変わらない）、なければ都道府県と名前から作る。"""
    return item["q"] if item else f"m{s['pf']:02d}-{s['key']}"


def strip_yomi(y: str | None) -> str | None:
    """"みちのえきみかさ" → "みかさ"（カタカナはひらがなにする）"""
    if not y:
        return None
    y = re.sub(r"^(みちのえき|ミチノエキ)", "", y.replace(" ", "").replace("　", ""))
    y = "".join(chr(ord(ch) - 0x60) if "ァ" <= ch <= "ヶ" else ch for ch in y)
    return y or None


def build(refresh: bool) -> tuple[dict, list[str]]:
    """stations.json の中身を作る。

    Returns:
        (stations.json の中身, 警告のリスト)。

    Raises:
        ValueError: 一覧の件数や都道府県名がおかしく、そのまま出力できないとき。
    """
    cache = Cache(RAW_DIR, refresh)
    asof, expected = parse_asof(cache.file("list_page", LIST_PAGE, ".html").decode("utf-8-sig", errors="replace"))
    stations = parse_official(read_xlsx_rows(cache.file("list", LIST_XLSX, ".xlsx")))
    if expected is not None and len(stations) != expected:
        raise ValueError(f"一覧の駅が {len(stations)} 件で、ページに書かれた {expected} 駅と合いません")

    prefs = load_prefs()
    items = fetch_wikidata_items(cache)
    matched, warnings = match_wikidata(stations, items, prefs)
    unmatched = [i for i in range(len(stations)) if i not in matched]
    matched.update(match_by_title(stations, unmatched, {it["q"] for it in matched.values()}, cache, prefs))
    p35 = match_p35(stations, load_p35(cache.file("p35", P35_ZIP, ".zip")))
    titles = sorted({it["wiki"] for it in matched.values() if it["wiki"]})
    pages = fetch_pages(titles, cache, YOMI_RE)
    checker = CityChecker(cache)

    out = []
    ids: set[str] = set()
    for i, s in enumerate(stations):
        key = (s["pref"], s["name"])
        label = f"{s['pref']} {s['name']}"
        ok = key in CHECKED_OK
        item = matched.get(i)
        page = pages.get(item["wiki"]) if item and item["wiki"] else None
        # 位置の候補（先にあるほど優先）。国土数値情報は国の座標データが元なので、名前が同じなら一番に使う
        cands: list[tuple[str, list[float]]] = []
        hit = p35.get(i)
        if hit and not hit.get("renamed"):
            cands.append(("国土数値情報", hit["p"]))
        if item and item["p"]:
            cands.append(("ウィキデータ", item["p"]))
        if page and page["p"]:
            cands.append(("記事", page["p"]))
        if hit and hit.get("renamed") and not cands:
            # 改名とみなした駅は、移転や別の駅のこともあるので、ほかに候補がないときだけ使う
            cands.append((f"国土数値情報（{hit['name']}）", hit["p"]))
        if key in COORD_OVERRIDES:
            cands = [("手入力", COORD_OVERRIDES[key][0])]
        if not cands:
            warnings.append(f"{label}: 位置がありません（COORD_OVERRIDES に追加してください）")
            continue
        src, p = cands[0]
        if key in PREFER_SOURCE:
            chosen = [c for c in cands if c[0] == PREFER_SOURCE[key][0]]
            if chosen:
                src, p = chosen[0]
            else:
                warnings.append(f"{label}: PREFER_SOURCE の{PREFER_SOURCE[key][0]}の位置がありません")
        elif not ok:
            far = [c for c in cands[1:] if distance_km(c[1], p) > COORD_GAP_KM]
            if far:
                # 候補が食い違うときは、一覧の市町村に入っている方を使う
                good = [c for c in [cands[0], *far] if checker.matches(c[1], s)]
                if len(good) == 1:
                    src, p = good[0]
                else:
                    why = "どちらも" if good else "どれも"
                    detail = "、".join(f"{n} {c}" for n, c in [cands[0], *far])
                    warnings.append(f"{label}（{s['city']}）: 位置の候補が {distance_km(far[0][1], cands[0][1]):.1f}km 離れていて、"
                                    f"{why}{'市町村に入っています' if good else '市町村に入っていません'}（{detail}）。{src}を使います")
            elif len(cands) == 1 and checker.matches(p, s) is False:
                got = checker.city_of(p)
                warnings.append(f"{label}: {src}の位置が{s['city']}ではなく{''.join(got) if got else '不明'}です（{p}）")
        if not ok and not in_pref(p, s["pf"], prefs) and not checker.matches(p, s):
            # 簡略化した境界では県境の外に見える駅もあるので、市町村でも確かめてから知らせる
            got = pref_of(p[0], p[1], prefs)
            warnings.append(f"{label}: 位置が{PREFS[got] if got else 'どの都道府県の範囲にも入らない'}です（{p}）")
        sid = station_id(s, item)
        if sid in ids:
            raise ValueError(f"{label}: ID {sid} が重なっています")
        ids.add(sid)
        st = {"id": sid, "n": display_name(s["name"]), "pf": s["pf"], "city": s["city"], "p": p}
        if key in APPROX:
            st["pa"] = 1
        yomi = YOMI_OVERRIDES.get(key) or strip_yomi(page["y"] if page else None) or strip_yomi(item["kana"] if item else None)
        if yomi:
            st["y"] = yomi
        if s["round"]:
            st["k"] = s["round"]
        if s["ym"]:
            st["ym"] = s["ym"]
        if s["hp"]:
            st["u"] = s["hp"]
        if page and not page["missing"]:
            st["w"] = page["title"]
        out.append(st)

    regions = [{"n": name, "pf": pfs} for name, pfs in REGIONS]
    data = {
        "source": "国土交通省「道の駅」一覧",
        "coords": "国土数値情報（道の駅データ、国土交通省）、ウィキデータ、ウィキペディア、OpenStreetMap（© OpenStreetMap contributors）、国土地理院の住所検索",
        "asof": asof,
        "built": time.strftime("%Y-%m-%d"),
        "regions": regions,
        "stations": out,
    }
    return data, warnings


def main(argv: list[str] | None = None) -> int:
    """コマンドラインから実行する。

    Returns:
        終了コード（0=成功、1=位置が足りないなど出力できなかった）。
    """
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--refresh", action="store_true", help="保存済みの取得結果を使わず、取り直して作る")
    args = ap.parse_args(argv)
    try:
        data, warnings = build(args.refresh)
    except (ValueError, RuntimeError) as e:
        print(f"エラー: {e}", file=sys.stderr)
        return 1
    for w in warnings:
        print(f"警告: {w}", file=sys.stderr)
    missing = sum(1 for w in warnings if "位置がありません" in w)
    if missing:
        print(f"エラー: 位置のない駅が {missing} 件あります", file=sys.stderr)
        return 1
    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUT_PATH.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    yomi = sum(1 for s in data["stations"] if "y" in s)
    print(f"{OUT_PATH.relative_to(ROOT)} に {len(data['stations'])} 駅を書き出しました"
          f"（{data['asof']} 時点、読みあり {yomi} 駅、警告 {len(warnings)} 件）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
