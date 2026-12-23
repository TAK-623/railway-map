"""SA・PAマップのデータ（docs/sapa/data/sapa.json）を作る。

1. 国土数値情報「高速道路時系列データ（N06）」から、いま供用している高速道路の線を読む
   （高速自動車国道・自動車専用道路・本四高速・首都高などの都市高速を含む）
2. OpenStreetMap の休憩施設（highway=services / rest_area）のうち、名前が「◯◯SA」「◯◯PA」のものを集める
   （道の駅・コインパーキングなどは除く。道の駅を兼ねる SA・PA は SA・PA として入れる）。
   N06 には京葉道路・横浜横須賀道路・第二神明などの一般有料道路やバイパスがないので、
   名前が SA・PA なら N06 の線から離れていても入れ、その数を知らせる
3. 上り・下りなどで分かれている施設を、名前と距離でまとめて1か所にする
   OpenStreetMap にない SA・PA は、ウィキデータ（「サービスエリア」「パーキングエリア」の項目で、
   位置があり廃止されていないもの）から足す。近くに同じ種類の施設があれば足さない
4. 路線名（近くの高速道路の OSM の名前）、都道府県・市町村（国土地理院の逆ジオコーダ）を付ける

取得結果は raw/sapa/ に保存し、2回目からはそれを使う（--refresh で取り直す）。

使い方:
    python scripts/build_sapa.py
"""

from __future__ import annotations

import argparse
import io
import json
import math
import re
import sys
import unicodedata
import urllib.parse
import zipfile
from collections import defaultdict
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from buildlib import PREFS, Cache, PrefIndex, load_prefs  # noqa: E402
from build_michinoeki import REGIONS, CityChecker  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
RAW = ROOT / "raw" / "sapa"
OUT = ROOT / "docs" / "sapa" / "data" / "sapa.json"

N06_URL = "https://nlftp.mlit.go.jp/ksj/gml/data/N06/N06-25/N06-25_GML.zip"
N06_FILE = "UTF-8/N06-25_HighwaySection.geojson"

TILE_DEG = 2        # OSM に問い合わせる範囲（度）。全国を一度に聞くと断られるため区切る
NEAR_M = 1000       # 高速道路の線からこれより離れた施設は使わない（一般道の同名の駐車場など）
GROUP_KM = 5.0      # 同じ名前の施設がこれより近ければ、上り・下りなどの組としてまとめる
ROUTE_KM = 3.0      # 路線名を付けるとき、これより遠い道の名前は使わない
WD_CLASSES = ("Q60985097", "Q785979")  # ウィキデータの「サービスエリア」「パーキングエリア」
WD_NEAR_KM = 3.0   # ウィキデータの項目は、これより近くに同じ種類（SA・PA）の施設があれば足さない
NUDGES = [(dx * s, dy * s) for s in (0.003, 0.01) for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1))]  # 都道府県を調べ直すときのずらし（度）

# 「海老名SA (上り)」「江戸崎PA(外回り)」「大井PA 西行き」などから、名前と種類を取り出す
DIRECTION_RE = re.compile(r"\s*[(（][^)）]*[)）]\s*$")
DIRECTION_WORD_RE = re.compile(r"\s+(上り線?|下り線?|内回り|外回り|[東西南北]行き?)$")
NAME_RE = re.compile(r"(.+?)\s*(SA|PA)")
PART_SEP_RE = re.compile(r"\s*[;・･]\s*")  # 「伊賀SA (下り);道の駅いが」「山東PA・道の駅但馬のまほろば」
NAME_KEYS = ("name:ja", "name", "short_name", "official_name", "alt_name")  # この順に名前を見る


def parse_name(name: str) -> tuple[str, str] | None:
    """OSM の名前から（施設名, "SA" か "PA"）を取り出す。SA・PA でなければ None。

    道の駅を兼ねる施設（「富楽里PA;道の駅富楽里とみやま」）は、SA・PA の部分を使う。

    Args:
        name: OSM の name（例：「海老名SA (上り)」「足柄サービスエリア（下り線）」）。

    Returns:
        (例：「海老名」, "SA")。
    """
    s = unicodedata.normalize("NFKC", name or "").strip()
    parts = [x for x in PART_SEP_RE.split(s) if x]
    if len(parts) > 1:
        return next((got for got in map(_parse_one, parts) if got), None)
    return _parse_one(s)


def _parse_one(s: str) -> tuple[str, str] | None:
    """名前1つ分（NFKC 済み）を読む。parse_name の中身。"""
    s = s.replace("サービスエリア", "SA").replace("パーキングエリア", "PA")
    s = DIRECTION_RE.sub("", s)
    s = DIRECTION_WORD_RE.sub("", s)
    # NEXCO中日本の愛称（EXPASA・NEOPASA は SA、Pasar は PA）
    m = re.fullmatch(r"(EXPASA|NEOPASA|Pasar)\s*(.+)", s, flags=re.IGNORECASE)
    if m:
        s = m.group(2) + ("PA" if m.group(1).lower() == "pasar" else "SA")
    m = NAME_RE.fullmatch(s)
    if not m or "道の駅" in s:
        return None
    base = re.sub(r"\s+", "", m.group(1))
    return (base, m.group(2)) if base else None


# ---------------------------------------------------------------- 高速道路の線


def load_highways(cache: Cache) -> list[tuple[str, list[tuple[float, float]]]]:
    """N06 の、いま供用している区間の線（路線名, 点の並び）。"""
    raw = cache.file("n06", N06_URL, ".zip")
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        name = next(n for n in z.namelist() if n.endswith(N06_FILE))
        gj = json.loads(z.read(name).decode("utf-8"))
    out = []
    for f in gj["features"]:
        p = f["properties"]
        if str(p.get("N06_003")) != "9999":  # 廃止・変更前の区間
            continue
        g = f["geometry"]
        parts = g["coordinates"] if g["type"] == "MultiLineString" else [g["coordinates"]]
        for part in parts:
            out.append((p.get("N06_007") or "", [(c[0], c[1]) for c in part]))
    return out


def local_xy(lon: float, lat: float, lat0: float) -> tuple[float, float]:
    """緯度 lat0 あたりで、度をメートルに直す（近い範囲の距離を測るため）。"""
    return lon * 111320 * math.cos(math.radians(lat0)), lat * 110540


def seg_dist_m(p: tuple[float, float], a: tuple[float, float], b: tuple[float, float]) -> float:
    """点 p と線分 ab の距離（メートル、近似）。"""
    lat0 = p[1]
    px, py = local_xy(*p, lat0)
    ax, ay = local_xy(*a, lat0)
    bx, by = local_xy(*b, lat0)
    dx, dy = bx - ax, by - ay
    seg2 = dx * dx + dy * dy
    t = 0.0 if seg2 == 0 else max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / seg2))
    return math.hypot(px - ax - t * dx, py - ay - t * dy)


class SegmentIndex:
    """線分を升目に分けて持ち、点から近い線までの距離を速く調べる。"""

    CELL = 0.02  # 度（約2km）

    def __init__(self, lines: list[tuple[str, list[tuple[float, float]]]]):
        self.cells: dict[tuple[int, int], list] = defaultdict(list)
        for name, pts in lines:
            for a, b in zip(pts, pts[1:]):
                for cx in range(int(min(a[0], b[0]) // self.CELL), int(max(a[0], b[0]) // self.CELL) + 1):
                    for cy in range(int(min(a[1], b[1]) // self.CELL), int(max(a[1], b[1]) // self.CELL) + 1):
                        self.cells[(cx, cy)].append((a, b, name))

    def nearest(self, p: tuple[float, float]) -> tuple[float, str]:
        """(一番近い線までの距離（メートル）, その路線名)。2km 以内になければ (inf, "")。"""
        cx, cy = int(p[0] // self.CELL), int(p[1] // self.CELL)
        best, best_name = math.inf, ""
        for x in range(cx - 1, cx + 2):
            for y in range(cy - 1, cy + 2):
                for a, b, name in self.cells.get((x, y), ()):
                    d = seg_dist_m(p, a, b)
                    if d < best:
                        best, best_name = d, name
        return best, best_name


def tiles_of(lines: list[tuple[str, list[tuple[float, float]]]]) -> list[tuple[int, int]]:
    """高速道路が通る TILE_DEG 度四方の区画（南西の角の (緯度, 経度)）。"""
    out = set()
    for _, pts in lines:
        for x, y in pts:
            out.add((int(y // TILE_DEG) * TILE_DEG, int(x // TILE_DEG) * TILE_DEG))
    return sorted(out)


# ---------------------------------------------------------------- OSM


def fetch_osm(cache: Cache, tiles: list[tuple[int, int]]) -> tuple[list[dict], list[dict]]:
    """区画ごとに、休憩施設と、その近くの名前の付いた高速道路（道の中心だけ）を取る。

    Returns:
        (休憩施設, 高速道路の道)。
    """
    facilities: dict[str, dict] = {}
    roads: dict[int, dict] = {}
    for i, (s, w) in enumerate(tiles):
        q = (f"[out:json][timeout:180][bbox:{s},{w},{s + TILE_DEG},{w + TILE_DEG}];"
             "(nwr[highway=services];nwr[highway=rest_area];)->.s;.s out tags center;"
             'way(around.s:400)[highway~"^(motorway|trunk)$"][name];out tags center;')
        data = cache.overpass("osm", q)
        for e in data["elements"]:
            tags = e.get("tags", {})
            if tags.get("highway") in ("services", "rest_area"):
                facilities[f"{e['type']}{e['id']}"] = e
            elif e["type"] == "way" and e.get("center"):
                roads[e["id"]] = e
        print(f"  OSM {i + 1}/{len(tiles)}（施設 {len(facilities)}、道 {len(roads)}）", file=sys.stderr)
    return list(facilities.values()), list(roads.values())


def center_of(e: dict) -> tuple[float, float] | None:
    """OSM の要素の位置（点はその場所、面は中心）。"""
    if "lon" in e:
        return (e["lon"], e["lat"])
    c = e.get("center")
    return (c["lon"], c["lat"]) if c else None


def dist_km(a: tuple[float, float], b: tuple[float, float]) -> float:
    """2点の距離（km、近似）。"""
    ax, ay = local_xy(*a, (a[1] + b[1]) / 2)
    bx, by = local_xy(*b, (a[1] + b[1]) / 2)
    return math.hypot(ax - bx, ay - by) / 1000


def route_name(p: tuple[float, float], roads: list[dict]) -> str | None:
    """近くの高速道路の OSM の名前（例：東名高速道路）。

    重なる区間の「東京湾アクアライン;東京湾横断・木更津東金道路」は「／」でつなぐ。
    """
    best, best_d = None, ROUTE_KM
    for r in roads:
        d = dist_km(p, center_of(r))
        if d < best_d:
            best, best_d = r["tags"]["name"], d
    return "／".join(x.strip() for x in best.split(";") if x.strip()) if best else None


# ---------------------------------------------------------------- ウィキデータ


def fetch_wikidata(cache: Cache) -> list[dict]:
    """ウィキデータの日本の SA・PA（位置があり、廃止されていないもの）を集める。

    Returns:
        [{"q", "label", "p": (経度, 緯度), "w": 日本語版ウィキペディアの記事名 or None}]
    """
    query = (
        "SELECT ?item ?itemLabel ?coord ?article WHERE {"
        f" VALUES ?cls {{ {' '.join('wd:' + c for c in WD_CLASSES)} }}"
        " ?item wdt:P31 ?cls ; wdt:P17 wd:Q17 ; wdt:P625 ?coord ."
        " FILTER NOT EXISTS { ?item wdt:P576 [] } FILTER NOT EXISTS { ?item wdt:P3999 [] }"
        " OPTIONAL { ?article schema:about ?item ; schema:isPartOf <https://ja.wikipedia.org/> }"
        ' SERVICE wikibase:label { bd:serviceParam wikibase:language "ja,en". } }'
    )
    url = "https://query.wikidata.org/sparql?" + urllib.parse.urlencode({"query": query, "format": "json"})
    rows = cache.url_json("wikidata", url)["results"]["bindings"]
    out: dict[str, dict] = {}
    for r in rows:
        m = re.fullmatch(r"Point\(([-\d.]+) ([-\d.]+)\)", r["coord"]["value"])
        if not m:
            continue
        q = r["item"]["value"].rsplit("/", 1)[1]
        article = r.get("article", {}).get("value")
        out.setdefault(q, {
            "q": q, "label": r["itemLabel"]["value"], "p": (float(m.group(1)), float(m.group(2))),
            "w": urllib.parse.unquote(article.rsplit("/", 1)[1]).replace("_", " ") if article else None,
        })
    return list(out.values())


def wikidata_extra(spots: list[dict], items: list[dict]) -> list[dict]:
    """OpenStreetMap から作った施設にない SA・PA を、ウィキデータの項目から作る。

    名前が SA・PA と読めない項目（道の駅・インターチェンジなど）と、
    WD_NEAR_KM 以内に同じ種類の施設がある項目（「船河原PA」と「船川原PA」のような表記ゆれを含む）は使わない。

    Args:
        spots: group() の結果。
        items: fetch_wikidata() の結果。

    Returns:
        group() と同じ形の施設のリスト。
    """
    out: list[dict] = []
    for it in sorted(items, key=lambda x: x["q"]):
        parsed = parse_name(it["label"])
        if not parsed:
            continue
        base, kind = parsed
        if any(s["k"] == kind and dist_km(s["p"], it["p"]) <= WD_NEAR_KM for s in spots + out):
            continue
        out.append({"n": f"{base}{kind}", "k": kind, "p": it["p"], "parts": 1, "far": False,
                    "w": it["w"], "osm": [], "wd": it["q"]})
    return out


# ---------------------------------------------------------------- まとめ


def collect(facilities: list[dict], index: SegmentIndex) -> tuple[list[dict], dict]:
    """SA・PA の施設を選び出す。

    名前が SA・PA なら、N06 の線から離れていても入れる（far=True）。
    N06 にない一般有料道路・バイパスの SA・PA があるため。

    Returns:
        (施設 [{base, kind, p, tags, osm, far}], 使わなかった施設の内訳)。
    """
    out = []
    counts = defaultdict(int)
    for e in facilities:
        tags = e.get("tags", {})
        p = center_of(e)
        if not p:
            continue
        d, _ = index.nearest(p)
        names = [tags[k] for k in NAME_KEYS if tags.get(k)]
        if not names:
            if d <= NEAR_M:
                counts["名前のない施設（高速道路の近く）"] += 1
            continue
        name, parsed = next(((n, parse_name(n)) for n in names if parse_name(n)), (names[0], None))
        if not parsed:
            continue
        out.append({"base": parsed[0], "kind": parsed[1], "p": p, "tags": tags, "osm": name, "far": d > NEAR_M})
    return out, dict(counts)


def group(found: list[dict]) -> list[dict]:
    """同じ名前で近い施設（上り・下りなど）をまとめる。"""
    by_name: dict[tuple, list] = defaultdict(list)
    for f in found:
        by_name[(f["base"], f["kind"])].append(f)
    out = []
    for (base, kind), fs in by_name.items():
        clusters: list[list[dict]] = []
        for f in sorted(fs, key=lambda x: x["p"]):
            for c in clusters:
                if any(dist_km(f["p"], g["p"]) <= GROUP_KM for g in c):
                    c.append(f)
                    break
            else:
                clusters.append([f])
        for c in clusters:
            x = sum(f["p"][0] for f in c) / len(c)
            y = sum(f["p"][1] for f in c) / len(c)
            wiki = next((f["tags"]["wikipedia"] for f in c if f["tags"].get("wikipedia", "").startswith("ja:")), None)
            out.append({"n": f"{base}{kind}", "k": kind, "p": (x, y), "parts": len(c),
                        "far": all(f.get("far") for f in c),
                        "w": wiki[3:] if wiki else None, "osm": sorted({f["osm"] for f in c})})
    return out


def build(refresh: bool) -> tuple[dict, list[str]]:
    """sapa.json の中身を作る。

    Returns:
        (sapa.json の中身, 知らせることのリスト)。
    """
    cache = Cache(RAW, refresh)
    lines = load_highways(cache)
    index = SegmentIndex(lines)
    tiles = tiles_of(lines)
    print(f"高速道路の線 {len(lines)} 本、区画 {len(tiles)}", file=sys.stderr)
    facilities, roads = fetch_osm(cache, tiles)
    found, counts = collect(facilities, index)
    spots = group(found)
    extra = wikidata_extra(spots, fetch_wikidata(cache))
    spots += extra

    prefs = PrefIndex(load_prefs())
    cities = CityChecker(Cache(RAW, refresh=False))
    notes = [f"{k}：{v}件（使っていません）" for k, v in sorted(counts.items())]
    if extra:
        notes.append(f"ウィキデータから足した SA・PA：{len(extra)}か所（{'、'.join(s['n'] for s in extra)}）")
    far = sum(1 for s in spots if s["far"])
    if far:
        notes.append(f"国の高速道路データ（N06）の線から{NEAR_M // 1000}km以上離れた SA・PA（一般有料道路・バイパスなど）：{far}か所（入れています）")
    out = []
    for i, s in enumerate(sorted(spots, key=lambda s: (-s["p"][1], s["p"][0]))):
        x, y = s["p"]
        pf = prefs.of(x, y)
        got = cities.city_of([x, y])
        if got and not pf:
            pf = PREFS.index(got[0]) if got[0] in PREFS else None
        if not pf:  # 川や海の上の施設（阪神高速の中島PA など）は、少しずらした地点で調べる
            pf = next((q for q in (prefs.of(x + dx, y + dy) for dx, dy in NUDGES) if q), None)
        if not pf:
            notes.append(f"都道府県が分からないので除きました：{s['n']}（{y:.4f}, {x:.4f}）")
            continue
        _, legal = index.nearest((x, y))
        item = {
            "n": s["n"], "k": s["k"], "pf": pf,
            "city": got[1] if got and got[0] == PREFS[pf] else "",
            "p": [round(x, 5), round(y, 5)],
            "r": route_name((x, y), roads) or legal,
        }
        if s["w"]:
            item["w"] = s["w"]
        out.append(item)
        if (i + 1) % 100 == 0:
            print(f"  所在地 {i + 1}/{len(spots)}", file=sys.stderr)

    # 記録の目印：都道府県＋名前（同じ都道府県に同じ名前が2つあれば、西から順に番号を付ける）
    seen: dict[str, int] = defaultdict(int)
    for it in sorted(out, key=lambda s: (s["pf"], s["n"], s["p"][0])):
        key = f"{it['pf']:02d}-{it['n']}"
        seen[key] += 1
        it["id"] = key if seen[key] == 1 else f"{key}-{seen[key]}"
        if seen[key] > 1:
            notes.append(f"同じ都道府県に同じ名前の施設があります：{PREFS[it['pf']]} {it['n']}")
    out.sort(key=lambda s: (s["pf"], -s["p"][1]))

    data = {
        "source": "OpenStreetMap（© OpenStreetMap contributors、ODbL）。OpenStreetMap にない数か所はウィキデータ（CC0）",
        "lines": "国土数値情報（高速道路時系列データ 2025年、国土交通省）",
        "built": date.today().isoformat(),
        "regions": [{"n": name, "pf": pfs} for name, pfs in REGIONS],
        "spots": [{k: it[k] for k in ("id", "n", "k", "pf", "city", "p", "r", "w") if it.get(k)} for it in out],
    }
    return data, notes


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--refresh", action="store_true", help="保存済みの取得結果を使わずに取り直す")
    args = ap.parse_args()
    data, notes = build(args.refresh)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    n_sa = sum(1 for s in data["spots"] if s["k"] == "SA")
    print(f"書き出し: {OUT.relative_to(ROOT)}（SA {n_sa}、PA {len(data['spots']) - n_sa}、"
          f"{OUT.stat().st_size // 1024} KB）", file=sys.stderr)
    for n in notes:
        print("  " + n, file=sys.stderr)


if __name__ == "__main__":
    main()
