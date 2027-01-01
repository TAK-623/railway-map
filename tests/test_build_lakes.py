"""日本地図あてゲームの湖（quiz/data/lakes.geojson）と、その前処理のテスト。"""

import json
import struct
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import build_lakes as bl  # noqa: E402

LAKES = json.loads(bl.OUT_PATH.read_text(encoding="utf-8"))["features"]
BY_NAME = {f["properties"]["n"]: f for f in LAKES}

# 時計回りの正方形（シェープファイルでは外周）と、反時計回りの正方形（穴）
CW = [(0.0, 0.0), (0.0, 1.0), (1.0, 1.0), (1.0, 0.0), (0.0, 0.0)]
CCW_HOLE = [(0.4, 0.4), (0.6, 0.4), (0.6, 0.6), (0.4, 0.6), (0.4, 0.4)]


def write_shp(path: Path, shapes: list) -> None:
    """テスト用のポリゴンのシェープファイルを書く（None は形のない図形）。"""
    records = b""
    for i, rings in enumerate(shapes, start=1):
        if rings is None:
            content = struct.pack("<i", 0)
        else:
            pts = [p for r in rings for p in r]
            parts, n = [], 0
            for r in rings:
                parts.append(n)
                n += len(r)
            content = struct.pack("<i4dii", 5, 0, 0, 1, 1, len(rings), len(pts))
            content += struct.pack(f"<{len(parts)}i", *parts)
            content += struct.pack(f"<{2 * len(pts)}d", *[c for p in pts for c in p])
        records += struct.pack(">ii", i, len(content) // 2) + content
    header = struct.pack(">i5ii", 9994, 0, 0, 0, 0, 0, (100 + len(records)) // 2)
    header += struct.pack("<ii4d4d", 1000, 5, 0, 0, 1, 1, 0, 0, 0, 0)
    path.write_bytes(header + records)


def write_dbf(path: Path, names: list[str], width: int = 20) -> None:
    """テスト用に W09_001 だけを持つ dBASE ファイルを書く（cp932）。"""
    header_len = 32 + 32 + 1
    record_len = 1 + width
    head = struct.pack("<B3BIHH20x", 3, 126, 1, 1, len(names), header_len, record_len)
    field = b"W09_001".ljust(11, b"\0") + b"C" + b"\0" * 4 + bytes([width, 0]) + b"\0" * 14
    rows = b"".join(b" " + n.encode("cp932").ljust(width, b" ") for n in names)
    path.write_bytes(head + field + b"\r" + rows + b"\x1a")


# ---- 読み取り（標準ライブラリだけ） ----

def test_read_dbf_reads_japanese_names(tmp_path):
    write_dbf(tmp_path / "x.dbf", ["琵琶湖", "霞ヶ浦"])
    assert [r["W09_001"] for r in bl.read_dbf(tmp_path / "x.dbf")] == ["琵琶湖", "霞ヶ浦"]


def test_read_dbf_with_no_rows_gives_empty_list(tmp_path):
    write_dbf(tmp_path / "x.dbf", [])
    assert bl.read_dbf(tmp_path / "x.dbf") == []


def test_read_dbf_rejects_broken_file(tmp_path):
    (tmp_path / "x.dbf").write_bytes(b"\x03")
    with pytest.raises(ValueError):
        bl.read_dbf(tmp_path / "x.dbf")


def test_read_shp_reads_rings_and_null_shapes(tmp_path):
    write_shp(tmp_path / "x.shp", [[CW, CCW_HOLE], None])
    shapes = bl.read_shp_polygons(tmp_path / "x.shp")
    assert shapes[0] == [CW, CCW_HOLE]
    assert shapes[1] is None


def test_read_shp_of_empty_file_gives_no_shapes(tmp_path):
    write_shp(tmp_path / "x.shp", [])
    assert bl.read_shp_polygons(tmp_path / "x.shp") == []


def test_read_shp_rejects_non_polygons(tmp_path):
    write_shp(tmp_path / "x.shp", [[CW]])
    b = bytearray((tmp_path / "x.shp").read_bytes())
    b[108:112] = struct.pack("<i", 1)  # 1件目の図形の種類を「点」にする
    (tmp_path / "x.shp").write_bytes(bytes(b))
    with pytest.raises(ValueError):
        bl.read_shp_polygons(tmp_path / "x.shp")


# ---- 図形の組み立て（shapely が要る） ----

def test_rings_to_geometry_cuts_out_islands():
    pytest.importorskip("shapely")
    hole_deg = 0.2
    big_hole = [(0.4, 0.4), (0.4 + hole_deg, 0.4), (0.4 + hole_deg, 0.4 + hole_deg), (0.4, 0.4 + hole_deg), (0.4, 0.4)]
    g = bl.rings_to_geometry([CW, big_hole])
    assert g.area == pytest.approx(1 - hole_deg ** 2)


def test_rings_to_geometry_fills_tiny_islands():
    pytest.importorskip("shapely")
    d = 0.0001  # 約11m四方：MIN_HOLE_KM2 より小さい
    tiny = [(0.5, 0.5), (0.5 + d, 0.5), (0.5 + d, 0.5 + d), (0.5, 0.5 + d), (0.5, 0.5)]
    assert bl.rings_to_geometry([CW, tiny]).area == pytest.approx(1)


def test_rings_to_geometry_without_outer_ring_is_empty():
    pytest.importorskip("shapely")
    assert bl.rings_to_geometry([CCW_HOLE]).is_empty


def test_select_lakes_keeps_big_ones_largest_first():
    pytest.importorskip("shapely")
    small = [(p[0] * 0.001, p[1] * 0.001) for p in CW]  # 約0.01km²
    rows = [{"W09_001": "小さい湖"}, {"W09_001": "大きい湖"}, {"W09_001": "形なし"}]
    got = bl.select_lakes(rows, [[small], [CW], None])
    assert [x["n"] for x in got] == ["大きい湖"]


def test_select_lakes_rejects_mismatched_counts():
    with pytest.raises(ValueError):
        bl.select_lakes([{"W09_001": "a"}], [])


# ---- できたデータ ----

@pytest.mark.parametrize("name", ["琵琶湖", "霞ヶ浦", "サロマ湖", "猪苗代湖", "中海", "宍道湖", "浜名湖",
                                  "十和田湖（東湖・中湖・西湖）", "諏訪湖", "中禅寺湖", "摩周湖"])
def test_major_lakes_are_drawn(name):
    assert name in BY_NAME


def test_all_lakes_are_at_least_the_minimum_size_and_largest_first():
    areas = [f["properties"]["a"] for f in LAKES]
    assert min(areas) >= bl.MIN_AREA_KM2
    assert areas == sorted(areas, reverse=True)
    assert LAKES[0]["properties"]["n"] == "琵琶湖"


def rings(geom):
    polys = [geom["coordinates"]] if geom["type"] == "Polygon" else geom["coordinates"]
    return [r for p in polys for r in p]


@pytest.mark.parametrize("f", LAKES, ids=lambda f: f["properties"]["n"])
def test_lake_shape_is_closed_polygon_in_japan(f):
    assert f["geometry"]["type"] in ("Polygon", "MultiPolygon")
    for r in rings(f["geometry"]):
        assert len(r) >= 4 and r[0] == r[-1]
        for lon, lat in r:
            assert 122 < lon < 154 and 20 < lat < 46


def test_big_islands_in_lakes_stay_as_land():
    # 中海の大根島・江島、琵琶湖の沖島などは穴として残る
    assert len(BY_NAME["中海"]["geometry"]["coordinates"]) > 1
    assert len(BY_NAME["琵琶湖"]["geometry"]["coordinates"]) > 1


@pytest.mark.parametrize("name", ["芦ノ湖", "山中湖", "印旛沼"])
def test_small_lakes_are_left_out_to_avoid_noise(name):
    assert name not in BY_NAME


def test_lake_file_is_light_enough():
    assert bl.OUT_PATH.stat().st_size < 250 * 1024
