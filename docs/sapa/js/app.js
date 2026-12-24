// SA・PAマップ（画面の仕組みは common/spotmap.js、記録は common/spotstore.js）
import { createSpotStore } from "../../common/spotstore.js?v=__V__";
import { startSpotMap } from "../../common/spotmap.js?v=__V__";
import { $, esc, PREFS } from "../../common/ui.js?v=__V__";

// 記録：visits[ID] = { n: 名前, d: 行った日, memo, photos?, t, del? }
// ID は "<都道府県コード2桁>-<名前>"（例："14-海老名SA"）。上り・下りで分かれている所もまとめて1か所
const store = createSpotStore({
  storageKey: "sapa.records.v1",
  pathField: "sapaPath",
  defaultPath: "sapa.json",
  message: "SA・PAの記録を更新",
  kind: "sapa",
});

const count = (xs) => xs.filter((s) => store.isVisited(s.id)).length;
const ofKind = (xs, k) => xs.filter((s) => s.k === k);
const where = (s) => `${PREFS[s.pf]} ${s.city || ""}`.trim();

startSpotMap({
  store,
  dataUrl: "data/sapa.json?v=__V__",
  triviaUrl: "data/trivia.json?v=__V__",
  // { id, n: 名前（例：海老名SA）, k: "SA"|"PA", pf: 都道府県コード, city, p: [経度, 緯度], r?: 路線名, w?: 記事名 }
  items: (data) => data.spots,
  // 地方 → 都道府県（北海道・沖縄は都道府県を挟まない）
  groups: (data, items) => data.regions.map((r) => ({
    key: r.n,
    label: r.n,
    items: items.filter((s) => r.pf.includes(s.pf)),
    children: r.pf.length > 1
      ? r.pf.map((pf) => ({ key: `pf${pf}`, label: PREFS[pf], items: items.filter((s) => s.pf === pf) }))
      : undefined,
  })),
  sourceHtml: (data) =>
    `SA・PAの名前と位置：${esc(data.source)}（${esc(data.built)}取得）。` +
    `高速道路の近くにあるものを選ぶのに、${esc(data.lines)}を使いました。` +
    "上り・下りなどで分かれている施設は、まとめて1か所にしています。" +
    "首都高・阪神高速などの都市高速、無料の自動車専用道路、京葉道路・第二神明などの有料道路のSA・PAも含みます。" +
    "OpenStreetMap にもウィキデータにも名前が入っていない施設は載っていません。" +
    "地図を引いた状態では、名前が重なる所は SA を優先して出し、ほかは拡大すると出ます。背景地図：地理院タイル。",
  attribution: 'SA・PAの位置：<a href="https://www.openstreetmap.org/copyright" target="_blank">© OpenStreetMap contributors</a>',
  unit: "か所",
  exportName: "sapa-map",
  labelZoom: 6,
  // 引いた地図では名前が重なるので、重ならない分だけ出す（SA を先に）
  labelCollide: true,
  labelPriority: (s) => (s.k === "SA" ? 0 : 1),
  filters: [
    { label: "すべて" },
    { label: "SA", test: (s) => s.k === "SA", expr: ["==", ["get", "k"], "SA"] },
    { label: "PA", test: (s) => s.k === "PA", expr: ["==", ["get", "k"], "PA"] },
  ],
  featureProps: (s) => ({ k: s.k }),
  paint: (v) => {
    const sa = ["==", ["get", "k"], "SA"];
    return {
      "circle-radius": ["interpolate", ["linear"], ["zoom"], 4, ["case", sa, 3.8, 2.8], 10, ["case", sa, 8.5, 6.5]],
      "circle-color": ["case", v, "#e4572e", "#ffffff"],
      "circle-stroke-color": ["case", v, "#ffffff", sa, "#1a7f37", "#24292f"],
      "circle-stroke-width": ["case", v, 1.4, 1.8],
    };
  },
  summary: (items) => {
    const sa = ofKind(items, "SA");
    const pa = ofKind(items, "PA");
    return `行った所 <b>${count(items)}</b> / ${items.length}　SA <b>${count(sa)}</b> / ${sa.length}・PA <b>${count(pa)}</b> / ${pa.length}`;
  },
  badge: (s) => `<span class="badge ${s.k.toLowerCase()}">${s.k}</span>`,
  popupLines: (s) => [esc(s.r || ""), esc(where(s))].filter(Boolean).join("<br>"),
  popupLinks: (s) => (s.w
    ? `<a href="https://ja.wikipedia.org/wiki/${encodeURIComponent(s.w)}" target="_blank" rel="noopener">Wikipedia で見る</a>`
    : ""),
  rowHint: (s) => s.r || s.city,
  // 記録タブと検索で使う（路線名でも探せるように入れる）
  place: (s) => `${where(s)}${s.r ? `・${s.r}` : ""}`,
  searchHint: (s) => `${s.r ? `${s.r}・` : ""}${PREFS[s.pf]}`,
  statSub: (xs) => {
    const sa = ofKind(xs, "SA");
    const pa = ofKind(xs, "PA");
    return `SA ${count(sa)} / ${sa.length}・PA ${count(pa)} / ${pa.length}`;
  },
  extraStats: (bar, visitedCount, items) => ["SA", "PA"].map((k) => {
    const xs = ofKind(items, k);
    return bar(k, visitedCount(xs), xs.length);
  }),
}).catch((e) => {
  $("#loading").textContent = "読み込みに失敗しました：" + e.message;
  console.error(e);
});
