"""日本地図あてゲームの「都道府県・政令市・県庁所在地・市町村」の問題と形を作る。

問題の一覧（docs/quiz/data/areas.json）と、県ごとの市区町村の形（docs/quiz/data/areas/NN.geojson）を書く。
ゲームは、タップした場所がその県・市区町村の形の中なら正解にし、外なら境までの距離で採点する。

- 市区町村の形：国土数値情報「行政区域（N03）」の都道府県別ファイル。政令市は区をまとめて1つの市にする。
  所属未定地と北方領土の6村は入れない。隣の市区町村と境界を共有したまま簡略化する（境に隙間や重なりを作らない）
- 読みがな：総務省「全国地方公共団体コード」（半角カナをひらがなにする）
- 都道府県の形：白地図と同じ docs/data/prefs.geojson（ゲームもこれで判定する）。代表点と、
  市町村を県で選んだときに最初に見せる範囲を、ここで決める
- 記事名：ウィキペディアで、名前のままの記事が曖昧さ回避でないかを確かめ、
  同じ名前の市区町村がほかの県にもあるときや曖昧さ回避のときは「名前 (都道府県名)」にする

使い方:
    pip install shapely
    python scripts/build_quiz_areas.py raw/n03            # 読みがな・記事名は raw/quiz_areas/ に保存して使い回す
    python scripts/build_quiz_areas.py raw/n03 --refresh  # 取り直して作る

raw/n03 には N03 の都道府県別 GeoJSON を 01.geojson〜47.geojson の名前で置く（README「データの更新」参照）。
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import math
import sys
import unicodedata
from collections import Counter
from pathlib import Path

from buildlib import PREFS, ROOT, Cache, distance_km, read_xlsx_rows

RAW_DIR = ROOT / "raw" / "quiz_areas"
OUT_INDEX = ROOT / "docs" / "quiz" / "data" / "areas.json"
OUT_DIR = ROOT / "docs" / "quiz" / "data" / "areas"
PREFS_PATH = ROOT / "docs" / "data" / "prefs.geojson"
CODE_XLSX = "https://www.soumu.go.jp/main_content/000925835.xlsx"  # 全国地方公共団体コード（令和6年1月1日現在）
AS_OF = "2025-01-01"  # N03 の基準日
USER_AGENT = "map-data-build/1.0"

SIMPLIFY_DEG = 0.0012   # 簡略化の許容（約120m）。ゲームで一番寄ったとき（縮尺10、1画素≒120m）に約1画素
PRECISION = 4           # 座標の小数の桁（約10m）
MIN_PART_KM2 = 0.1      # これより小さい島や飛び地は形に入れない（その市区町村でいちばん大きい形は残す）
HOME_KM = 200           # 県を選んだときに最初に見せる範囲に入れる、本土からの距離。遠い離島は地図を動かして見る
HOME_KM_BY_PREF = {13: 50}  # 東京は伊豆諸島まで入れると23区が小さくて見えないので、本土だけを見せる
WIKI_BATCH = 50         # ウィキペディアに一度に問い合わせる記事の数

UNASSIGNED = "所属未定地"
NORTHERN_TERRITORIES = {"01695", "01696", "01697", "01698", "01699", "01700"}  # 色丹村など。形にも問題にも入れない
KINDS = ("市", "町", "村", "区")
# 都道府県庁所在地（東京都は都庁のある新宿区）
CAPITALS = {
    1: "札幌市", 2: "青森市", 3: "盛岡市", 4: "仙台市", 5: "秋田市", 6: "山形市", 7: "福島市", 8: "水戸市",
    9: "宇都宮市", 10: "前橋市", 11: "さいたま市", 12: "千葉市", 13: "新宿区", 14: "横浜市", 15: "新潟市",
    16: "富山市", 17: "金沢市", 18: "福井市", 19: "甲府市", 20: "長野市", 21: "岐阜市", 22: "静岡市",
    23: "名古屋市", 24: "津市", 25: "大津市", 26: "京都市", 27: "大阪市", 28: "神戸市", 29: "奈良市",
    30: "和歌山市", 31: "鳥取市", 32: "松江市", 33: "岡山市", 34: "広島市", 35: "山口市", 36: "徳島市",
    37: "高松市", 38: "松山市", 39: "高知市", 40: "福岡市", 41: "佐賀市", 42: "長崎市", 43: "熊本市",
    44: "大分市", 45: "宮崎市", 46: "鹿児島市", 47: "那覇市",
}


# ---------------------------------------------------------------- 読みがな

def to_hiragana(kana: str | None) -> str:
    """半角・全角のカタカナをひらがなにする（長音の「ー」はそのまま）。

    Args:
        kana: 総務省の一覧のカナ（例: "ｻｯﾎﾟﾛｼ"）。

    Returns:
        ひらがな（例: "さっぽろし"）。空なら空文字。
    """
    text = unicodedata.normalize("NFKC", kana or "")
    return "".join(chr(ord(c) - 0x60) if "ァ" <= c <= "ヶ" else c for c in text)


def parse_codes(rows: list[list[str]]) -> tuple[dict[int, dict], dict[tuple[int, str], dict]]:
    """総務省「全国地方公共団体コード」の行から、都道府県と市区町村の名前・読み・コードを取り出す。

    Args:
        rows: 一覧の最初のシートの行（1行目は見出し）。列は 団体コード・都道府県名・市区町村名・都道府県名カナ・市区町村名カナ。

    Returns:
        (都道府県, 市区町村)。都道府県は {コード: {"n", "y"}}、市区町村は {(都道府県コード, 名前): {"id": 5桁のコード, "n", "y"}}。
        北方領土の6村は入れない（古宇郡の泊村と同じ名前の泊村があるため）。

    Raises:
        ValueError: 同じ県に同じ名前の市区町村が2つあるとき。
    """
    prefs: dict[int, dict] = {}
    munis: dict[tuple[int, str], dict] = {}
    for row in rows[1:]:
        cell = lambda i: (row[i] if i < len(row) else "").strip()  # noqa: E731
        code = cell(0)
        if not code.isdigit():
            continue
        code = code.zfill(6)
        pf, name = int(code[:2]), cell(2)
        if not name:
            prefs[pf] = {"n": cell(1), "y": to_hiragana(cell(3))}
            continue
        if code[:5] in NORTHERN_TERRITORIES:
            continue
        if (pf, name) in munis:
            raise ValueError(f"{PREFS[pf]}に「{name}」が2つあります")
        munis[(pf, name)] = {"id": code[:5], "n": name, "y": to_hiragana(cell(4))}
    return prefs, munis


# ---------------------------------------------------------------- 形

def area_km2(geom) -> float:
    """経度・緯度の形の面積（km²、形の中心の緯度で近似）。"""
    if geom.is_empty:
        return 0.0
    lat = geom.centroid.y
    return geom.area * 111.32 * math.cos(math.radians(lat)) * 110.57


def polygons_of(geom) -> list:
    """Polygon・MultiPolygon・GeometryCollection から Polygon だけを取り出す。"""
    if geom.is_empty:
        return []
    if geom.geom_type == "Polygon":
        return [geom]
    if hasattr(geom, "geoms"):
        return [p for g in geom.geoms for p in polygons_of(g)]
    return []


def group_features(features: list[dict], pf: int, codes: dict[tuple[int, str], dict]) -> tuple[dict[str, dict], list[str]]:
    """N03 の1県分の地物を、市区町村ごとにまとめる。政令市は区をまとめて1つの市にする。

    Args:
        features: N03 の GeoJSON の地物。
        pf: 都道府県コード。
        codes: parse_codes の市区町村。

    Returns:
        ({5桁のコード: {"n", "y", "s": 政令市か, "parts": [GeoJSON の geometry, ...]}}, 警告の文)。
        名前は総務省の一覧のものを使う。N03 と字が違うとき（檮原町と梼原町など）はコードで突き合わせる。
        所属未定地と北方領土の6村は入れない。
    """
    by_code = {v["id"]: v for (p, _), v in codes.items() if p == pf}
    out: dict[str, dict] = {}
    warns: list[str] = []
    for f in features:
        p = f["properties"]
        name, code = p.get("N03_004"), p.get("N03_007")
        if not name or name == UNASSIGNED or code in NORTHERN_TERRITORIES:
            continue
        info = codes.get((pf, name)) or (None if p.get("N03_005") else by_code.get(code))
        if info is None:
            warns.append(f"{PREFS[pf]}の「{name}」（{code}）が総務省の一覧にありません")
            continue
        ward = bool(p.get("N03_005"))
        if not ward and info["id"] != code:
            warns.append(f"{PREFS[pf]}の「{name}」のコードが違います（N03 {code}、総務省 {info['id']}）")
        m = out.setdefault(info["id"], {"n": info["n"], "y": info["y"], "s": False, "parts": []})
        m["s"] = m["s"] or ward
        m["parts"].append(f["geometry"])
    return out, warns


def merge_parts(parts: list[dict], min_km2: float = MIN_PART_KM2):
    """1つの市区町村の形をまとめ、小さな島や飛び地を落とす。

    Args:
        parts: GeoJSON の geometry。
        min_km2: これより小さい形は落とす。ただし、いちばん大きい形は必ず残す。

    Returns:
        shapely の Polygon または MultiPolygon。

    Raises:
        ValueError: 形が1つもないとき。
    """
    import shapely
    from shapely.geometry import shape

    merged = shapely.union_all([shapely.make_valid(shape(g)) for g in parts])
    polys = polygons_of(merged)
    if not polys:
        raise ValueError("形がありません")
    keep = [p for p in polys if area_km2(p) >= min_km2] or [max(polys, key=lambda p: p.area)]
    return shapely.union_all(keep)


def simplify_coverage(geoms: list, tolerance: float = SIMPLIFY_DEG) -> list:
    """隣どうしの境界を共有したまま簡略化する。簡略化で消えてしまう形は、元の形のまま残す。"""
    import numpy as np
    import shapely

    simple = shapely.coverage_simplify(np.array(geoms, dtype=object), tolerance)
    out = []
    for g, s in zip(geoms, simple):
        polys = polygons_of(shapely.make_valid(shapely.set_precision(s, 10 ** -PRECISION)))
        out.append(shapely.union_all(polys) if polys else g)
    return out


def representative_point(geom) -> list[float]:
    """形の代表点（いちばん大きい形の、縁からいちばん遠い点）。名前の札を立てる場所に使う。"""
    from shapely.ops import polylabel

    main = max(polygons_of(geom), key=lambda p: p.area)
    p = polylabel(main, tolerance=0.0005)
    return [round(p.x, 5), round(p.y, 5)]


def rounded(coords, digits: int = PRECISION):
    """座標の入れ子のリストを、小数 digits 桁に丸める（ファイルを小さくするため）。"""
    if isinstance(coords, (int, float)):
        return round(coords, digits)
    return [rounded(c, digits) for c in coords]


def geometry_json(geom) -> dict:
    """shapely の形を、座標を丸めた GeoJSON の geometry にする。"""
    from shapely.geometry import mapping

    g = mapping(geom)
    return {"type": g["type"], "coordinates": rounded(json.loads(json.dumps(g["coordinates"])))}


def home_bounds(main, geoms: list, points: list[list[float]], max_km: float = HOME_KM) -> list[list[float]]:
    """県を選んだときに最初に見せる範囲。本土と、本土から max_km 以内にある市区町村を入れる。

    Args:
        main: 県のいちばん大きい形（本土）。
        geoms: 県の市区町村の形。
        points: 市区町村の代表点（geoms と同じ順）。
        max_km: 本土からこれより遠い市区町村（遠い離島）は入れない。

    Returns:
        [[西, 南], [東, 北]]。
    """
    from shapely.geometry import Point
    from shapely.ops import nearest_points

    w, s, e, n = main.bounds
    for g, p in zip(geoms, points):
        near = nearest_points(main, Point(p))[0]
        if distance_km([near.x, near.y], p) <= max_km:
            gw, gs, ge, gn = g.bounds
            w, s, e, n = min(w, gw), min(s, gs), max(e, ge), max(n, gn)
    return [[round(w, 3), round(s, 3)], [round(e, 3), round(n, 3)]]


# ---------------------------------------------------------------- 記事名

def wiki_titles(munis: list[dict], cache: Cache) -> tuple[dict[str, str], list[str]]:
    """市区町村のウィキペディアの記事名を決める。

    ほかの県に同じ名前の市区町村があるとき、または名前のままの記事が曖昧さ回避・存在しないときは
    「名前 (都道府県名)」を使う。それもなければ名前のままにして警告を出す。

    Args:
        munis: 市区町村（"id", "n", "pf" を持つ）。
        cache: 問い合わせの保存先。

    Returns:
        ({コード: 記事名（名前と違うものだけ）}, 警告の文)。
    """
    dup = {n for n, c in Counter(m["n"] for m in munis).items() if c > 1}
    plain = sorted({m["n"] for m in munis if m["n"] not in dup})
    bad = {t for t, ok in check_titles(plain, cache).items() if not ok}
    want = {m["id"]: f"{m['n']} ({PREFS[m['pf']]})" for m in munis if m["n"] in dup or m["n"] in bad}
    found = check_titles(sorted(set(want.values())), cache)
    out: dict[str, str] = {}
    warns: list[str] = []
    for m in munis:
        title = want.get(m["id"])
        if title is None:
            continue
        if found.get(title):
            out[m["id"]] = title
        else:
            warns.append(f"記事が見つかりません：{m['n']}（{PREFS[m['pf']]}）")
    return out, warns


def check_titles(titles: list[str], cache: Cache) -> dict[str, bool]:
    """記事名ごとに、曖昧さ回避でない記事があるか（転送は転送先で判断する）。"""
    result: dict[str, bool] = {}
    for i in range(0, len(titles), WIKI_BATCH):
        batch = titles[i:i + WIKI_BATCH]
        data = cache.json("titles", {"action": "query", "titles": "|".join(batch), "redirects": 1,
                                     "prop": "pageprops", "ppprop": "disambiguation"})
        q = data.get("query", {})
        alias = {x["from"]: x["to"] for x in q.get("normalized", []) + q.get("redirects", [])}
        pages = {p["title"]: p for p in q.get("pages", [])}
        for t in batch:
            name = t
            for _ in range(3):  # 正規化 → 転送の順に追う
                name = alias.get(name, name)
            page = pages.get(name, {})
            result[t] = bool(page) and not page.get("missing") and "disambiguation" not in page.get("pageprops", {})
    return result


# ---------------------------------------------------------------- 全体

def load_pref_shapes() -> dict[int, object]:
    """白地図の都道府県の形（docs/data/prefs.geojson）を読む。"""
    from shapely.geometry import shape

    data = json.loads(PREFS_PATH.read_text(encoding="utf-8"))
    return {f["properties"]["c"]: shape(f["geometry"]) for f in data["features"]}


def kind_of(name: str) -> str:
    """市区町村の種類（市・町・村・区）。区は東京の特別区。"""
    if not name.endswith(KINDS):
        raise ValueError(f"市町村の種類が分かりません：{name}")
    return name[-1]


def build_pref(pf: int, features: list[dict], codes: dict) -> tuple[list[dict], list, list[str]]:
    """1県分の市区町村をまとめて簡略化する。

    Returns:
        (市区町村の一覧, 形（一覧と同じ順）, 警告の文)。一覧は id・n・y・pf・p・k・s を持つ。
    """
    groups, warns = group_features(features, pf, codes)
    ids = sorted(groups)
    geoms = simplify_coverage([merge_parts(groups[i]["parts"]) for i in ids])
    munis = []
    for i, g in zip(ids, geoms):
        m = groups[i]
        entry = {"id": i, "n": m["n"], "y": m["y"], "pf": pf, "p": representative_point(g), "k": kind_of(m["n"])}
        if m["s"]:
            entry["s"] = 1
        if CAPITALS[pf] == m["n"]:
            entry["cap"] = 1
        munis.append(entry)
    return munis, geoms, warns


def write_json(path: Path, obj) -> None:
    """区切りの空白を入れずに UTF-8 で書く。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    """問題の一覧と県ごとの形を作る。"""
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("n03", type=Path, help="N03 の都道府県別 GeoJSON（01.geojson〜47.geojson）を置いたフォルダ")
    ap.add_argument("--refresh", action="store_true", help="保存済みの読みがな・記事名を使わず取り直す")
    args = ap.parse_args(argv)

    cache = Cache(RAW_DIR, args.refresh, USER_AGENT)
    pref_names, codes = parse_codes(read_xlsx_rows(cache.file("codes", CODE_XLSX, ".xlsx")))
    pref_shapes = load_pref_shapes()
    munis: list[dict] = []
    prefs: list[dict] = []
    warns: list[str] = []
    for pf in range(1, 48):
        path = args.n03 / f"{pf:02d}.geojson"
        if not path.exists():
            print(f"見つかりません：{path}", file=sys.stderr)
            return 1
        features = json.loads(path.read_text(encoding="utf-8"))["features"]
        items, geoms, w = build_pref(pf, features, codes)
        warns += w
        main_land = max(polygons_of(pref_shapes[pf]), key=lambda p: p.area)
        caps = [m for m in items if m.get("cap")]
        if len(caps) != 1:
            warns.append(f"{PREFS[pf]}の県庁所在地「{CAPITALS[pf]}」が見つかりません")
        prefs.append({"pf": pf, "n": pref_names[pf]["n"], "y": pref_names[pf]["y"], "p": representative_point(pref_shapes[pf]),
                      "cap": CAPITALS[pf], "b": home_bounds(main_land, geoms, [m["p"] for m in items], HOME_KM_BY_PREF.get(pf, HOME_KM))})
        write_json(OUT_DIR / f"{pf:02d}.geojson", {"type": "FeatureCollection", "features": [
            {"type": "Feature", "properties": {"c": m["id"]}, "geometry": geometry_json(g)} for m, g in zip(items, geoms)]})
        munis += items
        print(f"{pf:02d} {PREFS[pf]} {len(items)}件 {(OUT_DIR / f'{pf:02d}.geojson').stat().st_size // 1024}KB")

    titles, w = wiki_titles(munis, cache)
    warns += w
    for m in munis:
        if m["id"] in titles:
            m["w"] = titles[m["id"]]
    write_json(OUT_INDEX, {
        "source": "国土数値情報「行政区域データ」（国土交通省、2025年1月1日時点）、総務省「全国地方公共団体コード」",
        "asOf": AS_OF,
        "built": dt.date.today().isoformat(),
        "prefs": prefs,
        "munis": munis,
    })
    kinds = Counter(m["k"] for m in munis)
    print(f"市区町村 {len(munis)}件（{dict(kinds)}）、政令市 {sum(1 for m in munis if m.get('s'))}、"
          f"県庁所在地 {sum(1 for m in munis if m.get('cap'))}、記事名を変えたもの {len(titles)}")
    print(f"{OUT_INDEX.name} {OUT_INDEX.stat().st_size // 1024}KB、形の合計 "
          f"{sum(p.stat().st_size for p in OUT_DIR.glob('*.geojson')) // 1024}KB")
    for w in warns:
        print("警告:", w)
    return 0


if __name__ == "__main__":
    sys.exit(main())
