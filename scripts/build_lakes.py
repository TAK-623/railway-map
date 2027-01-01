"""日本地図あてゲームの白地図に描く湖（docs/quiz/data/lakes.geojson）を作る。

国土数値情報「湖沼（W09、平成17年度）」のシェープファイルから、面積が MIN_AREA_KM2 以上の湖を選び、
形を簡略化して書き出す。県の形（docs/data/prefs.geojson）では湖も陸として塗られているため、
ゲームではこの形を海と同じ色で上に重ねる。

使い方:
    pip install shapely
    python scripts/build_lakes.py <W09-05_GML.zip を展開したフォルダ>

フォルダには W09-05-g_Lake.shp と W09-05-g_Lake.dbf が入っていること（README 参照）。
シェープファイルは標準ライブラリで読む（pyshp などは使わない）。
"""

from __future__ import annotations

import json
import math
import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT_PATH = ROOT / "docs" / "quiz" / "data" / "lakes.geojson"
SHP_NAME = "W09-05-g_Lake"
MIN_AREA_KM2 = 10.0     # これより小さい湖は、ゲームの縮尺では点になってノイズに見えるので描かない
MIN_HOLE_KM2 = 0.05     # 湖の中の島（竹生島・大根島など）は、これ以上の大きさなら残す
SIMPLIFY_DEG = 0.001    # 簡略化の許容（約100m）。ゲームで一番寄ったとき（縮尺10、1画素≒120m）に1画素未満
PRECISION_DEG = 0.0001  # 座標の丸め（約10m、県の形と同じ）
NAME_FIELD = "W09_001"
DBF_ENCODING = "cp932"


def read_dbf(path: Path) -> list[dict[str, str]]:
    """dBASE ファイルを読み、1行を {項目名: 文字列} にして返す。

    Args:
        path: .dbf ファイルのパス。

    Returns:
        行の一覧。値は前後の空白を落とした文字列（削除済みの行も含め、シェープと同じ順番）。

    Raises:
        ValueError: ヘッダーが壊れているとき。
    """
    b = path.read_bytes()
    if len(b) < 32:
        raise ValueError(f"{path} は dBASE ファイルではありません")
    n, header_len, record_len = struct.unpack("<IHH", b[4:12])
    fields = []
    for i in range(32, header_len - 1, 32):
        name = b[i:i + 11].split(b"\0")[0].decode("ascii")
        fields.append((name, b[i + 16]))
    rows = []
    for r in range(n):
        off = header_len + r * record_len + 1  # 先頭1バイトは削除の印
        row = {}
        for name, length in fields:
            row[name] = b[off:off + length].decode(DBF_ENCODING, "replace").strip()
            off += length
        rows.append(row)
    return rows


def read_shp_polygons(path: Path) -> list[list[list[tuple[float, float]]] | None]:
    """シェープファイル（ポリゴン）を読み、図形ごとの輪の一覧を返す。

    Args:
        path: .shp ファイルのパス。

    Returns:
        図形ごとに [輪, ...]（輪は (経度, 緯度) の列）。形のない図形（Null Shape）は None。

    Raises:
        ValueError: ポリゴン以外の図形があるとき。
    """
    b = path.read_bytes()
    pos, shapes = 100, []
    while pos + 8 <= len(b):
        _, content_words = struct.unpack(">ii", b[pos:pos + 8])
        pos += 8
        c = b[pos:pos + content_words * 2]
        pos += content_words * 2
        shape_type = struct.unpack("<i", c[:4])[0]
        if shape_type == 0:
            shapes.append(None)
            continue
        if shape_type not in (5, 15, 25):  # Polygon / PolygonZ / PolygonM
            raise ValueError(f"ポリゴン以外の図形（種類 {shape_type}）があります")
        n_parts, n_points = struct.unpack("<ii", c[36:44])
        parts = list(struct.unpack(f"<{n_parts}i", c[44:44 + 4 * n_parts]))
        p0 = 44 + 4 * n_parts
        xy = struct.unpack(f"<{2 * n_points}d", c[p0:p0 + 16 * n_points])
        points = list(zip(xy[0::2], xy[1::2]))
        shapes.append([points[s:e] for s, e in zip(parts, parts[1:] + [n_points])])
    return shapes


def area_km2(geom) -> float:
    """経緯度の図形のおおよその面積（km²）。日本の範囲なら誤差は1%未満。"""
    if geom.is_empty:
        return 0.0
    return geom.area * 111.32 * 110.57 * math.cos(math.radians(geom.centroid.y))


def rings_to_geometry(rings):
    """シェープファイルの輪から図形を作る（時計回りが外周、反時計回りが穴）。

    小さすぎる穴（MIN_HOLE_KM2 未満の島）は埋める。

    Args:
        rings: read_shp_polygons の1図形分。

    Returns:
        shapely の Polygon または MultiPolygon。輪がなければ空の図形。
    """
    import shapely
    from shapely.geometry import Polygon

    outers, holes = [], []
    for r in rings:
        if len(r) < 4:
            continue
        p = shapely.make_valid(Polygon(r))
        if not shapely.is_ccw(shapely.LinearRing(r)):
            outers.append(p)
        elif area_km2(p) >= MIN_HOLE_KM2:
            holes.append(p)
    geom = shapely.union_all(outers) if outers else Polygon()
    if holes:
        geom = geom.difference(shapely.union_all(holes))
    return geom


def select_lakes(rows: list[dict[str, str]], shapes: list, min_area_km2: float = MIN_AREA_KM2) -> list[dict]:
    """面積が min_area_km2 以上の湖を選び、大きい順に返す。

    Args:
        rows: read_dbf の結果。
        shapes: read_shp_polygons の結果（rows と同じ順番）。
        min_area_km2: 残す最小の面積。

    Returns:
        [{"n": 湖の名前, "a": 面積km², "g": 図形}, ...]（面積の大きい順）。

    Raises:
        ValueError: 行と図形の数が合わないとき。
    """
    if len(rows) != len(shapes):
        raise ValueError(f"属性（{len(rows)}件）と図形（{len(shapes)}件）の数が合いません")
    out = []
    for row, rings in zip(rows, shapes):
        if not rings:
            continue
        geom = rings_to_geometry(rings)
        a = area_km2(geom)
        if a >= min_area_km2:
            out.append({"n": row.get(NAME_FIELD, ""), "a": a, "g": geom})
    out.sort(key=lambda x: -x["a"])
    return out


def to_feature(lake: dict) -> dict | None:
    """湖を簡略化して GeoJSON の Feature にする。簡略化で消えたら None。"""
    import shapely
    from shapely.geometry import mapping

    g = shapely.simplify(lake["g"], SIMPLIFY_DEG, preserve_topology=True)
    g = shapely.set_precision(shapely.make_valid(g), PRECISION_DEG)
    g = shapely.make_valid(g)
    if g.geom_type == "GeometryCollection":
        g = shapely.union_all([p for p in g.geoms if p.geom_type in ("Polygon", "MultiPolygon")])
    if g.is_empty:
        return None
    return {"type": "Feature", "properties": {"n": lake["n"], "a": round(lake["a"], 1)}, "geometry": mapping(g)}


def main(folder: Path) -> None:
    rows = read_dbf(folder / f"{SHP_NAME}.dbf")
    shapes = read_shp_polygons(folder / f"{SHP_NAME}.shp")
    lakes = select_lakes(rows, shapes)
    feats = [f for f in (to_feature(x) for x in lakes) if f]
    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUT_PATH.write_text(json.dumps({"type": "FeatureCollection", "features": feats},
                                   ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"{len(feats)} lakes (>= {MIN_AREA_KM2} km2) -> {OUT_PATH.relative_to(ROOT)}",
          OUT_PATH.stat().st_size // 1024, "KB")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    main(Path(sys.argv[1]))
