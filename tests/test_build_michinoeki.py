"""scripts/build_michinoeki.py の読み取り・突き合わせ処理と、生成したデータのテスト（通信はしない）。

実行: python -m pytest tests
"""

import io
import json
import sys
import zipfile
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import build_michinoeki as bm  # noqa: E402
from buildlib import PREFS, extract_yomi  # noqa: E402


# ---------------------------------------------------------------- 名前・日付

@pytest.mark.parametrize("name, key", [
    ("道の駅 ほっと♡はぼろ", "ほっとはぼろ"),
    ("ほっと?はぼろ", "ほっとはぼろ"),
    ("つど～る・プラザ・さわら", "つどるプラザさわら"),
    ("つど〜る・プラザ・さわら", "つどるプラザさわら"),
    ("スタープラザ　芦別", "スタープラザ芦別"),
    ("道の駅高松 (石川県)", "高松"),
    ("可児ッテ「ＣＡＮＩＴＴＥ」", "可児ッテCANITTE"),
    ("", ""),
    (None, ""),
])
def test_name_key(name, key):
    assert bm.name_key(name) == key


def test_display_name_uses_half_width_space():
    assert bm.display_name("スタープラザ　芦別 ") == "スタープラザ 芦別"


@pytest.mark.parametrize("text, ym", [
    ("H5.4", "1993-04"),
    ("H30.4", "2018-04"),
    ("R1.8", "2019-08"),
    ("R元.8", "2019-08"),
    ("R7.6", "2025-06"),
    ("Ｒ８．９", "2026-09"),
    ("H5.13", None),
    ("", None),
    ("平成5年", None),
])
def test_parse_ym(text, ym):
    assert bm.parse_ym(text) == ym


def test_parse_round():
    assert bm.parse_round("第12回") == 12
    assert bm.parse_round("第６５回") == 65
    assert bm.parse_round("") is None


def test_parse_asof():
    assert bm.parse_asof("「道の駅」は、令和8年9月4日現在で1,234駅が登録") == ("2026-09-04", 1234)
    assert bm.parse_asof("令和元年5月1日現在で1,160駅") == ("2019-05-01", 1160)
    assert bm.parse_asof("書式が変わった") == (None, None)


def test_first_url():
    assert bm.first_url("静岡側 ： https://a.example/1.html\n藤枝側 ： https://a.example/2.html") == "https://a.example/1.html"
    assert bm.first_url("http://example.jp/") == "http://example.jp/"
    assert bm.first_url("準備中") == ""
    assert bm.first_url("") == ""


def test_strip_yomi():
    assert bm.strip_yomi("みちのえきみかさ") == "みかさ"
    assert bm.strip_yomi("みちのえき スタープラザあしべつ") == "すたーぷらざあしべつ"
    assert bm.strip_yomi("みちのえき") is None
    assert bm.strip_yomi(None) is None


def test_yomi_pattern_allows_katakana_and_digits():
    assert extract_yomi("道の駅スタープラザ芦別（みちのえき スタープラザあしべつ）は、", bm.YOMI_RE) == "みちのえきスタープラザあしべつ"
    assert extract_yomi("道の駅ピア21しほろ（みちのえき ピア21しほろ）は", bm.YOMI_RE) == "みちのえきピア21しほろ"
    assert extract_yomi("道の駅三笠（みかさ）は", bm.YOMI_RE) is None  # 「みちのえき」で始まらない読みは使わない


def test_guess_titles():
    s = {"name": "京丹波　味夢の里", "pref": "京都府"}
    assert bm.guess_titles(s) == ["道の駅京丹波味夢の里", "道の駅京丹波 味夢の里", "道の駅京丹波味夢の里 (京都府)"]


# ---------------------------------------------------------------- Excel

def make_xlsx(rows: list[list[str]], phonetic: bool = True) -> bytes:
    """共有文字列（ふりがな付き）だけで作った最小の xlsx。"""
    strings: list[str] = []
    cells_xml = []
    for r, row in enumerate(rows, start=1):
        cs = []
        for c, val in enumerate(row):
            if val == "":
                continue
            strings.append(val)
            cs.append(f'<c r="{chr(65 + c)}{r}" t="s"><v>{len(strings) - 1}</v></c>')
        cells_xml.append(f'<row r="{r}">{"".join(cs)}</row>')
    ns = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
    rph = "<rPh sb=\"0\" eb=\"1\"><t>フリガナ</t></rPh>" if phonetic else ""
    sst = f'<sst xmlns="{ns}">' + "".join(f"<si><t>{s}</t>{rph}</si>" for s in strings) + "</sst>"
    sheet = f'<worksheet xmlns="{ns}"><sheetData>{"".join(cells_xml)}</sheetData></worksheet>'
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("xl/sharedStrings.xml", sst)
        z.writestr("xl/worksheets/sheet1.xml", sheet)
    return buf.getvalue()


HEAD = ["県名", "駅 名", "登録回", "登録年月", "所在地", "ホームページアドレス"]


def test_read_xlsx_ignores_phonetic_and_keeps_columns():
    rows = bm.read_xlsx_rows(make_xlsx([HEAD, ["北海道", "三笠", "第1回", "H5.4", "三笠市", ""]]))
    assert rows[0] == HEAD
    assert rows[1] == ["北海道", "三笠", "第1回", "H5.4", "三笠市"]  # 空のセルは書かれていない


def test_parse_official():
    rows = bm.read_xlsx_rows(make_xlsx([
        ["「道の駅」一覧"], HEAD,
        ["北海道", "スタープラザ　芦別", "第1回", "H5.4", "芦別市", "http://example.jp/"],
        ["", "", "", "", "", ""],
        ["沖縄県", "許田", "第11回", "H8.8", "名護市", ""],
    ]))
    out = bm.parse_official(rows)
    assert [s["name"] for s in out] == ["スタープラザ　芦別", "許田"]
    want = {"pf": 1, "key": "スタープラザ芦別", "round": 1, "ym": "1993-04", "city": "芦別市", "hp": "http://example.jp/"}
    assert {k: out[0][k] for k in want} == want
    assert out[1]["pf"] == 47 and out[1]["hp"] == ""


def test_parse_official_errors():
    with pytest.raises(ValueError):
        bm.parse_official([["駅名だけ"]])
    with pytest.raises(ValueError):
        bm.parse_official([HEAD, ["北海通", "三笠", "第1回", "H5.4", "三笠市", ""]])


# ---------------------------------------------------------------- 突き合わせ

def station(pref, name, city="x市"):
    return {"pref": pref, "pf": PREFS.index(pref), "name": name, "key": bm.name_key(name), "city": city}


def test_match_p35_exact_and_renamed_in_same_city():
    stations = [station("岐阜県", "みのかも", "美濃加茂市"), station("北海道", "三笠", "三笠市"), station("岐阜県", "新駅", "郡上市")]
    p35 = [
        {"pref": "北海道", "city": "三笠市", "name": "三笠", "key": "三笠", "p": [1, 1]},
        {"pref": "岐阜県", "city": "美濃加茂市", "name": "日本昭和村", "key": "日本昭和村", "p": [2, 2]},
        {"pref": "岐阜県", "city": "郡上市", "name": "白鳥", "key": "白鳥", "p": [3, 3]},
        {"pref": "岐阜県", "city": "郡上市", "name": "古い駅", "key": "古い駅", "p": [4, 4]},
    ]
    out = bm.match_p35(stations, p35)
    assert out[1]["name"] == "三笠" and not out[1].get("renamed")
    assert out[0]["name"] == "日本昭和村" and out[0]["renamed"]
    assert 2 not in out  # 同じ市町村に候補が2つあるので結ばない


def test_match_wikidata_uses_prefecture_for_same_names():
    prefs = {"type": "FeatureCollection", "features": [
        {"properties": {"c": 17}, "geometry": {"type": "Polygon", "coordinates": [[[136, 36], [137, 36], [137, 37], [136, 37], [136, 36]]]}},
        {"properties": {"c": 37}, "geometry": {"type": "Polygon", "coordinates": [[[133, 34], [135, 34], [135, 35], [133, 35], [133, 34]]]}},
    ]}
    items = [
        {"q": "Q1", "label": "道の駅高松", "wiki": "道の駅高松 (香川県)", "p": [134, 34.5], "dissolved": False, "kana": None},
        {"q": "Q2", "label": "道の駅高松", "wiki": "道の駅高松 (石川県)", "p": [136.5, 36.5], "dissolved": False, "kana": None},
    ]
    matched, warnings = bm.match_wikidata([station("石川県", "高松"), station("香川県", "高松")], items, prefs)
    assert matched[0]["q"] == "Q2" and matched[1]["q"] == "Q1" and not warnings


@pytest.mark.parametrize("official, muni, ok", [
    ("空知郡南富良野町", "南富良野町", True),
    ("札幌市", "札幌市　中央区", True),
    ("刈田郡七ヶ宿町", "七ケ宿町", True),
    ("小郡市", "小郡市", True),
    ("郡上市", "郡上市", True),
    ("三笠市", "美唄市", False),
    ("白石市・七ヶ宿町", "七ケ宿町", True),
])
def test_city_matches(official, muni, ok):
    assert bm.city_matches(official, muni) is ok


def test_station_id():
    s = station("北海道", "三笠")
    assert bm.station_id(s, {"q": "Q123"}) == "Q123"
    assert bm.station_id(s, None) == "m01-三笠"


# ---------------------------------------------------------------- 生成したデータ

@pytest.fixture(scope="module")
def data():
    if not bm.OUT_PATH.exists():
        pytest.skip("stations.json がまだありません")
    return json.loads(bm.OUT_PATH.read_text(encoding="utf-8"))


def test_generated_count_and_ids(data):
    st = data["stations"]
    assert len(st) >= 1234
    assert len({s["id"] for s in st}) == len(st)
    assert all(s["id"].startswith("Q") or s["id"].startswith("m") for s in st)


def test_generated_fields(data):
    for s in data["stations"]:
        assert s["n"] and 1 <= s["pf"] <= 47 and s["city"]
        lon, lat = s["p"]
        assert 122 < lon < 154 and 20 < lat < 46, s
        if "u" in s:
            assert s["u"].startswith(("http://", "https://")), s


def test_generated_regions_cover_all_prefectures(data):
    pfs = [pf for r in data["regions"] for pf in r["pf"]]
    assert sorted(pfs) == list(range(1, 48))
    assert {s["pf"] for s in data["stations"]} == set(range(1, 48))
