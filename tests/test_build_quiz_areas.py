"""日本地図あてゲームの「都道府県・政令市・県庁所在地・市町村」のデータのテスト。"""

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import build_quiz_areas as ba  # noqa: E402

INDEX = json.loads(ba.OUT_INDEX.read_text(encoding="utf-8"))
MUNIS = INDEX["munis"]
PREFS = INDEX["prefs"]
DESIGNATED = {"札幌市", "仙台市", "さいたま市", "千葉市", "川崎市", "横浜市", "相模原市", "新潟市", "静岡市", "浜松市",
              "名古屋市", "京都市", "大阪市", "堺市", "神戸市", "岡山市", "広島市", "北九州市", "福岡市", "熊本市"}


def square(x, y, size=0.1):
    """左下が (x, y) の正方形の GeoJSON の Polygon。"""
    return {"type": "Polygon", "coordinates": [[[x, y], [x + size, y], [x + size, y + size], [x, y + size], [x, y]]]}


def in_ring(x, y, ring):
    inside = False
    for (xi, yi), (xj, yj) in zip(ring, ring[-1:] + ring[:-1]):
        if (yi > y) != (yj > y) and x < (xj - xi) * (y - yi) / (yj - yi) + xi:
            inside = not inside
    return inside


def inside(p, geometry):
    polys = [geometry["coordinates"]] if geometry["type"] == "Polygon" else geometry["coordinates"]
    return any(in_ring(*p, outer) and not any(in_ring(*p, h) for h in holes) for outer, *holes in polys)


# ---------------------------------------------------------------- 読みがな・総務省の一覧

@pytest.mark.parametrize("kana, want", [
    ("ｻｯﾎﾟﾛｼ", "さっぽろし"), ("ﾕｽﾊﾗﾁｮｳ", "ゆすはらちょう"), ("ﾎｯｶｲﾄﾞｳ", "ほっかいどう"), ("トーキョー", "とーきょー"), ("", ""), (None, ""),
])
def test_to_hiragana_turns_katakana_into_hiragana(kana, want):
    assert ba.to_hiragana(kana) == want


def test_parse_codes_reads_prefs_and_municipalities_and_skips_northern_territories():
    rows = [["団体コード", "都道府県名", "市区町村名", "都道府県カナ", "市区町村カナ"],
            ["010006", "北海道", "", "ﾎｯｶｲﾄﾞｳ", ""],
            ["11002", "北海道", "札幌市", "ﾎｯｶｲﾄﾞｳ", "ｻｯﾎﾟﾛｼ"],  # 先頭の0が落ちていても読む
            ["014036", "北海道", "泊村", "ﾎｯｶｲﾄﾞｳ", "ﾄﾏﾘﾑﾗ"],
            ["016969", "北海道", "泊村", "ﾎｯｶｲﾄﾞｳ", "ﾄﾏﾘﾑﾗ"],  # 北方領土の泊村（同じ名前）は入れない
            ["", "注", "", "", ""]]
    prefs, munis = ba.parse_codes(rows)
    assert prefs == {1: {"n": "北海道", "y": "ほっかいどう"}}
    assert munis == {(1, "札幌市"): {"id": "01100", "n": "札幌市", "y": "さっぽろし"},
                     (1, "泊村"): {"id": "01403", "n": "泊村", "y": "とまりむら"}}


def test_parse_codes_rejects_two_municipalities_with_the_same_name_in_one_pref():
    rows = [["見出し"], ["131016", "東京都", "千代田区", "", ""], ["131024", "東京都", "千代田区", "", ""]]
    with pytest.raises(ValueError):
        ba.parse_codes(rows)


def test_parse_codes_of_empty_rows_is_empty():
    assert ba.parse_codes([]) == ({}, {})


# ---------------------------------------------------------------- 市区町村にまとめる

CODES = {(22, "静岡市"): {"id": "22100", "n": "静岡市", "y": "しずおかし"},
         (22, "熱海市"): {"id": "22205", "n": "熱海市", "y": "あたみし"},
         (39, "梼原町"): {"id": "39405", "n": "梼原町", "y": "ゆすはらちょう"}}


def feature(name, code, ward=None, geometry=None):
    return {"properties": {"N03_004": name, "N03_005": ward, "N03_007": code}, "geometry": geometry or square(0, 0)}


def test_group_features_merges_wards_into_one_designated_city():
    groups, warns = ba.group_features(
        [feature("静岡市", "22101", "葵区"), feature("静岡市", "22102", "駿河区"), feature("熱海市", "22205")], 22, CODES)
    assert warns == []
    assert sorted(groups) == ["22100", "22205"]
    assert groups["22100"]["s"] is True and len(groups["22100"]["parts"]) == 2
    assert groups["22205"]["s"] is False and groups["22205"]["y"] == "あたみし"


def test_group_features_skips_unassigned_land_and_northern_territories():
    groups, warns = ba.group_features([feature("所属未定地", "22000"), feature("色丹村", "01695"), feature(None, "22999")], 22, CODES)
    assert groups == {} and warns == []


def test_group_features_matches_a_differently_written_name_by_code():
    groups, warns = ba.group_features([feature("檮原町", "39405")], 39, CODES)
    assert warns == []
    assert groups["39405"]["n"] == "梼原町"  # 総務省の字にそろえる


def test_group_features_warns_about_an_unknown_municipality_and_a_wrong_code():
    groups, warns = ba.group_features([feature("幻町", "22999"), feature("熱海市", "22206")], 22, CODES)
    assert list(groups) == ["22205"]
    assert len(warns) == 2 and "幻町" in warns[0] and "コードが違います" in warns[1]


@pytest.mark.parametrize("name, kind", [("札幌市", "市"), ("森町", "町"), ("檜枝岐村", "村"), ("新宿区", "区")])
def test_kind_of_reads_the_last_letter(name, kind):
    assert ba.kind_of(name) == kind


def test_kind_of_rejects_an_unknown_kind():
    with pytest.raises(ValueError):
        ba.kind_of("所属未定地")


# ---------------------------------------------------------------- 形（shapely が要る）

def test_merge_parts_drops_a_tiny_islet_but_keeps_the_mainland():
    pytest.importorskip("shapely")
    geom = ba.merge_parts([square(135, 35), square(136, 35, 0.001)])  # 約0.01km²の小島
    assert geom.geom_type == "Polygon" and round(geom.bounds[0]) == 135


def test_merge_parts_keeps_the_largest_part_when_every_part_is_tiny():
    pytest.importorskip("shapely")
    geom = ba.merge_parts([square(135, 35, 0.001), square(136, 35, 0.002)])
    assert round(geom.bounds[0]) == 136


def test_merge_parts_without_any_polygon_raises():
    pytest.importorskip("shapely")
    with pytest.raises(ValueError):
        ba.merge_parts([{"type": "LineString", "coordinates": [[0, 0], [1, 1]]}])


def test_simplify_coverage_keeps_the_shared_border_between_neighbours():
    shapely = pytest.importorskip("shapely")
    from shapely.geometry import shape
    a, b = shape(square(135, 35)), shape(square(135.1, 35))
    sa, sb = ba.simplify_coverage([a, b], 0.001)
    assert sa.intersection(sb).area < 1e-9  # 重ならない
    assert abs(shapely.union_all([sa, sb]).area - (a.area + b.area)) < 1e-6  # 隙間もない


def test_representative_point_is_inside_the_shape():
    pytest.importorskip("shapely")
    from shapely.geometry import Point, shape
    geom = shape({"type": "Polygon", "coordinates": [[[0, 0], [2, 0], [2, 0.2], [0.2, 0.2], [0.2, 2], [0, 2], [0, 0]]]})  # L字
    assert geom.contains(Point(ba.representative_point(geom)))


def test_home_bounds_leaves_out_a_far_island():
    pytest.importorskip("shapely")
    from shapely.geometry import shape
    main = shape(square(139, 35, 0.5))
    near, far = shape(square(139.2, 34.5, 0.1)), shape(square(142, 27, 0.1))  # 約50km・約900km離れた島
    bounds = ba.home_bounds(main, [main, near, far], [[139.25, 35.25], [139.25, 34.55], [142.05, 27.05]], 200)
    assert bounds == [[139.0, 34.5], [139.5, 35.5]]


# ---------------------------------------------------------------- 記事名

class FakeCache:
    """ウィキペディアに問い合わせず、決めた答えを返す。

    pages は {記事名: "ok"（ふつうの記事）または "dab"（曖昧さ回避）}、redirects は {転送元: 転送先}。
    """

    def __init__(self, pages, redirects=None):
        self.pages = pages
        self.redirects = redirects or {}

    def json(self, name, params):
        titles = params["titles"].split("|")
        redirects = [{"from": t, "to": self.redirects[t]} for t in titles if t in self.redirects]
        pages = []
        for t in titles:
            title = self.redirects.get(t, t)
            kind = self.pages.get(title)
            if kind is None:
                pages.append({"title": title, "missing": True})
            else:
                pages.append({"title": title, **({"pageprops": {"disambiguation": ""}} if kind == "dab" else {})})
        return {"query": {"redirects": redirects, "pages": pages}}


def test_check_titles_tells_articles_from_disambiguation_and_missing_pages():
    cache = FakeCache({"熱海市": "ok", "中央区": "dab", "ニセコ町": "ok"}, {"ニセコ": "ニセコ町"})
    assert ba.check_titles(["熱海市", "中央区", "ニセコ", "幻町"], cache) == {
        "熱海市": True, "中央区": False, "ニセコ": True, "幻町": False}


def test_wiki_titles_adds_the_pref_name_to_shared_or_ambiguous_names():
    munis = [{"id": "13206", "n": "府中市", "pf": 13}, {"id": "34208", "n": "府中市", "pf": 34},
             {"id": "13102", "n": "中央区", "pf": 13}, {"id": "22205", "n": "熱海市", "pf": 22}, {"id": "99999", "n": "幻町", "pf": 22}]
    cache = FakeCache({"府中市 (東京都)": "ok", "府中市 (広島県)": "ok", "中央区": "dab", "中央区 (東京都)": "ok", "熱海市": "ok"})
    titles, warns = ba.wiki_titles(munis, cache)
    assert titles == {"13206": "府中市 (東京都)", "34208": "府中市 (広島県)", "13102": "中央区 (東京都)"}
    assert warns == ["記事が見つかりません：幻町（静岡県）"]


# ---------------------------------------------------------------- できたデータ

def test_there_are_47_prefs_with_readings_capitals_and_home_views():
    assert [p["pf"] for p in PREFS] == list(range(1, 48))
    for p in PREFS:
        assert p["y"] and p["cap"] and p["n"].endswith(("都", "道", "府", "県"))
        (w, s), (e, n) = p["b"]
        assert w < p["p"][0] < e and s < p["p"][1] < n


def test_municipalities_are_counted_as_of_2025():
    kinds = {k: sum(1 for m in MUNIS if m["k"] == k) for k in ba.KINDS}
    assert kinds == {"市": 792, "町": 743, "村": 183, "区": 23}
    assert len({m["id"] for m in MUNIS}) == len(MUNIS) == 1741


def test_designated_cities_are_the_20():
    assert {m["n"] for m in MUNIS if m.get("s")} == DESIGNATED


def test_each_pref_has_exactly_one_capital_and_tokyo_is_shinjuku():
    caps = {m["pf"]: m["n"] for m in MUNIS if m.get("cap")}
    assert caps == ba.CAPITALS and caps[13] == "新宿区"


def test_no_unassigned_land_or_northern_territories():
    assert not [m for m in MUNIS if m["id"] in ba.NORTHERN_TERRITORIES or m["n"] == ba.UNASSIGNED]


def test_every_municipality_has_a_hiragana_reading():
    for m in MUNIS:
        assert m["y"] and all("ぁ" <= ch <= "ゖ" or ch == "ー" for ch in m["y"]), m


def test_shared_names_have_article_titles_with_the_pref():
    names = [m["n"] for m in MUNIS]
    for m in MUNIS:
        if names.count(m["n"]) > 1:
            assert m.get("w", "").startswith(m["n"] + " ("), m


def test_each_pref_file_has_the_same_municipalities_as_the_index_and_the_label_is_inside():
    for pf in range(1, 48):
        data = json.loads((ba.OUT_DIR / f"{pf:02d}.geojson").read_text(encoding="utf-8"))
        shapes = {f["properties"]["c"]: f["geometry"] for f in data["features"]}
        mine = [m for m in MUNIS if m["pf"] == pf]
        assert sorted(shapes) == sorted(m["id"] for m in mine)
        for m in mine:
            assert m["id"].startswith(f"{pf:02d}")
            assert inside(m["p"], shapes[m["id"]]), m["n"]


def test_tokyo_home_view_is_the_mainland():
    (w, s), (e, n) = PREFS[12]["b"]
    assert s > 35 and e < 140.5  # 伊豆諸島・小笠原は入れない


def test_files_are_small_enough_for_phones():
    sizes = [p.stat().st_size for p in ba.OUT_DIR.glob("*.geojson")]
    assert len(sizes) == 47
    assert max(sizes) < 2_000_000 and sum(sizes) < 9_000_000
    assert ba.OUT_INDEX.stat().st_size < 250_000
