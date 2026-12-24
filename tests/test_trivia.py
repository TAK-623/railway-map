"""各マップの豆知識（docs/<マップ>/data/trivia.json）のテスト（通信はしない）。

形がそろっているか、出典があるか、「地図で見る」の行き先と💡を出す相手がデータに実在するかを確かめる。

実行: python -m pytest tests
"""

import json
from pathlib import Path

import pytest

DOCS = Path(__file__).resolve().parent.parent / "docs"


def load(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def kokudo_keys():
    d = load(DOCS / "kokudo" / "data" / "routes.json")
    return {"r": {r["n"] for r in d["routes"]}}


def spot_keys(rel: str, ids_of):
    def f():
        return {"s": set(ids_of(load(DOCS / rel)))}
    return f


def kaido_keys():
    d = load(DOCS / "kaido" / "data" / "kaido.json")
    return {"s": {s["id"] for s in d["shuku"]}, "r": {r["id"] for r in d["roads"]}}


def railway_keys():
    lines = load(DOCS / "data" / "lines.json")["lines"]
    return {"r": {f"{l['op']}|{l['name']}" for l in lines}, "s": set(load(DOCS / "data" / "stations.json"))}


# マップごとに、trivia.json の場所と、行き先の鍵（r・s）に使える値
MAPS = {
    "railway": (DOCS / "data" / "trivia.json", railway_keys),
    "kokudo": (DOCS / "kokudo" / "data" / "trivia.json", kokudo_keys),
    "kaido": (DOCS / "kaido" / "data" / "trivia.json", kaido_keys),
    "castles": (DOCS / "castles" / "data" / "trivia.json",
                spot_keys("castles/data/castles.json", lambda d: [str(c["no"]) for c in d["castles"]])),
    "michinoeki": (DOCS / "michinoeki" / "data" / "trivia.json",
                   spot_keys("michinoeki/data/stations.json", lambda d: [s["id"] for s in d["stations"]])),
    "sapa": (DOCS / "sapa" / "data" / "trivia.json",
             spot_keys("sapa/data/sapa.json", lambda d: [s["id"] for s in d["spots"]])),
}


def existing():
    return [k for k, (p, _) in MAPS.items() if p.exists()]


@pytest.mark.parametrize("name", existing())
def test_trivia_shape_and_sources(name):
    path, _ = MAPS[name]
    d = load(path)
    assert d["checked"] and d["items"], name
    titles = [it["t"] for it in d["items"]]
    assert len(titles) == len(set(titles)), "見出しが重複しています"
    for it in d["items"]:
        assert set(it) <= {"t", "x", "go", "on", "src"}, it["t"]
        assert it["t"].strip() and it["x"].strip(), it
        assert len(it["x"]) <= 220, f"本文が長すぎます：{it['t']}"
        assert it["src"], f"出典がありません：{it['t']}"
        for label, url in it["src"]:
            assert label and url.startswith("https://"), it["t"]


@pytest.mark.parametrize("name", existing())
def test_trivia_targets_exist(name):
    path, keys_of = MAPS[name]
    keys = keys_of()
    for it in load(path)["items"]:
        go = it.get("go") or {}
        for k in ("r", "s"):
            for v in [] if go.get(k) is None else (go[k] if isinstance(go[k], list) else [go[k]]):
                assert v in keys.get(k, set()), f"{it['t']}：行き先 {k}={v} がデータにありません"
        if "p" in go:
            lng, lat = go["p"]
            assert 122 < lng < 154 and 20 < lat < 46, it["t"]
            assert 4 <= go.get("z", 14) <= 18, it["t"]
        all_keys = {str(v) for vs in keys.values() for v in vs}
        for k in it.get("on", []):
            assert str(k) in all_keys, f"{it['t']}：💡を出す相手 {k} がデータにありません"
        assert go or it.get("on") is None, it["t"]
