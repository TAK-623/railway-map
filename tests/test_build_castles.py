"""scripts/build_castles.py の読み取り処理のテスト（通信はしない）。

実行: python -m pytest tests
"""

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import build_castles as bc  # noqa: E402

# 実際の一覧表と同じ書き方を集めた小さな表
LIST_WIKITEXT = """\
== 選定 ==
本文
== 北海道・東北地方（1番 - 13番） ==
{| class="wikitable"
|+ 北海道
! {{nowrap|No.}}
! {{nowrap|城名}}
!colspan=2|所在地
! スタンプ
! 備考
|-
| {{center|1}}
! [[根室半島チャシ跡群]]
|rowspan=2|[[北海道]]
| {{nowrap|[[根室市]]}}
| {{plainlist|
* 根室市歴史と自然の資料館
}}
| [[史跡|国指定史跡]]
|-
| {{center|3}}
! {{nowrap|[[松前城]]}}
| [[松前町 (北海道)|松前町]]
|| {{plainlist|
* 松前城資料館
}}
| 国指定史跡
|}
== 九州・沖縄地方（85番 - 100番） ==
{|class="wikitable"
|-
| {{center|86}}
! {{nowrap|[[大野城 (筑前国)|大野城]]}}
| rowspan="2" rowspan2 |[[福岡県]]
|{{plainlist|
* [[太宰府市]]
* [[大野城市]]
}}
| スタンプ
| 備考
|-
|style="text-align:center"|88
! [[吉野ヶ里遺跡|吉野ヶ里]]<br>{{nowrap|（[[吉野ヶ里遺跡|吉野ヶ里歴史公園]]）}}
|[[吉野ヶ里町]]<ref>注</ref>
| スタンプ
| 備考
|}
"""


@pytest.fixture
def castles():
    return bc.parse_list(LIST_WIKITEXT, 1)


def test_parse_list_reads_only_numbered_rows(castles):
    assert [c["no"] for c in castles] == [1, 3, 86, 88]


def test_parse_list_carries_rowspan_prefecture_to_next_row(castles):
    assert [c["pref"] for c in castles] == ["北海道", "北海道", "福岡県", "福岡県"]


def test_parse_list_reads_region_from_heading(castles):
    assert castles[0]["r"] == "北海道・東北"
    assert castles[2]["r"] == "九州・沖縄"


def test_parse_list_city_uses_link_display_text(castles):
    assert castles[1]["city"] == "松前町"


def test_parse_list_joins_multiple_cities(castles):
    assert castles[2]["city"] == "太宰府市・大野城市"


def test_parse_list_drops_ref_from_city(castles):
    assert castles[3]["city"] == "吉野ヶ里町"


def test_parse_list_name_drops_text_after_br(castles):
    assert castles[3]["n"] == "吉野ヶ里"
    assert castles[3]["w"] == "吉野ヶ里遺跡"


def test_parse_list_title_is_link_target_not_display(castles):
    assert castles[2]["n"] == "大野城"
    assert castles[2]["w"] == "大野城 (筑前国)"


def test_parse_list_applies_overrides():
    text = LIST_WIKITEXT.replace("{{center|86}}", "{{center|17}}").replace("{{center|1}}", "{{center|124}}")
    got = {c["no"]: c for c in bc.parse_list(text, 1)}
    assert got[17]["n"] == bc.NAME_OVERRIDES[17]
    assert got[124]["w"] == bc.TITLE_OVERRIDES[124]


def test_parse_list_empty_text_returns_empty_list():
    assert bc.parse_list("", 1) == []


def test_split_cell_keeps_pipes_inside_links_and_templates():
    assert bc.split_cell(" [[松前町 (北海道)|松前町]]") == ("", " [[松前町 (北海道)|松前町]]")
    assert bc.split_cell(" {{center|1}}") == ("", " {{center|1}}")


def test_split_cell_separates_attributes():
    assert bc.split_cell('style="text-align:center"|101') == ('style="text-align:center"', "101")
    assert bc.split_cell("nowrap|[[函館市]]") == ("nowrap", "[[函館市]]")


def test_split_cell_empty_attribute_before_content():
    # 「|| {{plainlist|」の行は、属性が空のセル1つとして読む
    assert bc.split_cell("| {{plainlist|") == ("", " {{plainlist|")


def test_clean_text_unwraps_templates_and_links():
    assert bc.clean_text("{{nowrap|[[五稜郭]]}}") == "五稜郭"
    assert bc.clean_text("品川[[台場]]") == "品川台場"
    assert bc.clean_text("[[出石城]]・[[有子山城]]") == "出石城・有子山城"


def test_clean_text_none_like_inputs():
    assert bc.clean_text("") == ""
    assert bc.clean_text("{{Efn|注}}") == ""


@pytest.mark.parametrize("extract, expected", [
    ("熊本城（くまもとじょう）は、熊本県にあった城。", "くまもとじょう"),
    ("江戸城（えどじょう、旧字体：江戶城）は、", "えどじょう"),
    ("座喜味城（ざきみぐすく・ざきみじょう）は、", "ざきみぐすくざきみじょう"),
    ("広島城（Hiroshima Castle）は、", None),
    ("", None),
])
def test_extract_yomi(extract, expected):
    assert bc.extract_yomi(extract) == expected


def test_distance_km_same_point_is_zero():
    assert bc.distance_km([135.0, 35.0], [135.0, 35.0]) == 0


def test_distance_km_one_degree_latitude():
    assert bc.distance_km([135.0, 35.0], [135.0, 36.0]) == pytest.approx(111.2, abs=0.2)


SQUARE_PREFS = {
    "features": [
        {"properties": {"c": 1}, "geometry": {"type": "MultiPolygon", "coordinates": [
            [[[0, 0], [10, 0], [10, 10], [0, 10], [0, 0]], [[4, 4], [6, 4], [6, 6], [4, 6], [4, 4]]],
        ]}},
        {"properties": {"c": 2}, "geometry": {"type": "Polygon", "coordinates": [
            [[20, 0], [30, 0], [30, 10], [20, 10], [20, 0]],
        ]}},
    ],
}


@pytest.mark.parametrize("lon, lat, expected", [
    (1, 1, 1),
    (5, 5, None),  # 穴の中
    (25, 5, 2),
    (15, 5, None),  # どこにも入らない
])
def test_pref_of(lon, lat, expected):
    assert bc.pref_of(lon, lat, SQUARE_PREFS) == expected


def test_built_data_has_all_200_castles():
    """生成済みの castles.json が 200 件そろい、必要な項目を持っていること。"""
    data = json.loads(bc.OUT_PATH.read_text(encoding="utf-8"))
    cs = data["castles"]
    assert [c["no"] for c in cs] == list(range(1, 201))
    assert {c["s"] for c in cs[:100]} == {1}
    assert {c["s"] for c in cs[100:]} == {2}
    for c in cs:
        assert 1 <= c["pf"] <= 47
        lon, lat = c["p"]
        assert 122 < lon < 154 and 20 < lat < 46
        assert c["n"] and c["y"] and c["r"]
