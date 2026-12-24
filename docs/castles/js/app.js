// 日本100名城・続日本100名城マップ（画面の仕組みは common/spotmap.js、記録は common/spotstore.js）
import { createSpotStore } from "../../common/spotstore.js?v=__V__";
import { startSpotMap } from "../../common/spotmap.js?v=__V__";
import { $, esc, PREFS } from "../../common/ui.js?v=__V__";

const SERIES_SHORT = { 1: "100名城", 2: "続100名城" };
const SERIES_NAME = { 1: "日本100名城", 2: "続日本100名城" };

// 記録：visits[番号] = { n: 城名, d: 行った日, memo, photos?, t, del? }
const store = createSpotStore({
  storageKey: "castlemap.records.v1",
  pathField: "castlesPath",
  defaultPath: "castles.json",
  message: "百名城の記録を更新",
  kind: "castles",
});

const prefText = (c) => c.pt || PREFS[c.pf]; // 県境の城は「福井県・滋賀県」
const ofSeries = (xs, s) => xs.filter((c) => c.s === s);
const count = (xs) => xs.filter((c) => store.isVisited(c.id)).length;

startSpotMap({
  store,
  dataUrl: "data/castles.json?v=__V__",
  triviaUrl: "data/trivia.json?v=__V__",
  // { no, n: 城名, y: 読み, s: 1|2, r: 地方, pf: 都道府県コード, pt?: 県境の城の都道府県, city, p: [経度, 緯度], w: 記事名 }
  items: (data) => data.castles.map((c) => ({ ...c, id: String(c.no) })),
  groups: (data, items) => {
    const regions = [...new Set(items.map((c) => c.r))];
    return regions.map((r) => ({ key: r, label: r, items: items.filter((c) => c.r === r) }));
  },
  sourceHtml: (data) =>
    `城の一覧・位置・読み：${esc(data.source)}を加工して作成（${esc(data.built)}時点）。` +
    "日本100名城・続日本100名城は公益財団法人日本城郭協会の選定です。背景地図：地理院タイル。",
  attribution: "城の位置：Wikipedia（CC BY-SA）",
  unit: "城",
  exportName: "castle-map",
  labelZoom: 7,
  filters: [
    { label: "すべて" },
    { label: "100名城", test: (c) => c.s === 1, expr: ["==", ["get", "s"], 1] },
    { label: "続100名城", test: (c) => c.s === 2, expr: ["==", ["get", "s"], 2] },
  ],
  featureProps: (c) => ({ s: c.s }),
  paint: (v) => {
    const s1 = ["==", ["get", "s"], 1];
    return {
      "circle-radius": ["interpolate", ["linear"], ["zoom"], 4, ["case", s1, 4.5, 3.5], 10, ["case", s1, 9, 7.5]],
      "circle-color": ["case", v, "#e4572e", "#ffffff"],
      "circle-stroke-color": ["case", v, "#ffffff", s1, "#24292f", "#8792a2"],
      "circle-stroke-width": ["case", v, 1.5, 2],
    };
  },
  summary: (items) => {
    const n1 = count(ofSeries(items, 1));
    const n2 = count(ofSeries(items, 2));
    return `行った城 <b>${n1 + n2}</b> / ${items.length}　100名城 <b>${n1}</b> / 100・続100名城 <b>${n2}</b> / 100`;
  },
  badge: (c) => `<span class="badge s${c.s}">${SERIES_SHORT[c.s]} ${c.no}</span>`,
  popupLines: (c) => `${esc(c.y || "")}<br>${esc(prefText(c))} ${esc(c.city)}`,
  popupLinks: (c) => `<a href="https://ja.wikipedia.org/wiki/${encodeURIComponent(c.w)}" target="_blank" rel="noopener">Wikipedia で見る</a>`,
  rowTag: (c) => String(c.no),
  rowHint: (c) => prefText(c),
  place: (c) => `${prefText(c)} ${c.city}`,
  searchHint: (c) => `${SERIES_SHORT[c.s]} ${c.no}・${prefText(c)}`,
  numberOf: (c) => c.no,
  statSub: (xs) => {
    const a = ofSeries(xs, 1);
    const b = ofSeries(xs, 2);
    return `100名城 ${count(a)} / ${a.length}・続100名城 ${count(b)} / ${b.length}`;
  },
  extraStats: (bar, visitedCount, items) => [1, 2].map((s) => {
    const xs = ofSeries(items, s);
    return bar(SERIES_NAME[s], visitedCount(xs), xs.length);
  }),
  prefNote: "県境の城（玄蕃尾城）は、城跡のある側の県で数えています。",
}).catch((e) => {
  $("#loading").textContent = "読み込みに失敗しました：" + e.message;
  console.error(e);
});
