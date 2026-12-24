// 旧街道マップ（画面の仕組みは common/spotmap.js、記録は common/spotstore.js）
// 宿場は百名城・道の駅と同じく「行った」を記録する。街道は国道マップと同じく、選ぶと道筋を太く表示する。
import { createSpotStore } from "../../common/spotstore.js?v=__V__";
import { startSpotMap, triviaFor } from "../../common/spotmap.js?v=__V__";
import { showTriviaBanner } from "../../common/trivia.js?v=__V__";
import { $, esc, PREFS } from "../../common/ui.js?v=__V__";
import { fitPadding } from "../../common/basemap.js?v=__V__";

const COLOR_ROAD = "#9a6b3f";
const COLOR_SEL = "#1f6feb";
const OSM_LINK = '<a href="https://www.openstreetmap.org/copyright" target="_blank">© OpenStreetMap contributors</a>';
const NONE = ["==", ["get", "r"], ""]; // 何にも当てはまらない filter

// 記録：visits[ID] = { n: 宿場名, d: 行った日, memo, photos?, t, del? }
// ID は "<都道府県コード2桁>-<宿場名>"（例："22-掛川宿"）。2つの街道が通る宿場も1か所
const store = createSpotStore({
  storageKey: "kaido.records.v1",
  pathField: "kaidoPath",
  defaultPath: "kaido.json",
  message: "旧街道の記録を更新",
  kind: "kaido",
});

let data;
let map;
let popup;
let selected = null;
const roadById = new Map(); // 街道の ID → 街道
const bounds = new Map(); // 街道の ID → [西, 南, 東, 北]
let lineFeatures = [];

const count = (xs) => xs.filter((s) => store.isVisited(s.id)).length;
const where = (s) => `${PREFS[s.pf]} ${s.city || ""}`.trim();
const roadsOf = (s) => s.r.map((id) => roadById.get(id));
const fromTo = (r) => `${r.from}→${r.to}`;

/** 差分の整数で入っている線をほどき、地図の地物にする（あわせて街道ごとの範囲を出す） */
function decodeLines(d) {
  const out = [];
  for (const r of d.roads) {
    const b = [180, 90, -180, -90];
    for (const l of r.lines) {
      const coords = [];
      let x = 0;
      let y = 0;
      for (let i = 0; i < l.c.length; i += 2) {
        x += l.c[i];
        y += l.c[i + 1];
        const p = [x / d.scale, y / d.scale];
        coords.push(p);
        if (p[0] < b[0]) b[0] = p[0];
        if (p[1] < b[1]) b[1] = p[1];
        if (p[0] > b[2]) b[2] = p[0];
        if (p[1] > b[3]) b[3] = p[1];
      }
      out.push({ type: "Feature", properties: { r: r.id, e: l.e }, geometry: { type: "LineString", coordinates: coords } });
    }
    bounds.set(r.id, b);
  }
  return out;
}

// ---------------- 地図の街道の線 ----------------

function addRoadLayers(m) {
  map = m;
  map.addSource("kd", { type: "geojson", data: { type: "FeatureCollection", features: lineFeatures } });
  const real = ["==", ["get", "e"], 0];
  const est = ["==", ["get", "e"], 1];
  const width = (a, b, c) => ["interpolate", ["linear"], ["zoom"], 4, a, 8, b, 12, c];
  map.addLayer({
    id: "kd-all", type: "line", source: "kd", filter: real,
    layout: { "line-cap": "round", "line-join": "round" },
    paint: { "line-color": COLOR_ROAD, "line-opacity": 0.75, "line-width": width(1, 1.8, 3) },
  });
  map.addLayer({
    id: "kd-all-est", type: "line", source: "kd", filter: est,
    paint: { "line-color": COLOR_ROAD, "line-opacity": 0.6, "line-width": width(1, 1.5, 2.5), "line-dasharray": [2, 2] },
  });
  map.addLayer({
    id: "kd-sel-casing", type: "line", source: "kd", filter: NONE,
    layout: { "line-cap": "round", "line-join": "round" },
    paint: { "line-color": "#ffffff", "line-width": width(4.5, 6.5, 9) },
  });
  map.addLayer({
    id: "kd-sel", type: "line", source: "kd", filter: NONE,
    layout: { "line-cap": "round", "line-join": "round" },
    paint: { "line-color": COLOR_SEL, "line-width": width(2.5, 4, 6) },
  });
  map.addLayer({
    id: "kd-sel-est", type: "line", source: "kd", filter: NONE,
    paint: { "line-color": COLOR_SEL, "line-width": width(2, 3, 4), "line-dasharray": [2, 1.5] },
  });
  // タップしやすいように、見えない太い線を重ねる
  map.addLayer({
    id: "kd-hit", type: "line", source: "kd",
    paint: { "line-color": "#000000", "line-opacity": 0, "line-width": 14 },
  });
  map.on("mouseenter", "kd-hit", () => { map.getCanvas().style.cursor = "pointer"; });
  map.on("mouseleave", "kd-hit", () => { map.getCanvas().style.cursor = ""; });
  const want = decodeURIComponent(location.hash.slice(1));
  if (roadById.has(want)) select(want, { fit: true });
}

/** 宿場のない所をタップしたとき：街道の線なら、その街道を選ぶ */
function onMapClickEmpty(e) {
  const pad = 8;
  const box = [[e.point.x - pad, e.point.y - pad], [e.point.x + pad, e.point.y + pad]];
  const ids = [...new Set(map.queryRenderedFeatures(box, { layers: ["kd-hit"] }).map((f) => f.properties.r))]
    .filter((id) => roadById.has(id));
  if (!ids.length) return;
  if (ids.length === 1) {
    select(ids[0]);
    return;
  }
  // 重なっている所（千住〜宇都宮の日光道中と奥州道中など）では、どの街道かを選んでもらう
  const html = `<div class="pop"><h4>どの街道を表示しますか</h4><div class="choices">${ids
    .map((id) => `<button type="button" data-road="${esc(id)}">${esc(roadById.get(id).n)}<span class="hint">（${esc(fromTo(roadById.get(id)))}）</span></button>`)
    .join("")}</div></div>`;
  popup?.remove();
  popup = new maplibregl.Popup({ maxWidth: "300px" }).setLngLat(e.lngLat).setHTML(html).addTo(map);
}

/**
 * 街道を選んで強調する。
 * @param {string|null} id 街道の ID（null で選ぶのをやめる）
 * @param {{fit?: boolean, keepPanel?: boolean}} [o] fit: その街道の全体が入るように地図を動かす。
 *   keepPanel: スマホでもパネルを閉じない（一覧で街道を開いたとき。続けて宿場を見るため）
 */
function select(id, { fit = false, keepPanel = false } = {}) {
  selected = id;
  if (map?.getLayer("kd-sel")) {
    const f = id ? ["==", ["get", "r"], id] : NONE;
    map.setFilter("kd-sel-casing", id ? ["all", ["==", ["get", "e"], 0], f] : NONE);
    map.setFilter("kd-sel", id ? ["all", ["==", ["get", "e"], 0], f] : NONE);
    map.setFilter("kd-sel-est", id ? ["all", ["==", ["get", "e"], 1], f] : NONE);
  }
  const chip = $("#sel-chip");
  if (id) {
    const r = roadById.get(id);
    $("span", chip).textContent = `${r.n}（${fromTo(r)}）`;
    chip.hidden = false;
    history.replaceState(null, "", `#${encodeURIComponent(id)}`);
    showTriviaBanner(triviaFor(id));
    if (fit) fitRoad(id, keepPanel);
  } else {
    chip.hidden = true;
    showTriviaBanner(null);
    history.replaceState(null, "", location.pathname + location.search);
  }
}

function fitRoad(id, keepPanel = false) {
  const b = bounds.get(id);
  if (!b || !map) return;
  if (!keepPanel && window.innerWidth <= 760) $("#panel").classList.add("collapsed");
  // 上に選んだ街道の名札が出るので、その分だけ上の余白を足す
  const pad = fitPadding();
  map.fitBounds([[b[0], b[1]], [b[2], b[3]]], { padding: { ...pad, top: pad.top + 44 }, maxZoom: 12, duration: 600 });
}

// 「この街道を表示」（ふきだし）と、重なっている所の選択
document.addEventListener("click", (ev) => {
  const b = ev.target.closest("[data-road]");
  if (!b) return;
  ev.preventDefault();
  popup?.remove();
  // 宿場のふきだしから選んだときも、街道が隠れないようにふきだしを閉じる
  b.closest(".maplibregl-popup")?.querySelector(".maplibregl-popup-close-button")?.click();
  select(b.dataset.road, { fit: true });
});
$("#sel-chip button").onclick = () => select(null);

// ---------------- 宿場 ----------------

const nth = (s, r) => r.s.indexOf(s.id) + 1;

startSpotMap({
  store,
  dataUrl: "data/kaido.json?v=__V__",
  triviaUrl: "data/trivia.json?v=__V__",
  // shuku: { id, n: 宿場名, y?: 読み, pf: 都道府県コード, city, p: [経度, 緯度], w?: 記事名, a?: 位置がおおよそ, r: [街道の ID] }
  // roads: { id, n: 街道名, g: 1 なら五街道, w: 記事名, from, to, s: [宿場の ID（並び順）], km, est, lines }
  items: (d) => {
    data = d;
    d.roads.forEach((r) => roadById.set(r.id, r));
    lineFeatures = decodeLines(d);
    return d.shuku;
  },
  // 五街道・脇往還 → 街道（中の宿場は街道の並び順）
  groups: (d, items) => {
    const byId = new Map(items.map((s) => [s.id, s]));
    return [1, 0].map((g) => {
      const roads = d.roads.filter((r) => r.g === g);
      const children = roads.map((r) => ({ key: r.id, label: r.n, items: r.s.map((id) => byId.get(id)).filter(Boolean) }));
      return { key: `g${g}`, label: g ? "五街道" : "脇往還", items: [...new Set(children.flatMap((c) => c.items))], children };
    });
  },
  sourceHtml: (d) =>
    `宿場の並びは、Wikipedia の各街道のテンプレート・記事（${esc(d.built)}時点）から作りました。` +
    "宿場の位置は Wikipedia・ウィキデータの座標、なければ国土地理院の住所検索で探しました（ふきだしに「おおよそ」と出るもの）。" +
    `街道の道筋は ${OSM_LINK} の旧街道のルートから、宿場と宿場の間ごとに探しました。` +
    "OpenStreetMap に道筋がない区間（水戸街道・奥州街道の白河以北・西国街道・薩摩街道・唐津街道など）は、宿場を直線で結んだ推定の線（点線）です。" +
    "西日本の街道も、一覧では「脇往還」に入れています。" +
    "間の宿は数えていません。北国街道は高田まで（松代道は含まない）、長崎街道は塩田道を含まず、薩摩街道は出水筋だけ、唐津街道は小倉から唐津までです。背景地図：地理院タイル。",
  attribution: `道筋：${OSM_LINK}`,
  unit: "宿",
  exportName: "kaido-map",
  labelZoom: 8,
  labelCollide: true,
  filters: [
    { label: "すべて" },
    { label: "五街道", test: (s) => roadsOf(s).some((r) => r.g === 1), expr: ["==", ["get", "g5"], 1], group: (k) => k === "g1" },
    { label: "脇往還", test: (s) => roadsOf(s).some((r) => r.g === 0), expr: ["==", ["get", "g0"], 1], group: (k) => k === "g0" },
  ],
  featureProps: (s) => ({ g5: roadsOf(s).some((r) => r.g === 1) ? 1 : 0, g0: roadsOf(s).some((r) => r.g === 0) ? 1 : 0 }),
  summary: (items) => {
    const g5 = items.filter((s) => roadsOf(s).some((r) => r.g === 1));
    const g0 = items.filter((s) => roadsOf(s).some((r) => r.g === 0));
    return `行った宿場 <b>${count(items)}</b> / ${items.length}　五街道 <b>${count(g5)}</b> / ${g5.length}・脇往還 <b>${count(g0)}</b> / ${g0.length}`;
  },
  popupLines: (s) =>
    `${s.y ? `${esc(s.y)}<br>` : ""}${esc(where(s))}` +
    `<br>${roadsOf(s).map((r) => `${esc(r.n)}の${nth(s, r)}番目`).join("・")}` +
    (s.a ? '<br><span class="approx">地図の位置はおおよそです</span>' : "") +
    `<div class="roads">${roadsOf(s).map((r) => `<button type="button" class="small" data-road="${esc(r.id)}">${esc(r.n)}を表示</button>`).join("")}</div>`,
  popupLinks: (s) => (s.w ? `<a href="https://ja.wikipedia.org/wiki/${encodeURIComponent(s.w)}" target="_blank" rel="noopener">Wikipedia で見る</a>` : ""),
  rowHint: (s) => where(s),
  place: (s) => where(s),
  searchText: (s) => roadsOf(s).map((r) => r.n).join(""),
  searchHint: (s) => `${roadsOf(s).map((r) => r.n).join("・")}・${PREFS[s.pf]}`,
  groupStatsTitle: "街道ごと",
  statChildren: true,
  prefNote: "",
  onMapLoad: addRoadLayers,
  onMapClickEmpty,
  // 豆知識の「地図で見る」で街道（go.r）を選ぶ
  onTriviaGo: (g, { fit }) => {
    if (g.r && roadById.has(g.r)) select(g.r, { fit });
  },
  onGroupToggle: (key, open) => {
    if (open && roadById.has(key)) select(key, { fit: true, keepPanel: true });
  },
}).catch((e) => {
  $("#loading").textContent = "読み込みに失敗しました：" + e.message;
  console.error(e);
});

