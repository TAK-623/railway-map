"""百名城・続百名城のデータ（docs/castles/data/castles.json）を作る。

日本語版ウィキペディアの「日本100名城」「続日本100名城」の一覧表から番号・城名・地方・都道府県・
市町村を読み、各城の記事から座標と読みを取得する。座標が一覧表の都道府県の範囲に入っているかは
docs/data/prefs.geojson で確かめ、入っていなければ警告を出す。

使い方:
    python scripts/build_castles.py            # 取得して作る（取得結果は raw/castles/ に保存して使い回す）
    python scripts/build_castles.py --refresh  # 保存済みの取得結果を使わず、取り直して作る

標準ライブラリだけで動く。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RAW_DIR = ROOT / "raw" / "castles"
OUT_PATH = ROOT / "docs" / "castles" / "data" / "castles.json"
PREFS_PATH = ROOT / "docs" / "data" / "prefs.geojson"

API_URL = "https://ja.wikipedia.org/w/api.php"
WIKIDATA_URL = "https://www.wikidata.org/w/api.php"
USER_AGENT = "castle-map-build/1.0 (personal hobby project)"

# (一覧の記事名, 種別 1=日本100名城 2=続日本100名城)
LISTS = [("日本100名城", 1), ("続日本100名城", 2)]
EXPECTED_COUNT = 200

# 一覧表の最初のリンクが城の記事でない番号 → 使う記事名
TITLE_OVERRIDES: dict[int, str] = {
    124: "品川台場",  # 一覧表では「品川[[台場]]」と一般の記事にリンクしている
}
# 一覧表の表記が公式の城名と違う番号 → 公式の城名（日本城郭協会）
NAME_OVERRIDES: dict[int, str] = {
    17: "金山城",  # 一覧表は「新田金山城」
    153: "多気北畠氏城館",  # 一覧表は「北畠氏館」で、リンク先は北畠神社
}
# 記事にもウィキデータにも正しい座標がない番号 → [経度, 緯度]
COORD_OVERRIDES: dict[int, list[float]] = {
    48: [136.5261, 34.5778],  # 松阪城：記事の座標が伊勢湾の上（34.7092）になっている。国土地理院の住所検索（松阪市殿町）で確認
}
# 記事から読みが取れない、または記事名の読みで公式の城名と合わない番号 → 読み（「・」で別の読みも並べられる）
YOMI_OVERRIDES: dict[int, str] = {
    1: "ねむろはんとうちゃしあとぐん",
    12: "あいづわかまつじょう・つるがじょう",
    15: "あしかがしやかた・ばんなじ",
    24: "たけだしやかた・つつじがさきやかた",
    73: "ひろしまじょう",
    86: "おおのじょう",
    94: "おおいたふないじょう",
    102: "かみのくにかつやまだて",
    107: "あきたじょう",
    124: "しながわだいば",
    138: "えちぜんおおのじょう",
    139: "さがきくによしじょう",
    143: "みのかねやまじょう",
    148: "はままつじょう",
    149: "こまきやまじょう",
    153: "たげきたばたけしじょうかん",
    156: "かまはじょう",
    162: "いずしじょう・ありこやまじょう",
    165: "やまとこおりやまじょう",
    171: "びっちゅうたかまつじょう",
    174: "おおうちしやかた・こうのみねじょう",
    178: "のしまじょう",
    184: "きいじょう・きざん",
    186: "かねだじょう",
    187: "ふくえじょう・いしだじょう",
    188: "はらじょう",
    189: "きくちじょう",
    200: "かつれんぐすく",
}
# 記事とウィキデータの座標がこれ以上離れていたら警告する（km）
COORD_GAP_KM = 1.5
# 確認済みで、警告を出さない番号
CHECKED_OK: dict[int, str] = {
    1: "海沿いで、都道府県の範囲（簡略化した境界）から少しはみ出すだけ",
    143: "ウィキデータの座標が別の場所。記事の座標（可児市兼山）が正しい",
    178: "小さな島で、都道府県の範囲（簡略化した境界）に入らないだけ",
}

PREFS = ["", "北海道", "青森県", "岩手県", "宮城県", "秋田県", "山形県", "福島県", "茨城県", "栃木県", "群馬県",
         "埼玉県", "千葉県", "東京都", "神奈川県", "新潟県", "富山県", "石川県", "福井県", "山梨県", "長野県", "岐阜県",
         "静岡県", "愛知県", "三重県", "滋賀県", "京都府", "大阪府", "兵庫県", "奈良県", "和歌山県", "鳥取県", "島根県",
         "岡山県", "広島県", "山口県", "徳島県", "香川県", "愛媛県", "高知県", "福岡県", "佐賀県", "長崎県", "熊本県",
         "大分県", "宮崎県", "鹿児島県", "沖縄県"]

# 一覧表の列：番号・城名・都道府県・市町村・スタンプ設置場所・備考
COL_NO, COL_NAME, COL_PREF, COL_CITY = 0, 1, 2, 3


# ---------------------------------------------------------------- 取得


REQUEST_INTERVAL = 1.5  # 秒。続けて問い合わせると 429（Too Many Requests）になるため


def fetch_json(params: dict, url: str = API_URL, retries: int = 4) -> dict:
    """ウィキペディア（またはウィキデータ）の API を呼んで JSON を返す。

    Args:
        params: API に渡すパラメータ（format などは自動で付ける）。
        url: API の URL。
        retries: 失敗したときに試す回数。

    Returns:
        API の応答。

    Raises:
        RuntimeError: 何度か試しても取得できなかったとき。
    """
    query = {**params, "format": "json", "formatversion": 2}
    url = url + "?" + urllib.parse.urlencode(query)
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    last: Exception | None = None
    for i in range(retries):
        time.sleep(REQUEST_INTERVAL)
        try:
            with urllib.request.urlopen(req, timeout=60) as res:
                return json.load(res)
        except urllib.error.HTTPError as e:
            last = e
            wait = e.headers.get("Retry-After", "") if e.headers else ""
            time.sleep(max(int(wait) if wait.isdigit() else 0, 5 * (i + 1)))
        except OSError as e:  # 接続エラー・タイムアウト
            last = e
            time.sleep(5 * (i + 1))
    raise RuntimeError(f"取得できませんでした（{last}）: {url[:200]}…") from last


def cached(name: str, params: dict, refresh: bool, url: str = API_URL) -> dict:
    """取得結果を raw/castles/ に保存して使い回す。

    ファイル名にはパラメータのハッシュを付けるので、取得する記事が変われば取り直す。

    Args:
        name: 保存するファイル名の頭。
        params: fetch_json に渡すパラメータ。
        refresh: True なら保存済みでも取り直す。
        url: API の URL。
    """
    key = json.dumps([url, params], sort_keys=True, ensure_ascii=False)
    digest = hashlib.sha1(key.encode()).hexdigest()[:10]
    path = RAW_DIR / f"{name}_{digest}.json"
    if path.exists() and not refresh:
        return json.loads(path.read_text(encoding="utf-8"))
    data = fetch_json(params, url)
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return data


# ---------------------------------------------------------------- 一覧表の読み取り

LINK_RE = re.compile(r"\[\[([^\[\]|]+)(?:\|([^\[\]]*))?\]\]")
ROWSPAN_RE = re.compile(r"rowspan\s*=\s*\"?(\d+)")
ATTR_RE = re.compile(r"^\s*(?:rowspan|colspan|style|nowrap|align|class|scope)\b", re.I)


def split_cell(raw: str) -> tuple[str, str]:
    """表のセル「属性|中身」を属性と中身に分ける。

    リンク [[a|b]] やテンプレート {{a|b}} の中の「|」では分けない。属性らしくないものは
    すべて中身として扱う。

    Args:
        raw: セルの文字列（先頭の「|」「!」は除いたもの）。

    Returns:
        (属性, 中身)。属性がなければ空文字。
    """
    depth = 0
    i = 0
    while i < len(raw):
        two = raw[i:i + 2]
        if two in ("[[", "{{"):
            depth += 1
            i += 2
            continue
        if two in ("]]", "}}"):
            depth = max(0, depth - 1)
            i += 2
            continue
        if raw[i] == "|" and depth == 0:
            attrs = raw[:i]
            if not attrs.strip() or ATTR_RE.match(attrs):
                return attrs, raw[i + 1:]
            return "", raw
        i += 1
    return "", raw


def parse_rows(wikitext: str):
    """記事中の表を行ごとに読み、地方名とセルの中身のリストを返す。

    rowspan で省略されたセルは、上の行の値で埋める。

    Args:
        wikitext: 記事のウィキテキスト。

    Yields:
        (地方名, セルの中身のリスト)。見出し行も含む。
    """
    region = ""
    in_table = False
    carry: dict[int, list] = {}  # 列 → [残り行数, 値]
    row: list[str] | None = None

    def finish(cells: list[str] | None):
        if cells is None:
            return None
        out: list[str] = []
        queue = list(cells)
        col = 0
        while True:
            if carry.get(col, [0])[0] > 0:
                out.append(carry[col][1])
                carry[col][0] -= 1
            elif queue:
                attrs, content = queue.pop(0)
                m = ROWSPAN_RE.search(attrs)
                if m and int(m.group(1)) > 1:
                    carry[col] = [int(m.group(1)) - 1, content]
                out.append(content)
            else:
                break
            col += 1
        return region, out

    for line in wikitext.splitlines():
        s = line.strip()
        heading = re.match(r"^==\s*([^=].*?)\s*==$", s)
        if heading:
            region = re.sub(r"地方?\s*（.*$", "", heading.group(1)).strip()
            continue
        if s.startswith("{|"):
            in_table, carry, row = True, {}, None
            continue
        if not in_table:
            continue
        if s.startswith("|}"):
            done = finish(row)
            if done:
                yield done
            in_table, row = False, None
            continue
        if s.startswith("|-"):
            done = finish(row)
            if done:
                yield done
            row = []
            continue
        if s.startswith("|+"):
            continue
        if s[:1] in ("|", "!") and row is not None:
            sep = "||" if s[0] == "|" else "!!"
            for part in s[1:].split(sep):
                row.append(list(split_cell(part)))
            continue
        if row:  # 前のセルの続きの行
            row[-1][1] += "\n" + line


def clean_text(text: str, first_line: bool = False) -> str:
    """セルの中身から表示用の文字列を作る。

    リンク・テンプレート・注釈を外す。複数行（改行・<br>・箇条書き）は「・」でつなぐ。

    Args:
        text: セルの中身。
        first_line: True なら <br> より後を捨てる（城名の下の補足を外すため）。
    """
    t = re.sub(r"<ref[^>]*/>|<ref[^>]*>.*?</ref>", "", text, flags=re.S)
    if first_line:
        t = re.split(r"<br\s*/?>", t)[0]
    else:
        t = re.sub(r"<br\s*/?>", "\n", t)
    t = LINK_RE.sub(lambda m: m.group(2) or m.group(1), t)
    for _ in range(3):  # {{nowrap|x}} {{plainlist|x}} などの入れ子を外す
        t = re.sub(r"\{\{(?:nowrap|center|small|plainlist)\|([^{}]*)\}\}", r"\1", t, flags=re.I | re.S)
    t = re.sub(r"\{\{[^{}]*\}\}", "", t)
    t = re.sub(r"'{2,}", "", t)
    parts = [re.sub(r"^[*#:\s]+", "", x).strip() for x in t.splitlines()]
    return "・".join(x for x in parts if x)


def first_link(text: str) -> str | None:
    """セルの中の最初のリンク先の記事名を返す。"""
    m = LINK_RE.search(text)
    return m.group(1).strip() if m else None


def parse_list(wikitext: str, series: int) -> list[dict]:
    """一覧の記事から城の行を読み取る。

    Args:
        wikitext: 「日本100名城」または「続日本100名城」のウィキテキスト。
        series: 1=日本100名城、2=続日本100名城。

    Returns:
        城ごとの dict（no, n, w, s, r, pref, city）のリスト。番号のない行（見出し）は含まない。
    """
    out = []
    for region, cells in parse_rows(wikitext):
        if len(cells) <= COL_CITY:
            continue
        no_text = clean_text(cells[COL_NO])
        if not no_text.isdigit():
            continue
        no = int(no_text)
        name_cell = cells[COL_NAME]
        out.append({
            "no": no,
            "n": NAME_OVERRIDES.get(no) or clean_text(name_cell, first_line=True),
            "w": TITLE_OVERRIDES.get(no) or first_link(name_cell),
            "s": series,
            "r": region,
            "pref": clean_text(cells[COL_PREF]),
            "city": clean_text(cells[COL_CITY]),
        })
    return out


# ---------------------------------------------------------------- 記事の座標・読み

YOMI_RE = re.compile(r"（\s*([ぁ-ゖー・ 　]+?)\s*[、，,）;；]")


def extract_yomi(extract: str) -> str | None:
    """記事の冒頭文「熊本城（くまもとじょう）は…」から読みを取り出す。

    Args:
        extract: 記事の冒頭の文章（プレーンテキスト）。

    Returns:
        ひらがなの読み。見つからなければ None。
    """
    m = YOMI_RE.search(extract[:200])
    if not m:
        return None
    return re.sub(r"[・ 　]", "", m.group(1)) or None


def fetch_pages(titles: list[str], refresh: bool) -> dict[str, dict]:
    """記事ごとの座標・読みを取得する。

    Args:
        titles: 記事名のリスト。
        refresh: 保存済みの取得結果を使わず取り直すか。

    Returns:
        元の記事名 → {"p": [経度, 緯度] or None, "y": 読み or None, "title": 転送後の記事名,
        "qid": ウィキデータの ID or None, "missing": 記事がないか}。
    """
    result: dict[str, dict] = {}
    batch = 20  # 冒頭文（extracts）を一度に取れる上限
    for i in range(0, len(titles), batch):
        chunk = titles[i:i + batch]
        data = cached(f"pages_{i // batch:02d}", {
            "action": "query", "titles": "|".join(chunk), "redirects": 1,
            "prop": "coordinates|extracts|pageprops", "coprimary": "primary", "colimit": "max", "ppprop": "wikibase_item",
            "exintro": 1, "explaintext": 1, "exlimit": batch,
        }, refresh)
        q = data.get("query", {})
        alias = {t: t for t in chunk}
        for key in ("normalized", "redirects"):
            for r in q.get(key, []):
                for orig, cur in list(alias.items()):
                    if cur == r["from"]:
                        alias[orig] = r["to"]
        pages = {p["title"]: p for p in q.get("pages", [])}
        for orig, cur in alias.items():
            p = pages.get(cur, {})
            co = (p.get("coordinates") or [None])[0]
            result[orig] = {
                "p": [round(co["lon"], 5), round(co["lat"], 5)] if co else None,
                "y": extract_yomi(p.get("extract", "")),
                "title": cur,
                "qid": (p.get("pageprops") or {}).get("wikibase_item"),
                "missing": "missing" in p,
            }
    return result


def fetch_wikidata_coords(qids: list[str], refresh: bool) -> dict[str, list[float]]:
    """ウィキデータの座標（P625）を取得する。

    Args:
        qids: ウィキデータの ID のリスト。
        refresh: 保存済みの取得結果を使わず取り直すか。

    Returns:
        ID → [経度, 緯度]。座標のないものは含まない。
    """
    out: dict[str, list[float]] = {}
    batch = 50
    for i in range(0, len(qids), batch):
        chunk = qids[i:i + batch]
        data = cached(f"wikidata_{i // batch:02d}", {"action": "wbgetentities", "ids": "|".join(chunk), "props": "claims"}, refresh, WIKIDATA_URL)
        for qid, ent in data.get("entities", {}).items():
            for claim in ent.get("claims", {}).get("P625", []):
                v = claim.get("mainsnak", {}).get("datavalue", {}).get("value")
                if v and claim.get("rank") != "deprecated":
                    out[qid] = [round(v["longitude"], 5), round(v["latitude"], 5)]
                    break
    return out


def distance_km(a: list[float], b: list[float]) -> float:
    """2点（[経度, 緯度]）の距離を km で返す（球面近似）。"""
    lon1, lat1, lon2, lat2 = map(math.radians, (*a, *b))
    h = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    return 6371 * 2 * math.asin(math.sqrt(h))


# ---------------------------------------------------------------- 都道府県の確認


def _in_ring(x: float, y: float, ring: list) -> bool:
    inside = False
    j = len(ring) - 1
    for i in range(len(ring)):
        xi, yi = ring[i][:2]
        xj, yj = ring[j][:2]
        if (yi > y) != (yj > y) and x < (xj - xi) * (y - yi) / (yj - yi) + xi:
            inside = not inside
        j = i
    return inside


def pref_of(lon: float, lat: float, prefs: dict) -> int | None:
    """座標が入っている都道府県のコードを返す。どこにも入らなければ None。

    Args:
        lon: 経度。
        lat: 緯度。
        prefs: prefs.geojson（MultiPolygon、properties.c が都道府県コード）。
    """
    for f in prefs["features"]:
        geom = f["geometry"]
        polys = geom["coordinates"] if geom["type"] == "MultiPolygon" else [geom["coordinates"]]
        for poly in polys:
            if _in_ring(lon, lat, poly[0]) and not any(_in_ring(lon, lat, h) for h in poly[1:]):
                return f["properties"]["c"]
    return None


# ---------------------------------------------------------------- 本体


def build(refresh: bool) -> tuple[dict, list[str]]:
    """castles.json の中身を作る。

    Returns:
        (castles.json の中身, 警告のリスト)。

    Raises:
        ValueError: 一覧の件数や都道府県名がおかしく、そのまま出力できないとき。
    """
    castles: list[dict] = []
    revs: list[str] = []
    for title, series in LISTS:
        d = cached(f"list_{series}", {"action": "parse", "page": title, "prop": "wikitext|revid", "redirects": 1}, refresh)
        castles += parse_list(d["parse"]["wikitext"], series)
        revs.append(str(d["parse"].get("revid", "")))
    castles.sort(key=lambda c: c["no"])

    nos = [c["no"] for c in castles]
    if nos != list(range(1, EXPECTED_COUNT + 1)):
        missing = sorted(set(range(1, EXPECTED_COUNT + 1)) - set(nos))
        dup = sorted({n for n in nos if nos.count(n) > 1})
        raise ValueError(f"一覧の番号がそろっていません（足りない: {missing}、重複: {dup}）")

    pages = fetch_pages(sorted({c["w"] for c in castles if c["w"]}), refresh)
    wd = fetch_wikidata_coords(sorted({p["qid"] for p in pages.values() if p.get("qid")}), refresh)
    prefs = json.loads(PREFS_PATH.read_text(encoding="utf-8"))
    warnings: list[str] = []
    out = []
    for c in castles:
        ok = c["no"] in CHECKED_OK
        # 県境の城は「福井県・滋賀県」のように並ぶので、座標が入っている方の県で数える
        codes = [PREFS.index(x) for x in c["pref"].split("・") if x in PREFS]
        if not codes or len(codes) != len(c["pref"].split("・")):
            raise ValueError(f"{c['no']} {c['n']}: 都道府県名「{c['pref']}」が読めません")
        page = pages.get(c["w"] or "", {})
        p_wiki = page.get("p")
        p_wd = wd.get(page.get("qid") or "")
        p = COORD_OVERRIDES.get(c["no"]) or p_wiki or p_wd
        if not ok and c["no"] not in COORD_OVERRIDES and p_wiki and p_wd and distance_km(p_wiki, p_wd) > COORD_GAP_KM:
            warnings.append(f"{c['no']} {c['n']}: 記事とウィキデータの座標が {distance_km(p_wiki, p_wd):.1f}km 離れています（記事 {p_wiki}、ウィキデータ {p_wd}）")
        if page.get("missing"):
            warnings.append(f"{c['no']} {c['n']}: 記事「{c['w']}」がありません")
        if not p:
            warnings.append(f"{c['no']} {c['n']}: 座標がありません（COORD_OVERRIDES に追加してください）")
            continue
        got = pref_of(p[0], p[1], prefs)
        if got in codes:
            pf = got
        else:
            pf = codes[0]
            if not ok:
                where = PREFS[got] if got else "どの都道府県の範囲にも入らない"
                warnings.append(f"{c['no']} {c['n']}: 座標が{c['pref']}ではなく{where}（{p}）")
        item = {"no": c["no"], "n": c["n"], "s": c["s"], "r": c["r"], "pf": pf, "city": c["city"], "p": p, "w": page.get("title") or c["w"]}
        if len(codes) > 1:
            item["pt"] = c["pref"]  # 表示用（県境の城）
        yomi = YOMI_OVERRIDES.get(c["no"]) or page.get("y")
        if yomi:
            item["y"] = yomi
        out.append(item)

    data = {
        "source": "ウィキペディア日本語版「日本100名城」「続日本100名城」と各城の記事（CC BY-SA 4.0）",
        "revs": revs,
        "built": time.strftime("%Y-%m-%d"),
        "castles": out,
    }
    return data, warnings


def main(argv: list[str] | None = None) -> int:
    """コマンドラインから実行する。

    Returns:
        終了コード（0=成功、1=座標が足りないなど出力できなかった）。
    """
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--refresh", action="store_true", help="保存済みの取得結果を使わず、取り直して作る")
    args = ap.parse_args(argv)
    try:
        data, warnings = build(args.refresh)
    except (ValueError, RuntimeError) as e:
        print(f"エラー: {e}", file=sys.stderr)
        return 1
    for w in warnings:
        print(f"警告: {w}", file=sys.stderr)
    if len(data["castles"]) != EXPECTED_COUNT:
        print(f"エラー: 座標のある城が {len(data['castles'])} 件しかありません", file=sys.stderr)
        return 1
    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUT_PATH.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    yomi = sum(1 for c in data["castles"] if "y" in c)
    print(f"{OUT_PATH.relative_to(ROOT)} に {len(data['castles'])} 件を書き出しました（読みあり {yomi} 件、警告 {len(warnings)} 件）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
