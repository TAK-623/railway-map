// 道の駅マップ（画面の仕組みは common/spotmap.js、記録は common/spotstore.js）
import { createSpotStore } from "../../common/spotstore.js?v=__V__";
import { startSpotMap } from "../../common/spotmap.js?v=__V__";
import { $, esc, PREFS } from "../../common/ui.js?v=__V__";

// 記録：visits[駅の ID] = { n: 駅名, d: 行った日, memo, photos?, t, del? }
// 駅の ID はウィキデータの ID（改名しても変わらない）。ない駅は "m<都道府県コード>-<駅名>"
const store = createSpotStore({
  storageKey: "michinoeki.records.v1",
  pathField: "michinoekiPath",
  defaultPath: "michinoeki.json",
  message: "道の駅の記録を更新",
  kind: "michinoeki",
});

const count = (xs) => xs.filter((s) => store.isVisited(s.id)).length;
const place = (s) => `${PREFS[s.pf]} ${s.city}`;
/** "1993-04" → "1993年4月" */
const fmtYm = (ym) => (ym ? ym.replace(/^(\d{4})-0?(\d+)$/, "$1年$2月") : "");
const safeUrl = (u) => (/^https?:\/\//.test(u || "") ? u : "");

startSpotMap({
  store,
  dataUrl: "data/stations.json?v=__V__",
  triviaUrl: "data/trivia.json?v=__V__",
  // { id, n: 駅名, y?: 読み, pf: 都道府県コード, city, p: [経度, 緯度], k?: 登録回, ym?: 登録年月, u?: 紹介ページ, w?: 記事名, pa?: 位置がおおよそ }
  items: (data) => data.stations,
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
    `駅の一覧：${esc(data.source)}（${esc(data.asof)}時点、${data.stations.length}駅）を元に作成。` +
    `位置：${esc(data.coords)}。読み：ウィキペディア（CC BY-SA 4.0）。背景地図：地理院タイル。`,
  attribution: "道の駅の位置：国土数値情報・Wikidata・© OpenStreetMap contributors",
  unit: "駅",
  exportName: "michinoeki-map",
  labelZoom: 9,
  summary: (items) => `行った道の駅 <b>${count(items)}</b> / ${items.length}`,
  popupLines: (s) => [
    esc(s.y || ""),
    esc(place(s)),
    s.k ? `第${s.k}回登録${s.ym ? `（${fmtYm(s.ym)}）` : ""}` : "",
    s.pa ? `<span class="approx">地図の位置はおおよそです</span>` : "",
  ].filter(Boolean).join("<br>"),
  popupLinks: (s) => [
    safeUrl(s.u) ? `<a href="${esc(safeUrl(s.u))}" target="_blank" rel="noopener">紹介ページ</a>` : "",
    s.w ? `<a href="https://ja.wikipedia.org/wiki/${encodeURIComponent(s.w)}" target="_blank" rel="noopener">Wikipedia で見る</a>` : "",
  ].filter(Boolean).join(""),
  rowHint: (s) => s.city,
  place,
}).catch((e) => {
  $("#loading").textContent = "読み込みに失敗しました：" + e.message;
  console.error(e);
});
