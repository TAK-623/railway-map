"""都道府県の情報を docs/data に追加する（build_data.py の後に実行する）。

使い方:
    pip install shapely
    python scripts/build_pref.py <N03 の都道府県別 GeoJSON を置いたフォルダ>

フォルダには 国土数値情報「行政区域（N03）」の都道府県別ファイルを
01.geojson 〜 47.geojson の名前で置く（README 参照）。

追加する情報:
    lines.json    各区間 seg の5番目の要素に [[都道府県コード, km], ...]
                  （区間を約0.5kmおきの点で調べ、県境をまたぐ区間は長さを按分）
    stations.json 各駅に "pf": 都道府県コード
    prefs.geojson 色分け地図用の都道府県の形（簡略化済み。隣の県と境界を共有）
"""
from __future__ import annotations

import json
import math
import sys
from collections import defaultdict
from pathlib import Path

import numpy as np
import shapely
from shapely import STRtree

DATA = Path(__file__).resolve().parent.parent / "docs" / "data"
STEP_KM = 0.5


def dist(a, b):
    lat = math.radians((a[1] + b[1]) / 2)
    return math.hypot((a[0] - b[0]) * 111.32 * math.cos(lat), (a[1] - b[1]) * 110.57)


def samples(lines):
    """折れ線群の上に約 STEP_KM 間隔の点を取る（各点が代表する長さ付き）。"""
    pts = []
    for line in lines:
        for a, b in zip(line, line[1:]):
            d = dist(a, b)
            n = max(1, math.ceil(d / STEP_KM))
            for i in range(n):
                t = (i + 0.5) / n
                pts.append(((a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t), d / n))
    return pts


def main(n03: Path):
    polys, codes = [], []
    for i in range(1, 48):
        f = n03 / f"{i:02d}.geojson"
        for feat in json.loads(f.read_text(encoding="utf-8"))["features"]:
            g = feat["geometry"]
            if not g:
                continue
            polys.append(shapely.geometry.shape(g))
            codes.append(i)
        print(f"loaded {i:02d}", end="\r")
    codes = np.array(codes)
    tree = STRtree(polys)
    print(f"polygons={len(polys)}")

    def classify(points):
        """点ごとの都道府県コード。陸地に乗らない点（海上・橋など）は一番近い都道府県。"""
        geoms = shapely.points(np.array(points))
        res = np.zeros(len(points), dtype=int)
        pi, gi = tree.query(geoms, predicate="intersects")
        res[pi] = codes[gi]
        miss = np.where(res == 0)[0]
        if len(miss):
            pi2, gi2 = tree.query_nearest(geoms[miss])
            res[miss[pi2]] = codes[gi2]
        return res

    lines_json = json.loads((DATA / "lines.json").read_text(encoding="utf-8"))
    seg_geo = json.loads((DATA / "segments.geojson").read_text(encoding="utf-8"))
    stations = json.loads((DATA / "stations.json").read_text(encoding="utf-8"))

    # 区間
    seg_lines = {}
    for f in seg_geo["features"]:
        g = f["geometry"]
        seg_lines[f["properties"]["id"]] = g["coordinates"] if g["type"] == "MultiLineString" else [g["coordinates"]]
    all_pts, owner = [], []
    for sid, lines in seg_lines.items():
        for p, w in samples(lines):
            all_pts.append(p)
            owner.append((sid, w))
    pf = classify(all_pts)
    alloc = defaultdict(lambda: defaultdict(float))
    for (sid, w), c in zip(owner, pf):
        alloc[sid][int(c)] += w

    for line in lines_json["lines"]:
        for seg in line["seg"]:
            sid, length = seg[0], seg[3]
            a = alloc.get(sid)
            if not a:
                part = []
            else:
                tot = sum(a.values())
                part = [[c, round(length * v / tot, 3)] for c, v in sorted(a.items(), key=lambda x: -x[1])]
                part = [x for x in part if x[1] > 0] or part[:1]
            del seg[4:]
            seg.append(part)

    # 駅
    keys = list(stations)
    spf = classify([stations[k]["p"] for k in keys])
    for k, c in zip(keys, spf):
        stations[k]["pf"] = int(c)

    build_outlines(polys, codes)
    dump(DATA / "lines.json", lines_json)
    dump(DATA / "stations.json", stations)
    tot = defaultdict(float)
    for line in lines_json["lines"]:
        for seg in line["seg"]:
            for c, km in seg[4]:
                tot[c] += km
    print("km by pref:", {c: round(v) for c, v in sorted(tot.items())})


def build_outlines(polys, codes, min_area=3e-5, tol=0.004):
    """都道府県ごとに市区町村をまとめ、境界を共有したまま簡略化して prefs.geojson に書く。"""
    geoms = []
    for c in range(1, 48):
        parts = [p for p, k in zip(polys, codes) if k == c and p.area >= min_area]
        geoms.append(shapely.union_all(shapely.make_valid(np.array(parts))))
        print(f"union {c:02d}", end="\r")
    simple = shapely.coverage_simplify(np.array(geoms), tol)
    feats = []
    for c, g in enumerate(simple, start=1):
        g = shapely.set_precision(g, 0.0001)
        feats.append({"type": "Feature", "id": c, "properties": {"c": c}, "geometry": shapely.geometry.mapping(g)})
    dump(DATA / "prefs.geojson", {"type": "FeatureCollection", "features": feats})
    print("prefs.geojson", (DATA / "prefs.geojson").stat().st_size // 1024, "KB")


def dump(path, obj):
    path.write_text(json.dumps(obj, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
