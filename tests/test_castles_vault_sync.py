"""scripts/castles_vault_sync.py のテスト（git も通信も使わない）。

実行: python -m pytest tests
"""

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import castles_vault_sync as cvs  # noqa: E402

NAMES = cvs.load_names()

TOP = """\
---
tags:
  - 城
---
## 日本百名城

| 番号 | 城名 | 所在地 | 観光日 |
| --- | --- | --- | --- |
| 12 | [[012_会津若松城\\|会津若松城]] | 福島県会津若松市 |  |
| 29 | [[029_松本城\\|松本城]] | 長野県松本市 | 2023/8/18 |
| 44 | [[044_名古屋城\\|名古屋城]] | 愛知県名古屋市 | 2026/4/12など |


## 続日本百名城

| 番号 | 城名 | 所在地 |
| --- | --- | --- |
| 101 | [[101_志苔城\\|志苔城]] | 北海道函館市 |
"""


def note_text(value: str, nl: str = "\n") -> str:
    """実際の百名城ノートと同じ形のノート。"""
    lines = ["---", "aliases:", "tags:", "  - 城", 'created: "2026-05-05"', "所在地: どこか",
             f"観光日: {value}", "---", "## 概要", "", "本文"]
    return nl.join(lines) + nl


def make_note(no, value="", dates=None, has_field=True):
    return cvs.Note(no, Path(f"{no:03d}_x.md"), has_field, value,
                    cvs.parse_dates(value) if dates is None else dates)


# ---------------------------------------------------------------- 日付

@pytest.mark.parametrize("text, expected", [
    ("2026/4/12など", ["2026-04-12"]),
    ("2023/8/18、2026/1/3", ["2023-08-18", "2026-01-03"]),
    ("2026年4月12日", ["2026-04-12"]),
    ("2026-04-12", ["2026-04-12"]),
    ("2026.4.2", ["2026-04-02"]),
    ("2026/4/12, 2026/4/12", ["2026-04-12"]),
    ("2026/2/30", []),
    ("行った", []),
    ("2010年頃", []),
    ("", []),
    (None, []),
])
def test_parse_dates(text, expected):
    assert cvs.parse_dates(text) == expected


def test_format_note_date_does_not_pad_zeros():
    assert cvs.format_note_date("2026-04-02") == "2026/4/2"
    assert cvs.format_note_date("2026-12-20") == "2026/12/20"


# ---------------------------------------------------------------- フロントマター

@pytest.mark.parametrize("raw, expected", [
    ("観光日: 2023/8/18", "2023/8/18"),
    ("観光日: ", ""),
    ("観光日:", ""),
    ('観光日: "2023/8/18"', "2023/8/18"),
    ("観光日: '2023/8/18'", "2023/8/18"),
])
def test_get_field_values(raw, expected):
    lines = ["---\n", "所在地: x\n", raw + "\n", "---\n"]
    assert cvs.get_field(lines) == (2, expected)


def test_get_field_reads_list_form():
    lines = ["---\n", "観光日:\n", "  - 2023/8/18\n", "  - 2026/1/3\n", "tags:\n", "---\n"]
    assert cvs.get_field(lines) == (1, "2023/8/18、2026/1/3")


def test_get_field_with_crlf():
    lines = note_text("2023/8/18", "\r\n").splitlines(keepends=True)
    assert cvs.get_field(lines) == (6, "2023/8/18")


def test_get_field_ignores_body_and_missing_frontmatter():
    assert cvs.get_field(["本文\n", "観光日: 2023/8/18\n"]) == (None, "")
    assert cvs.get_field(["---\n", "所在地: x\n", "---\n", "観光日: 2023/8/18\n"]) == (None, "")
    assert cvs.get_field([]) == (None, "")


def test_set_field_keeps_line_ending():
    lines = note_text("", "\r\n").splitlines(keepends=True)
    cvs.set_field(lines, 6, "2026/4/2")
    assert lines[6] == "観光日: 2026/4/2\r\n"


def test_read_write_keeps_bom_and_line_endings(tmp_path):
    p = tmp_path / "a.md"
    raw = cvs.BOM + note_text("", "\r\n").encode("utf-8")
    p.write_bytes(raw)
    text, bom = cvs.read_text(p)
    assert bom and text.startswith("---\r\n")
    cvs.write_text(p, text, bom)
    assert p.read_bytes() == raw


# ---------------------------------------------------------------- 一覧のノートの表

def test_top_cells_only_tables_with_the_column():
    cells = cvs.top_cells(TOP.splitlines(keepends=True))
    assert set(cells) == {12, 29, 44}  # 続日本100名城の表には観光日の欄がない
    assert cells[12].value == ""
    assert cells[44].value == "2026/4/12など"
    assert cells[29].col == 4


def test_set_top_cell_keeps_link_and_other_cells():
    lines = TOP.splitlines(keepends=True)
    cell = cvs.top_cells(lines)[12]
    assert cvs.set_top_cell(lines[cell.line], cell.col, "2026/12/1") == \
        "| 12 | [[012_会津若松城\\|会津若松城]] | 福島県会津若松市 | 2026/12/1 |\n"


def test_set_top_cell_keeps_crlf():
    line = "| 12 | [[012_会津若松城\\|会津若松城]] | 福島県会津若松市 |  |\r\n"
    assert cvs.set_top_cell(line, 4, "2026/12/1").endswith("| 2026/12/1 |\r\n")


# ---------------------------------------------------------------- 突き合わせ

def visit(d="", t=1, **kw):
    return {"n": "x", "d": d, "memo": "", "t": t, **kw}


def test_plan_note_date_marks_app_visited_with_earliest_date():
    plan = cvs.make_plan({29: make_note(29, "2026/1/3、2023/8/18")}, {}, {}, NAMES)
    assert plan.app_add == [(29, "2023-08-18")]
    assert not plan.vault_changes and not plan.notices


def test_plan_fills_empty_app_date():
    plan = cvs.make_plan({29: make_note(29, "2023/8/18")}, {"29": visit("")}, {}, NAMES)
    assert plan.app_date == [(29, "2023-08-18")] and not plan.app_add


def test_plan_same_date_does_nothing():
    plan = cvs.make_plan({44: make_note(44, "2026/4/12など")}, {"44": visit("2026-04-12")}, {}, NAMES)
    assert not plan.app_changes and not plan.vault_changes and not plan.notices


def test_plan_conflicting_dates_only_notice():
    plan = cvs.make_plan({29: make_note(29, "2023/8/18")}, {"29": visit("2026-12-01")}, {}, NAMES)
    assert not plan.app_changes and not plan.vault_changes
    assert "2026/12/1" in plan.notices[0] and "松本城" in plan.notices[0]


def test_plan_tombstone_is_not_overwritten():
    plan = cvs.make_plan({29: make_note(29, "2023/8/18")}, {"29": {"n": "松本城", "del": True, "t": 5}}, {}, NAMES)
    assert not plan.app_changes and "行っていない" in plan.notices[0]


def test_plan_writes_app_date_to_empty_note_and_top():
    top = cvs.top_cells(TOP.splitlines(keepends=True))
    plan = cvs.make_plan({12: make_note(12)}, {"12": visit("2026-12-01")}, top, NAMES)
    assert plan.note_write == [(12, "2026/12/1")]
    assert plan.top_write == [(12, "2026/12/1")]
    assert not plan.app_changes


def test_plan_fills_empty_top_from_note():
    top = cvs.top_cells(TOP.splitlines(keepends=True))
    plan = cvs.make_plan({12: make_note(12, "2025/5/5")}, {"12": visit("2025-05-05")}, top, NAMES)
    assert plan.top_write == [(12, "2025/5/5")] and not plan.note_write


def test_plan_top_mismatch_only_notice():
    top = cvs.top_cells(TOP.splitlines(keepends=True))
    plan = cvs.make_plan({29: make_note(29, "2023/8/19")}, {"29": visit("2023-08-19")}, top, NAMES)
    assert not plan.top_write and "一覧のノート" in plan.notices[0]


def test_plan_app_visit_without_date_is_not_written():
    plan = cvs.make_plan({12: make_note(12)}, {"12": visit("")}, {}, NAMES)
    assert not plan.vault_changes and "日が空" in plan.notices[0]


def test_plan_invalid_app_date_is_not_written():
    plan = cvs.make_plan({12: make_note(12)}, {"12": visit("2026/12/1")}, {}, NAMES)
    assert not plan.vault_changes and "読めない" in plan.notices[0]


def test_plan_note_text_without_date_only_notice():
    plan = cvs.make_plan({12: make_note(12, "行った")}, {}, {}, NAMES)
    assert not plan.app_changes and "読み取れない" in plan.notices[0]


def test_plan_nothing_for_empty_note_and_no_record():
    plan = cvs.make_plan({12: make_note(12)}, {"12": {"n": "x", "del": True, "t": 1}}, {}, NAMES)
    assert not plan.app_changes and not plan.vault_changes and not plan.notices


def test_plan_note_without_field():
    plan = cvs.make_plan({12: make_note(12, has_field=False)}, {"12": visit("2026-12-01")}, {}, NAMES)
    assert not plan.vault_changes and "項目がない" in plan.notices[0]


# ---------------------------------------------------------------- アプリの記録

def test_apply_to_records_keeps_photos_and_memo():
    data = {"version": 1, "visits": {"29": visit("", memo="天守", photos=["photos/castles/29/a.jpg"])}, "kind": "castles"}
    plan = cvs.Plan(app_add=[(44, "2026-04-12")], app_date=[(29, "2023-08-18")])
    cvs.apply_to_records(data, plan, NAMES, 99)
    assert data["visits"]["44"] == {"n": "名古屋城", "d": "2026-04-12", "memo": "", "t": 99}
    v = data["visits"]["29"]
    assert v["d"] == "2023-08-18" and v["memo"] == "天守" and v["photos"] and v["t"] == 99


def test_dump_records_matches_app_order():
    data = {"kind": "castles", "visits": {"10": visit(), "2": visit()}, "version": 1}
    out = cvs.dump_records(data)
    assert list(json.loads(out)) == ["version", "visits", "kind"]
    assert list(json.loads(out)["visits"]) == ["2", "10"]
    assert out.startswith('{\n "version": 1,\n "visits": {\n  "2": {')
    assert not out.endswith("\n")


def test_load_records_missing_file_and_wrong_kind(tmp_path):
    assert cvs.load_records(tmp_path / "castles.json") == {"version": 1, "visits": {}, "kind": "castles"}
    rail = tmp_path / "records.json"
    rail.write_text(json.dumps({"version": 1, "rides": {}, "visits": {}}), encoding="utf-8")
    with pytest.raises(SystemExit):
        cvs.load_records(rail)


# ---------------------------------------------------------------- 通しの動き

@pytest.fixture
def vault(tmp_path):
    v = tmp_path / "vault"
    v.mkdir()
    for no in range(1, cvs.CASTLE_COUNT + 1):
        (v / f"{no:03d}_城{no}.md").write_bytes(cvs.BOM + note_text("").encode("utf-8"))
    (v / "029_城29.md").write_bytes(cvs.BOM + note_text("2023/8/18").encode("utf-8"))
    (v / "000_日本百名城・続日本百名城_Top.md").write_text(TOP, encoding="utf-8", newline="")
    return v


def test_load_notes_reports_duplicates_and_missing(vault):
    (vault / "012_城12 2.md").write_text(note_text("2026/1/1"), encoding="utf-8")
    (vault / "150_城150.md").unlink()
    notes, problems = cvs.load_notes(vault)
    assert 12 not in notes and 150 not in notes and len(notes) == 198
    assert any("012" in p and "複数" in p for p in problems)
    assert any("150" in p for p in problems)


def test_main_apply_both_ways_and_is_idempotent(vault, tmp_path, capsys):
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    rec = {"version": 1, "visits": {"12": {"n": "会津若松城", "d": "2026-12-01", "memo": "", "t": 1}}, "kind": "castles"}
    (data_dir / "castles.json").write_text(json.dumps(rec), encoding="utf-8")
    args = ["--vault", str(vault), "--data", str(data_dir), "--no-git"]

    # 表示だけでは何も変えない
    before = (vault / "012_城12.md").read_bytes()
    assert cvs.main(args) == 0
    assert "--apply" in capsys.readouterr().out
    assert (vault / "012_城12.md").read_bytes() == before

    assert cvs.main(args + ["--apply"]) == 0
    out = json.loads((data_dir / "castles.json").read_text(encoding="utf-8"))
    assert out["visits"]["29"]["d"] == "2023-08-18" and out["visits"]["29"]["n"] == "松本城"
    assert out["visits"]["12"]["t"] == 1  # アプリから来た記録は変えない

    note = (vault / "012_城12.md").read_bytes()
    assert note.startswith(cvs.BOM) and "観光日: 2026/12/1\n".encode() in note
    top = (vault / "000_日本百名城・続日本百名城_Top.md").read_text(encoding="utf-8")
    assert "| 福島県会津若松市 | 2026/12/1 |" in top
    assert top.replace("| 福島県会津若松市 | 2026/12/1 |", "| 福島県会津若松市 |  |") == TOP

    capsys.readouterr()
    assert cvs.main(args + ["--apply"]) == 0
    assert "書き換えることはありません" in capsys.readouterr().out


def test_main_requires_vault(capsys, monkeypatch):
    monkeypatch.delenv(cvs.VAULT_ENV, raising=False)
    assert cvs.main(["--no-git"]) == 2
