"""国土数値情報（鉄道 N02）から乗りつぶしマップ用のデータを生成する。

使い方:
    python scripts/build_data.py <N02-xx_GML/UTF-8 のフォルダ> [出力先(既定: docs/data)]

出力:
    lines.json     路線一覧（事業者・路線名・区分・駅の並び・区間ID）
    stations.json  駅（乗換駅は N02_005g のグループでまとめる）
    segments.geojson  駅間（分岐点で区切る）の線形。properties.id が区間ID

標準ライブラリだけで動く。
"""
from __future__ import annotations

import heapq
import json
import math
import sys
from collections import defaultdict
from pathlib import Path

ROUND = 5          # 座標の丸め桁（約1m）
SIMPLIFY_TOL = 0.00008  # 線の簡略化許容値（度、約8m）

# N02_002 事業者種別
OPERATOR_KIND = {"1": "新幹線", "2": "JR在来線", "3": "公営", "4": "民営", "5": "第三セクター"}
# N02_001 鉄道区分
RAIL_KIND = {
    "11": "普通鉄道JR", "12": "普通鉄道", "13": "鋼索鉄道", "14": "懸垂式鉄道",
    "15": "跨座式鉄道", "16": "案内軌条式鉄道", "17": "無軌条鉄道",
    "21": "軌道", "22": "懸垂式モノレール", "23": "跨座式モノレール",
    "24": "案内軌条式", "25": "浮上式",
}


def rc(c):
    return (round(c[0], ROUND), round(c[1], ROUND))


def dist(a, b):
    """おおよその距離(km)。"""
    lat = math.radians((a[1] + b[1]) / 2)
    dx = (a[0] - b[0]) * 111.32 * math.cos(lat)
    dy = (a[1] - b[1]) * 110.57
    return math.hypot(dx, dy)


def simplify(pts, tol):
    """Douglas-Peucker。"""
    if len(pts) < 3:
        return pts
    keep = [False] * len(pts)
    keep[0] = keep[-1] = True
    stack = [(0, len(pts) - 1)]
    while stack:
        s, e = stack.pop()
        ax, ay = pts[s]
        bx, by = pts[e]
        dx, dy = bx - ax, by - ay
        L = dx * dx + dy * dy
        best, bi = -1.0, -1
        for i in range(s + 1, e):
            px, py = pts[i]
            if L == 0:
                d = math.hypot(px - ax, py - ay)
            else:
                t = max(0, min(1, ((px - ax) * dx + (py - ay) * dy) / L))
                d = math.hypot(px - ax - t * dx, py - ay - t * dy)
            if d > best:
                best, bi = d, i
        if best > tol:
            keep[bi] = True
            stack.append((s, bi))
            stack.append((bi, e))
    return [p for p, k in zip(pts, keep) if k]


def load(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))["features"]


def main(src: Path, out: Path):
    stations_raw = load(src / next(p.name for p in src.glob("*_Station.geojson")))
    sections_raw = load(src / next(p.name for p in src.glob("*_RailroadSection.geojson")))

    # ---- 路線ごとに駅と線路をまとめる ----
    line_meta = {}
    for f in stations_raw:
        p = f["properties"]
        k = (p["N02_004"], p["N02_003"])
        line_meta.setdefault(k, (p["N02_002"], p["N02_001"]))

    sec_by_line = defaultdict(list)
    for f in sections_raw:
        p = f["properties"]
        k = (p["N02_004"], p["N02_003"])
        if k not in line_meta and (k[1], k[0]) in line_meta:  # 事業者名と路線名が入れ替わったデータ
            k = (k[1], k[0])
        if k not in line_meta:
            continue
        sec_by_line[k].append([rc(c) for c in f["geometry"]["coordinates"]])

    st_by_line = defaultdict(dict)  # line -> code -> {name, group, coords}
    for f in stations_raw:
        p = f["properties"]
        k = (p["N02_004"], p["N02_003"])
        code = p["N02_005c"]
        d = st_by_line[k].setdefault(code, {"name": p["N02_005"], "group": p["N02_005g"], "coords": []})
        d["coords"].extend(rc(c) for c in f["geometry"]["coordinates"])

    lines_out = []
    seg_features = []
    groups = {}  # group -> {name, coords, lines}
    line_id = 0
    seg_id = 0

    order = sorted(line_meta, key=lambda x: (x[0], x[1]))
    line_ids = {k: i for i, k in enumerate(order)}

    # 1回目：路線ごとの頂点グラフと駅の位置
    pre = {}
    for k in order:
        adj = defaultdict(set)
        for poly in sec_by_line.get(k, []):
            for a, b in zip(poly, poly[1:]):
                if a != b:
                    adj[a].add(b)
                    adj[b].add(a)
        verts = list(adj)
        v2st = {}
        for code, d in st_by_line[k].items():
            hit = [c for c in d["coords"] if c in adj]
            if not hit and verts:  # 一致しなければ最寄り頂点へ
                c0 = d["coords"][len(d["coords"]) // 2]
                hit = [min(verts, key=lambda v: dist(v, c0))]
            for c in hit:
                v2st.setdefault(c, code)
        pre[k] = (adj, v2st)

    # 駅でない場所で別の路線につながる線路の端（例：三岐鉄道の近鉄連絡線と三岐線の分岐）を探す
    forced, keep, links = find_links(order, pre)
    print(f"links={len(links)}")

    for k in order:
        operator, lname = k
        okind, rkind = line_meta[k]
        stations = st_by_line[k]
        adj, v2st = pre[k]
        verts = list(adj)
        force = forced.get(k, set())

        # ノード: 駅（複数頂点をまとめる）・分岐点（次数3以上）・端点（次数1）・他路線との接続点
        def node_of(v):
            if v in v2st:
                return "s:" + v2st[v]
            if len(adj[v]) != 2 or v in force:
                return "j:%s,%s" % v
            return None

        # 駅内部の頂点同士の辺は区間にしない。ノードから非ノード頂点をたどって次のノードまで
        seen_edges = set()
        line_segs = []
        platform = defaultdict(list)  # 駅構内の線（同じ駅の頂点同士）
        for v in verts:
            nv = node_of(v)
            if nv is None:
                continue
            for w in adj[v]:
                if (v, w) in seen_edges:
                    continue
                path = [v, w]
                seen_edges.add((v, w)); seen_edges.add((w, v))
                prev, cur = v, w
                while node_of(cur) is None:
                    nxt = next(iter(adj[cur] - {prev}))
                    seen_edges.add((cur, nxt)); seen_edges.add((nxt, cur))
                    path.append(nxt)
                    prev, cur = cur, nxt
                na, nb = nv, node_of(cur)
                if na == nb and na.startswith("s:") and len(path) == 2:
                    platform[na].append(path)
                    continue
                length = sum(dist(a, b) for a, b in zip(path, path[1:]))
                line_segs.append((na, nb, path, length))

        # 駅につながらない行き止まり（車庫線・引込線など）を刈り取る
        line_segs = prune_stubs(line_segs, {"j:%s,%s" % v for v in keep.get(k, ())})
        # 駅構内の線は「その駅だけの区間」としてまとめる（色塗りで駅の所が途切れないように）
        for n, parts in platform.items():
            length = sum(dist(a, b) for p in parts for a, b in zip(p, p[1:]))
            line_segs.append((n, n, chain(parts), length))

        # 駅ノードの位置
        node_pos = {}
        for code, d in stations.items():
            cs = d["coords"]
            node_pos["s:" + code] = cs[len(cs) // 2]

        segs_json = []
        for na, nb, path, length in line_segs:
            sid = seg_id
            seg_id += 1
            if path and isinstance(path[0][0], tuple):  # 複数の線（駅構内）
                geom = {"type": "MultiLineString",
                        "coordinates": [[list(c) for c in simplify(p, SIMPLIFY_TOL)] for p in path]}
            else:
                geom = {"type": "LineString", "coordinates": [list(c) for c in simplify(path, SIMPLIFY_TOL)]}
            seg_features.append({
                "type": "Feature",
                "properties": {"id": sid, "l": line_id, "k": okind},
                "geometry": geom,
            })
            segs_json.append([sid, na, nb, round(length, 3)])

        # 駅の並び（路線の一方の端から近い順に近似。一覧表示用）
        st_list = []
        for code, d in stations.items():
            st_list.append({"c": code, "n": d["name"], "g": d["group"]})
            g = groups.setdefault(d["group"], {"n": d["name"], "pts": [], "l": []})
            g["pts"].append(node_pos["s:" + code])
            g["l"].append(line_id)

        order = order_stations(stations, segs_json)
        st_list.sort(key=lambda s: order.get(s["c"], 1e9))

        lines_out.append({
            "id": line_id,
            "op": operator,
            "name": lname,
            "ok": okind,
            "rk": rkind,
            "st": st_list,
            "seg": segs_json,
            "km": round(sum(s[3] for s in segs_json), 2),
        })
        line_id += 1

    stations_out = {}
    for gid, g in groups.items():
        x = sum(p[0] for p in g["pts"]) / len(g["pts"])
        y = sum(p[1] for p in g["pts"]) / len(g["pts"])
        stations_out[gid] = {"n": g["n"], "p": [round(x, ROUND), round(y, ROUND)], "l": sorted(set(g["l"]))}

    out.mkdir(parents=True, exist_ok=True)
    link_json = []
    for ka, va, kb, vb in links:
        na = "j:%s,%s" % va
        vb_node = ("s:" + pre[kb][1][vb]) if vb in pre[kb][1] else "j:%s,%s" % vb
        link_json.append([line_ids[ka], na, line_ids[kb], vb_node])
    dump(out / "lines.json", {"source": src.parent.name, "lines": lines_out, "links": link_json})
    dump(out / "stations.json", stations_out)
    dump(out / "segments.geojson", {"type": "FeatureCollection", "features": seg_features})
    print(f"lines={len(lines_out)} stations(groups)={len(stations_out)} segments={seg_id}")


def chain(parts):
    """2点の線分をできるだけつないで折れ線のリストにする。"""
    parts = [list(p) for p in parts]
    out = []
    while parts:
        cur = parts.pop()
        changed = True
        while changed:
            changed = False
            for i, p in enumerate(parts):
                if p[0] == cur[-1]:
                    cur += p[1:]
                elif p[-1] == cur[-1]:
                    cur += p[-2::-1]
                elif p[-1] == cur[0]:
                    cur = p[:-1] + cur
                elif p[0] == cur[0]:
                    cur = p[:0:-1] + cur
                else:
                    continue
                parts.pop(i)
                changed = True
                break
        out.append(cur)
    return out


def find_links(order, pre, tol_km=0.05):
    """線路の行き止まり（駅でない端）が、別の路線の線路の上（tol_km 以内の頂点）にあるものを探す。
    返り値: forced[路線]=ノードにする頂点, keep[路線]=刈り取らない端, links=[(路線A, 頂点A, 路線B, 頂点B)]"""
    cell = lambda v: (int(v[0] / 0.002), int(v[1] / 0.002))
    grid = defaultdict(list)
    for k in order:
        for v in pre[k][0]:
            grid[cell(v)].append((k, v))
    forced, keep, links = defaultdict(set), defaultdict(set), []
    for k in order:
        adj, v2st = pre[k]
        for v in adj:
            if len(adj[v]) != 1 or v in v2st:
                continue
            cx, cy = cell(v)
            best = None
            for dx in (-1, 0, 1):
                for dy in (-1, 0, 1):
                    for k2, w in grid.get((cx + dx, cy + dy), ()):
                        if k2 == k:
                            continue
                        d = dist(v, w)
                        if d <= tol_km and (best is None or d < best[0]):
                            best = (d, k2, w)
            if best:
                _, k2, w = best
                if w not in pre[k2][1]:
                    forced[k2].add(w)
                keep[k].add(v)
                links.append((k, v, k2, w))
    return forced, keep, links


def prune_stubs(segs, keep_nodes=frozenset()):
    """分岐点・端点で行き止まりになる区間を、駅に当たるまで繰り返し取り除く（keep_nodes の端は残す）。"""
    segs = list(segs)
    while True:
        deg = defaultdict(int)
        for a, b, _, _ in segs:
            deg[a] += 1
            deg[b] += 1
        dead = lambda n: n.startswith("j:") and deg[n] == 1 and n not in keep_nodes
        keep = [s for s in segs if not (dead(s[0]) or dead(s[1]))]
        if len(keep) == len(segs):
            return keep
        segs = keep


def order_stations(stations, segs):
    """駅を路線上の並びに近い順に並べる（最も遠い2駅の一方を起点に最短距離順）。"""
    g = defaultdict(list)
    for _, a, b, l in segs:
        g[a].append((b, l))
        g[b].append((a, l))
    codes = ["s:" + c for c in stations]
    if not codes or not g:
        return {}

    def dij(src):
        d = {src: 0.0}
        q = [(0.0, src)]
        while q:
            du, u = heapq.heappop(q)
            if du > d[u]:
                continue
            for v, l in g[u]:
                nd = du + l
                if nd < d.get(v, 1e18):
                    d[v] = nd
                    heapq.heappush(q, (nd, v))
        return d

    start = next((c for c in codes if c in g), None)
    if start is None:
        return {}
    d0 = dij(start)
    far = max((c for c in codes if c in d0), key=lambda c: d0[c])
    d1 = dij(far)
    # 起点は東・北寄りではなく単に端。番号は距離順
    return {c[2:]: d1.get(c, 1e9) for c in codes}


def dump(path, obj):
    path.write_text(json.dumps(obj, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")


if __name__ == "__main__":
    src = Path(sys.argv[1])
    out = Path(sys.argv[2]) if len(sys.argv) > 2 else Path(__file__).resolve().parent.parent / "docs" / "data"
    main(src, out)
