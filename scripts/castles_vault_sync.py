"""百名城マップの記録と、Obsidian の百名城ノートの「観光日」をつなぐ。

- ノート → アプリ：ノートの観光日に日付があり、アプリでまだ記録していない城を「行った」にする。
  アプリで行ったのに行った日が空なら、ノートの日付を入れる。日付が複数あるときは一番古い日を使う。
- アプリ → ノート：アプリに行った日があり、ノートの観光日が空なら、その日を書く。
  一覧のノート（000_…Top.md）に観光日の欄があって空なら、そこにも書く。
- 両方に値があって食い違うときや、アプリで「行っていない」に戻したときは、どちらも書き換えずに知らせるだけにする。

アプリの記録は、データのリポジトリ（railway-map-data）を手元に複製したフォルダの castles.json を
読み書きする。--apply のときだけ書き換えてコミット・push し、アプリは次の同期でそれを取り込む。

使い方:
    python scripts/castles_vault_sync.py --vault <百名城ノートのフォルダ>           # 変わる内容を表示するだけ
    python scripts/castles_vault_sync.py --vault <百名城ノートのフォルダ> --apply   # 書き換えて push する

--vault を省くと、環境変数 CASTLE_NOTES_DIR のフォルダを使う。標準ライブラリだけで動く。
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import stat
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CASTLES_DATA = ROOT / "docs" / "castles" / "data" / "castles.json"
DEFAULT_DATA_DIR = ROOT.parent / "railway-map-data"
DEFAULT_FILE = "castles.json"
VAULT_ENV = "CASTLE_NOTES_DIR"

KIND = "castles"
FIELD = "観光日"
COMMIT_MESSAGE = "百名城の記録をObsidianの観光日から更新"
CASTLE_COUNT = 200
BOM = b"\xef\xbb\xbf"

NOTE_RE = re.compile(r"^(\d{3})_.+\.md$")
TOP_GLOB = "000_*Top.md"
DATE_RE = re.compile(r"(\d{4})\s*[/\-.年]\s*(\d{1,2})\s*[/\-.月]\s*(\d{1,2})")
CELL_SPLIT_RE = re.compile(r"(?<!\\)\|")

# 中身が手元になく、開くとクラウドから取り寄せるファイルの属性（Windows）。
# iCloud のこの状態のファイルを開くと読み込み待ちで止まることがあるので、開かずに飛ばす。
CLOUD_ONLY = (getattr(stat, "FILE_ATTRIBUTE_RECALL_ON_DATA_ACCESS", 0x400000)
              | getattr(stat, "FILE_ATTRIBUTE_RECALL_ON_OPEN", 0x40000)
              | getattr(stat, "FILE_ATTRIBUTE_OFFLINE", 0x1000))


# ---------------------------------------------------------------- 日付

def parse_dates(text: str) -> list[str]:
    """観光日の文字列から日付を読み取る。

    Args:
        text: 観光日の値（例: "2026/4/12など"、"2023/8/18、2026/1/3"、"2026年4月12日"）。

    Returns:
        書かれている順の "YYYY-MM-DD" のリスト（重複と、存在しない日付は除く）。
    """
    out: list[str] = []
    for y, m, d in DATE_RE.findall(text or ""):
        try:
            iso = dt.date(int(y), int(m), int(d)).isoformat()
        except ValueError:
            continue
        if iso not in out:
            out.append(iso)
    return out


def format_note_date(iso: str) -> str:
    """"YYYY-MM-DD" をノートの書き方（"2026/4/2"、0 を詰めない）にする。"""
    d = dt.date.fromisoformat(iso)
    return f"{d.year}/{d.month}/{d.day}"


# ---------------------------------------------------------------- ファイル

def is_cloud_only(path: Path) -> bool:
    """中身が手元になくクラウドにだけあるファイルか（属性を見るだけで、開かない）。"""
    return bool(getattr(os.stat(path), "st_file_attributes", 0) & CLOUD_ONLY)


def read_text(path: Path) -> tuple[str, bool]:
    """改行コードを変えずに読む。

    Returns:
        (本文, 先頭に BOM があったか)
    """
    data = path.read_bytes()
    bom = data.startswith(BOM)
    return data[len(BOM) if bom else 0:].decode("utf-8"), bom


def write_text(path: Path, text: str, bom: bool) -> None:
    """改行コードと BOM の有無を元のまま書く。"""
    path.write_bytes((BOM if bom else b"") + text.encode("utf-8"))


def _body(line: str) -> tuple[str, str]:
    """行を (改行を除いた中身, 改行) に分ける。"""
    body = line.rstrip("\r\n")
    return body, line[len(body):]


# ---------------------------------------------------------------- ノートのフロントマター

def frontmatter_end(lines: list[str]) -> int | None:
    """フロントマターの終わりの "---" の行番号。フロントマターがなければ None。"""
    if not lines or _body(lines[0])[0] != "---":
        return None
    for i in range(1, len(lines)):
        if _body(lines[i])[0] == "---":
            return i
    return None


def get_field(lines: list[str], name: str = FIELD) -> tuple[int | None, str]:
    """フロントマターの項目を読む。

    "観光日: 2023/8/18" の形のほか、値を引用符で囲んだ形と、次の行からのリスト（"  - 2023/8/18"）も読む。

    Returns:
        (項目の行番号, 値)。項目がなければ (None, "")。リストは "、" でつなぐ。
    """
    end = frontmatter_end(lines)
    if end is None:
        return None, ""
    pat = re.compile(rf"^{re.escape(name)}:(.*)$")
    for i in range(1, end):
        m = pat.match(_body(lines[i])[0])
        if not m:
            continue
        value = m.group(1).strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1].strip()
        if not value:
            items = []
            for j in range(i + 1, end):
                item = re.match(r"^\s+-\s*(.*)$", _body(lines[j])[0])
                if not item:
                    break
                if item.group(1).strip():
                    items.append(item.group(1).strip().strip("\"'"))
            value = "、".join(items)
        return i, value
    return None, ""


def set_field(lines: list[str], index: int, value: str, name: str = FIELD) -> None:
    """フロントマターの項目の行を "名前: 値" に置き換える（改行コードは元のまま）。"""
    lines[index] = f"{name}: {value}{_body(lines[index])[1]}"


# ---------------------------------------------------------------- 一覧のノートの表

@dataclass
class TopCell:
    """一覧のノートの表で、ある城の観光日の欄の位置と値。"""

    line: int
    col: int
    value: str


def split_cells(body: str) -> list[str]:
    """表の行を "|" で分ける（リンクの中の "\\|" では分けない）。両端の空の要素も含む。"""
    return CELL_SPLIT_RE.split(body)


def top_cells(lines: list[str], name: str = FIELD) -> dict[int, TopCell]:
    """一覧のノートから、観光日の欄がある表の行を番号ごとに集める。

    観光日の欄がない表（続日本100名城の表など）の行は含めない。
    """
    out: dict[int, TopCell] = {}
    col = None
    for i, line in enumerate(lines):
        body = _body(line)[0].strip()
        if not body.startswith("|"):
            col = None  # 表が終わった
            continue
        cells = split_cells(body)
        texts = [c.strip() for c in cells]
        if name in texts:
            col = texts.index(name)  # 見出しの行
            continue
        if col is None or len(cells) < 3 or col >= len(cells) - 1:
            continue
        if re.fullmatch(r"\d+", texts[1]):
            out[int(texts[1])] = TopCell(i, col, texts[col])
    return out


def set_top_cell(line: str, col: int, value: str) -> str:
    """表の行の col 番目の欄を値に置き換える（ほかの欄の空白は変えない）。"""
    body, nl = _body(line)
    cells = split_cells(body)
    cells[col] = f" {value} "
    return "|".join(cells) + nl


# ---------------------------------------------------------------- ボールトの読み込み

@dataclass
class Note:
    """百名城ノート1件の観光日。"""

    no: int
    path: Path
    has_field: bool
    value: str
    dates: list[str]


def load_notes(vault: Path) -> tuple[dict[int, Note], list[str]]:
    """百名城ノート（"NNN_城名.md"）の観光日を読む。

    Returns:
        (番号ごとのノート, 読めなかったなどの知らせ)
    """
    notes: dict[int, Note] = {}
    dup: set[int] = set()
    problems: list[str] = []
    for p in sorted(vault.iterdir()):
        m = NOTE_RE.match(p.name)
        if not m or not p.is_file():
            continue
        no = int(m.group(1))
        if not 1 <= no <= CASTLE_COUNT:
            continue
        if is_cloud_only(p):
            problems.append(f"{p.name}: 中身がクラウドにだけあり、開くと止まるおそれがあるので飛ばしました")
            dup.add(no)  # この番号は書き換えない
            continue
        if no in notes or no in dup:
            dup.add(no)
            continue
        idx, value = get_field(read_text(p)[0].splitlines(keepends=True))
        notes[no] = Note(no, p, idx is not None, value, parse_dates(value))
    for no in sorted(dup):
        if notes.pop(no, None) is not None:
            problems.append(f"{no:03d}: 同じ番号のノートが複数あるので、この城は書き換えません")
    missing = [n for n in range(1, CASTLE_COUNT + 1) if n not in notes and n not in dup]
    if missing:
        problems.append("ノートが見つからない番号: " + ", ".join(map(str, missing)))
    return notes, problems


def find_top(vault: Path) -> Path | None:
    """一覧のノート（000_…Top.md）を探す。"""
    found = sorted(vault.glob(TOP_GLOB))
    return found[0] if found else None


# ---------------------------------------------------------------- アプリの記録

def load_names() -> dict[int, str]:
    """番号ごとの城名（アプリのデータ docs/castles/data/castles.json の名前）。"""
    data = json.loads(CASTLES_DATA.read_text(encoding="utf-8"))
    return {c["no"]: c["n"] for c in data["castles"]}


def load_records(path: Path) -> dict:
    """アプリの記録（castles.json）を読む。まだなければ空の記録を返す。

    Raises:
        SystemExit: 別のマップの記録だったとき。
    """
    if not path.exists():
        return {"version": 1, "visits": {}, "kind": KIND}
    data = json.loads(path.read_text(encoding="utf-8"))
    if data.get("kind") != KIND:
        raise SystemExit(f"{path} は百名城の記録ではありません（kind={data.get('kind')!r}）。"
                         "--file を確認してください")
    data.setdefault("visits", {})
    return data


def dump_records(data: dict) -> str:
    """アプリ（common/sync.js の mergeRecords と JSON.stringify(…, null, 1)）と同じ並びで書き出す。"""
    def order(kv):
        k = kv[0]
        return (0, int(k), "") if k.isdigit() else (1, 0, k)

    out = {"version": data.get("version", 1), "visits": dict(sorted(data["visits"].items(), key=order))}
    for k in sorted(data):
        if k not in out:
            out[k] = data[k]
    return json.dumps(out, ensure_ascii=False, indent=1)


# ---------------------------------------------------------------- 突き合わせ

@dataclass
class Plan:
    """書き換える内容と、書き換えずに知らせること。"""

    app_add: list[tuple[int, str]] = field(default_factory=list)     # (番号, YYYY-MM-DD) 行ったにする
    app_date: list[tuple[int, str]] = field(default_factory=list)    # (番号, YYYY-MM-DD) 行った日を入れる
    note_write: list[tuple[int, str]] = field(default_factory=list)  # (番号, ノートの書き方の日付)
    top_write: list[tuple[int, str]] = field(default_factory=list)   # (番号, 値) 一覧の観光日の欄に書く
    notices: list[str] = field(default_factory=list)

    @property
    def app_changes(self) -> bool:
        return bool(self.app_add or self.app_date)

    @property
    def vault_changes(self) -> bool:
        return bool(self.note_write or self.top_write)


def make_plan(notes: dict[int, Note], visits: dict, top: dict[int, TopCell],
              names: dict[int, str]) -> Plan:
    """ノートの観光日とアプリの記録を突き合わせて、書き換える内容を決める。"""
    plan = Plan()
    for no in range(1, CASTLE_COUNT + 1):
        label = f"{no} {names.get(no, '')}"
        note = notes.get(no)
        rec = visits.get(str(no))
        alive = rec is not None and not rec.get("del")
        app_d = (rec.get("d") or "") if alive else ""
        if app_d and parse_dates(app_d) != [app_d]:
            plan.notices.append(f"{label}: アプリの行った日「{app_d}」が日付として読めないので、使いません")
            app_d = ""
        if note is None:
            continue  # 読めなかった理由は load_notes で知らせている
        if not note.has_field:
            if alive:
                plan.notices.append(f"{label}: ノートに「{FIELD}」の項目がないので書けません")
            continue

        note_value = note.value
        if note.value and not note.dates:
            plan.notices.append(f"{label}: ノートの{FIELD}「{note.value}」から日付が読み取れないので、アプリには入れません")
        elif note.value:
            first = min(note.dates)
            if rec is None:
                plan.app_add.append((no, first))
            elif not alive:
                plan.notices.append(f"{label}: アプリでは「行っていない」に戻してありますが、"
                                    f"ノートの{FIELD}は「{note.value}」です")
            elif not app_d:
                plan.app_date.append((no, first))
            elif app_d not in note.dates:
                plan.notices.append(f"{label}: アプリの行った日 {format_note_date(app_d)} が、"
                                    f"ノートの{FIELD}「{note.value}」にありません")
        elif alive and app_d:
            note_value = format_note_date(app_d)
            plan.note_write.append((no, note_value))
        elif alive:
            plan.notices.append(f"{label}: アプリでは行ったになっていますが、行った日が空なのでノートには書きません")

        cell = top.get(no)
        if cell and note_value:
            if not cell.value:
                plan.top_write.append((no, note_value))
            elif cell.value != note_value:
                plan.notices.append(f"{label}: 一覧のノートの{FIELD}「{cell.value}」が、"
                                    f"ノートの「{note_value}」と違います")
    return plan


def apply_to_records(data: dict, plan: Plan, names: dict[int, str], now_ms: int) -> None:
    """アプリの記録に、ノートから入れる内容を反映する（写真やメモはそのまま残す）。"""
    visits = data["visits"]
    for no, iso in plan.app_add:
        visits[str(no)] = {"n": names[no], "d": iso, "memo": "", "t": now_ms}
    for no, iso in plan.app_date:
        visits[str(no)] = {**visits[str(no)], "d": iso, "t": now_ms}


def apply_to_vault(notes: dict[int, Note], top_path: Path | None, plan: Plan) -> list[str]:
    """ノートと一覧のノートに書く。書く直前に読み直し、空でなくなっていたら書かない。

    Returns:
        書かなかった理由の知らせ。
    """
    skipped: list[str] = []
    for no, value in plan.note_write:
        path = notes[no].path
        text, bom = read_text(path)
        lines = text.splitlines(keepends=True)
        idx, cur = get_field(lines)
        if idx is None or cur:
            skipped.append(f"{path.name}: 書く前に{FIELD}が変わっていたので書きませんでした")
            continue
        set_field(lines, idx, value)
        write_text(path, "".join(lines), bom)

    if plan.top_write and top_path:
        text, bom = read_text(top_path)
        lines = text.splitlines(keepends=True)
        cells = top_cells(lines)
        changed = False
        for no, value in plan.top_write:
            cell = cells.get(no)
            if not cell or cell.value:
                skipped.append(f"{top_path.name} の {no}: 書く前に{FIELD}の欄が変わっていたので書きませんでした")
                continue
            lines[cell.line] = set_top_cell(lines[cell.line], cell.col, value)
            changed = True
        if changed:
            write_text(top_path, "".join(lines), bom)
    return skipped


# ---------------------------------------------------------------- git

def git(data_dir: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess:
    """データのリポジトリで git を実行する。"""
    return subprocess.run(["git", "-C", str(data_dir), *args], capture_output=True,
                          text=True, encoding="utf-8", errors="replace", check=check)


def commit_and_push(data_dir: Path, file: str) -> bool:
    """記録のファイルをコミットして push する。

    Returns:
        push できたか。できなかったときは今回のコミットを取り消す（作業中の変更は消さない）。
    """
    git(data_dir, "add", "--", file)
    if git(data_dir, "diff", "--cached", "--quiet", check=False).returncode == 0:
        return True  # 変更なし
    git(data_dir, "commit", "--quiet", "-m", COMMIT_MESSAGE)
    if git(data_dir, "push", "--quiet", check=False).returncode == 0:
        return True
    git(data_dir, "reset", "--keep", "HEAD~1")
    return False


# ---------------------------------------------------------------- 表示

def describe(plan: Plan, names: dict[int, str]) -> list[str]:
    """書き換える内容を文にする。"""
    def items(pairs, fmt=lambda v: v):
        return "、".join(f"{no} {names.get(no, '')}（{fmt(v)}）" for no, v in pairs)

    out = []
    if plan.app_add:
        out.append("アプリで「行った」にする: " + items(plan.app_add, format_note_date))
    if plan.app_date:
        out.append("アプリに行った日を入れる: " + items(plan.app_date, format_note_date))
    if plan.note_write:
        out.append(f"ノートの{FIELD}に書く: " + items(plan.note_write))
    if plan.top_write:
        out.append(f"一覧のノートの{FIELD}の欄に書く: " + items(plan.top_write))
    return out


# ---------------------------------------------------------------- 本体

def parse_args(argv: list[str] | None) -> argparse.Namespace:
    ap = argparse.ArgumentParser(description="百名城マップの記録と、Obsidian の百名城ノートの観光日をつなぐ")
    ap.add_argument("--vault", default=os.environ.get(VAULT_ENV),
                    help=f"百名城ノートのフォルダ（省くと環境変数 {VAULT_ENV}）")
    ap.add_argument("--data", default=str(DEFAULT_DATA_DIR),
                    help="データのリポジトリを複製したフォルダ（既定: railway-map と同じ階層の railway-map-data）")
    ap.add_argument("--file", default=DEFAULT_FILE, help=f"記録のファイル（既定: {DEFAULT_FILE}）")
    ap.add_argument("--apply", action="store_true", help="実際に書き換えて push する（付けなければ表示だけ）")
    ap.add_argument("--no-git", action="store_true", help="git の取り込み・コミット・push をしない")
    return ap.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    if not args.vault:
        print(f"百名城ノートのフォルダを --vault か環境変数 {VAULT_ENV} で指定してください", file=sys.stderr)
        return 2
    vault, data_dir = Path(args.vault), Path(args.data)
    if not vault.is_dir():
        print(f"フォルダがありません: {vault}", file=sys.stderr)
        return 2
    if not args.no_git and not (data_dir / ".git").exists():
        print(f"データのリポジトリの複製がありません: {data_dir}\n"
              "README の「Obsidian の観光日とつなぐ」の手順で複製してください", file=sys.stderr)
        return 2

    names = load_names()
    notes, problems = load_notes(vault)
    top_path = find_top(vault)
    top = top_cells(read_text(top_path)[0].splitlines(keepends=True)) if top_path else {}
    rec_path = data_dir / args.file

    plan = Plan()
    for attempt in range(2):
        if not args.no_git:
            pulled = git(data_dir, "pull", "--ff-only", "--quiet", check=False)
            if pulled.returncode != 0:
                print("データのリポジトリを取り込めませんでした:\n" + pulled.stderr, file=sys.stderr)
                return 1
        data = load_records(rec_path)
        plan = make_plan(notes, data["visits"], top, names)
        if not args.apply or not plan.app_changes:
            break
        apply_to_records(data, plan, names, int(time.time() * 1000))
        rec_path.write_bytes(dump_records(data).encode("utf-8"))
        if args.no_git or commit_and_push(data_dir, args.file):
            break
        print("push できなかったので（アプリが同時に同期した可能性）、取り込み直してやり直します", file=sys.stderr)
    else:
        print("push できませんでした。少し待ってからもう一度実行してください", file=sys.stderr)
        return 1

    lines = describe(plan, names)
    print("\n".join(lines) if lines else "書き換えることはありません")
    notices = problems + plan.notices
    if args.apply and plan.vault_changes:
        notices += apply_to_vault(notes, top_path, plan)
    if notices:
        print("\n書き換えずに知らせること:")
        print("\n".join(f"- {n}" for n in notices))
    if not args.apply and (plan.app_changes or plan.vault_changes):
        print("\n（表示だけです。書き換えるには --apply を付けて実行してください）")
    elif args.apply and plan.app_changes and not args.no_git:
        print(f"\n{args.file} を push しました。アプリを次に開いたときに取り込まれます")
    return 0


if __name__ == "__main__":
    sys.exit(main())
