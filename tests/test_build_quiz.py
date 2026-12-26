"""日本地図あてゲームの問題データのテスト。"""

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import build_quiz as bq  # noqa: E402

PLACES = json.loads(bq.OUT_PATH.read_text(encoding="utf-8"))
GENRES = ["mountains", "sights", "islands", "stations"]


def test_parse_list_splits_display_name_and_title():
    assert bq.parse_list({2: "恐山、山寺=立石寺"}) == [
        {"n": "恐山", "w": "恐山", "pf": 2}, {"n": "山寺", "w": "立石寺", "pf": 2}]


def test_parse_mountains_reads_name_yomi_and_border_prefs():
    text = ("{|\n!番号\n!山名\n|-\n| 1 || '''[[利尻山|利尻岳]]''' || {{smaller|りしりだけ}} || 1721 || 利尻島 || [[北海道]] || x\n"
            "|-\n|15 || '''[[鳥海山]]''' || {{smaller|ちょうかいさん}} || 2236 || 出羽山地 || 秋田県<br />[[山形県]] || y\n|}")
    assert bq.parse_mountains(text) == [
        {"n": "利尻岳", "w": "利尻山", "y": "りしりだけ", "pf": 1},
        {"n": "鳥海山", "w": "鳥海山", "y": "ちょうかいさん", "pf": 5, "pt": "秋田県・山形県"}]


def test_parse_mountains_empty_text_gives_no_rows():
    assert bq.parse_mountains("") == []


def test_there_are_100_mountains():
    assert len(PLACES["mountains"]) == 100


@pytest.mark.parametrize("genre", GENRES)
def test_places_have_name_pref_and_position_in_japan(genre):
    assert len(PLACES[genre]) >= 5
    for x in PLACES[genre]:
        assert x["n"] and x["id"] and 1 <= x["pf"] <= 47, x
        assert 122 < x["p"][0] < 154 and 24 < x["p"][1] < 46, x


@pytest.mark.parametrize("genre", GENRES)
def test_ids_are_unique(genre):
    ids = [x["id"] for x in PLACES[genre]]
    assert len(ids) == len(set(ids))


def test_hints_do_not_give_away_the_prefecture():
    for hint in bq.HINTS.values():
        assert not any(name and name.rstrip("都府県") in hint for name in bq.PREFS), hint


def test_every_hint_and_override_is_used():
    names = {x["n"] for g in GENRES for x in PLACES[g]}
    assert set(bq.HINTS) | set(bq.YOMI_OVERRIDES) | set(bq.COORD_OVERRIDES) <= names


def test_every_prefecture_has_a_main_station_and_a_sight():
    for genre in ("stations", "sights"):
        assert {x["pf"] for x in PLACES[genre]} == set(range(1, 48))
