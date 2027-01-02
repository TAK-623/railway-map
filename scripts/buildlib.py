"""地点のマップ（百名城・道の駅など）のデータを作るスクリプトで共通に使う部品。

ウィキペディア・ウィキデータの取得（取得結果の保存と使い回し）、読みの取り出し、
距離の計算、座標が入っている都道府県の判定。標準ライブラリだけで動く。
"""

from __future__ import annotations

import hashlib
import io
import json
import math
import re
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PREFS_PATH = ROOT / "docs" / "data" / "prefs.geojson"

WIKIPEDIA_API = "https://ja.wikipedia.org/w/api.php"
WIKIDATA_API = "https://www.wikidata.org/w/api.php"
OVERPASS_API = "https://overpass-api.de/api/interpreter"
USER_AGENT = "railway-map-build/1.0 (personal hobby project)"
REQUEST_INTERVAL = 1.5  # 秒。続けて問い合わせると 429（Too Many Requests）になるため

PREFS = ["", "北海道", "青森県", "岩手県", "宮城県", "秋田県", "山形県", "福島県", "茨城県", "栃木県", "群馬県",
         "埼玉県", "千葉県", "東京都", "神奈川県", "新潟県", "富山県", "石川県", "福井県", "山梨県", "長野県", "岐阜県",
         "静岡県", "愛知県", "三重県", "滋賀県", "京都府", "大阪府", "兵庫県", "奈良県", "和歌山県", "鳥取県", "島根県",
         "岡山県", "広島県", "山口県", "徳島県", "香川県", "愛媛県", "高知県", "福岡県", "佐賀県", "長崎県", "熊本県",
         "大分県", "宮崎県", "鹿児島県", "沖縄県"]


# ---------------------------------------------------------------- 取得


def fetch_bytes(url: str, retries: int = 4, user_agent: str = USER_AGENT) -> bytes:
    """URL の中身を取得する。

    Args:
        url: 取得する URL。
        retries: 失敗したときに試す回数。
        user_agent: 名乗る User-Agent。

    Returns:
        取得した中身。

    Raises:
        RuntimeError: 何度か試しても取得できなかったとき。
    """
    req = urllib.request.Request(url, headers={"User-Agent": user_agent})
    last: Exception | None = None
    for i in range(retries):
        time.sleep(REQUEST_INTERVAL)
        try:
            with urllib.request.urlopen(req, timeout=60) as res:
                return res.read()
        except urllib.error.HTTPError as e:
            last = e
            if e.code == 404:
                break
            wait = e.headers.get("Retry-After", "") if e.headers else ""
            time.sleep(max(int(wait) if wait.isdigit() else 0, 5 * (i + 1)))
        except OSError as e:  # 接続エラー・タイムアウト
            last = e
            time.sleep(5 * (i + 1))
    raise RuntimeError(f"取得できませんでした（{last}）: {url[:200]}…") from last


def fetch_overpass(query: str, retries: int = 6, user_agent: str = USER_AGENT, timeout: int = 400) -> bytes:
    """Overpass API（OpenStreetMap の検索）に問い合わせる。

    混んでいると 502・504・429 で断られたり、返事が来ないまま時間切れになったりするので、
    間をあけて取り直す。

    Args:
        query: Overpass QL の問い合わせ。
        retries: 試す回数。
        user_agent: 名乗る User-Agent。
        timeout: 返事を待つ秒数。

    Returns:
        応答（JSON のバイト列）。

    Raises:
        RuntimeError: 何度か試しても取得できなかったとき。
    """
    data = urllib.parse.urlencode({"data": query}).encode()
    last: Exception | None = None
    for i in range(retries):
        req = urllib.request.Request(OVERPASS_API, data=data, headers={"User-Agent": user_agent})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as res:
                return res.read()
        except urllib.error.HTTPError as e:
            last = e
            if e.code == 400:  # 問い合わせの書き方の誤り。取り直しても同じ
                break
        except OSError as e:  # 接続エラー・タイムアウト
            last = e
        time.sleep(20 * (i + 1))
    raise RuntimeError(f"Overpass から取得できませんでした（{last}）: {query[:120]}…") from last


def fetch_json(params: dict, url: str = WIKIPEDIA_API, retries: int = 4, user_agent: str = USER_AGENT) -> dict:
    """ウィキペディア（またはウィキデータ）の API を呼んで JSON を返す。

    Args:
        params: API に渡すパラメータ（format などは自動で付ける）。
        url: API の URL。
        retries: 失敗したときに試す回数。
        user_agent: 名乗る User-Agent。
    """
    query = {**params, "format": "json", "formatversion": 2}
    return json.loads(fetch_bytes(url + "?" + urllib.parse.urlencode(query), retries, user_agent))


class Cache:
    """取得結果を raw/<名前>/ に保存して使い回す。

    ファイル名にはパラメータのハッシュを付けるので、取得する内容が変われば取り直す。
    """

    def __init__(self, raw_dir: Path, refresh: bool = False, user_agent: str = USER_AGENT):
        """
        Args:
            raw_dir: 保存先のフォルダ。
            refresh: True なら保存済みでも取り直す。
            user_agent: 名乗る User-Agent。
        """
        self.raw_dir = raw_dir
        self.refresh = refresh
        self.user_agent = user_agent

    def _path(self, name: str, key: object, suffix: str) -> Path:
        digest = hashlib.sha1(json.dumps(key, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:10]
        return self.raw_dir / f"{name}_{digest}{suffix}"

    def json(self, name: str, params: dict, url: str = WIKIPEDIA_API) -> dict:
        """API の応答を、保存済みならそれを、なければ取得して返す。"""
        path = self._path(name, [url, params], ".json")
        if path.exists() and not self.refresh:
            return json.loads(path.read_text(encoding="utf-8"))
        data = fetch_json(params, url, user_agent=self.user_agent)
        self.raw_dir.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        return data

    def url_json(self, name: str, url: str) -> dict:
        """URL の JSON を、保存済みならそれを、なければ取得して返す（ウィキメディア以外の API 用）。"""
        return json.loads(self.file(name, url, ".json"))

    def overpass(self, name: str, query: str) -> dict:
        """Overpass API（OpenStreetMap の検索）の応答を、保存済みならそれを、なければ取得して返す。"""
        path = self._path(name, query, ".json")
        if path.exists() and not self.refresh:
            return json.loads(path.read_text(encoding="utf-8"))
        raw = fetch_overpass(query, user_agent=self.user_agent)
        data = json.loads(raw)
        if data.get("remark"):  # サーバー側の時間切れなど。途中までの結果は保存しない
            raise RuntimeError(f"Overpass の応答に注意書きがあります: {data['remark'][:200]}")
        self.raw_dir.mkdir(parents=True, exist_ok=True)
        path.write_bytes(raw)
        return data

    def file(self, name: str, url: str, suffix: str) -> bytes:
        """ファイルを、保存済みならそれを、なければ取得して返す。"""
        path = self._path(name, url, suffix)
        if path.exists() and not self.refresh:
            return path.read_bytes()
        data = fetch_bytes(url, user_agent=self.user_agent)
        self.raw_dir.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return data


# ---------------------------------------------------------------- ウィキペディア・ウィキデータ

YOMI_RE = re.compile(r"（\s*([ぁ-ゖー・ 　]+?)\s*[、，,）;；]")


def extract_yomi(extract: str, pattern: re.Pattern = YOMI_RE) -> str | None:
    """記事の冒頭文「熊本城（くまもとじょう）は…」から読みを取り出す。

    Args:
        extract: 記事の冒頭の文章（プレーンテキスト）。
        pattern: 読みを取り出す正規表現（グループ1が読み）。

    Returns:
        読み（中黒と空白は除く）。見つからなければ None。
    """
    m = pattern.search(extract[:200])
    if not m:
        return None
    return re.sub(r"[・ 　]", "", m.group(1)) or None


def fetch_pages(titles: list[str], cache: Cache, pattern: re.Pattern = YOMI_RE,
                ppprop: str = "wikibase_item") -> dict[str, dict]:
    """記事ごとの座標・読みを取得する。

    Args:
        titles: 記事名のリスト。
        cache: 取得結果の保存先。
        pattern: 読みを取り出す正規表現。
        ppprop: 取得するページの属性（"wikibase_item|disambiguation" なら曖昧さ回避かもわかる）。

    Returns:
        元の記事名 → {"p": [経度, 緯度] or None, "y": 読み or None, "title": 転送後の記事名,
        "qid": ウィキデータの ID or None, "missing": 記事がないか, "disambig": 曖昧さ回避のページか}。
    """
    result: dict[str, dict] = {}
    batch = 20  # 冒頭文（extracts）を一度に取れる上限
    for i in range(0, len(titles), batch):
        chunk = titles[i:i + batch]
        data = cache.json(f"pages_{i // batch:02d}", {
            "action": "query", "titles": "|".join(chunk), "redirects": 1,
            "prop": "coordinates|extracts|pageprops", "coprimary": "primary", "colimit": "max", "ppprop": ppprop,
            "exintro": 1, "explaintext": 1, "exlimit": batch,
        })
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
                "y": extract_yomi(p.get("extract", ""), pattern),
                "title": cur,
                "qid": (p.get("pageprops") or {}).get("wikibase_item"),
                "missing": "missing" in p,
                "disambig": "disambiguation" in (p.get("pageprops") or {}),
            }
    return result


def claim_coord(entity: dict) -> list[float] | None:
    """ウィキデータの項目の座標（P625）。非推奨のものは使わない。"""
    for claim in entity.get("claims", {}).get("P625", []):
        v = claim.get("mainsnak", {}).get("datavalue", {}).get("value")
        if v and claim.get("rank") != "deprecated":
            return [round(v["longitude"], 5), round(v["latitude"], 5)]
    return None


def fetch_wikidata_entities(qids: list[str], cache: Cache, props: str = "claims", name: str = "wikidata",
                            extra: dict | None = None) -> dict[str, dict]:
    """ウィキデータの項目を50件ずつ取得する。

    Args:
        qids: ウィキデータの ID のリスト。
        cache: 取得結果の保存先。
        props: 取得する内容（wbgetentities の props）。
        name: 保存するファイル名の頭。
        extra: wbgetentities に足すパラメータ（languages など）。

    Returns:
        ID → 項目。
    """
    out: dict[str, dict] = {}
    batch = 50
    for i in range(0, len(qids), batch):
        chunk = qids[i:i + batch]
        data = cache.json(f"{name}_{i // batch:02d}",
                          {"action": "wbgetentities", "ids": "|".join(chunk), "props": props, **(extra or {})},
                          WIKIDATA_API)
        out.update(data.get("entities", {}))
    return out


def fetch_wikidata_coords(qids: list[str], cache: Cache) -> dict[str, list[float]]:
    """ウィキデータの座標（P625）を取得する。

    Returns:
        ID → [経度, 緯度]。座標のないものは含まない。
    """
    out = {}
    for qid, ent in fetch_wikidata_entities(qids, cache).items():
        p = claim_coord(ent)
        if p:
            out[qid] = p
    return out


# ---------------------------------------------------------------- 距離・都道府県


def distance_km(a: list[float], b: list[float]) -> float:
    """2点（[経度, 緯度]）の距離を km で返す（球面近似）。"""
    lon1, lat1, lon2, lat2 = map(math.radians, (*a, *b))
    h = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    return 6371 * 2 * math.asin(math.sqrt(h))


def load_prefs() -> dict:
    """都道府県の境界（docs/data/prefs.geojson）。"""
    return json.loads(PREFS_PATH.read_text(encoding="utf-8"))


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


class PrefIndex:
    """座標が入っている都道府県を、たくさんの点について速く調べる（外枠の四角で先に絞る）。"""

    def __init__(self, prefs: dict):
        """
        Args:
            prefs: prefs.geojson（MultiPolygon、properties.c が都道府県コード）。
        """
        self.polys = []
        for f in prefs["features"]:
            geom = f["geometry"]
            polys = geom["coordinates"] if geom["type"] == "MultiPolygon" else [geom["coordinates"]]
            for poly in polys:
                xs = [q[0] for q in poly[0]]
                ys = [q[1] for q in poly[0]]
                self.polys.append((min(xs), min(ys), max(xs), max(ys), poly, f["properties"]["c"]))

    def of(self, lon: float, lat: float) -> int | None:
        """都道府県コード。どこにも入らなければ None。"""
        for x0, y0, x1, y1, poly, c in self.polys:
            if x0 <= lon <= x1 and y0 <= lat <= y1:
                if _in_ring(lon, lat, poly[0]) and not any(_in_ring(lon, lat, h) for h in poly[1:]):
                    return c
        return None


def nearest_pref(lon: float, lat: float, prefs: dict, codes: list[int], max_km: float = 5) -> int | None:
    """どの都道府県にも入らない海沿い・島の地点を、近くの都道府県に寄せる。

    簡略化した境界からはみ出しただけの地点のため。codes の中で、境界の頂点が max_km 以内にある
    都道府県のうち一番近いものを返す。なければ None。
    """
    best, best_d = None, max_km
    for f in prefs["features"]:
        c = f["properties"]["c"]
        if c not in codes:
            continue
        geom = f["geometry"]
        polys = geom["coordinates"] if geom["type"] == "MultiPolygon" else [geom["coordinates"]]
        for poly in polys:
            for x, y, *_ in poly[0]:
                d = distance_km([lon, lat], [x, y])
                if d < best_d:
                    best, best_d = c, d
    return best


# ---------------------------------------------------------------- Excel

NS = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}


def _col(ref: str) -> int:
    """"C12" → 2（0から数える列番号）"""
    n = 0
    for ch in re.match(r"[A-Z]+", ref).group(0):
        n = n * 26 + ord(ch) - 64
    return n - 1


def read_xlsx_rows(data: bytes, sheet: int = 0) -> list[list[str]]:
    """Excel ファイル（.xlsx）のシートを、文字列の行のリストで返す。

    Args:
        data: .xlsx ファイルの中身。
        sheet: 何枚目のシートか（0から数える）。
    """
    z = zipfile.ZipFile(io.BytesIO(data))
    shared: list[str] = []
    if "xl/sharedStrings.xml" in z.namelist():
        for si in ET.fromstring(z.read("xl/sharedStrings.xml")).findall("m:si", NS):
            # ふりがな（rPh）の中の t は含めない
            ts = si.findall("m:t", NS) + si.findall("m:r/m:t", NS)
            shared.append("".join(t.text or "" for t in ts))
    sheets = sorted((n for n in z.namelist() if re.fullmatch(r"xl/worksheets/sheet\d+\.xml", n)),
                    key=lambda n: int(re.search(r"\d+", n.rsplit("/", 1)[1]).group()))
    rows: list[list[str]] = []
    for row in ET.fromstring(z.read(sheets[sheet])).iter(f"{{{NS['m']}}}row"):
        cells: dict[int, str] = {}
        for c in row.findall("m:c", NS):
            t = c.get("t")
            if t == "inlineStr":
                val = "".join(x.text or "" for x in c.iter(f"{{{NS['m']}}}t"))
            else:
                v = c.find("m:v", NS)
                val = "" if v is None or v.text is None else v.text
                if t == "s" and val:
                    val = shared[int(val)]
            cells[_col(c.get("r"))] = val
        if cells:
            rows.append([cells.get(i, "") for i in range(max(cells) + 1)])
    return rows
