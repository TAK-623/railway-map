"""scripts/build_kokudo.py の線の加工・国道の対応づけと、生成したデータのテスト（通信はしない）。

実行: python -m pytest tests
"""

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import build_kokudo as bk  # noqa: E402

DATA = Path(__file__).resolve().parent.parent / "docs" / "kokudo" / "data" / "routes.json"


# ---------------------------------------------------------------- 国道の番号

def test_official_numbers():
    assert len(bk.OFFICIAL) == 459
    assert 59 not in bk.OFFICIAL and 109 not in bk.OFFICIAL and 216 not in bk.OFFICIAL
    assert bk.OFFICIAL[0] == 1 and bk.OFFICIAL[-1] == 507


@pytest.mark.parametrize("ref, nums", [
    ("1", [1]),
    ("1;8", [1, 8]),
    ("E14;127", [127]),  # 高速道路の番号（E14）は捨てる
    ("E9", []),
    ("59", []),  # 欠番
    ("", []),
])
def test_route_numbers(ref, nums):
    assert bk.route_numbers({"ref": ref}) == nums


@pytest.mark.parametrize("tags, ok", [
    ({"name": "国道1号"}, True),
    ({"name": "小田原箱根道路"}, True),
    ({"name": "旧国道170号 (旧道 四條畷市〜熊取町)"}, False),
    ({"name": "国道1号旧道"}, False),
    ({"name": "国道1号", "disused:route": "road"}, False),
])
def test_usable(tags, ok):
    assert bk.usable(tags) is ok


def test_way_routes_unions_overlaps_and_skips_old_roads():
    rels = [
        {"tags": {"name": "国道1号", "ref": "1"}, "members": [{"type": "way", "ref": 10}, {"type": "way", "ref": 11}]},
        {"tags": {"name": "国道1号・8号重複", "ref": "1;8"}, "members": [{"type": "way", "ref": 11}]},
        {"tags": {"name": "旧道", "ref": "1"}, "members": [{"type": "way", "ref": 12}]},
        {"tags": {"name": "国道8号", "ref": "8"}, "members": [{"type": "node", "ref": 13}]},
    ]
    got = bk.way_routes(rels)
    assert got == {10: {1}, 11: {1, 8}}


def test_main_relation_prefers_largest():
    rels = [
        {"tags": {"name": "国道40号"}, "members": [1, 2]},
        {"tags": {"name": "国道40号"}, "members": [1, 2, 3]},
        {"tags": {"name": "国道40号バイパス"}, "members": [1, 2, 3, 4]},
    ]
    assert len(bk.main_relation(rels, 40)["members"]) == 3
    assert bk.main_relation(rels, 1) is None


# ---------------------------------------------------------------- 線の加工

def test_merge_lines_joins_in_any_direction():
    a = [(0, 0), (1, 0)]
    b = [(2, 0), (1, 0)]  # 逆向き
    c = [(-1, 0), (0, 0)]
    d = [(5, 5), (6, 6)]  # 離れている
    out = sorted(bk.merge_lines([a, b, c, d]), key=len)
    assert out[0] == [(5, 5), (6, 6)]
    assert out[1] in ([(-1, 0), (0, 0), (1, 0), (2, 0)], [(2, 0), (1, 0), (0, 0), (-1, 0)])


def test_merge_lines_ignores_too_short():
    assert bk.merge_lines([[(0, 0)], []]) == []


def test_simplify_drops_points_on_a_straight_line():
    pts = [(139.0 + i * 0.001, 35.0) for i in range(11)]
    assert bk.simplify(pts) == [pts[0], pts[-1]]


def test_simplify_keeps_corner():
    pts = [(139.0, 35.0), (139.01, 35.0), (139.01, 35.01)]
    assert bk.simplify(pts) == pts


def test_encode_round_trip():
    pts = [(139.12345, 35.5), (139.12355, 35.49999), (139.0, 35.6)]
    enc = bk.encode(pts)
    x = y = 0
    back = []
    for i in range(0, len(enc), 2):
        x += enc[i]
        y += enc[i + 1]
        back.append((x / bk.COORD_SCALE, y / bk.COORD_SCALE))
    assert back == pytest.approx(pts, abs=1e-5)
    assert enc[2:4] == [10, -1]


def test_sample_points_includes_ends():
    pts = [(139.0 + i * 0.01, 35.0) for i in range(5)]  # 約3.6 km
    got = list(bk.sample_points(pts, step_m=1000))
    assert got[0] == pts[0] and got[-1] == pts[-1]
    assert len(got) >= 4


# ---------------------------------------------------------------- 生成したデータ

@pytest.fixture(scope="module")
def data():
    if not DATA.exists():
        pytest.skip("routes.json がまだない")
    return json.loads(DATA.read_text(encoding="utf-8"))


def test_generated_routes(data):
    ns = [r["n"] for r in data["routes"]]
    assert ns == sorted(set(ns))
    assert len(ns) + len(data["missing"]) == 459
    assert len(ns) >= 450
    for r in data["routes"]:
        assert r["pf"], f"国道{r['n']}号の都道府県がない"
        assert all(1 <= c <= 47 for c in r["pf"])


def test_generated_lines_refer_to_known_routes(data):
    known = {r["n"] for r in data["routes"]}
    for l in data["lines"]:
        assert l["r"] and set(l["r"]) <= known
        assert len(l["c"]) >= 4 and len(l["c"]) % 2 == 0


def test_route1_runs_tokyo_to_osaka(data):
    r1 = next(r for r in data["routes"] if r["n"] == 1)
    assert {13, 14, 22, 23, 24, 25, 26, 27} <= set(r1["pf"])
