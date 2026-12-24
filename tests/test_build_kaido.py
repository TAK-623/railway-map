"""scripts/build_kaido.py の宿場の並びの読み取り・道筋の探し方と、生成したデータのテスト（通信はしない）。

実行: python -m pytest tests
"""

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import build_kaido as bk  # noqa: E402

DATA = Path(__file__).resolve().parent.parent / "docs" / "kaido" / "data" / "kaido.json"


# ---------------------------------------------------------------- 名前

@pytest.mark.parametrize("title, label, want", [
    ("品川宿", "品川", "品川宿"),
    ("原宿 (東海道)", "原", "原宿"),
    ("興津", "興津", "興津宿"),
    ("淀", "淀", "淀宿"),
    ("内藤新宿", "内藤新宿", "内藤新宿"),
    ("宮宿 (奥州街道)", "宮宿", "宮宿"),
    (None, "真鍋宿", "真鍋宿"),
])
def test_shuku_name(title, label, want):
    assert bk.shuku_name(title, label) == want


# ---------------------------------------------------------------- テンプレートの並び

def test_template_bullets_with_endpoints_and_ai_no_shuku():
    text = """
*（[[江戸]]：[[日本橋 (東京都中央区の橋)|日本橋]]）
* [[板橋宿|板橋]]
* [[吹上宿|吹上（間の宿）]]
* [[熊谷宿|熊谷]]
* （京：[[三条大橋]]）
"""
    items = bk.parse_template_items(text)
    assert [(i["kind"], i.get("title")) for i in items] == [
        ("way", "日本橋 (東京都中央区の橋)"), ("shuku", "板橋宿"), ("shuku", "熊谷宿"), ("way", "三条大橋")]
    assert items[0]["label"] == "日本橋"


def test_template_inline_list_with_double_dash_and_br():
    text = "（[[宮宿|熱田（宮）]]） - [[名古屋宿|名古屋]] - [[萩原宿|萩原]] - -[[起宿|起]] <br />- [[墨俣宿|墨俣]] - （[[垂井宿|垂井]]）"
    items = bk.parse_template_items(text)
    assert [(i["kind"], i.get("title")) for i in items] == [
        ("way", "宮宿"), ("shuku", "名古屋宿"), ("shuku", "萩原宿"), ("shuku", "起宿"), ("shuku", "墨俣宿"), ("way", "垂井宿")]


def test_template_nikko_style_endpoint_sub_bullets():
    text = """*
**[[江戸]]：[[日本橋 (東京都中央区の橋)|日本橋]]
*[[千住宿|千住]]
*[[鉢石宿|鉢石]]
*
**[[日光市|日光]]：[[日光東照宮|日光坊中]]"""
    items = bk.parse_template_items(text)
    assert [(i["kind"], i.get("label")) for i in items] == [
        ("way", "日本橋"), ("shuku", "千住"), ("shuku", "鉢石"), ("way", "日光坊中")]


def test_template_anchor_link_has_no_article_and_plain_text_kept():
    items = bk.parse_template_items("*大津\n*([[髭茶屋追分]])\n*[[土浦宿#真鍋宿|真鍋宿]]\n*[[淀]]\n*[[五稜郭|箱館奉行所]]")
    assert items == [
        {"kind": "plain", "label": "大津"},
        {"kind": "way", "title": "髭茶屋追分", "label": "髭茶屋追分"},
        {"kind": "shuku", "title": None, "label": "真鍋宿"},
        {"kind": "shuku", "title": "淀", "label": "淀"},
    ]


def test_template_list_reads_one_field():
    wt = "{{Navbox\n|group1 = 宿場\n|list1 = * [[a宿]]\n* [[b宿]]\n|group2 = 関所\n|list2 = *[[箱根関所]]\n}}"
    assert "[[b宿]]" in bk.template_list(wt, "list1")
    assert "箱根関所" not in bk.template_list(wt, "list1")
    with pytest.raises(ValueError):
        bk.template_list(wt, "list9")


def test_merge_repeats_joins_same_article_in_a_row():
    items = [{"kind": "shuku", "title": "布田五宿", "label": "国領"}, {"kind": "shuku", "title": "布田五宿", "label": "下布田"},
             {"kind": "shuku", "title": "府中宿 (甲州街道)", "label": "府中"}]
    assert [i["label"] for i in bk.merge_repeats(items)] == ["国領", "府中"]


# ---------------------------------------------------------------- 記事の節の並び

def test_section_numbered_with_endpoints_and_branch_after_end():
    text = """
* 小倉[[常盤橋 (紫川)|常盤橋]]（[[福岡県]][[北九州市]]） - 起点
# 黒崎宿（福岡県北九州市[[八幡西区]][[黒崎 (北九州市)|黒崎]]）
# [[木屋瀬宿|木屋瀬（こやのせ）宿]]（福岡県北九州市八幡西区）
# 山家（やまえ）宿（福岡県[[筑紫野市]]） - [[大宰府]]のある[[日田街道]]に接続
# [[矢上村 (長崎県)|矢上]]宿（長崎県[[長崎市]]）
* 長崎（長崎県長崎市） - 終点
# 鳴瀬宿（佐賀県武雄市）
"""
    items = bk.parse_section_items(text)
    assert [(i["kind"], i["label"]) for i in items] == [
        ("way", "小倉常盤橋"), ("shuku", "黒崎宿"), ("shuku", "木屋瀬宿"), ("shuku", "山家宿"), ("shuku", "矢上宿"),
        ("way", "長崎")]
    assert items[1]["hint"] == "福岡県北九州市八幡西区黒崎" and items[1]["title"] is None
    assert items[2]["title"] == "木屋瀬宿" and items[2]["yomi"] == "こやのせ"
    assert items[3]["yomi"] == "やまえ" and items[3]["hint"] == "福岡県筑紫野市"
    assert items[4]["title"] is None  # 宿の字がリンクの外なので、村の記事の位置は使わない


def test_section_bullets_split_aishuku_skip_ai_no_shuku_and_stop_at_branch():
    text = """
*[[追分宿]]（[[長野県]][[北佐久郡]][[軽井沢町]]）
*[[小諸城|小諸城下]]・[[小諸宿本陣主屋|小諸宿]]（長野県[[小諸市]]）
*[[田中宿]]・[[海野宿]]（長野県[[東御市]]）
*[[上田城|上田城下]]（長野県[[上田市]]）
*（間の宿）[[鼠宿]]（長野県[[埴科郡]][[坂城町]]）
*[[五料宿|五料（ごりょう）宿]]・[[五料関所]]（群馬県佐波郡玉村町）
;松代道（脇道）
*矢代宿（長野県千曲市）
"""
    items = bk.parse_section_items(text)
    assert [i["label"] for i in items] == ["追分宿", "小諸宿", "田中宿", "海野宿", "上田宿", "五料宿"]
    assert items[1]["title"] == "小諸宿本陣主屋"  # 宿があれば城下は使わない
    assert items[4]["title"] == "上田城"  # 城下は城の記事の位置
    assert all(i["kind"] == "shuku" for i in items)


def test_section_hint_inherits_prefecture():
    text = "# [[楡木宿]]（にれぎ）（栃木県[[鹿沼市]]）\n# 飯塚宿（[[小山市]]）"
    items = bk.parse_section_items(text)
    assert items[0]["label"] == "楡木宿" and items[0]["hint"] == "栃木県鹿沼市"
    assert items[1]["hint"] == "栃木県小山市"


def test_section_text_and_missing_heading():
    wt = "前文\n== 概要 ==\nあ\n== 宿場 ==\n# [[a宿]]（群馬県）\n=== 小見出し ===\n# [[b宿]]（群馬県）\n== 脚注 ==\nい"
    body = bk.section_text(wt, "宿場")
    assert "a宿" in body and "b宿" in body and "脚注" not in body
    with pytest.raises(ValueError):
        bk.section_text(wt, "宿駅")


def test_section_text_level3_heading_ends_at_same_or_upper_level():
    wt = "== 経路 ==\n=== 宿場 ===\n# [[a宿]]（岡山県）\n==== 細目 ====\nx\n=== 智頭往来 ===\ny\n== 脚注 =="
    body = bk.section_text(wt, "宿場")
    assert "a宿" in body and "細目" in body and "智頭往来" not in body and "脚注" not in body


# ---------------------------------------------------------------- 表・地名の並び

SAIGOKU_TABLE = """
{| class="wikitable"
|-
! 宿駅 !! 所在地（比定地） !! 特記事項
|-
! 京都[[東寺]]口（起点）<ref name="h">{{Cite web|和書|title=山陽道}}</ref>
| [[京都府]][[京都市]][[南区 (京都市)|南区]] ||
|-
! [[山崎宿|山崎]]
| 京都府[[乙訓郡]][[大山崎町]]<br>[[大阪府]][[三島郡 (大阪府)|三島郡]][[島本町]] ||
|-
! 郡山
| 大阪府[[茨木市]] || [[郡山宿本陣]]が現存
|-
! [[兵庫津]]
| 兵庫県[[神戸市]][[兵庫区]] || 本陣<ref>注</ref>
|-
! [[有年村|有年]]
| [[赤穂市]] ||
|-
! 下関（終点）
| 山口県[[下関市]] ||
|}
"""


def test_table_items_rows_endpoints_hints_and_titles():
    items = bk.parse_table_items(SAIGOKU_TABLE)
    assert [it["kind"] for it in items] == ["way", "shuku", "shuku", "shuku", "shuku", "way"]
    assert items[0]["label"] == "京都東寺口" and items[-1]["label"] == "下関"
    yamazaki, koriyama, hyogo, une = items[1:5]
    assert yamazaki == {"kind": "shuku", "title": "山崎宿", "label": "山崎宿", "hint": "京都府乙訓郡大山崎町", "yomi": None}
    assert koriyama["title"] is None and koriyama["label"] == "郡山宿" and koriyama["hint"] == "大阪府茨木市"
    assert hyogo["label"] == "兵庫宿" and hyogo["title"] is None  # 兵庫津は兵庫宿に直す
    assert une["title"] is None and une["hint"] == "兵庫県赤穂市"  # 村の記事は使わず、都道府県は前の行から


KARATSU_LIST = """
カッコ内は現在の市区町村。
*大里（内裏）
*[[小倉市|小倉]]
*若松
*[[芦屋]]:筑前国遠賀郡（福岡県遠賀郡[[芦屋町]]）
*[[今宿]]:筑前国[[志摩郡 (福岡県)|志摩郡]]（福岡県福岡市西区）
*'''[[唐津]]''' - 1586年[[九州平定]]時には島津の攻撃を逃れた。
* 伊万里
"""


def test_place_items_between_start_and_end():
    items = bk.parse_place_items(KARATSU_LIST, "小倉", "唐津")
    assert [(it["kind"], it["label"]) for it in items] == [
        ("way", "小倉"), ("shuku", "若松宿"), ("shuku", "芦屋宿"), ("shuku", "今宿"), ("way", "唐津")]
    assert all(it["title"] is None for it in items)
    assert items[1]["hint"] == "" and items[2]["hint"] == "福岡県遠賀郡芦屋町"
    assert items[-1]["hint"] == "福岡県"  # 終点は前の行の都道府県


def test_place_items_missing_endpoint_raises():
    with pytest.raises(ValueError):
        bk.parse_place_items(KARATSU_LIST, "小倉", "平戸")
    with pytest.raises(ValueError):
        bk.parse_place_items(KARATSU_LIST, "門司", "唐津")


def test_spots_named_matches_endpoint_in_same_prefecture():
    sp = bk.Spots()
    himeji = sp.add({"n": "姫路宿", "pf": 28, "p": [134.69, 34.83], "city": "姫路市"})
    sp.add({"n": "山家宿", "pf": 40, "p": [130.57, 33.5], "city": "筑紫野市"})
    assert sp.named("姫路", 28) is himeji
    assert sp.named("姫路", 33) is None
    assert sp.named("姫路", None) is himeji
    assert sp.named("鳥取", 31) is None


@pytest.mark.parametrize("label, hint, want", [
    ("楡木宿", "栃木県鹿沼市", "栃木県鹿沼市楡木"),
    ("黒崎宿", "福岡県北九州市八幡西区黒崎", "福岡県北九州市八幡西区黒崎"),
    ("上田宿", "長野県上田市", "長野県上田市"),
])
def test_address_query(label, hint, want):
    assert bk.address_query(label, hint) == want


def test_pick_near_prefers_place_near_previous_and_ahead():
    prev, nxt = [140.0, 37.0], [140.0, 37.3]
    cands = [
        ("秋田県北秋田市根田", [140.4, 40.2]),       # 遠い同名の地名
        ("根田川", [140.0, 37.03]),                  # 川は使わない
        ("根田郵便局", [140.0, 37.04]),              # 郵便局は住所がないときだけ
        ("福島県白河市根田", [140.01, 37.08]),
        ("福島県白河市根田（手前）", [140.0, 36.95]),  # 前の宿場より手前（遠回り）
    ]
    assert bk.pick_near(cands, prev, nxt) == [140.01, 37.08]
    assert bk.pick_near([("秋田県北秋田市根田", [140.4, 40.2])], prev, nxt) is None
    assert bk.pick_near(cands, None, None) is None
    assert bk.pick_near([("根田川", [140.0, 37.05])], prev, None) is None
    assert bk.pick_near([("字根田", [140.0, 37.05])], prev, None) == [140.0, 37.05]
    # 住所なら「川」で終わっても地名（福島県白河市小田川）。住所がなければ郵便局の場所
    assert bk.pick_near([("福島県白河市小田川", [140.0, 37.05])], prev, None) == [140.0, 37.05]
    assert bk.pick_near([("白河根田簡易郵便局", [140.0, 37.04]), ("根田川", [140.0, 37.02])], prev, None) == [140.0, 37.04]


def test_spots_find_same_name_only_when_near_or_same_city():
    sp = bk.Spots()
    a = sp.add({"n": "野尻宿", "pf": 20, "city": "木曽郡大桑村", "p": [137.66, 35.69], "w": "野尻宿", "r": []})
    b = sp.add({"n": "楡木宿", "pf": 9, "city": "鹿沼市", "p": [139.70, 36.53], "w": "楡木宿", "r": []})
    assert sp.find("野尻宿", "x") is a
    assert sp.find(None, "野尻宿", hint="長野県信濃町") is None  # 北国街道の野尻宿は別
    assert sp.find(None, "野尻宿", p=[138.21, 36.82]) is None
    assert sp.find(None, "楡木宿", hint="栃木県鹿沼市") is b  # 壬生通りと例幣使街道の楡木宿は同じ
    assert sp.find(None, "楡木宿", p=[139.71, 36.54]) is b


def test_pick_near_skips_the_previous_point():
    prev = [141.0589, 38.7962]  # 金成沢辺
    cands = [("金成沢辺", [141.05888, 38.7962]), ("宮城県栗原市金成", [141.07007, 38.8242])]
    assert bk.pick_near(cands, prev, None) == [141.07007, 38.8242]


def test_spread_same_points_moves_later_ones():
    spots = [{"n": "下鳥沢宿", "p": [139.0, 35.6]}, {"n": "上鳥沢宿", "p": [139.0, 35.6]}, {"n": "猿橋宿", "p": [139.05, 35.61]}]
    notes = []
    bk.spread_same_points(spots, notes)
    assert spots[0]["p"] == [139.0, 35.6] and "a" not in spots[0]
    assert spots[1]["p"] == [139.0015, 35.6] and spots[1]["a"] is True
    assert spots[2]["p"] == [139.05, 35.61] and len(notes) == 1


def test_assign_ids_adds_road_name_only_on_collision():
    spots = [{"pf": 20, "n": "野尻宿", "r": ["nakasendo"]}, {"pf": 20, "n": "野尻宿", "r": ["hokkoku"]},
             {"pf": 13, "n": "板橋宿", "r": ["nakasendo"]}, {"pf": 9, "n": "板橋宿", "r": ["reiheishi"]}]
    bk.assign_ids(spots, {"nakasendo": "中山道", "hokkoku": "北国街道", "reiheishi": "日光例幣使街道"})
    assert [s["id"] for s in spots] == ["20-野尻宿（中山道）", "20-野尻宿（北国街道）", "13-板橋宿", "09-板橋宿"]


# ---------------------------------------------------------------- 道筋

def _line(x0, x1, y, n):
    return [(x0 + (x1 - x0) * i / n, y) for i in range(n + 1)]


def test_graph_route_follows_line_and_bridges_small_gap():
    # 東西の道が 10 m ほど切れている（OSM のルートの抜け）
    a = _line(139.00, 139.05, 35.0, 50)
    b = _line(139.0501, 139.10, 35.0, 50)
    g = bk.Graph([a, b])
    path = bk.route_between(g, [139.0, 35.001], [139.1, 35.001])
    assert path and abs(path[0][0] - 139.0) < 1e-6 and abs(path[-1][0] - 139.1) < 1e-6


def test_graph_does_not_bridge_big_gap():
    a = _line(139.00, 139.05, 35.0, 50)
    b = _line(139.06, 139.10, 35.0, 40)  # 約 900 m 離れている
    g = bk.Graph([a, b])
    assert bk.route_between(g, [139.0, 35.0], [139.1, 35.0]) is None


def test_route_between_rejects_far_points_and_big_detours():
    g = bk.Graph([_line(139.0, 139.1, 35.0, 50)])
    assert bk.route_between(g, [139.0, 35.1], [139.1, 35.0]) is None  # 線から 11 km 離れている
    # U 字に大回りする道（直線 1 km、道は約 40 km）
    u = _line(139.0, 139.2, 35.0, 40) + [(139.2, 35.01)] + _line(139.2, 139.01, 35.01, 40)[1:]
    g2 = bk.Graph([u])
    assert bk.route_between(g2, [139.0, 35.0], [139.01, 35.01]) is None


def test_road_lines_marks_unreachable_section_as_estimate():
    g = bk.Graph([_line(139.0, 139.1, 35.0, 50)])
    lines, km, est = bk.road_lines(g, [[139.0, 35.0], [139.1, 35.0], [139.1, 35.3]])
    assert [l["e"] for l in lines] == [0, 1]
    assert 8 < km - est < 10.5 and 30 < est < 36


# ---------------------------------------------------------------- 生成したデータ

@pytest.fixture(scope="module")
def data():
    if not DATA.exists():
        pytest.skip("docs/kaido/data/kaido.json がまだありません")
    return json.loads(DATA.read_text(encoding="utf-8"))


def test_generated_ids_are_unique_and_members_exist(data):
    ids = [s["id"] for s in data["shuku"]]
    assert len(ids) == len(set(ids))
    known = set(ids)
    for r in data["roads"]:
        assert r["s"] and all(i in known for i in r["s"]), r["n"]
        assert len(r["s"]) == len(set(r["s"])), r["n"]


def test_generated_fields(data):
    roads = {r["id"] for r in data["roads"]}
    for s in data["shuku"]:
        assert 1 <= s["pf"] <= 47, s
        assert 122 < s["p"][0] < 146 and 24 < s["p"][1] < 46, s
        assert s["r"] and set(s["r"]) <= roads, s
        assert s["n"].endswith("宿"), s


def test_generated_well_known_counts(data):
    n = {r["id"]: len(r["s"]) for r in data["roads"]}
    assert n["tokaido"] == 53
    assert n["nakasendo"] == 69
    assert n["nikko"] == 21
    assert data["roads"][0]["from"] == "日本橋" and data["roads"][0]["to"] == "三条大橋"
    # 西日本の街道（Wikipedia の並びの数）
    assert n["saigoku"] == 53
    assert n["izumo"] == 20
    assert n["inaba"] == 11
    assert n["satsuma"] == 23
    assert n["karatsu"] == 13
    assert n["saya"] == 4
    ends = {r["id"]: (r["from"], r["to"]) for r in data["roads"]}
    assert ends["saigoku"] == ("京都東寺口", "下関")
    assert ends["saya"] == ("宮宿", "桑名宿")


def test_generated_shared_shuku_are_one_spot(data):
    by_name = {}
    for s in data["shuku"]:
        by_name.setdefault(s["n"], []).append(s)
    satte = by_name["幸手宿"]
    assert len(satte) == 1 and set(satte[0]["r"]) >= {"nikko", "oshu", "onari"}
    kusatsu = by_name["草津宿"]
    assert len(kusatsu) == 1 and set(kusatsu[0]["r"]) == {"tokaido", "nakasendo"}
    shikisai = by_name["飾西宿"]  # 出雲街道と因幡街道は姫路から4宿が同じ
    assert len(shikisai) == 1 and set(shikisai[0]["r"]) == {"izumo", "inaba"}
