"""scripts/build_sapa.py の名前の読み取り・まとめ処理と、生成したデータのテスト（通信はしない）。

実行: python -m pytest tests
"""

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import build_sapa as bs  # noqa: E402

DATA = Path(__file__).resolve().parent.parent / "docs" / "sapa" / "data" / "sapa.json"


# ---------------------------------------------------------------- 名前

@pytest.mark.parametrize("name, want", [
    ("蓮田SA (上り)", ("蓮田", "SA")),
    ("江戸崎PA (外回り)", ("江戸崎", "PA")),
    ("坂東PA(内回り)", ("坂東", "PA")),
    ("出流原PA (東行き)", ("出流原", "PA")),
    ("大井PA 西行き", ("大井", "PA")),
    ("海ほたるPA", ("海ほたる", "PA")),
    ("辰巳第二PA (上り)", ("辰巳第二", "PA")),
    ("足柄サービスエリア（下り線）", ("足柄", "SA")),
    ("談合坂ＳＡ（下り）", ("談合坂", "SA")),
    ("EXPASA海老名", ("海老名", "SA")),
    ("NEOPASA 駿河湾沼津（上り）", ("駿河湾沼津", "SA")),
    ("Pasar三芳", ("三芳", "PA")),
    ("伊賀SA (下り);道の駅いが", ("伊賀", "SA")),  # 道の駅を兼ねる SA・PA
    ("山東PA・道の駅但馬のまほろば", ("山東", "PA")),
    ("名和PA;道の駅大山 恵みの里", ("名和", "PA")),
])
def test_parse_name(name, want):
    assert bs.parse_name(name) == want


@pytest.mark.parametrize("name", ["道の駅 たばやま", "美野里ロードパーク", "コインパーキング", "ＰＡ", "SA", "", None,
                                  "道の駅 〇〇PA", "道の駅 すさき;道の駅 〇〇", "淡路ハイウェイオアシス"])
def test_parse_name_rejects_others(name):
    assert bs.parse_name(name) is None


# ---------------------------------------------------------------- 距離・まとめ

def test_segment_index_nearest():
    idx = bs.SegmentIndex([("東名", [(139.0, 35.0), (139.1, 35.0)])])
    d, name = idx.nearest((139.05, 35.001))
    assert name == "東名"
    assert 100 < d < 120  # 0.001 度 ≒ 110 m
    far, _ = idx.nearest((140.0, 36.0))
    assert far == float("inf")


def test_tiles_of():
    tiles = bs.tiles_of([("x", [(139.5, 35.5), (141.2, 35.9)])])
    assert tiles == [(34, 138), (34, 140)]


def _f(base, kind, x, y, wiki=None):
    tags = {"wikipedia": f"ja:{wiki}"} if wiki else {}
    return {"base": base, "kind": kind, "p": (x, y), "tags": tags, "osm": f"{base}{kind}"}


def test_group_merges_up_and_down():
    out = bs.group([
        _f("海老名", "SA", 139.380, 35.440),
        _f("海老名", "SA", 139.383, 35.446, wiki="海老名サービスエリア"),
        _f("足柄", "SA", 138.97, 35.33),
    ])
    names = sorted((g["n"], g["parts"]) for g in out)
    assert names == [("海老名SA", 2), ("足柄SA", 1)]
    ebina = next(g for g in out if g["n"] == "海老名SA")
    assert ebina["w"] == "海老名サービスエリア"


def test_group_keeps_same_name_far_apart_and_sa_pa_apart():
    out = bs.group([
        _f("中央", "PA", 139.0, 35.0),
        _f("中央", "PA", 135.0, 34.0),  # 遠くの同じ名前は別の施設
        _f("中央", "SA", 139.0, 35.0),  # SA と PA は別
    ])
    assert len(out) == 3


def test_collect_keeps_sa_pa_names_and_marks_far_ones():
    idx = bs.SegmentIndex([("東名", [(139.0, 35.0), (139.1, 35.0)])])
    els = [
        {"type": "way", "id": 1, "center": {"lon": 139.05, "lat": 35.002}, "tags": {"highway": "services", "name": "港北PA (上り)"}},
        {"type": "way", "id": 2, "center": {"lon": 139.05, "lat": 35.003}, "tags": {"highway": "services", "name": "道の駅 すぐそば"}},
        {"type": "node", "id": 3, "lon": 139.05, "lat": 35.002, "tags": {"highway": "rest_area"}},
        {"type": "node", "id": 4, "lon": 139.05, "lat": 35.5, "tags": {"highway": "rest_area", "name": "遠いPA"}},
        {"type": "way", "id": 5, "center": {"lon": 139.06, "lat": 35.001},
         "tags": {"highway": "services", "name": "Ebina", "name:ja": "大井松田PA"}},
    ]
    found, counts = bs.collect(els, idx)
    assert sorted(f["base"] for f in found) == ["大井松田", "港北", "遠い"]
    assert {f["base"]: f["far"] for f in found} == {"大井松田": False, "港北": False, "遠い": True}
    assert counts == {"名前のない施設（高速道路の近く）": 1}


def test_route_name_picks_nearest_and_joins_overlaps():
    roads = [
        {"type": "way", "center": {"lon": 139.88, "lat": 35.465}, "tags": {"name": "東京湾アクアライン;東京湾横断・木更津東金道路"}},
        {"type": "way", "center": {"lon": 139.95, "lat": 35.47}, "tags": {"name": "館山自動車道"}},
    ]
    assert bs.route_name((139.876, 35.464), roads) == "東京湾アクアライン／東京湾横断・木更津東金道路"
    assert bs.route_name((141.0, 38.0), roads) is None


def test_group_far_only_when_every_part_is_far():
    near = dict(_f("京田辺", "PA", 135.72, 34.83), far=False)
    away = dict(_f("京田辺", "PA", 135.721, 34.831), far=True)
    solo = dict(_f("海ほたる", "PA", 139.876, 35.464), far=True)
    out = {g["n"]: g["far"] for g in bs.group([near, away, solo])}
    assert out == {"京田辺PA": False, "海ほたるPA": True}


def _wd(q, label, x, y, w=None):
    return {"q": q, "label": label, "p": (x, y), "w": w}


def test_wikidata_extra_adds_only_missing_sa_pa():
    spots = [
        {"n": "船川原PA", "k": "PA", "p": (141.703, 39.028)},
        {"n": "朝来SA", "k": "SA", "p": (134.794, 35.212)},
    ]
    items = [
        _wd("Q1", "船河原パーキングエリア", 141.7035, 39.0283),        # 表記ゆれで近くに同じ PA がある
        _wd("Q2", "道の駅フレッシュあさご", 134.794, 35.212),          # SA・PA と読めない
        _wd("Q3", "天龍峡パーキングエリア", 137.81, 35.437, w="天龍峡パーキングエリア"),
        _wd("Q4", "朝来パーキングエリア", 134.7945, 35.2125),           # 近くでも SA と PA は別
        _wd("Q5", "天龍峡パーキングエリア (上り)", 137.811, 35.4372),    # 足したばかりのものとも比べる
    ]
    out = bs.wikidata_extra(spots, items)
    assert [(s["n"], s["k"], s["wd"]) for s in out] == [("天龍峡PA", "PA", "Q3"), ("朝来PA", "PA", "Q4")]
    assert out[0]["w"] == "天龍峡パーキングエリア" and out[0]["far"] is False


# ---------------------------------------------------------------- 生成したデータ

@pytest.fixture(scope="module")
def data():
    if not DATA.exists():
        pytest.skip("sapa.json がまだない")
    return json.loads(DATA.read_text(encoding="utf-8"))


def test_generated_ids_are_unique(data):
    ids = [s["id"] for s in data["spots"]]
    assert len(ids) == len(set(ids))
    assert len(ids) > 500


def test_generated_fields(data):
    for s in data["spots"]:
        assert s["k"] in ("SA", "PA")
        assert s["n"].endswith(s["k"])
        assert 1 <= s["pf"] <= 47
        assert s["id"].startswith(f"{s['pf']:02d}-{s['n']}")
        assert 122 < s["p"][0] < 154 and 24 < s["p"][1] < 46


def test_generated_regions_cover_all_prefectures(data):
    pfs = sorted(pf for r in data["regions"] for pf in r["pf"])
    assert pfs == list(range(1, 48))
