"""旧街道マップのデータ（docs/kaido/data/kaido.json）を作る。

1. 街道ごとの宿場の並びを、日本語版ウィキペディアのテンプレート（Template:東海道 など）と、
   記事の「宿場」の節（箇条書き・表・地名の並び）から読む。記事の並びが読み取りにくい街道（佐屋路）は、
   記事に載っている宿場を ROADS に並べる
2. 宿場の位置を、ウィキペディアの記事の座標 → ウィキデータ → 国土地理院の住所検索 の順で決める
3. 街道の道筋を、OpenStreetMap の旧街道のルートから、宿場と宿場の間ごとに探す。
   見つからない区間は宿場を直線で結び、推定の線（点線）にする

取得結果は raw/kaido/ に保存し、2回目からはそれを使う（--refresh で取り直す）。

使い方:
    python scripts/build_kaido.py
"""

from __future__ import annotations

import argparse
import heapq
import json
import math
import re
import sys
import urllib.parse
from collections import defaultdict
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from buildlib import (PREFS, Cache, PrefIndex, distance_km, fetch_pages, fetch_wikidata_coords,  # noqa: E402
                      load_prefs, nearest_pref)
from build_kokudo import encode, length_m, simplify  # noqa: E402
from build_michinoeki import CityChecker  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
RAW = ROOT / "raw" / "kaido"
OUT = ROOT / "docs" / "kaido" / "data" / "kaido.json"

GSI_SEARCH = "https://msearch.gsi.go.jp/address-search/AddressSearch?q={q}"

# 街道の一覧。src は宿場の並びの読み先：
#   ("tpl", テンプレート名, 欄) … ナビゲーション用テンプレートの listN
#   ("sec", 記事名, 節の見出し) … 記事の節の箇条書き（「（群馬県高崎市）」のような所在地付き）
#   ("table", 記事名, 節の見出し) … 記事の節の表（行の見出しが宿場、最初の欄が所在地）
#   ("places", 記事名, 節の見出し, 起点, 終点) … 記事の節の地名の箇条書き（「宿」の付かない地名）
#   ("list", 記事名, 項目) … 記事の宿場を並べたもの（記事にリンクがあるかを確かめる）
# g は 1 が五街道、0 が脇往還（西日本の街道も、一覧ではここに入れる）
ROADS = [
    {"id": "tokaido", "n": "東海道", "g": 1, "w": "東海道", "src": ("tpl", "Template:東海道", "list1")},
    {"id": "nakasendo", "n": "中山道", "g": 1, "w": "中山道", "src": ("tpl", "Template:中山道", "list1")},
    {"id": "koshu", "n": "甲州道中", "g": 1, "w": "甲州街道", "src": ("tpl", "Template:甲州街道", "list1")},
    {"id": "nikko", "n": "日光道中", "g": 1, "w": "日光街道", "src": ("tpl", "Template:日光街道", "list1")},
    {"id": "oshu", "n": "奥州道中", "g": 1, "w": "奥州街道", "src": ("tpl", "Template:奥州街道", "list1")},
    {"id": "oshu_n", "n": "奥州街道（白河以北）", "g": 0, "w": "奥州街道", "src": ("tpl", "Template:奥州街道", "list2")},
    {"id": "mito", "n": "水戸街道", "g": 0, "w": "水戸街道", "src": ("tpl", "Template:水戸街道", "list1")},
    {"id": "onari", "n": "日光御成道", "g": 0, "w": "日光御成道", "src": ("tpl", "Template:日光御成道", "list1")},
    {"id": "reiheishi", "n": "日光例幣使街道", "g": 0, "w": "日光例幣使街道", "src": ("sec", "日光例幣使街道", "宿場")},
    {"id": "mibu", "n": "壬生通り", "g": 0, "w": "壬生通り", "src": ("sec", "壬生通り", "宿")},
    {"id": "hokkoku", "n": "北国街道", "g": 0, "w": "北国街道 (信越)", "src": ("sec", "北国街道 (信越)", "宿駅")},
    {"id": "minoji", "n": "美濃路", "g": 0, "w": "美濃路", "src": ("tpl", "Template:美濃路", "list1")},
    {"id": "saya", "n": "佐屋路", "g": 0, "w": "佐屋街道", "src": ("list", "佐屋街道", [
        {"kind": "way", "title": "宮宿", "label": "宮宿", "hint": "愛知県"},
        {"kind": "shuku", "title": "岩塚宿", "label": "岩塚宿", "hint": "愛知県名古屋市中村区", "yomi": None},
        {"kind": "shuku", "title": "万場宿", "label": "万場宿", "hint": "愛知県名古屋市中川区", "yomi": None},
        {"kind": "shuku", "title": "神守宿", "label": "神守宿", "hint": "愛知県津島市", "yomi": None},
        {"kind": "shuku", "title": "佐屋宿", "label": "佐屋宿", "hint": "愛知県愛西市", "yomi": None},
        {"kind": "way", "title": "桑名宿", "label": "桑名宿", "hint": "三重県"},  # 佐屋から川船で桑名へ
    ])},
    {"id": "honzaka", "n": "本坂通（姫街道）", "g": 0, "w": "本坂通", "src": ("tpl", "Template:本坂通", "list1")},
    {"id": "kyokaido", "n": "京街道", "g": 0, "w": "京街道 (大坂街道)", "src": ("tpl", "Template:東海道", "list3")},
    {"id": "nagasaki", "n": "長崎街道", "g": 0, "w": "長崎街道", "src": ("sec", "長崎街道", "宿場")},
    {"id": "saigoku", "n": "西国街道（山陽道）", "g": 0, "w": "西国街道", "src": ("table", "西国街道", "宿場一覧")},
    {"id": "izumo", "n": "出雲街道", "g": 0, "w": "出雲街道", "src": ("sec", "出雲街道", "宿場")},
    {"id": "inaba", "n": "因幡街道", "g": 0, "w": "因幡街道", "src": ("sec", "因幡街道", "宿場")},
    {"id": "satsuma", "n": "薩摩街道（出水筋）", "g": 0, "w": "薩摩街道", "src": ("sec", "薩摩街道", "宿場")},
    {"id": "karatsu", "n": "唐津街道", "g": 0, "w": "唐津街道", "src": ("places", "唐津街道", "宿場", "小倉", "唐津")},
]

# 道筋に使う OpenStreetMap の旧街道のルート（relation）。どの街道の区間にも使う（重なる区間があるため）。
# 甲州街道（4040813）は今の国道20号、亀山バイパス（8788841）は今の道路なので使わない。
OSM_RELATIONS = [
    5185746,  # 旧東海道
    23487, 54496, 2195916, 15937376,  # 中山道・旧中山道
    10128790, 10531451, 10601310, 11198696, 11919089,  # 中山道の区間（木曽路・近江・美濃・信濃など）
    9561988,  # 甲州道中
    15068652,  # 日光道中
    3340015,  # 日光例幣使街道
    11592023,  # 壬生通
    18043028,  # 北国街道（信越）
    15523828,  # 美濃路
    6545331,  # 旧姫街道
    4516769, 4544900,  # 京街道
    16189217,  # 長崎街道
    7037302, 18640528,  # 西国街道・山陽道（どちらも一部の区間だけ）
    8755127,  # 出雲街道
    6531503,  # 佐屋街道
]

# 住所で位置を決める宿場・起点（記事の座標より先に使う）。記事に座標がない・記事の座標が違う・
# 住所検索に昔の地名がない、のどれかのもの。値は国土地理院の住所検索で見つかる住所。
# キーは記事へのリンク先（中田宿と「中田宿 (奥州街道)」を分けるため）、リンクがなければ宿場名
ADDRESS_FIX: dict[str, str] = {
    "長崎": "長崎県長崎市江戸町",            # 長崎街道の終点（長崎奉行所の西役所のあたり）
    "真鍋宿": "茨城県土浦市真鍋",            # 記事は土浦宿の中の節だけ
    "松前宿": "北海道松前町松城",            # 松前城下。海を渡るので前の宿場（三厩）からは探せない
    "箱館宿": "北海道函館市元町",            # 今の函館。住所検索に「箱館」がない
    "白河宿": "福島県白河市本町",            # 住所検索の「白河」で別の所を拾わないように
    "幸手宿": "埼玉県幸手市中",              # 記事・ウィキデータの座標が栗橋宿とほぼ同じ所（誤り）
    "中田宿": "茨城県古河市中田",            # 日光道中。記事の座標が利根川の対岸の栗橋宿の所（誤り）
    "片倉宿": "茨城県小美玉市堅倉",          # 今の表記は堅倉。笠間市の片倉を拾わないように
    "一戸宿": "岩手県一戸町一戸",            # 岩手町の別の一戸を拾わないように
    "荒井宿 (北国街道)": "新潟県妙高市朝日町",  # 今の妙高市新井の中心。住所検索に「荒井」がない
    "上戸倉宿": "長野県千曲市戸倉",          # 下戸倉宿との合宿。住所検索に上・下がない
    "下戸倉宿": "長野県千曲市戸倉",
    "荒谷宿": "宮城県大崎市古川荒谷",        # 栗原市の別の荒谷を拾わないように
    "駒木野宿": "東京都八王子市裏高尾町",    # 甲州街道の記事の表で、駒木野宿は裏高尾町へのリンク
    "下鳥沢宿": "山梨県大月市富浜町鳥沢",    # 上鳥沢宿と合わせて鳥沢宿（今の富浜町鳥沢）
    "上鳥沢宿": "山梨県大月市富浜町鳥沢",
    "阿弥陀海道宿": "山梨県大月市笹子町吉久保",  # 旧笹子村。住所検索に「阿弥陀海道」がない
    "駒飼宿": "山梨県甲州市大和町日影",      # 旧大和村。住所検索に「駒飼」がない
    "大和久宿": "福島県矢吹町大和久",
    "矢代宿": "長野県千曲市屋代",            # 今の表記は屋代
    "坂木宿": "長野県坂城町坂城",            # 今の表記は坂城
    "上原宿": "新潟県妙高市関川",            # 関川宿との合宿。住所検索に妙高市の上原がない
    "京都東寺口": "京都府京都市南区九条町",  # 西国街道の起点（東寺の前）
    "下関": "山口県下関市阿弥陀寺町",        # 西国街道の終点（赤間関の本陣のあたり）
    "鳥取": "鳥取県鳥取市東町",              # 因幡街道の終点（鳥取城下）
    "松江": "島根県松江市殿町",              # 出雲街道の終点（松江城下）
    "鹿児島城": "鹿児島県鹿児島市城山町",    # 薩摩街道の終点
    "小倉": "福岡県北九州市小倉北区室町",    # 唐津街道の起点（常盤橋の西のたもと）
    "唐津": "佐賀県唐津市本町",              # 唐津街道の終点（唐津城下）
    "今宿": "福岡県福岡市西区今宿",          # 名前の「宿」を取ると「今」になってしまう
    "那珂宿": "福岡県福岡市中央区天神",      # 唐津街道。記事は中央区（福岡城下）。住所検索だと博多区の那珂になる
    "府中宿": "福岡県久留米市御井町",        # 薩摩街道（高良大社の下）。ほかの府中宿は記事名が「府中宿 (東海道)」など
    "味取新町宿": "熊本県熊本市北区植木町味取",  # 住所検索に「味取新町」がなく、熊本市の中心になってしまう
    "熊本宿": "熊本県熊本市中央区新町",      # 熊本城下の新町（同上）
}

# 記事の名前を、宿場の名前として直すもの（西国街道の表の「兵庫津」は兵庫宿）
NAME_FIX: dict[str, str] = {
    "兵庫津": "兵庫宿",
}

NEAR_KM = 35          # 記事のない宿場を住所検索で探すとき、前後の宿場からこれより遠い地名は使わない
DETOUR_PICK_KM = 15   # 同じく、前→候補→次 の遠回りがこれより大きい地名は使わない
MIN_STEP_KM = 0.3     # 同じく、前の宿場からこれより近い地名は使わない
SAME_KM = 3           # 同じ名前の宿場がこれより近ければ、2つの街道が通る同じ宿場とみなす
SNAP_KM = 1.2         # 宿場の位置から、道筋の線の点までこれより遠ければ、その宿場では線を使わない
DETOUR_RATIO = 1.8    # 道筋の長さが、直線距離のこの倍＋DETOUR_KM より長ければ、別の道に迷い込んだとみなす
DETOUR_KM = 3.0
BRIDGE_M = 500        # 線の切れ目を、これより近ければつなぐ（OSM のルートは細かく途切れていることが多い）
SIMPLIFY_M = 20
COORD_SCALE = 100000

LINK_RE = re.compile(r"\[\[([^\]|]+)(?:\|([^\]]+))?\]\]")
PAREN_RE = re.compile(r"（[^（）]*）|\([^()]*\)")
# 住所検索の結果のうち、住所（「福島県白河市小田川」「字根田」）でない名前の見分け。
# 郵便局・駅・学校などはその地名の場所にあるので、住所が見つからないときだけ使う。川・山などは使わない
FACILITY_RE = re.compile(r"(郵便局|駅|学校|キャンパス|駐在所|交番|警察署|病院|税務署|裁判所|検察庁|職業安定所|ホーム)$")
NATURE_RE = re.compile(r"(ＩＣ|IC|ＪＣＴ|公園|川|湾|岬|池|沼|山|岳|峠|高原|温泉|滝|橋)$")
PREF_RE = re.compile("|".join(sorted((p for p in PREFS if p), key=len, reverse=True)))


# ---------------------------------------------------------------- 宿場の並びを読む


def base_title(title: str) -> str:
    """記事名から「 (東海道)」のような曖昧さ回避の括弧を外す。"""
    return re.sub(r"\s*\([^()]*\)$", "", title).strip()


def shuku_name(title: str | None, label: str) -> str:
    """宿場の表示名。記事名が「◯◯宿」ならそれ、違えば「表示名＋宿」（興津 → 興津宿）。"""
    for s in (base_title(title) if title else "", label):
        s = PAREN_RE.sub("", s).strip()
        if s.endswith("宿"):
            return s
    return PAREN_RE.sub("", label).strip() + "宿"


def template_list(wikitext: str, field: str) -> str:
    """ナビゲーション用テンプレートの |listN= の中身。"""
    m = re.search(r"\|\s*" + re.escape(field) + r"\s*=(.*?)(?=\n\s*\|\s*\w+\s*=|\n\}\})", wikitext, re.S)
    if not m:
        raise ValueError(f"テンプレートに {field} がありません")
    return m.group(1)


def parse_template_items(text: str) -> list[dict]:
    """テンプレートの宿場の並びを読む。

    箇条書き（* [[品川宿|品川]]）と、横に並べる書き方（[[千住宿]] - [[新宿 (水戸街道)|新宿]]）の両方を読む。

    Returns:
        並び順の項目。{"kind": "shuku", "title", "label"} は宿場、{"kind": "way", "title", "label"} は
        起点・終点や他の街道の宿場（括弧で囲まれたもの。線を引くのにだけ使い、数えない）、
        {"kind": "plain", "label"} はリンクのない文字（他の街道の宿場の名前）。
    """
    text = re.sub(r"<br\s*/?>", "\n", text)
    parts = re.split(r"\n\s*\*+\s*|^\s*\*+\s*|\s+-\s+", text)
    out: list[dict] = []
    for raw in parts:
        s = raw.strip().lstrip("-").strip()
        if not s or "間の宿" in s:
            continue
        links = LINK_RE.findall(s)
        is_way = s.startswith(("（", "(")) or "：" in LINK_RE.sub("", s)
        if not links:
            label = PAREN_RE.sub("", s).strip(" ()（）")
            if label:
                out.append({"kind": "plain", "label": label})
            continue
        title, label = links[-1] if is_way else links[0]
        label = label or title
        if "#" in title:  # [[土浦宿#真鍋宿|真鍋宿]] のように記事の中の節へのリンクは、その記事の位置を使わない
            title, label = "", PAREN_RE.sub("", label).strip()
        if is_way:
            out.append({"kind": "way", "title": title, "label": PAREN_RE.sub("", label).strip()})
        elif "宿" in title or "宿" in label or title in ("興津", "淀"):
            out.append({"kind": "shuku", "title": title or None, "label": label})
    return out


def section_text(wikitext: str, heading: str) -> str:
    """記事の「== 見出し ==」の節の本文（「=== 見出し ===」でもよい。次の同じか上の見出しまで）。"""
    m = re.search(r"^(==+)\s*" + re.escape(heading) + r"\s*\1\s*$", wikitext, re.M)
    if not m:
        raise ValueError(f"節「{heading}」がありません")
    level = len(m.group(1))
    end = re.compile(r"^={2,%d}[^=]" % level, re.M).search(wikitext, m.end())
    return wikitext[m.end():end.start() if end else len(wikitext)]


def parse_section_items(text: str) -> list[dict]:
    """記事の節の箇条書き（# [[倉賀野宿]]（群馬県高崎市））を読む。

    番号付き（#）の行があれば、それが宿場で「*」の行は起点・終点。なければ「*」の行が宿場。
    「;」で始まる見出し（北国街道の「松代道（脇道）」）から先と、宿場の後の起点・終点より先（長崎街道の
    塩田道）は別の道なので読まない。間の宿は数えない。1行に「田中宿・海野宿」とあれば2つの宿場にする。

    Returns:
        並び順の項目。宿場は {"kind": "shuku", "title" (リンク先、なければ None), "label", "hint" (所在地),
        "yomi"}、起点・終点は {"kind": "way", ...}。
    """
    lines = [l.strip() for l in text.splitlines()]
    numbered = any(l.startswith("#") for l in lines)
    out: list[dict] = []
    started = False
    pref = ""
    for line in lines:
        if line.startswith(";"):
            break
        if not line.startswith(("#", "*")):
            continue
        is_way = numbered and line.startswith("*")
        if is_way and started:
            out.append(_way_item(line, pref))
            break
        if "間の宿" in line:
            continue
        body = line.lstrip("#* ").strip()
        hint = ""
        flat = LINK_RE.sub(lambda m: m.group(2) or m.group(1), body)
        hm = None
        for hm in re.finditer(r"（([^（）]*)）", flat):
            pass
        if hm and PREF_RE.search(hm.group(1)) or hm and re.search(r"[市町村区郡]", hm.group(1)):
            hint = hm.group(1)
        pm = PREF_RE.match(hint)
        if pm:
            pref = pm.group(0)
        elif hint:
            hint = pref + hint
        if is_way:
            out.append(_way_item(line, pref))
            continue
        # 所在地の括弧より前が名前
        name_part = body
        if hm:
            cut = _raw_index_of_hint(body)
            if cut is not None:
                name_part = body[:cut]
        items = []
        for part in re.split(r"・", name_part):
            item = _section_shuku(part.strip(), hint)
            if item:
                items.append(item)
        if any(not it["castle"] for it in items):
            items = [it for it in items if not it["castle"]]
        for it in items:
            del it["castle"]
            out.append(it)
            started = True
    return out


def _strip_refs(s: str) -> str:
    """脚注（<ref>…</ref>・<ref … />）を取る。"""
    return re.sub(r"<ref[^>]*/>|<ref[^>]*>.*?</ref>", "", s).strip()


def _flat(s: str) -> str:
    """リンクを表示の文字にし、太字の印を取る。"""
    return LINK_RE.sub(lambda m: m.group(2) or m.group(1), s).replace("'''", "").strip()


def _with_shuku(name: str) -> str:
    """「山崎」→「山崎宿」（もう「宿」で終わっていればそのまま）。"""
    name = NAME_FIX.get(name, name)
    return name if name.endswith("宿") else name + "宿"


def parse_table_items(text: str) -> list[dict]:
    """記事の節の表（西国街道の「宿場一覧」）を読む。

    行の見出し（! [[山崎宿|山崎]]）が宿場、最初の欄（| 大阪府[[高槻市]]）が所在地。見出しに「（起点）」
    「（終点）」があれば起点・終点にする。名前に「宿」がなければ足す。リンク先が「◯◯宿」の記事のときだけ使う
    （[[有年村|有年]] のような村の記事は使わない）。所在地に都道府県がなければ前の行のものを使う。
    """
    out: list[dict] = []
    pref = ""
    for row in re.split(r"^\|-.*$", text, flags=re.M):
        heads: list[str] = []
        cells: list[str] = []
        for line in row.splitlines():
            line = line.strip()
            if line.startswith("!"):
                heads += [c.strip() for c in line[1:].split("!!")]
            elif line.startswith("|") and not line.startswith(("|}", "|+")):
                cells += [c.strip() for c in line[1:].split("||")]
        if not heads or not cells:
            continue  # 表の見出しの行
        raw = _strip_refs(heads[0])
        hint = PAREN_RE.sub("", _flat(re.split(r"<br\s*/?>", _strip_refs(cells[0]))[0]))
        pm = PREF_RE.match(hint)
        if pm:
            pref = pm.group(0)
        elif hint or pref:
            hint = pref + hint
        flat = _flat(raw)
        name = PAREN_RE.sub("", flat).strip()
        links = LINK_RE.findall(raw)
        if re.search(r"（(起点|終点)）", flat):
            out.append({"kind": "way", "title": links[0][0] if links else None, "label": name, "hint": pref})
            continue
        title = links[0][0] if links and links[0][0].endswith("宿") else None
        out.append({"kind": "shuku", "title": title, "label": _with_shuku(name), "hint": hint, "yomi": None})
    return out


def parse_place_items(text: str, start: str, end: str) -> list[dict]:
    """記事の節の地名の箇条書き（*[[芦屋]]:筑前国遠賀郡（福岡県遠賀郡[[芦屋町]]））を読む。

    start の行より前と end の行より後は読まない。start・end は起点・終点、その間が宿場（名前に「宿」を足す）。
    リンク先は地名の記事（曖昧さ回避のページのこともある）なので使わず、所在地から探す。
    """
    out: list[dict] = []
    on = False
    pref = ""
    for line in text.splitlines():
        line = line.strip()
        if not line.startswith("*"):
            continue
        flat = _flat(line.lstrip("* "))
        name = re.split(r"[:：（(]| - ", flat)[0].strip()
        hint = ""
        for hm in re.finditer(r"（([^（）]*)）", flat):
            if PREF_RE.search(hm.group(1)):
                hint = hm.group(1)
        pm = PREF_RE.match(hint)
        if pm:
            pref = pm.group(0)
        if name == start:
            on = True
        if not on:
            continue
        if name in (start, end):
            out.append({"kind": "way", "title": None, "label": name, "hint": hint or pref})
            if name == end:
                break
            continue
        out.append({"kind": "shuku", "title": None, "label": _with_shuku(name), "hint": hint, "yomi": None})
    if not on or out[-1]["label"] != end:
        raise ValueError(f"地名の並びに起点「{start}」・終点「{end}」がありません")
    return out


def _raw_index_of_hint(body: str) -> int | None:
    """行の中の、最後の「（…県…）」の始まりの位置（リンクの中の括弧は数えない）。"""
    depth = 0
    last = None
    i = 0
    while i < len(body):
        if body.startswith("[[", i):
            depth += 1
            i += 2
            continue
        if body.startswith("]]", i):
            depth -= 1
            i += 2
            continue
        if body[i] == "（" and depth == 0:
            j = body.find("）", i)
            if j > 0 and (PREF_RE.search(body[i:j]) or re.search(r"[市町村区郡]", body[i:j])):
                last = i
        i += 1
    return last


def _section_shuku(part: str, hint: str) -> dict | None:
    """節の1行の、「・」で区切った1つ分を宿場の項目にする（宿場でなければ None）。"""
    links = LINK_RE.findall(part)
    text = LINK_RE.sub(lambda m: m.group(2) or m.group(1), part)
    yomi = None
    ym = re.search(r"（([ぁ-ゖー]+)）", text)
    if ym:
        yomi = ym.group(1)
    clean = PAREN_RE.sub("", text).strip()
    castle = clean.endswith("城下")
    if not (clean.endswith("宿") or castle):
        return None
    title = None
    if links:
        t, l = links[0]
        lab = PAREN_RE.sub("", l or t).strip()
        if lab.endswith(("宿", "城下")):  # [[矢上村 (長崎県)|矢上]]宿 のように、宿の字がリンクの外なら使わない
            title = t
    name = clean[:-2] + "宿" if castle else clean
    return {"kind": "shuku", "title": title, "label": name, "hint": hint, "yomi": yomi, "castle": castle}


def _way_item(line: str, pref: str) -> dict:
    """節の起点・終点の行（* 小倉[[常盤橋 (紫川)|常盤橋]]（…） - 起点）。"""
    body = line.lstrip("#* ").strip()
    links = LINK_RE.findall(body.split("（")[0])
    name = PAREN_RE.sub("", LINK_RE.sub(lambda m: m.group(2) or m.group(1), body)).split(" - ")[0].strip()
    title = links[-1][0] if links else None
    return {"kind": "way", "title": title, "label": name, "hint": pref}


def merge_repeats(items: list[dict]) -> list[dict]:
    """同じ記事の宿場が続くとき（布田五宿・高井戸宿の上下）は1つにまとめる。"""
    out: list[dict] = []
    for it in items:
        if out and it["kind"] == "shuku" and out[-1]["kind"] == "shuku" and it.get("title") \
                and it.get("title") == out[-1].get("title"):
            continue
        out.append(it)
    return out


def read_roads(cache: Cache) -> dict[str, list[dict]]:
    """街道ごとの宿場の並び（項目のリスト）を読む。"""
    titles = sorted({r["src"][1] for r in ROADS})
    d = cache.json("wikitext", {"action": "query", "titles": "|".join(titles), "prop": "revisions",
                                "rvprop": "content", "rvslots": "main"})
    texts = {p["title"]: p["revisions"][0]["slots"]["main"]["content"] for p in d["query"]["pages"]}
    out = {}
    for r in ROADS:
        kind, page, field = r["src"][:3]
        if kind == "tpl":
            items = parse_template_items(template_list(texts[page], field))
        elif kind == "sec":
            items = parse_section_items(section_text(texts[page], field))
        elif kind == "table":
            items = parse_table_items(section_text(texts[page], field))
        elif kind == "places":
            items = parse_place_items(section_text(texts[page], field), r["src"][3], r["src"][4])
        else:
            items = [dict(it) for it in field]
            for it in items:
                if it["title"] and f"[[{it['title']}" not in texts[page]:
                    raise ValueError(f"{page} の記事に {it['title']} がありません")
        out[r["id"]] = merge_repeats(items)
    return out


# ---------------------------------------------------------------- 位置


def gsi_results(q: str, cache: Cache) -> list[tuple[str, list[float]]]:
    """国土地理院の住所検索の結果 [(名前, [経度, 緯度])]。"""
    res = cache.url_json("gsi", GSI_SEARCH.format(q=urllib.parse.quote(q)))
    out = []
    for r in res or []:
        x, y = r["geometry"]["coordinates"]
        out.append((r.get("properties", {}).get("title", ""), [round(x, 5), round(y, 5)]))
    return out


def gsi_search(q: str, cache: Cache, pref: str = "") -> list[float] | None:
    """国土地理院の住所検索。都道府県が分かっていれば、その都道府県の結果だけを使う。"""
    for title, p in gsi_results(q, cache):
        if pref and not title.startswith(pref):
            continue
        return p
    return None


def pick_near(cands: list[tuple[str, list[float]]], prev: list[float] | None, nxt: list[float] | None,
              max_km: float = NEAR_KM) -> list[float] | None:
    """同じ地名の候補から、街道の前後の宿場の近くにあるものを選ぶ。

    住所と地名を使い、なければ郵便局・駅・学校など（その地名の場所にある）を使う。川・山などは使わない。

    前の宿場からいちばん近い候補を選ぶ。次の宿場も分かっていれば、前→候補→次 の遠回りが
    DETOUR_PICK_KM 以内の候補だけにし、近さに遠回りの分を足して比べる（前の宿場より手前や、
    脇にそれた所にある同名の地名を選ばないため）。

    Args:
        cands: 住所検索の結果。
        prev: 街道の前の地点（なければ None）。
        nxt: 街道の次の、位置が分かっている地点（なければ None）。
        max_km: 前（なければ次）の地点からこれより遠い候補は使わない。
    """
    if not prev and not nxt:
        return None
    ref = prev or nxt
    def is_address(title: str) -> bool:
        return bool(PREF_RE.match(title)) or title.startswith(("字", "大字"))

    places = [c for c in cands if is_address(c[0]) or not (FACILITY_RE.search(c[0]) or NATURE_RE.search(c[0]))]
    facilities = [c for c in cands if not is_address(c[0]) and FACILITY_RE.search(c[0])]
    for group in (places, facilities):
        best, best_s = None, math.inf
        for _, p in group:
            d = distance_km(ref, p)
            if d > max_km or (prev and d < MIN_STEP_KM):  # 前の宿場と同じ所（金成沢辺 → 金成）は選ばない
                continue
            score = d
            if prev and nxt:
                detour = d + distance_km(p, nxt) - distance_km(prev, nxt)
                if detour > DETOUR_PICK_KM:
                    continue
                score += detour
            if score < best_s:
                best, best_s = p, score
        if best:
            return best
    return None


def address_query(label: str, hint: str) -> str:
    """住所検索の言葉。所在地（「栃木県鹿沼市」）に宿場の名前（「楡木」）を足す。

    所在地にもう地名まで入っていれば（「福岡県北九州市八幡西区黒崎」）そのまま。
    """
    base = re.sub(r"(宿|城下)$", "", label)
    if base and base in hint:
        return hint
    return hint + base


class Spots:
    """宿場（地点）をまとめる。同じ記事か、同じ名前で近く（または所在地が同じ）なら同じ宿場にする。"""

    def __init__(self):
        self.list: list[dict] = []
        self.by_title: dict[str, dict] = {}
        self.by_name: dict[str, list[dict]] = defaultdict(list)

    def find(self, title: str | None, name: str, p: list[float] | None = None, hint: str = "") -> dict | None:
        """同じ宿場を探す。

        Args:
            title: 記事名（同じ記事なら同じ宿場）。
            name: 宿場名。
            p: 位置（同じ名前で SAME_KM 以内なら同じ宿場）。
            hint: 所在地（「栃木県鹿沼市」。同じ名前で、都道府県と市町村が入っていれば同じ宿場）。
        """
        if title and title in self.by_title:
            return self.by_title[title]
        for s in self.by_name.get(name, []):
            if p and distance_km(p, s["p"]) <= SAME_KM:
                return s
            city = re.sub(r"^.*郡", "", s.get("city", ""))
            if hint and city and PREFS[s["pf"]] in hint and city in hint:
                return s
        return None

    def named(self, label: str, pf: int | None) -> dict | None:
        """起点・終点の名前（「姫路」）と同じ名前の宿場（「姫路宿」）を、同じ都道府県から探す。"""
        for s in self.by_name.get(label, []) + self.by_name.get(label + "宿", []):
            if pf is None or s["pf"] == pf:
                return s
        return None

    def add(self, s: dict) -> dict:
        self.list.append(s)
        if s.get("w"):
            self.by_title[s["w"]] = s
        self.by_name[s["n"]].append(s)
        return s


def assign_ids(spots: list[dict], road_names: dict[str, str]) -> None:
    """記録に使う ID（"09-楡木宿"）。同じ都道府県に同じ名前の宿場があれば、街道の名前を足して区別する。"""
    count: dict[tuple[int, str], int] = defaultdict(int)
    for s in spots:
        count[(s["pf"], s["n"])] += 1
    for s in spots:
        sid = f"{s['pf']:02d}-{s['n']}"
        if count[(s["pf"], s["n"])] > 1:
            sid += f"（{road_names[s['r'][0]]}）"
        s["id"] = sid


def spread_same_points(spots: list[dict], notes: list[str], step: float = 0.0015) -> None:
    """同じ位置になった宿場（合宿で住所が同じ上鳥沢宿・下鳥沢宿など）を、少しずつ東へずらす。

    地図の点が重なると、タップで片方しか選べないため。ずらしたものは位置がおおよそになる。
    """
    seen: dict[tuple[float, float], int] = {}
    for s in spots:
        key = tuple(s["p"])
        n = seen.get(key, 0)
        seen[key] = n + 1
        if n:
            s["p"] = [round(s["p"][0] + step * n, 5), s["p"][1]]
            s["a"] = True
            notes.append(f"{s['n']}：前の宿場と同じ位置なので、少し東にずらしました")


# ---------------------------------------------------------------- 道筋


def fetch_osm(cache: Cache) -> list[list[tuple[float, float]]]:
    """旧街道のルートの道（way）の形をすべて取る。"""
    lines = []
    for rid in OSM_RELATIONS:
        q = f"[out:json][timeout:300];rel(id:{rid})->.a;(.a;rel(r.a););way(r);out geom;"
        data = cache.overpass(f"rel{rid}", q)
        for e in data.get("elements", []):
            if e["type"] == "way" and len(e.get("geometry", [])) >= 2:
                lines.append([(g["lon"], g["lat"]) for g in e["geometry"]])
    return lines


def _m(a: tuple[float, float], b: tuple[float, float]) -> float:
    kx = 111320 * math.cos(math.radians((a[1] + b[1]) / 2))
    return math.hypot((a[0] - b[0]) * kx, (a[1] - b[1]) * 110540)


class Graph:
    """道の線をつないだ網。宿場と宿場の間の道筋を、いちばん短い経路で探す。"""

    CELL = 0.01  # 近い点を探すための升目（度）

    def __init__(self, lines: list[list[tuple[float, float]]], bridge_m: float = BRIDGE_M):
        self.idx: dict[tuple[float, float], int] = {}
        self.pts: list[tuple[float, float]] = []
        self.adj: list[list[tuple[int, float]]] = []
        self.grid: dict[tuple[int, int], list[int]] = defaultdict(list)
        ends = []
        for line in lines:
            ids = [self._node(p) for p in line]
            for a, b in zip(ids, ids[1:]):
                if a != b:
                    self._edge(a, b)
            ends += [ids[0], ids[-1]]
        # ルートの抜けで切れている所を、近ければつなぐ（線の端から、つながっていない別のかたまりの
        # いちばん近い点へ。同じかたまりの中はつながなくてよい）
        parent = list(range(len(self.pts)))

        def find(i: int) -> int:
            while parent[i] != i:
                parent[i] = parent[parent[i]]
                i = parent[i]
            return i

        for a, nbrs in enumerate(self.adj):
            for b, _ in nbrs:
                parent[find(a)] = find(b)
        for e in sorted(set(ends)):
            p = self.pts[e]
            best, best_d = None, bridge_m
            for j in self._near_ids(p, 1):
                if find(j) == find(e):
                    continue
                d = _m(p, self.pts[j])
                if d < best_d:
                    best, best_d = j, d
            if best is not None:
                self._edge(e, best)
                parent[find(e)] = find(best)

    def _node(self, p: tuple[float, float]) -> int:
        key = (round(p[0], 7), round(p[1], 7))
        i = self.idx.get(key)
        if i is None:
            i = self.idx[key] = len(self.pts)
            self.pts.append(key)
            self.adj.append([])
            self.grid[(int(key[0] // self.CELL), int(key[1] // self.CELL))].append(i)
        return i

    def _edge(self, a: int, b: int) -> None:
        d = _m(self.pts[a], self.pts[b])
        self.adj[a].append((b, d))
        self.adj[b].append((a, d))

    def _near_ids(self, p, r: int):
        cx, cy = int(p[0] // self.CELL), int(p[1] // self.CELL)
        for dx in range(-r, r + 1):
            for dy in range(-r, r + 1):
                yield from self.grid.get((cx + dx, cy + dy), [])

    def nearest(self, p: list[float], max_km: float = SNAP_KM) -> int | None:
        """p にいちばん近い網の点（max_km より遠ければ None）。"""
        best, best_d = None, max_km * 1000
        for i in self._near_ids(p, 2):
            d = _m(p, self.pts[i])
            if d < best_d:
                best, best_d = i, d
        return best

    def path(self, a: int, b: int, limit_m: float) -> list[tuple[float, float]] | None:
        """a から b までのいちばん短い経路の点の並び（limit_m より長ければ None）。"""
        dist = {a: 0.0}
        prev: dict[int, int] = {}
        heap = [(0.0, a)]
        while heap:
            d, u = heapq.heappop(heap)
            if u == b:
                out = [b]
                while out[-1] != a:
                    out.append(prev[out[-1]])
                return [self.pts[i] for i in reversed(out)]
            if d > dist.get(u, math.inf) or d > limit_m:
                continue
            for v, w in self.adj[u]:
                nd = d + w
                if nd < dist.get(v, math.inf):
                    dist[v] = nd
                    prev[v] = u
                    heapq.heappush(heap, (nd, v))
        return None


def route_between(g: Graph, a: list[float], b: list[float]) -> list[tuple[float, float]] | None:
    """2つの地点の間の道筋。網の線から外れていたり、遠回りすぎたりすれば None（推定の直線にする）。"""
    na, nb = g.nearest(a), g.nearest(b)
    if na is None or nb is None:
        return None
    straight = _m(tuple(a), tuple(b))
    path = g.path(na, nb, straight * DETOUR_RATIO + DETOUR_KM * 1000)
    if not path or len(path) < 2:
        return None
    return path


def road_lines(g: Graph, pts: list[list[float]]) -> tuple[list[dict], float, float]:
    """街道の点の並び（起点・宿場・終点）から、地図の線を作る。

    Returns:
        (線のリスト [{"c": 差分の整数, "e": 推定なら 1}], 全体の km, そのうち推定の km)
    """
    segs: list[tuple[list[tuple[float, float]], bool]] = []
    for a, b in zip(pts, pts[1:]):
        path = route_between(g, a, b)
        if path:
            segs.append(([tuple(a)] + path + [tuple(b)], False))
        else:
            segs.append(([tuple(a), tuple(b)], True))
    out = []
    total = est = 0.0
    cur: list[tuple[float, float]] = []
    cur_est = None
    for line, e in segs:
        km = length_m(line) / 1000
        total += km
        if e:
            est += km
        if cur and cur_est == e:
            cur += line[1:]
        else:
            if cur:
                out.append((cur, cur_est))
            cur, cur_est = list(line), e
    if cur:
        out.append((cur, cur_est))
    lines = [{"c": encode(simplify(l, SIMPLIFY_M)), "e": 1 if e else 0} for l, e in out]
    return lines, round(total, 1), round(est, 1)


# ---------------------------------------------------------------- 本体


def build(refresh: bool = False) -> tuple[dict, list[str]]:
    """データを作る。

    Returns:
        (kaido.json の中身, 知らせること)
    """
    cache = Cache(RAW, refresh=refresh)
    notes: list[str] = []
    road_items = read_roads(cache)

    # 記事の座標・読み
    titles = sorted({it["title"] for items in road_items.values() for it in items if it.get("title")})
    pages = fetch_pages(titles, cache, ppprop="wikibase_item|disambiguation")
    need_wd = [p["qid"] for p in pages.values() if not p["p"] and p["qid"]]
    wd = fetch_wikidata_coords(need_wd, cache) if need_wd else {}

    prefs = load_prefs()
    pidx = PrefIndex(prefs)
    cities = CityChecker(cache)

    def pref_code(p: list[float]) -> int | None:
        return pidx.of(*p) or nearest_pref(p[0], p[1], prefs, list(range(1, 48)))

    def hint_pref(it: dict) -> int | None:
        pm = PREF_RE.match(it.get("hint", "") or "")
        return PREFS.index(pm.group(0)) if pm else None

    def locate(it: dict) -> tuple[list[float] | None, bool]:
        """記事の座標・住所の書き換え・所在地から、項目の位置と、おおよそかどうかを決める。"""
        t = it.get("title")
        hp = hint_pref(it)
        label = it["label"]
        fix = ADDRESS_FIX.get(t) if t else (ADDRESS_FIX.get(label) or ADDRESS_FIX.get(shuku_name(None, label)))
        if fix:
            p = gsi_search(fix, cache, PREF_RE.match(fix).group(0))
            if not p:
                notes.append(f"{label}：住所「{fix}」が見つかりません")
            return p, True
        if t and t in pages and not pages[t]["missing"]:
            pg = pages[t]
            p = pg["p"] or wd.get(pg["qid"])
            # 所在地と都道府県が違えば、同じ名前の別の記事（例幣使街道の境宿 → 茨城県の境町）
            if p and (not hp or pref_code(p) == hp):
                return p, False
        if it.get("hint"):
            # 所在地の市町村の中で、宿場の名前の入った住所（見つからなければ前後の宿場から探す）
            base = re.sub(r"(宿|城下)$", "", label)
            pref = PREFS[hp] if hp else ""
            for title, p in gsi_results(address_query(label, it["hint"]), cache):
                if base in title and (not pref or title.startswith(pref) or not PREF_RE.match(title)):
                    return p, True
        return None, True

    def queries(e: dict) -> list[str]:
        """記事も所在地もない宿場を住所検索で探す言葉（「根田宿」→「根田」、表示名「甲府」）。"""
        out = []
        for s in (e["name"], e["it"]["label"]):
            q = re.sub(r"(宿|城下)$", "", PAREN_RE.sub("", s)).strip()
            for v in (q, re.sub(r"^[上下南北中東西]", "", q) if len(q) >= 3 else ""):
                if v and v not in out:
                    out.append(v)
        return out

    spots = Spots()
    roads_out = []
    for r in ROADS:
        # 1. 項目ごとに、すでにある宿場か、位置を決める
        entries: list[dict] = []
        for it in road_items[r["id"]]:
            if it["kind"] == "plain":
                # 他の街道の宿場の名前（京街道の「大津」）。線を引くのにだけ使う
                hit = next((s for s in spots.list if s["n"] in (it["label"], it["label"] + "宿")), None)
                if hit:
                    entries.append({"kind": "way", "label": hit["n"], "p": hit["p"]})
                else:
                    notes.append(f"{r['n']}：「{it['label']}」がどの宿場か分からないので使いません")
                continue
            if it["kind"] == "way":
                hit = spots.find(it.get("title"), "") if it.get("title") else spots.named(it["label"], hint_pref(it))
                if not hit and it.get("title") and "宿" in it["title"]:
                    notes.append(f"{r['n']}：{it['title']} は他の街道の宿場として先に読む必要があります")
                p = hit["p"] if hit else locate(it)[0]
                if p:
                    entries.append({"kind": "way", "label": hit["n"] if hit else it["label"], "p": p})
                else:
                    notes.append(f"{r['n']}：起点・終点「{it['label']}」の位置が分からないので使いません")
                continue
            name = shuku_name(it.get("title"), it["label"])
            pg = pages.get(it.get("title"))
            title = pg["title"] if pg and not pg["missing"] else None
            e = {"kind": "shuku", "it": it, "name": name, "title": title, "p": None, "approx": True,
                 "spot": spots.find(title, name, hint=it.get("hint", ""))}
            if e["spot"]:
                e["p"] = e["spot"]["p"]
            else:
                e["p"], e["approx"] = locate(it)
            entries.append(e)

        # 2. 記事も所在地もない宿場は、前後の宿場の近くにある同じ地名を住所検索で探す
        for i, e in enumerate(entries):
            if e["p"]:
                continue
            prev = next((x["p"] for x in reversed(entries[:i]) if x["p"]), None)
            nxt = next((x["p"] for x in entries[i + 1:] if x["p"]), None)
            for q in queries(e):
                e["p"] = pick_near(gsi_results(q, cache), prev, nxt)
                if e["p"]:
                    break
            if not e["p"] and e["it"].get("hint"):
                # 今の住所に名前が残っていない宿場は、所在地の市町村の位置（おおよそ）
                hp = hint_pref(e["it"])
                e["p"] = gsi_search(e["it"]["hint"], cache, PREFS[hp] if hp else "")
                if e["p"]:
                    notes.append(f"{r['n']}：{e['name']} は今の住所に名前がないので、{e['it']['hint']}の位置にしました")
            if not e["p"]:
                notes.append(f"{r['n']}：{e['name']} の位置が分からないので載せません")

        # 3. 宿場にする（同じ名前で近くにあれば、他の街道と同じ宿場）
        members: list[dict] = []
        pts: list[list[float]] = []
        labels: list[str] = []
        for e in entries:
            if not e["p"]:
                continue
            if e["kind"] == "way":
                pts.append(e["p"])
                labels.append(e["label"])
                continue
            s = e["spot"] or spots.find(e["title"], e["name"], p=e["p"])
            if not s:
                pf = pref_code(e["p"])
                hp = hint_pref(e["it"])
                if hp and hp != pf:
                    notes.append(f"{e['name']}：所在地は{PREFS[hp]}だが、位置は{PREFS[pf]}（要確認）")
                yomi = pages[e["it"]["title"]]["y"] if e["title"] and e["title"].endswith("宿") else e["it"].get("yomi")
                got = cities.city_of(e["p"])
                s = spots.add({"n": e["name"], "y": yomi, "pf": pf, "city": got[1] if got else "",
                               "p": e["p"], "w": e["title"], "a": e["approx"], "r": []})
            if r["id"] not in s["r"]:
                s["r"].append(r["id"])
            if not members or members[-1] is not s:
                members.append(s)
                pts.append(s["p"])
                labels.append(s["n"])
        roads_out.append({"r": r, "members": members, "pts": pts, "from": labels[0], "to": labels[-1]})

    road_names = {r["id"]: r["n"] for r in ROADS}
    assign_ids(spots.list, road_names)
    spread_same_points(spots.list, notes)

    # 道筋
    g = Graph(fetch_osm(cache))
    out_roads = []
    for ro in roads_out:
        r = ro["r"]
        lines, km, est_km = road_lines(g, ro["pts"])
        out_roads.append({"id": r["id"], "n": r["n"], "g": r["g"], "w": r["w"], "from": ro["from"], "to": ro["to"],
                          "s": [s["id"] for s in ro["members"]], "km": km, "est": est_km, "lines": lines})
        # 隣り合う宿場が離れすぎていないか（位置の取り違えの見張り）
        for a, b in zip(ro["members"], ro["members"][1:]):
            d = _m(tuple(a["p"]), tuple(b["p"])) / 1000
            if d > 30:
                notes.append(f"{r['n']}：{a['n']}→{b['n']} が {d:.0f} km 離れています（要確認）")

    data = {
        "built": date.today().isoformat(),
        "source": "宿場の並び：Wikipedia（各街道のテンプレート・記事）。宿場の位置：Wikipedia・ウィキデータ・"
                  "国土地理院の住所検索。道筋：OpenStreetMap（© OpenStreetMap contributors、ODbL）",
        "scale": COORD_SCALE,
        "roads": out_roads,
        "shuku": [{k: v for k, v in s.items() if v not in (None, False) or k in ("pf",)} for s in spots.list],
    }
    return data, notes


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--refresh", action="store_true", help="保存済みの取得結果を使わずに取り直す")
    args = ap.parse_args()
    data, notes = build(args.refresh)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"書き出し: {OUT.relative_to(ROOT)}（街道 {len(data['roads'])}、宿場 {len(data['shuku'])}、"
          f"{OUT.stat().st_size // 1024} KB）", file=sys.stderr)
    for r in data["roads"]:
        print(f"  {r['n']}：宿場 {len(r['s'])}、{r['from']}→{r['to']}、{r['km']} km（推定 {r['est']} km）", file=sys.stderr)
    for n in notes:
        print("  " + n, file=sys.stderr)


if __name__ == "__main__":
    main()
