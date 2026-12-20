"""国道マップのデータ（docs/kokudo/data/routes.json）を作る。

1. OpenStreetMap の国道のルート（route=road, network=JP:national）の一覧を取る
2. ルートに含まれる道（way）の形を取る
3. 国道ごとに道を集め、つながる道をまとめて線にし、間引いて軽くする
4. 起点・終点（OSM の from/to）、通る都道府県、ウィキペディアの記事名を付ける

取得結果は raw/kokudo/ に保存し、2回目からはそれを使う（--refresh で取り直す）。
地図の線は OpenStreetMap（ODbL）由来なので、出典に「© OpenStreetMap contributors」を出す。

使い方:
    python scripts/build_kokudo.py            # 取得（保存済みは使い回す）→ 作成
    python scripts/build_kokudo.py --fetch    # 取得だけ
"""

from __future__ import annotations

import argparse
import json
import math
import re
import sys
from collections import defaultdict
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from buildlib import PREFS, Cache, PrefIndex, load_prefs  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
RAW = ROOT / "raw" / "kokudo"
OUT = ROOT / "docs" / "kokudo" / "data" / "routes.json"

REL_CHUNK = 100   # 1回の問い合わせで取るルートの数
WAY_CHUNK = 1500  # 1回の問い合わせで取る道の数

# 欠番（109・110・111・214・215・216）を除いた国道の番号。全部で459路線
OFFICIAL = sorted((set(range(1, 59)) | set(range(101, 508))) - {109, 110, 111, 214, 215, 216})

# 旧道・廃道などのルートは国道ではないので使わない
SKIP_NAME_RE = re.compile(r"旧国道|旧道|^旧|廃道|計画")
# 線として描かない道（工事中・計画中など）
SKIP_HIGHWAY = {"construction", "proposed", "disused", "abandoned", "razed"}

SIMPLIFY_M = 25   # 線を間引くときに許すずれ（メートル）
COORD_SCALE = 100000  # 座標を整数にするときの倍率（1e-5 度 ≒ 1 m）
PREF_STEP_M = 1000    # 通る都道府県を調べる間隔（メートル）


# ---------------------------------------------------------------- 取得


def fetch_relations(cache: Cache) -> list[dict]:
    """国道のルートを、メンバー（道の ID）付きで全部取る。"""
    listing = cache.overpass(
        "relations_list",
        '[out:json][timeout:200];rel[type=route][route=road][network="JP:national"];out tags;')
    ids = sorted(e["id"] for e in listing["elements"])
    rels: list[dict] = []
    for i in range(0, len(ids), REL_CHUNK):
        part = ids[i:i + REL_CHUNK]
        data = cache.overpass("relations", "[out:json][timeout:200];rel(id:%s);out body;" % ",".join(map(str, part)))
        rels.extend(data["elements"])
        print(f"  ルート {min(i + REL_CHUNK, len(ids))}/{len(ids)}", file=sys.stderr)
    return rels


def fetch_ways(way_ids: list[int], cache: Cache) -> dict[int, dict]:
    """道の形とタグを取る。"""
    ways: dict[int, dict] = {}
    ids = sorted(way_ids)
    for i in range(0, len(ids), WAY_CHUNK):
        part = ids[i:i + WAY_CHUNK]
        data = cache.overpass("ways", "[out:json][timeout:250];way(id:%s);out geom;" % ",".join(map(str, part)))
        for e in data["elements"]:
            if e.get("type") == "way" and e.get("geometry"):
                ways[e["id"]] = e
        print(f"  道 {min(i + WAY_CHUNK, len(ids))}/{len(ids)}", file=sys.stderr)
    return ways


# ---------------------------------------------------------------- ルートと国道の対応


def route_numbers(tags: dict) -> list[int]:
    """ルートのタグから、国道の番号を取り出す（ref="1;8" なら [1, 8]。E 番号などは捨てる）。"""
    nums = []
    for part in re.split(r"[;,]", tags.get("ref", "")):
        part = part.strip()
        if part.isdigit() and int(part) in OFFICIAL_SET:
            nums.append(int(part))
    return nums


OFFICIAL_SET = set(OFFICIAL)


def usable(tags: dict) -> bool:
    """国道として使ってよいルートか（旧道・計画中などは除く）。"""
    name = tags.get("name", "")
    if SKIP_NAME_RE.search(name):
        return False
    return not any(k in tags for k in ("disused:route", "abandoned:route", "proposed:route"))


def main_relation(rels: list[dict], n: int) -> dict | None:
    """「国道N号」という名前のルート（本線）。複数あればメンバーが一番多いもの。"""
    cands = [r for r in rels if r["tags"].get("name") == f"国道{n}号"]
    return max(cands, key=lambda r: len(r.get("members", [])), default=None)


def way_routes(rels: list[dict]) -> dict[int, set[int]]:
    """道ごとに、その道を通る国道の番号の集まり。"""
    out: dict[int, set[int]] = defaultdict(set)
    for r in rels:
        tags = r.get("tags", {})
        if not usable(tags):
            continue
        nums = route_numbers(tags)
        if not nums:
            continue
        for m in r.get("members", []):
            if m["type"] == "way":
                out[m["ref"]].update(nums)
    return out


# ---------------------------------------------------------------- 線の加工


def merge_lines(lines: list[list[tuple[float, float]]]) -> list[list[tuple[float, float]]]:
    """端がつながる線をつないで、本数を減らす（向きは気にしない）。

    Args:
        lines: 点の並び（(経度, 緯度)）のリスト。

    Returns:
        つないだ後の線のリスト。
    """
    pending = [list(l) for l in lines if len(l) >= 2]
    ends: dict[tuple, list[int]] = defaultdict(list)
    for i, l in enumerate(pending):
        ends[l[0]].append(i)
        ends[l[-1]].append(i)
    used = [False] * len(pending)

    def take(pt: tuple) -> int | None:
        for j in ends.get(pt, []):
            if not used[j]:
                return j
        return None

    out = []
    for i in range(len(pending)):
        if used[i]:
            continue
        used[i] = True
        line = pending[i]
        # 後ろへ伸ばす
        while (j := take(line[-1])) is not None:
            used[j] = True
            nxt = pending[j]
            line = line + (nxt[1:] if nxt[0] == line[-1] else nxt[::-1][1:])
        # 前へ伸ばす
        while (j := take(line[0])) is not None:
            used[j] = True
            prv = pending[j]
            line = (prv[:-1] if prv[-1] == line[0] else prv[::-1][:-1]) + line
        out.append(line)
    return out


def simplify(points: list[tuple[float, float]], tol_m: float = SIMPLIFY_M) -> list[tuple[float, float]]:
    """ダグラス・ポイカー法で線を間引く（始点と終点は残す）。"""
    if len(points) <= 2:
        return list(points)
    lat0 = sum(p[1] for p in points) / len(points)
    kx = 111320 * math.cos(math.radians(lat0))
    ky = 110540
    xy = [(p[0] * kx, p[1] * ky) for p in points]
    keep = [False] * len(points)
    keep[0] = keep[-1] = True
    stack = [(0, len(points) - 1)]
    tol2 = tol_m * tol_m
    while stack:
        a, b = stack.pop()
        ax, ay = xy[a]
        bx, by = xy[b]
        dx, dy = bx - ax, by - ay
        seg2 = dx * dx + dy * dy
        best, best_d = -1, tol2
        for i in range(a + 1, b):
            px, py = xy[i]
            if seg2 == 0:
                d2 = (px - ax) ** 2 + (py - ay) ** 2
            else:
                t = max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / seg2))
                d2 = (px - ax - t * dx) ** 2 + (py - ay - t * dy) ** 2
            if d2 > best_d:
                best, best_d = i, d2
        if best >= 0:
            keep[best] = True
            stack.append((a, best))
            stack.append((best, b))
    return [p for p, k in zip(points, keep) if k]


def encode(points: list[tuple[float, float]]) -> list[int]:
    """座標を、1つ前の点との差の整数（1e-5 度単位）の並びにする（ファイルを小さくするため）。"""
    out: list[int] = []
    px = py = 0
    for x, y in points:
        ix, iy = round(x * COORD_SCALE), round(y * COORD_SCALE)
        out += [ix - px, iy - py]
        px, py = ix, iy
    return out


def length_m(points: list[tuple[float, float]]) -> float:
    """線の長さ（メートル、近似）。"""
    total = 0.0
    for (x1, y1), (x2, y2) in zip(points, points[1:]):
        kx = 111320 * math.cos(math.radians((y1 + y2) / 2))
        total += math.hypot((x2 - x1) * kx, (y2 - y1) * 110540)
    return total


# ---------------------------------------------------------------- 都道府県


def sample_points(points: list[tuple[float, float]], step_m: float = PREF_STEP_M):
    """線の上の点を、だいたい step_m ごとに返す（両端を含む）。"""
    yield points[0]
    acc = 0.0
    for (x1, y1), (x2, y2) in zip(points, points[1:]):
        kx = 111320 * math.cos(math.radians((y1 + y2) / 2))
        seg = math.hypot((x2 - x1) * kx, (y2 - y1) * 110540)
        acc += seg
        if acc >= step_m:
            acc = 0.0
            yield (x2, y2)
    yield points[-1]


# ---------------------------------------------------------------- 作成


def build(rels: list[dict], ways: dict[int, dict], prefs: dict) -> dict:
    """routes.json の中身を作る。"""
    by_way = way_routes(rels)
    # 同じ国道の組み合わせの道をまとめる（重複区間は1本の線にし、両方の番号を持たせる）
    groups: dict[tuple, list] = defaultdict(list)
    skipped = 0
    for wid, nums in by_way.items():
        w = ways.get(wid)
        if not w:
            continue
        tags = w.get("tags", {})
        if tags.get("highway") in SKIP_HIGHWAY:
            skipped += 1
            continue
        kind = 1 if tags.get("route") == "ferry" else 0
        pts = [(round(g["lon"], 7), round(g["lat"], 7)) for g in w["geometry"]]
        groups[(tuple(sorted(nums)), kind)].append(pts)

    pref_index = PrefIndex(prefs)
    route_prefs: dict[int, set[int]] = defaultdict(set)
    route_len: dict[int, float] = defaultdict(float)
    lines = []
    for (nums, kind), parts in sorted(groups.items()):
        for line in merge_lines(parts):
            if kind == 0:
                for x, y in sample_points(line):
                    c = pref_index.of(x, y)
                    if c:
                        for n in nums:
                            route_prefs[n].add(c)
                ln = length_m(line)
                for n in nums:
                    route_len[n] += ln
            thin = simplify(line)
            entry = {"r": list(nums), "c": encode(thin)}
            if kind:
                entry["f"] = 1
            lines.append(entry)

    routes = []
    missing = []
    for n in OFFICIAL:
        main = main_relation(rels, n)
        if n not in route_prefs and not any(n in l["r"] for l in lines):
            missing.append(n)
            continue
        tags = main["tags"] if main else {}
        r = {"n": n, "pf": sorted(route_prefs.get(n, ()))}
        if tags.get("from"):
            r["from"] = tags["from"]
        if tags.get("to"):
            r["to"] = tags["to"]
        if tags.get("wikipedia", "").startswith("ja:"):
            r["w"] = tags["wikipedia"][3:]
        if tags.get("wikidata"):
            r["wd"] = tags["wikidata"]
        routes.append(r)

    print(f"国道 {len(routes)}/{len(OFFICIAL)}、線 {len(lines)} 本、工事中などで除いた道 {skipped}", file=sys.stderr)
    if missing:
        print("線がない国道:", ", ".join(f"{n}号" for n in missing), file=sys.stderr)
    return {
        "source": "OpenStreetMap（© OpenStreetMap contributors、ODbL）",
        "built": date.today().isoformat(),
        "scale": COORD_SCALE,
        "prefs": PREFS[1:],
        "routes": routes,
        "lines": lines,
        "missing": missing,
    }


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--refresh", action="store_true", help="保存済みの取得結果を使わずに取り直す")
    ap.add_argument("--fetch", action="store_true", help="取得だけして終わる")
    args = ap.parse_args()

    cache = Cache(RAW, refresh=args.refresh)
    print("国道のルートを取得…", file=sys.stderr)
    rels = fetch_relations(cache)
    way_ids = sorted({m["ref"] for r in rels for m in r.get("members", []) if m["type"] == "way"})
    print(f"ルート {len(rels)}、道 {len(way_ids)}。道の形を取得…", file=sys.stderr)
    ways = fetch_ways(way_ids, cache)
    if args.fetch:
        return
    data = build(rels, ways, load_prefs())
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"書き出し: {OUT.relative_to(ROOT)}（{OUT.stat().st_size // 1024} KB）", file=sys.stderr)


if __name__ == "__main__":
    main()
