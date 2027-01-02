"""世界地図あてゲーム（国・首都）のデータのテスト。"""

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import build_quiz_world as bw  # noqa: E402

INDEX = json.loads(bw.OUT_INDEX.read_text(encoding="utf-8"))
SHAPES = json.loads(bw.OUT_SHAPES.read_text(encoding="utf-8"))
COUNTRIES = INDEX["countries"]
BY_ID = {c["id"]: c for c in COUNTRIES}
ROWS = bw.parse_countries()


def in_ring(x, y, ring):
    inside = False
    for (xi, yi), (xj, yj) in zip(ring, ring[-1:] + ring[:-1]):
        if (yi > y) != (yj > y) and x < (xj - xi) * (y - yi) / (yj - yi) + xi:
            inside = not inside
    return inside


def owner_of(x, y):
    """点を含む形の国の記号（なければ None）。"""
    for f in SHAPES["features"]:
        g = f["geometry"]
        polys = [g["coordinates"]] if g["type"] == "Polygon" else g["coordinates"]
        if any(in_ring(x, y, outer) and not any(in_ring(x, y, h) for h in holes) for outer, *holes in polys):
            return f["properties"]["id"]
    return None


# ---------------------------------------------------------------- 国の一覧の表

def test_country_table_has_196_countries_japan_recognizes():
    ids = [r["a3"] for r in ROWS]
    assert len(ids) == 196
    assert len(set(ids)) == 196
    assert {"JPN", "VAT", "KOS", "COK", "NIU"} <= set(ids)  # 日本が承認している、国連に入っていない国も出す
    assert not {"PRK", "TWN", "PSX", "SAH"} & set(ids)   # 北朝鮮・台湾・パレスチナ・西サハラは出題しない


def test_country_names_are_unique():
    names = [r["n"] for r in ROWS]
    assert len(set(names)) == len(names)


def test_parse_countries_reads_capital_alternatives_and_traps():
    rows = bw.parse_countries("ZZZ|テスト国|首都=Capital|第二=Second;第三=Third|大都市=Big City\nYYY|都市国家|||")
    assert rows[0] == {"a3": "ZZZ", "n": "テスト国", "cap": ("首都", "Capital"),
                       "alt": [("第二", "Second"), ("第三", "Third")], "traps": [("大都市", "Big City")]}
    assert rows[1]["cap"] is None and rows[1]["alt"] == [] and rows[1]["traps"] == []


def test_parse_countries_rejects_wrong_column_count():
    with pytest.raises(ValueError):
        bw.parse_countries("ZZZ|テスト国|首都=Capital")


@pytest.mark.parametrize("text", ["首都", "=Capital", "首都="])
def test_parse_pair_rejects_missing_name_or_english(text):
    with pytest.raises(ValueError):
        bw.parse_pair(text)


def test_countries_without_capital_have_a_reason_and_no_others_do():
    no_cap = {r["a3"] for r in ROWS if not r["cap"]}
    assert no_cap == set(bw.NO_CAPITAL)


def test_alternative_capitals_all_have_a_note():
    with_alt = {r["a3"] for r in ROWS if r["alt"]}
    assert with_alt == set(bw.ALT_NOTES)


def test_traps_are_not_the_capital_or_an_accepted_capital():
    for r in ROWS:
        accepted = {r["cap"][0], *(a[0] for a in r["alt"])} if r["cap"] else set()
        assert not accepted & {t[0] for t in r["traps"]}, r["a3"]


def test_familiar_countries_are_in_the_table():
    assert bw.FAMILIAR <= {r["a3"] for r in ROWS}


# ---------------------------------------------------------------- 入力の答えのそろえ方

@pytest.mark.parametrize("typed, answer", [
    ("うぃーん", "ウィーン"),
    ("ヴィエンチャン", "ビエンチャン"),
    ("ワシントン D.C.", "ワシントンD.C."),
    ("ブエノス・アイレス", "ブエノスアイレス"),
    ("メキシコ市", "メキシコシティ"),
    ("アシガバート", "アシガバット"),
    ("ｷｰｳ", "キーウ"),
    ("ウランバトル", "ウランバートル"),
])
def test_normalize_treats_common_spelling_differences_as_the_same(typed, answer):
    assert bw.normalize(typed) == bw.normalize(answer)


@pytest.mark.parametrize("a, b", [("パリ", "ローマ"), ("ソウル", "ソフィア"), ("キト", "キエフ")])
def test_normalize_keeps_different_cities_different(a, b):
    assert bw.normalize(a) != bw.normalize(b)


def test_normalize_does_not_strip_a_name_that_is_only_the_suffix():
    assert bw.normalize("市") == "市"


def test_answers_of_includes_alternatives_and_aliases_without_duplicates():
    row = next(r for r in ROWS if r["a3"] == "ZAF")
    ok = bw.answers_of(row)
    for name in ("プレトリア", "ケープタウン", "ブルームフォンテーン", "ツワネ"):
        assert bw.normalize(name) in ok
    assert len(ok) == len(set(ok))


# ---------------------------------------------------------------- 形の道具

def test_shift_lon_moves_longitude_within_180_degrees():
    assert bw.shift_lon(-179, 179) == 181
    assert bw.shift_lon(179, -179) == -181
    assert bw.shift_lon(10, 20) == 10


def test_around_makes_a_box_around_the_point():
    assert bw.around([10, 20], 2) == [[8, 18], [12, 22]]


def test_area_km2_of_one_degree_square_at_the_equator():
    shapely = pytest.importorskip("shapely")
    assert bw.area_km2(shapely.box(0, 0, 1, 1)) == pytest.approx(111.32 * 110.57, rel=0.01)


def test_drop_small_parts_keeps_the_largest_part_even_if_small():
    shapely = pytest.importorskip("shapely")
    tiny = shapely.box(0, 0, 0.01, 0.01)
    assert bw.drop_small_parts(tiny, 1000).equals(tiny)
    big_and_small = shapely.union_all([shapely.box(0, 0, 1, 1), shapely.box(5, 5, 5.01, 5.01)])
    assert bw.drop_small_parts(big_and_small, 10).equals(shapely.box(0, 0, 1, 1))


# ---------------------------------------------------------------- できあがったデータ

def test_index_has_all_countries_with_position_view_and_region():
    assert len(COUNTRIES) == 196
    regions = set(bw.REGIONS.values())
    for c in COUNTRIES:
        assert c["r"] in regions, c["id"]
        assert -180 <= c["p"][0] <= 180 and -90 <= c["p"][1] <= 90, c["id"]
        (w, s), (e, n) = c["b"]
        assert w < e and s < n, c["id"]


def test_every_capital_has_a_position_and_its_own_name_is_accepted():
    with_cap = [c for c in COUNTRIES if "cap" in c]
    assert len(with_cap) == 196 - len(bw.NO_CAPITAL)
    for c in with_cap:
        cap = c["cap"]
        assert len(cap["p"]) == 2, c["id"]
        assert bw.normalize(cap["n"]) in cap["ok"], c["id"]
        for alt in cap.get("alt", []):
            assert bw.normalize(alt["n"]) in cap["ok"], c["id"]


def test_countries_without_capital_say_why():
    for c in COUNTRIES:
        assert ("cap" in c) != ("noCap" in c), c["id"]


def test_capitals_are_inside_or_near_their_country():
    for c in COUNTRIES:
        if "cap" in c:
            assert bw.distance_km(c["cap"]["p"], c["p"]) < 3000, c["id"]  # 位置の取り違えを見つける


def test_hard_countries_are_small_and_familiar_ones_are_not_hard():
    for c in COUNTRIES:
        if c.get("hard"):
            assert c.get("s"), c["id"]
    assert not any(BY_ID[a3].get("hard") for a3 in bw.FAMILIAR)
    normal = [c for c in COUNTRIES if not c.get("hard")]
    assert len(normal) >= 150  # 今日の5問は、ふつうの国から出す


def test_inland_marks_only_small_countries_without_a_coast():
    inland = {c["id"] for c in COUNTRIES if c.get("inland")}
    assert {"VAT", "SMR", "LIE", "AND", "LUX"} <= inland
    assert not inland & {"MCO", "SGP", "MLT", "BHR", "JAM", "QAT", "BRN", "TUV"}
    assert all(BY_ID[a3].get("s") for a3 in inland)


def test_is_inland_sees_a_coast_only_where_no_neighbor_touches():
    shapely = pytest.importorskip("shapely")
    box = shapely.geometry.box
    enclave = box(0, 0, 1, 1)
    assert bw.is_inland(enclave, [box(-5, -5, 5, 5).difference(enclave)])
    assert not bw.is_inland(enclave, [box(1, 0, 3, 1)])  # 東側だけ接する → ほかは海
    assert not bw.is_inland(enclave, [])


def test_shapes_have_every_quiz_country_once_and_no_antarctica():
    ids = [f["properties"]["id"] for f in SHAPES["features"]]
    assert len(ids) == len(set(ids))
    quiz = {f["properties"]["id"] for f in SHAPES["features"] if f["properties"].get("q")}
    assert quiz == set(BY_ID)
    assert "ATA" not in ids
    assert not {"HKG", "MAC", "ALD"} & set(ids)  # 中国・フィンランドにまとめた


def test_others_are_named_and_not_quiz_countries():
    others = INDEX["others"]
    ids = {f["properties"]["id"] for f in SHAPES["features"]}
    assert set(others) == ids - set(BY_ID)
    assert others["TWN"] == "台湾" and others["PRK"] == "北朝鮮"
    assert not any("領（" in n or n.count("領") > 2 for n in others.values())


@pytest.mark.parametrize("place, lon, lat, a3", [
    ("択捉島", 147.6, 45.0, "JPN"),
    ("国後島", 145.96, 44.18, "JPN"),
    ("色丹島", 146.75, 43.8, "JPN"),
    ("宮古島", 125.32, 24.75, "JPN"),
    ("クリミア半島", 34.1, 44.95, "UKR"),
    ("香港", 114.15, 22.35, "CHN"),
    ("北キプロス", 33.6, 35.25, "CYP"),
    ("ソマリランド", 44.06, 9.56, "SOM"),
    ("台北", 121.56, 25.04, "TWN"),
    ("パリ", 2.35, 48.86, "FRA"),
])
def test_shapes_follow_the_japanese_view(place, lon, lat, a3):
    assert owner_of(lon, lat) == a3, place
