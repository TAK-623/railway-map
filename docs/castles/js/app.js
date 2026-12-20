// 日本100名城・続日本100名城マップ：画面・地図
import {
  store, onChange, replaceAll, sync, syncState, filePath, getSyncConfig, setSyncConfig,
  getVisit, isVisited, setVisit, updateVisit, addPhoto, removePhoto,
} from "./store.js?v=__V__";
import { photoStrip, bindPhotoBoxes } from "../../common/photos.js?v=__V__";
import { $, esc, pct, PREFS, normName, keyNav, toast } from "../../common/ui.js?v=__V__";
import { createBaseMap, fitPadding } from "../../common/basemap.js?v=__V__";

const COLOR_VISITED = "#e4572e";
const COLOR_SEL = "#1f6feb";
const SERIES_NAME = { 1: "日本100名城", 2: "続日本100名城" };
const SERIES_SHORT = { 1: "100名城", 2: "続100名城" };
const LABEL_ZOOM = 7; // これ以上拡大したら城名を出す

let castles = []; // [{ no, n: 城名, y: 読み, s: 1|2, r: 地方, pf: 都道府県コード, pt?: 県境の城の都道府県, city, p: [経度, 緯度], w: 記事名 }]
const byNo = new Map();
const regions = []; // 地方（一覧の順）
let map;
let popup;
let series = 0; // 0=すべて 1=100名城 2=続100名城
const labels = new Map(); // no -> 城名の要素
let prefSort = "code";

// ---------------- 起動 ----------------

async function main() {
  const res = await fetch("data/castles.json?v=__V__");
  if (!res.ok) throw new Error(`城のデータを読めません (${res.status})`);
  const data = await res.json();
  castles = data.castles;
  for (const c of castles) {
    byNo.set(c.no, c);
    if (!regions.includes(c.r)) regions.push(c.r);
  }
  $("#data-source").innerHTML =
    `城の一覧・位置・読み：${esc(data.source)}を加工して作成（${esc(data.built)}時点）。` +
    "日本100名城・続日本100名城は公益財団法人日本城郭協会の選定です。背景地図：地理院タイル。";

  initMap();
  initPanel();
  initSearch();
  onChange(renderAll);
  syncState.onStatus = (s) => { $("#sync-status").textContent = s; };
  renderAll();
  $("#loading").remove();
  if (getSyncConfig().token) sync();
  document.addEventListener("visibilitychange", () => {
    if (document.visibilityState === "visible" && getSyncConfig().token) sync();
  });
}

function renderAll() {
  paintMap();
  renderSummary();
  renderList();
  renderLog();
  renderStats();
}

const prefText = (c) => c.pt || PREFS[c.pf];
const inSeries = (c) => !series || c.s === series;
const visitedCount = (cs) => cs.filter((c) => isVisited(c.no)).length;

function today() {
  const d = new Date();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}

/** "2026-05-05" → "2026/5/5" */
const fmtDate = (d) => (d ? d.replace(/^(\d{4})-0?(\d+)-0?(\d+)$/, "$1/$2/$3") : "");

/** 消すと失うもの（日付・メモ・写真）がある記録か */
const hasDetails = (v) => !!(v && (v.d || v.memo || v.photos?.length));

// ---------------- 地図 ----------------

function initMap() {
  map = createBaseMap({ attribution: "城の位置：Wikipedia（CC BY-SA）" });
  const features = castles.map((c) => ({
    type: "Feature", id: c.no, properties: { no: c.no, s: c.s }, geometry: { type: "Point", coordinates: c.p },
  }));
  for (const c of castles) {
    const el = document.createElement("div");
    el.className = "c-label";
    el.textContent = c.n;
    labels.set(c.no, el);
    new maplibregl.Marker({ element: el, anchor: "left", offset: [9, 0] }).setLngLat(c.p).addTo(map);
  }

  map.on("load", () => {
    map.addSource("castles", { type: "geojson", data: { type: "FeatureCollection", features } });
    const v = ["boolean", ["feature-state", "v"], false];
    const s1 = ["==", ["get", "s"], 1];
    map.addLayer({
      id: "castle", type: "circle", source: "castles",
      paint: {
        "circle-radius": ["interpolate", ["linear"], ["zoom"], 4, ["case", s1, 4.5, 3.5], 10, ["case", s1, 9, 7.5]],
        "circle-color": ["case", v, COLOR_VISITED, "#ffffff"],
        "circle-stroke-color": ["case", v, "#ffffff", s1, "#24292f", "#8792a2"],
        "circle-stroke-width": ["case", v, 1.5, 2],
      },
    });
    map.addLayer({
      id: "castle-sel", type: "circle", source: "castles",
      filter: ["==", ["get", "no"], -1],
      paint: {
        "circle-radius": ["interpolate", ["linear"], ["zoom"], 4, 8, 10, 14],
        "circle-opacity": 0,
        "circle-stroke-color": COLOR_SEL,
        "circle-stroke-width": 3,
      },
    });
    applySeries();
    paintMap();
    map.on("click", onMapClick);
    map.on("mouseenter", "castle", () => { map.getCanvas().style.cursor = "pointer"; });
    map.on("mouseleave", "castle", () => { map.getCanvas().style.cursor = ""; });
  });
  map.on("zoom", updateLabelVisibility);
  updateLabelVisibility();
}

function paintMap() {
  for (const c of castles) {
    const on = isVisited(c.no);
    labels.get(c.no)?.classList.toggle("visited", on);
    if (map?.getSource("castles")) map.setFeatureState({ source: "castles", id: c.no }, { v: on });
  }
}

function updateLabelVisibility() {
  document.body.classList.toggle("labels-on", map.getZoom() >= LABEL_ZOOM);
}

/** 100名城・続100名城の絞り込みを地図に反映する */
function applySeries() {
  if (map.getLayer("castle")) map.setFilter("castle", series ? ["==", ["get", "s"], series] : null);
  for (const c of castles) labels.get(c.no)?.classList.toggle("off", !inSeries(c));
}

function onMapClick(e) {
  const pad = 10;
  const box = [[e.point.x - pad, e.point.y - pad], [e.point.x + pad, e.point.y + pad]];
  const hit = map.queryRenderedFeatures(box, { layers: ["castle"] });
  if (hit.length) return showPopup(hit[0].properties.no);
  if (map.getZoom() < LABEL_ZOOM) {
    // 引いた状態ではタップした場所へ寄る
    map.easeTo({ center: e.lngLat, zoom: Math.min(map.getZoom() + 2.5, 10) });
  }
}

function openPopup(lngLat, html, bind) {
  if (popup) popup.remove();
  popup = new maplibregl.Popup({ maxWidth: "300px", focusAfterOpen: false }).setLngLat(lngLat).setHTML(html).addTo(map);
  bind(popup.getElement());
}

function showPopup(no) {
  const c = byNo.get(no);
  if (!c) return;
  const v = getVisit(no);
  const html = `<div class="pop">
    <h4><span class="badge s${c.s}">${SERIES_SHORT[c.s]} ${c.no}</span>${esc(c.n)}</h4>
    <div class="lines">${esc(c.y || "")}<br>${esc(prefText(c))} ${esc(c.city)}</div>
    <label class="check"><input type="checkbox" id="pv" ${v ? "checked" : ""}> 行った</label>
    <label>行った日<span class="date-row"><input type="date" id="pd" value="${esc(v?.d || "")}"><button class="small" type="button" id="ptoday">今日</button></span></label>
    <label>メモ<textarea id="pm" rows="2">${esc(v?.memo || "")}</textarea></label>
    ${photoStrip("visits", String(no), v)}
    <div class="row"><a href="https://ja.wikipedia.org/wiki/${encodeURIComponent(c.w)}" target="_blank" rel="noopener">Wikipedia で見る</a></div>
  </div>`;
  openPopup(c.p, html, (el) => {
    $("#pv", el).onchange = (ev) => {
      if (!ev.target.checked && hasDetails(getVisit(no)) && !confirm(`${c.n}の行った日・メモ・写真の記録も消えます。よろしいですか？`)) {
        ev.target.checked = true;
        return;
      }
      setVisit(no, c.n, ev.target.checked);
      if (!ev.target.checked) {
        $("#pd", el).value = "";
        $("#pm", el).value = "";
      }
    };
    const setDate = (d) => {
      updateVisit(no, c.n, { d });
      $("#pv", el).checked = true;
    };
    $("#pd", el).onchange = (ev) => setDate(ev.target.value);
    $("#ptoday", el).onclick = () => {
      $("#pd", el).value = today();
      setDate($("#pd", el).value);
    };
    $("#pm", el).onchange = (ev) => {
      updateVisit(no, c.n, { memo: ev.target.value });
      $("#pv", el).checked = true;
    };
    bindPhotos(el, () => showPopup(no));
  });
  map.setFilter("castle-sel", ["==", ["get", "no"], no]);
  popup.on("close", () => { if (map.getLayer("castle-sel")) map.setFilter("castle-sel", ["==", ["get", "no"], -1]); });
}

function goCastle(no) {
  const c = byNo.get(no);
  if (!c) return;
  if (window.innerWidth <= 760) $("#panel").classList.add("collapsed");
  map.flyTo({ center: c.p, zoom: Math.max(map.getZoom(), 11) });
  map.once("moveend", () => showPopup(no));
}

// ---------------- パネル ----------------

function initPanel() {
  document.querySelectorAll("#tabs button").forEach((b) => {
    b.onclick = () => showTab(b.dataset.tab);
  });
  $("#panel-handle").onclick = () => $("#panel").classList.toggle("collapsed");

  // 一覧
  document.querySelectorAll("#series-switch button").forEach((b) => {
    b.onclick = () => {
      series = +b.dataset.series;
      document.querySelectorAll("#series-switch button").forEach((x) => x.classList.toggle("on", x === b));
      applySeries();
      renderList();
    };
  });
  $("#only-todo").onchange = renderList;

  // 設定
  const cfg = getSyncConfig();
  $("#sync-repo").value = cfg.repo || "";
  $("#sync-path").value = filePath(cfg);
  $("#sync-token").value = cfg.token || "";
  $("#sync-save").onclick = () => {
    setSyncConfig({
      repo: $("#sync-repo").value.trim(),
      castlesPath: $("#sync-path").value.trim() || "castles.json",
      token: $("#sync-token").value.trim(),
    });
    sync();
  };
  $("#sync-now").onclick = () => sync();
  $("#export").onclick = () => {
    const blob = new Blob([JSON.stringify(store.data, null, 1)], { type: "application/json" });
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = `castle-map-${today()}.json`;
    a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 1000);
  };
  $("#import").onchange = async (ev) => {
    const f = ev.target.files[0];
    if (!f) return;
    try {
      replaceAll(JSON.parse(await f.text()));
      toast("読み込みました（今の記録と統合しました）");
    } catch (e) {
      alert("読み込めませんでした：" + e.message);
    }
    ev.target.value = "";
  };
}

function showTab(name) {
  document.querySelectorAll("#tabs button").forEach((b) => b.classList.toggle("active", b.dataset.tab === name));
  document.querySelectorAll(".tab").forEach((t) => t.classList.toggle("hidden", t.id !== `tab-${name}`));
  $("#panel").classList.remove("collapsed");
}

function renderSummary() {
  const n1 = visitedCount(castles.filter((c) => c.s === 1));
  const n2 = visitedCount(castles.filter((c) => c.s === 2));
  $("#summary").innerHTML =
    `行った城 <b>${n1 + n2}</b> / ${castles.length}　100名城 <b>${n1}</b> / 100・続100名城 <b>${n2}</b> / 100`;
}

/** 行った城のチェック（一覧から） */
function checkCastle(no, on) {
  const c = byNo.get(no);
  if (on) {
    setVisit(no, c.n, true);
    toast(`${c.n}を「行った」にしました`, { label: "取り消す", run: () => { setVisit(no, c.n, false); toast("取り消しました"); } });
    return;
  }
  if (hasDetails(getVisit(no)) && !confirm(`${c.n}の行った日・メモ・写真の記録も消えます。よろしいですか？`)) {
    renderList();
    return;
  }
  setVisit(no, c.n, false);
}

function castleRow(c) {
  const v = getVisit(c.no);
  return `<div class="castle-row ${v ? "done" : ""}">
    <input type="checkbox" data-ck="${c.no}" ${v ? "checked" : ""} aria-label="${esc(c.n)}に行った">
    <span class="no">${c.no}</span>
    <span class="cname"><a href="#" data-go="${c.no}">${esc(c.n)}</a><span class="hint">${esc(prefText(c))}</span></span>
    <span class="date">${esc(fmtDate(v?.d))}</span>
  </div>`;
}

function renderList() {
  const todo = $("#only-todo").checked;
  const open = new Set([...document.querySelectorAll("#castle-list details[open]")].map((d) => d.dataset.r));
  const html = regions.map((r) => {
    const cs = castles.filter((c) => c.r === r && inSeries(c));
    const shown = todo ? cs.filter((c) => !isVisited(c.no)) : cs;
    return `<details class="op region" data-r="${esc(r)}" ${open.has(r) ? "open" : ""}>
      <summary><span>${esc(r)}</span><span class="pct">${visitedCount(cs)} / ${cs.length}</span></summary>
      <div class="castle-rows">${shown.map(castleRow).join("") || `<p class="hint">すべて行きました</p>`}</div>
    </details>`;
  }).join("");
  const el = $("#castle-list");
  el.innerHTML = html;
  el.querySelectorAll("[data-ck]").forEach((b) => {
    b.onchange = () => checkCastle(+b.dataset.ck, b.checked);
  });
  bindGo(el);
}

function bindGo(el) {
  el.querySelectorAll("[data-go]").forEach((a) => {
    a.onclick = (ev) => { ev.preventDefault(); goCastle(+a.dataset.go); };
  });
}

// 記録一覧（行った日の新しい順。日付のないものは番号順で最後に）
function renderLog() {
  const vs = castles.map((c) => [c, getVisit(c.no)]).filter(([, v]) => v)
    .sort(([a, x], [b, y]) => (y.d || "").localeCompare(x.d || "") || a.no - b.no);
  const el = $("#tab-log");
  el.innerHTML = vs.length ? vs.map(([c, v]) => `<div class="log-item">
      <div class="head"><span><span class="badge s${c.s}">${SERIES_SHORT[c.s]} ${c.no}</span><a href="#" data-go="${c.no}">${esc(c.n)}</a></span>
        <span class="row" style="margin:0"><button class="small" data-memo="${c.no}">メモ</button><button class="small danger" data-del="${c.no}">削除</button></span></div>
      <div class="meta hint">${v.d ? `${esc(fmtDate(v.d))}・` : "日付なし・"}${esc(prefText(c))} ${esc(c.city)}</div>
      ${v.memo ? `<div class="memo">${esc(v.memo)}</div>` : ""}
      ${photoStrip("visits", String(c.no), v)}
    </div>`).join("") + `<p class="hint">行った日は、城名をタップして地図のふきだしで変えられます。</p>`
    : `<p class="hint">まだありません。「一覧」タブでチェックを入れるか、地図の城をタップして記録します。</p>`;
  bindPhotos(el);
  bindGo(el);
  el.querySelectorAll("[data-del]").forEach((b) => {
    b.onclick = () => {
      const c = byNo.get(+b.dataset.del);
      if (confirm(`${c.n}の記録を削除しますか？`)) setVisit(c.no, c.n, false);
    };
  });
  el.querySelectorAll("[data-memo]").forEach((b) => {
    b.onclick = () => {
      const c = byNo.get(+b.dataset.memo);
      const m = prompt("メモ", getVisit(c.no)?.memo || "");
      if (m !== null) updateVisit(c.no, c.n, { memo: m });
    };
  });
}

// 達成率
function renderStats() {
  const bar = (label, a, b, sub = "") => {
    const p = pct(a, b);
    return `<div class="stat"><div class="head"><span>${esc(label)}</span><span>${a} / ${b} 城（${p.toFixed(0)}%）</span></div><div class="bar"><i style="width:${Math.min(100, p)}%"></i></div>${sub ? `<div class="sub">${sub}</div>` : ""}</div>`;
  };
  const both = (cs) => {
    const a = cs.filter((c) => c.s === 1);
    const b = cs.filter((c) => c.s === 2);
    return `100名城 ${visitedCount(a)} / ${a.length}・続100名城 ${visitedCount(b)} / ${b.length}`;
  };
  const out = [`<h3>全体</h3>`, bar("合計", visitedCount(castles), castles.length)];
  for (const s of [1, 2]) {
    const cs = castles.filter((c) => c.s === s);
    out.push(bar(SERIES_NAME[s], visitedCount(cs), cs.length));
  }

  out.push(`<h3>地方ごと</h3>`);
  for (const r of regions) {
    const cs = castles.filter((c) => c.r === r);
    out.push(bar(r, visitedCount(cs), cs.length, both(cs)));
  }

  out.push(`<h3 class="row" style="justify-content:space-between">都道府県ごと
    <span class="seg-switch small-switch"><button data-psort="code" class="${prefSort === "code" ? "on" : ""}">北から</button><button data-psort="pct" class="${prefSort === "pct" ? "on" : ""}">達成率順</button></span></h3>`);
  const rows = [];
  for (let pf = 1; pf < PREFS.length; pf++) {
    const cs = castles.filter((c) => c.pf === pf);
    if (cs.length) rows.push({ pf, cs, done: visitedCount(cs) });
  }
  if (prefSort === "pct") rows.sort((a, b) => pct(b.done, b.cs.length) - pct(a.done, a.cs.length) || a.pf - b.pf);
  out.push(`<div class="pref-list">${rows.map((x) => `<div class="pref" data-pref="${x.pf}">${bar(PREFS[x.pf], x.done, x.cs.length, both(x.cs))}</div>`).join("")}</div>
    <p class="hint">県境の城（玄蕃尾城）は、城跡のある側の県で数えています。タップするとその都道府県へ移動します。</p>`);

  const el = $("#tab-stats");
  el.innerHTML = out.join("");
  el.querySelectorAll("[data-psort]").forEach((b) => {
    b.onclick = () => { prefSort = b.dataset.psort; renderStats(); };
  });
  el.querySelectorAll("[data-pref]").forEach((r) => {
    r.onclick = () => fitPref(+r.dataset.pref);
  });
}

function fitPref(pf) {
  let x0 = 180, y0 = 90, x1 = -180, y1 = -90;
  for (const c of castles) {
    if (c.pf !== pf) continue;
    const [x, y] = c.p;
    if (x < x0) x0 = x; if (y < y0) y0 = y; if (x > x1) x1 = x; if (y > y1) y1 = y;
  }
  if (x0 > x1) return;
  map.fitBounds([[x0, y0], [x1, y1]], { padding: fitPadding(), maxZoom: 10, duration: 600 });
}

// ---------------- 写真 ----------------

function bindPhotos(el, after) {
  bindPhotoBoxes(el, {
    photosOf: (kind, id) => getVisit(+id)?.photos || [],
    add: (kind, id, path) => addPhoto(+id, byNo.get(+id).n, path),
    remove: (kind, id, path) => removePhoto(+id, path),
    toast,
    after,
  });
}

// ---------------- 検索 ----------------

/** 城名・読み・都道府県・市町村・番号で探す（城名の一致→読みの一致→所在地の順） */
function findCastles(text, limit = 30) {
  const q = normName(text.trim());
  if (!q) return [];
  const hits = [];
  for (const c of castles) {
    const n = normName(c.n);
    const y = normName(c.y || "");
    const loc = normName(`${prefText(c)}${c.city}`);
    let rank = -1;
    if (/^\d+$/.test(q) && +q === c.no) rank = 0;
    else if (n === q) rank = 0;
    else if (n.startsWith(q)) rank = 1;
    else if (n.includes(q)) rank = 2;
    else if (y.startsWith(q) || y.includes(`・${q}`)) rank = 3;
    else if (y.includes(q)) rank = 4;
    else if (loc.includes(q)) rank = 5;
    if (rank >= 0) hits.push([rank, c]);
  }
  hits.sort((a, b) => a[0] - b[0] || a[1].no - b[1].no);
  return hits.slice(0, limit).map(([, c]) => c);
}

function initSearch() {
  const input = $("#search");
  const list = $("#search-results");
  keyNav(input, list);
  input.oninput = () => {
    if (!input.value.trim()) { list.innerHTML = ""; return; }
    const hits = findCastles(input.value);
    list.innerHTML = hits.map((c, i) => `<button data-g="${c.no}" tabindex="-1" class="${i === 0 ? "active" : ""}"><b>${esc(c.n)}</b> <span class="hint">${SERIES_SHORT[c.s]} ${c.no}・${esc(prefText(c))}</span>${isVisited(c.no) ? " ✔" : ""}</button>`).join("")
      || `<p class="hint">見つかりません</p>`;
    list.querySelectorAll("[data-g]").forEach((b) => {
      b.onclick = () => {
        list.innerHTML = "";
        input.value = "";
        input.blur();
        goCastle(+b.dataset.g);
      };
    });
  };
}

main().catch((e) => {
  $("#loading").textContent = "読み込みに失敗しました：" + e.message;
  console.error(e);
});
