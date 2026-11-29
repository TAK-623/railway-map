import { Network } from "./graph.js?v=__V__";
import {
  store, onChange, alive, addRide, updateRide, removeRide, isVisited, setVisit, batch,
  replaceAll, getSyncConfig, setSyncConfig, sync, syncState, addPhoto, removePhoto,
} from "./store.js?v=__V__";
import { uploadPhoto, deletePhoto, hydrate, viewer, photosEnabled } from "./photos.js?v=__V__";

const $ = (s, el = document) => el.querySelector(s);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const fmtKm = (k) => k.toLocaleString("ja-JP", { maximumFractionDigits: 1, minimumFractionDigits: 1 });
const pct = (a, b) => (b ? (a / b) * 100 : 0);
const OK_ORDER = { 1: 0, 2: 1, 3: 2, 4: 3, 5: 4 };
const OK_NAME = { 1: "新幹線", 2: "JR在来線", 3: "公営", 4: "民営", 5: "第三セクター" };
const COLOR_RIDDEN = "#e4572e";
const COLOR_SEL = "#1f6feb";

let net;
let map;
let segCoords = new Map();
let ridden = new Set(); // 乗車済み区間ID
let riddenKmByLine = new Map();
let prevRidden = new Set();
let prevVisited = new Set();
const stationIndex = new Map(); // group -> feature id

// ---------------- 起動 ----------------

async function main() {
  const [lines, stations, segs] = await Promise.all(
    ["data/lines.json", "data/stations.json", "data/segments.geojson"].map((u) => fetch(`${u}?v=__V__`).then((r) => r.json())),
  );
  net = new Network(lines, stations);
  for (const f of segs.features) segCoords.set(f.properties.id, f.geometry.coordinates);
  $("#data-source").innerHTML =
    `出典：「国土数値情報（鉄道データ・行政区域データ）」（国土交通省）${esc(lines.source)} を加工して作成。距離は線形から計算した概算で、営業キロとは一致しません。背景地図：地理院タイル。`;

  initMap(segs);
  initPanel();
  initSearch();
  onChange(refresh);
  syncState.onStatus = (s) => { $("#sync-status").textContent = s; };
  computeRidden();
  renderAll();
  $("#loading").remove();
  if (getSyncConfig().token) sync();
  document.addEventListener("visibilitychange", () => {
    if (document.visibilityState === "visible" && getSyncConfig().token) sync();
  });
}

function computeRidden() {
  ridden = new Set();
  for (const [, r] of alive(store.data.rides)) {
    const line = net.byKey.get(r.line);
    if (!line) continue;
    for (const id of net.segsOfRide(line, r)) ridden.add(id);
  }
  riddenKmByLine = new Map();
  for (const id of ridden) {
    const l = net.segLine.get(id);
    riddenKmByLine.set(l.id, (riddenKmByLine.get(l.id) || 0) + net.segLen.get(id));
  }
}

function refresh() {
  computeRidden();
  renderAll();
}

function renderAll() {
  paintMap();
  paintPrefs();
  renderSummary();
  renderLog();
  renderStats();
  renderBulkOpen();
}

// ---------------- 地図 ----------------

function initMap(segs) {
  map = new maplibregl.Map({
    container: "map",
    style: {
      version: 8,
      sources: {
        gsi: {
          type: "raster",
          tiles: ["https://cyberjapandata.gsi.go.jp/xyz/pale/{z}/{x}/{y}.png"],
          tileSize: 256,
          maxzoom: 18,
          attribution: '<a href="https://maps.gsi.go.jp/development/ichiran.html" target="_blank">地理院タイル</a> | 国土数値情報（鉄道）',
        },
      },
      layers: [{ id: "gsi", type: "raster", source: "gsi", paint: { "raster-saturation": -0.6, "raster-opacity": 0.85 } }],
    },
    center: [137.5, 37.2],
    zoom: window.innerWidth < 760 ? 3.8 : 4.6,
    minZoom: 3,
    maxZoom: 17,
    attributionControl: { compact: true },
    // 北向き固定（回転・傾きを無効化）
    dragRotate: false,
    pitchWithRotate: false,
    maxPitch: 0,
  });
  map.touchZoomRotate.disableRotation();
  map.touchPitch.disable();
  map.keyboard.disableRotation();
  map.addControl(new maplibregl.NavigationControl({ showCompass: false }), "top-right");
  map.addControl(new maplibregl.GeolocateControl({ positionOptions: { enableHighAccuracy: true } }), "top-right");
  map.addControl({
    onAdd() {
      const el = document.createElement("div");
      el.className = "maplibregl-ctrl maplibregl-ctrl-group";
      el.innerHTML = `<button type="button" id="pref-toggle" title="都道府県の達成率で色分け" aria-label="都道府県の達成率で色分け">県</button>`;
      el.firstChild.onclick = () => setChoropleth(!choroplethOn);
      return el;
    },
    onRemove() {},
  }, "top-right");

  const stFeatures = [];
  let i = 0;
  for (const [g, s] of Object.entries(net.stations)) {
    stationIndex.set(g, i);
    stFeatures.push({ type: "Feature", id: i, properties: { g }, geometry: { type: "Point", coordinates: s.p } });
    i++;
  }

  map.on("load", () => {
    map.addSource("seg", { type: "geojson", data: segs, promoteId: "id" });
    map.addSource("st", { type: "geojson", data: { type: "FeatureCollection", features: stFeatures } });
    const w = (a, b, c) => ["interpolate", ["linear"], ["zoom"], 4, a, 9, b, 14, c];
    map.addLayer({
      id: "seg-base", type: "line", source: "seg",
      layout: { "line-cap": "round", "line-join": "round" },
      paint: {
        "line-color": ["match", ["get", "k"], "1", "#5b6b80", "#8792a2"],
        "line-width": w(0.6, 1.4, 3),
      },
    });
    map.addLayer({
      id: "seg-sel", type: "line", source: "seg",
      layout: { "line-cap": "round", "line-join": "round" },
      filter: ["==", ["get", "l"], -1],
      paint: { "line-color": COLOR_SEL, "line-width": w(3, 6, 10), "line-opacity": 0.55 },
    });
    map.addLayer({
      id: "seg-ridden", type: "line", source: "seg",
      layout: { "line-cap": "round", "line-join": "round" },
      paint: {
        "line-color": COLOR_RIDDEN,
        "line-width": w(1.6, 3, 6),
        "line-opacity": ["case", ["boolean", ["feature-state", "r"], false], 1, 0],
      },
    });
    map.addLayer({
      id: "seg-preview", type: "line", source: "seg",
      layout: { "line-cap": "round", "line-join": "round" },
      filter: ["in", ["get", "id"], ["literal", []]],
      paint: { "line-color": COLOR_RIDDEN, "line-width": w(2.5, 4, 7), "line-dasharray": [1.2, 0.8] },
    });
    map.addLayer({
      id: "seg-hit", type: "line", source: "seg",
      paint: { "line-color": "#000", "line-opacity": 0, "line-width": 16 },
      minzoom: 8,
    });
    map.addLayer({
      id: "st-all", type: "circle", source: "st", minzoom: 9,
      paint: {
        "circle-radius": ["interpolate", ["linear"], ["zoom"], 9, 2.5, 14, 6],
        "circle-color": ["case", ["boolean", ["feature-state", "v"], false], COLOR_RIDDEN, "#ffffff"],
        "circle-stroke-color": ["case", ["boolean", ["feature-state", "v"], false], "#ffffff", "#5b6b80"],
        "circle-stroke-width": 1.2,
      },
    });
    map.addLayer({
      id: "st-visited", type: "circle", source: "st", maxzoom: 9,
      paint: {
        "circle-radius": ["interpolate", ["linear"], ["zoom"], 4, 2, 9, 3],
        "circle-color": COLOR_RIDDEN,
        "circle-stroke-color": "#fff",
        "circle-stroke-width": 0.8,
        "circle-opacity": ["case", ["boolean", ["feature-state", "v"], false], 1, 0],
        "circle-stroke-opacity": ["case", ["boolean", ["feature-state", "v"], false], 1, 0],
      },
    });
    map.addLayer({
      id: "st-sel", type: "circle", source: "st",
      filter: ["in", ["get", "g"], ["literal", []]],
      paint: {
        "circle-radius": ["interpolate", ["linear"], ["zoom"], 4, 2.5, 9, 4, 14, 7],
        "circle-color": ["case", ["boolean", ["feature-state", "v"], false], COLOR_RIDDEN, "#ffffff"],
        "circle-stroke-color": COLOR_SEL,
        "circle-stroke-width": 2,
      },
    });
    prevRidden = new Set();
    prevVisited = new Set();
    paintMap();
    map.on("zoom", updateLabelVisibility);
    let saved = false;
    try { saved = localStorage.getItem("railmap.choropleth") === "1"; } catch (_) { /* noop */ }
    if (saved) setChoropleth(true);

    map.on("click", onMapClick);
    for (const id of ["st-all", "st-sel", "seg-hit"]) {
      map.on("mouseenter", id, () => { map.getCanvas().style.cursor = "pointer"; });
      map.on("mouseleave", id, () => { map.getCanvas().style.cursor = ""; });
    }
  });
}

function paintMap() {
  if (!map || !map.getSource("seg")) return;
  for (const id of prevRidden) if (!ridden.has(id)) map.setFeatureState({ source: "seg", id }, { r: false });
  for (const id of ridden) if (!prevRidden.has(id)) map.setFeatureState({ source: "seg", id }, { r: true });
  prevRidden = new Set(ridden);
  const visited = new Set(alive(store.data.visits).map(([g]) => g));
  for (const g of prevVisited) if (!visited.has(g) && stationIndex.has(g)) map.setFeatureState({ source: "st", id: stationIndex.get(g) }, { v: false });
  for (const g of visited) if (!prevVisited.has(g) && stationIndex.has(g)) map.setFeatureState({ source: "st", id: stationIndex.get(g) }, { v: true });
  prevVisited = visited;
}

let popup;
function onMapClick(e) {
  const pad = 10;
  const box = [[e.point.x - pad, e.point.y - pad], [e.point.x + pad, e.point.y + pad]];
  const st = map.queryRenderedFeatures(box, { layers: map.getZoom() >= 9 ? ["st-sel", "st-all"] : ["st-sel"] });
  if (st.length) return showStationPopup(st[0].properties.g, e.lngLat);
  const sg = map.getZoom() >= 8 ? map.queryRenderedFeatures(box, { layers: ["seg-hit"] }) : [];
  if (sg.length) return showSegmentPopup(sg[0].properties.id, e.lngLat);
  if (choroplethOn) {
    const pf = map.queryRenderedFeatures(e.point, { layers: ["pref-fill"] });
    if (pf.length) return showPrefPopup(pf[0].id, e.lngLat);
  }
  if (map.getZoom() < 8) {
    // 引いた状態ではタップした場所へ寄る
    map.easeTo({ center: e.lngLat, zoom: Math.min(map.getZoom() + 2.5, 10) });
  }
}

function openPopup(lngLat, html, bind) {
  if (popup) popup.remove();
  popup = new maplibregl.Popup({ maxWidth: "300px", focusAfterOpen: false }).setLngLat(lngLat).setHTML(html).addTo(map);
  bind(popup.getElement());
}

function lineLabel(l) {
  return `${l.op} ${l.name}`;
}

function showStationPopup(g, lngLat) {
  const s = net.stations[g];
  const v = store.data.visits[g];
  const visited = isVisited(g);
  const lines = s.l.map((id) => net.lines[id]);
  const html = `<div class="pop">
    <h4>${esc(s.n)}</h4>
    <div class="lines">${lines.map((l) => esc(lineLabel(l))).join("<br>")}</div>
    <label class="check"><input type="checkbox" id="pv" ${visited ? "checked" : ""}> 訪問済み（乗り降りした）</label>
    <label>メモ<textarea id="pm" rows="2">${esc(visited ? v.memo : "")}</textarea></label>
    ${photoStrip("visits", g, visited ? v : null)}
    <div class="row">${lines.map((l) => `<button class="small" data-line="${l.id}">${esc(l.name)}で乗車登録</button>`).join("")}</div>
  </div>`;
  openPopup(lngLat, html, (el) => {
    $("#pv", el).onchange = (ev) => {
      if (!ev.target.checked && (v?.photos?.length) && !confirm("この駅の写真の記録も外れます。よろしいですか？")) {
        ev.target.checked = true;
        return;
      }
      setVisit(g, s.n, ev.target.checked, $("#pm", el).value);
    };
    bindPhotos(el, s.n, () => showStationPopup(g, lngLat));
    $("#pm", el).onchange = (ev) => {
      setVisit(g, s.n, true, ev.target.value);
      $("#pv", el).checked = true;
    };
    el.querySelectorAll("[data-line]").forEach((b) => {
      b.onclick = () => {
        const l = net.lines[+b.dataset.line];
        const code = l.st.find((x) => x.g === g)?.c;
        setRideForm(l, code, null);
        popup.remove();
      };
    });
  });
}

function showSegmentPopup(segId, lngLat) {
  const [a, b, line] = net.nearestStations(segId);
  const covering = alive(store.data.rides).filter(([, r]) => r.line === line.key && net.segsOfRide(line, r).includes(segId));
  const an = a ? net.stationName(line, a) : "?";
  const bn = b ? net.stationName(line, b) : "?";
  const html = `<div class="pop">
    <h4>${esc(line.name)}</h4>
    <div class="lines">${esc(line.op)}<br>${esc(an)} 〜 ${esc(bn)}</div>
    ${covering.length ? `<div class="lines">乗車済み：${covering.map(([id, r]) => `<div>${esc(rideLabel(r))} <button class="small danger" data-del="${id}">削除</button></div>`).join("")}</div>` : ""}
    <div class="row">
      ${a && b && a !== b && !covering.length ? `<button class="small" id="pr">${esc(an)}〜${esc(bn)}を乗車済みに</button>` : ""}
      <button class="small" id="pf">この路線で乗車登録</button>
    </div>
  </div>`;
  openPopup(lngLat, html, (el) => {
    $("#pr", el)?.addEventListener("click", () => {
      withUndo(() => addRide({ line: line.key, a, b, an, bn }), `${line.name} ${an}〜${bn} を登録しました`);
      popup.remove();
    });
    $("#pf", el).onclick = () => { setRideForm(line, a, b); popup.remove(); };
    el.querySelectorAll("[data-del]").forEach((btn) => {
      btn.onclick = () => { if (confirm("この乗車記録を削除しますか？")) { removeRide(btn.dataset.del); popup.remove(); } };
    });
  });
}

// ---------------- 路線の選択表示 ----------------

let selLine = null;
let labelMarkers = [];

/** 路線を青く強調し、駅を表示する。null で解除 */
function selectLine(line) {
  if (!map.getLayer("seg-sel")) return;
  selLine = line;
  labelMarkers.forEach((m) => m.remove());
  labelMarkers = [];
  map.setFilter("seg-sel", ["==", ["get", "l"], line ? line.id : -1]);
  map.setFilter("st-sel", ["in", ["get", "g"], ["literal", line ? line.st.map((s) => s.g) : []]]);
  previewRide(null);
  const chip = $("#sel-chip");
  chip?.classList.toggle("hidden", !line);
  if (!line) return;
  if (chip) $("span", chip).textContent = `${line.name}（${line.op}）`;
  const last = line.st.length - 1;
  line.st.forEach((s, i) => {
    const el = document.createElement("div");
    el.className = "st-label" + (i === 0 || i === last ? " end" : "");
    el.textContent = s.n;
    const st = net.stations[s.g];
    if (!st) return;
    labelMarkers.push(new maplibregl.Marker({ element: el, anchor: "left", offset: [7, 0] }).setLngLat(st.p).addTo(map));
  });
  updateLabelVisibility();
}

function updateLabelVisibility() {
  document.body.classList.toggle("labels-all", map.getZoom() >= 10);
}

/** 乗車登録の予定区間を点線で表示する */
/** 1つの路線モード：予定区間の表示と、環状線などの「反対回り」ボタン */
let singleVia = null;
function updateSingle() {
  const l = net.lines[+$("#ride-line").value];
  const a = $("#ride-from").value;
  const b = $("#ride-to").value;
  const box = $("#single-alt");
  box.innerHTML = "";
  if (!l || !a || !b || a === b) { previewRide(null); return; }
  const r = { a, b, ...(singleVia ? { v: singleVia } : {}) };
  previewIds(net.segsOfRide(l, r));
  const alt = net.altVia(l, r);
  if (alt) {
    const now = singleVia && net.needsVia(l, r) ? `今は${esc(net.stationName(l, singleVia))}経由。` : "";
    box.innerHTML = `<span class="hint">${now}回り方が違うときは</span> <button class="small" type="button">反対回り（${esc(net.stationName(l, alt))}経由）にする</button>`;
    $("button", box).onclick = () => { singleVia = alt; updateSingle(); };
  }
}

function previewRide(line, a, b) {
  previewIds(line && a && b && a !== b ? net.rideSegments(line, a, b) : []);
}

function previewIds(ids) {
  if (!map.getLayer("seg-preview")) return;
  map.setFilter("seg-preview", ["in", ["get", "id"], ["literal", ids]]);
}

function fitLine(line) {
  selectLine(line);
  fitSegs(line.seg.map((x) => x[0]));
}

function fitSegs(ids) {
  let x0 = 180, y0 = 90, x1 = -180, y1 = -90;
  for (const id of ids) {
    const c = segCoords.get(id) || [];
    for (const [x, y] of typeof c[0]?.[0] === "number" ? c : c.flat()) {
      if (x < x0) x0 = x; if (y < y0) y0 = y; if (x > x1) x1 = x; if (y > y1) y1 = y;
    }
  }
  if (x0 > x1) return;
  const mobile = window.innerWidth <= 760;
  map.fitBounds([[x0, y0], [x1, y1]], {
    padding: mobile ? { top: 40, bottom: window.innerHeight * 0.58, left: 30, right: 30 } : { top: 40, bottom: 40, left: 440, right: 60 },
    maxZoom: 13,
    duration: 600,
  });
}

// ---------------- パネル ----------------

const operators = new Map(); // op -> [lines]

function initPanel() {
  for (const l of net.lines) {
    if (!operators.has(l.op)) operators.set(l.op, []);
    operators.get(l.op).push(l);
  }
  for (const ls of operators.values()) ls.sort((a, b) => a.ok.localeCompare(b.ok) || a.name.localeCompare(b.name, "ja"));
  const opSorted = sortedOperators();

  // タブ
  document.querySelectorAll("#tabs button").forEach((b) => {
    b.onclick = () => showTab(b.dataset.tab);
  });
  $("#panel-handle").onclick = () => $("#panel").classList.toggle("collapsed");

  // 乗車登録
  const opSel = $("#ride-op");
  opSel.innerHTML = `<option value="">選択してください</option>` + opSorted.map((op) => `<option>${esc(op)}</option>`).join("");
  opSel.onchange = () => fillLines(opSel.value);
  $("#ride-line").onchange = () => {
    const l = net.lines[+$("#ride-line").value];
    fillStations(l);
    singleVia = null;
    updateSingle();
    if (l) fitLine(l);
    else selectLine(null);
  };
  const onStation = () => { singleVia = null; updateSingle(); };
  $("#ride-from").onchange = onStation;
  $("#ride-to").onchange = onStation;
  $("#sel-chip button")?.addEventListener("click", () => selectLine(null));
  initTrip();
  $("#ride-add").onclick = () => {
    if (rideMode === "trip") return addTrip();
    const l = net.lines[+$("#ride-line").value];
    const a = $("#ride-from").value;
    const b = $("#ride-to").value;
    if (!l || !a || !b) return alert("路線と駅を選んでください");
    if (a === b) return alert("乗った駅と降りた駅が同じです");
    if (!net.rideSegments(l, a, b).length) return alert("この2駅の間の線路がデータ上つながっていません。区間を分けて登録してください。");
    const an = net.stationName(l, a);
    const bn = net.stationName(l, b);
    const v = singleVia && net.needsVia(l, { a, b, v: singleVia }) ? singleVia : undefined;
    withUndo(() => {
      addRide({ line: l.key, a, b, an, bn, ...(v ? { v } : {}), memo: $("#ride-memo").value.trim() });
      if ($("#ride-visit").checked) {
        setVisit(net.codeGroup.get(`${l.id}:${a}`), an, true);
        setVisit(net.codeGroup.get(`${l.id}:${b}`), bn, true);
      }
    }, `${l.name} ${an}〜${bn} を登録しました`);
    $("#ride-memo").value = "";
    previewRide(null);
  };

  // 一括入力
  $("#bulk-search").oninput = renderBulk;
  renderBulk();

  // 設定
  const cfg = getSyncConfig();
  $("#sync-repo").value = cfg.repo || "";
  $("#sync-path").value = cfg.path || "records.json";
  $("#sync-token").value = cfg.token || "";
  $("#sync-save").onclick = () => {
    setSyncConfig({ repo: $("#sync-repo").value.trim(), path: $("#sync-path").value.trim() || "records.json", token: $("#sync-token").value.trim() });
    sync();
  };
  $("#sync-now").onclick = () => sync();
  $("#export").onclick = () => {
    const blob = new Blob([JSON.stringify(store.data, null, 1)], { type: "application/json" });
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = `railway-map-${new Date().toISOString().slice(0, 10)}.json`;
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

function sortedOperators() {
  const minOk = (op) => Math.min(...operators.get(op).map((l) => OK_ORDER[l.ok] ?? 9));
  return [...operators.keys()].sort((a, b) => {
    const ja = minOk(a) <= 1 ? 0 : 1;
    const jb = minOk(b) <= 1 ? 0 : 1;
    return ja - jb || a.localeCompare(b, "ja");
  });
}

function showTab(name) {
  document.querySelectorAll("#tabs button").forEach((b) => b.classList.toggle("active", b.dataset.tab === name));
  document.querySelectorAll(".tab").forEach((t) => t.classList.toggle("hidden", t.id !== `tab-${name}`));
  $("#panel").classList.remove("collapsed");
}

function fillLines(op, selectId) {
  const ls = operators.get(op) || [];
  $("#ride-line").innerHTML = `<option value="">選択してください</option>` + ls.map((l) => `<option value="${l.id}">${esc(l.name)}</option>`).join("");
  if (selectId !== undefined) $("#ride-line").value = selectId;
  fillStations(net.lines[+$("#ride-line").value]);
}

function fillStations(l) {
  const opts = l ? l.st.map((s) => `<option value="${s.c}">${esc(s.n)}</option>`).join("") : "";
  const head = `<option value="">選択してください</option>`;
  $("#ride-from").innerHTML = head + opts;
  $("#ride-to").innerHTML = head + opts;
}

function setRideForm(l, a, b) {
  if (rideMode !== "single") setRideMode("single");
  $("#ride-op").value = l.op;
  fillLines(l.op, String(l.id));
  if (a) $("#ride-from").value = a;
  if (b) $("#ride-to").value = b;
  showTab("ride");
  fitLine(l);
  singleVia = null;
  updateSingle();
}

function rideLabel(r) {
  const [, name] = r.line.split("|");
  if (r.a === "*") return `${name}（全線）`;
  const l = net.byKey.get(r.line);
  const via = r.v && l ? `（${net.stationName(l, r.v)}経由）` : "";
  return `${name} ${r.an}〜${r.bn}${via}`;
}

function renderSummary() {
  let km = 0;
  for (const v of riddenKmByLine.values()) km += v;
  const vis = alive(store.data.visits).length;
  const total = Object.keys(net.stations).length;
  $("#summary").innerHTML =
    `乗車 <b>${fmtKm(km)}</b> / ${fmtKm(net.totalKm)} km（${pct(km, net.totalKm).toFixed(1)}%）　訪問駅 <b>${vis.toLocaleString()}</b> / ${total.toLocaleString()}`;
}

// 一括入力
function lineFull(l) {
  return alive(store.data.rides).find(([, r]) => r.line === l.key && r.a === "*");
}

function renderBulk() {
  const q = $("#bulk-search").value.trim();
  const html = [];
  for (const op of sortedOperators()) {
    const ls = operators.get(op).filter((l) => !q || op.includes(q) || l.name.includes(q));
    if (!ls.length) continue;
    const tot = ls.reduce((a, l) => a + l.km, 0);
    const done = ls.reduce((a, l) => a + (riddenKmByLine.get(l.id) || 0), 0);
    html.push(`<details class="op" data-op="${esc(op)}" ${q ? "open" : ""}>
      <summary><span>${esc(op)}</span><span class="pct">${ls.length}路線・${pct(done, tot).toFixed(0)}%</span></summary>
      <div class="op-body"></div>
    </details>`);
  }
  $("#bulk-list").innerHTML = html.join("") || `<p class="hint">該当なし</p>`;
  document.querySelectorAll("#bulk-list details.op").forEach((d) => {
    d.addEventListener("toggle", () => { if (d.open) renderOpBody(d); });
    if (d.open) renderOpBody(d);
  });
}

function renderBulkOpen() {
  document.querySelectorAll("#bulk-list details.op").forEach((d) => {
    const op = d.dataset.op;
    const ls = operators.get(op);
    const tot = ls.reduce((a, l) => a + l.km, 0);
    const done = ls.reduce((a, l) => a + (riddenKmByLine.get(l.id) || 0), 0);
    $(".pct", d).textContent = `${ls.length}路線・${pct(done, tot).toFixed(0)}%`;
    if (d.open) renderOpBody(d, true);
  });
}

const openStationLists = new Set();

function renderOpBody(d) {
  const op = d.dataset.op;
  const q = $("#bulk-search").value.trim();
  const ls = operators.get(op).filter((l) => !q || op.includes(q) || l.name.includes(q));
  const body = $(".op-body", d);
  body.innerHTML = ls.map((l) => {
    const km = riddenKmByLine.get(l.id) || 0;
    const p = Math.min(100, pct(km, l.km));
    const full = lineFull(l);
    const open = openStationLists.has(l.id);
    return `<div class="line-item" data-line="${l.id}">
      <div class="head">
        <div class="line-main" data-act="show"><span class="name">${esc(l.name)}</span><div class="meta">${OK_NAME[l.ok] || ""}・${l.st.length}駅・${fmtKm(l.km)}km・${p.toFixed(0)}%</div></div>
        <div class="row" style="margin:0">
          <button class="small" data-act="full">${full ? "全線を解除" : "全線乗車済み"}</button>
          <button class="small" data-act="st">${open ? "閉じる" : "駅"}</button>
        </div>
      </div>
      <div class="bar"><i style="width:${p}%"></i></div>
      ${open ? stationEditor(l) : ""}
    </div>`;
  }).join("");
  body.querySelectorAll(".line-item").forEach((item) => {
    const l = net.lines[+item.dataset.line];
    $('[data-act="full"]', item).onclick = () => {
      const f = lineFull(l);
      if (f) removeRide(f[0]);
      else withUndo(() => addRide({ line: l.key, a: "*", b: "*", an: "", bn: "" }), `${l.name} を全線乗車済みにしました`);
    };
    // 路線名（とその下の行）をタップ：開いていなければ地図をその路線へ移動して駅の一覧を開く。開いていれば閉じる
    $('[data-act="show"]', item).onclick = () => {
      if (openStationLists.has(l.id)) {
        openStationLists.delete(l.id);
      } else {
        openStationLists.add(l.id);
        fitLine(l);
      }
      renderOpBody(d);
    };
    $('[data-act="st"]', item).onclick = () => {
      if (openStationLists.has(l.id)) openStationLists.delete(l.id);
      else { openStationLists.add(l.id); fitLine(l); }
      renderOpBody(d);
    };
    item.querySelectorAll("input[data-g]").forEach((cb) => {
      cb.onchange = () => {
        if (cb.checked && extendOn()) extendToStation(l, cb.dataset.c, cb.dataset.g, cb.dataset.n);
        else setVisit(cb.dataset.g, cb.dataset.n, cb.checked);
      };
    });
    item.querySelectorAll("input.extend").forEach((x) => {
      x.onchange = () => {
        try { localStorage.setItem("railmap.extend", x.checked ? "1" : "0"); } catch (_) { /* noop */ }
        document.querySelectorAll("input.extend").forEach((y) => { y.checked = x.checked; });
      };
    });
    $('[data-act="allst"]', item)?.addEventListener("click", () => {
      const on = !l.st.every((s) => isVisited(s.g));
      batch(() => l.st.forEach((s) => setVisit(s.g, s.n, on)));
    });
    item.querySelectorAll(".rf, .rt").forEach((sel) => {
      sel.onchange = () => { if (selLine !== l) selectLine(l); previewRide(l, $(".rf", item).value, $(".rt", item).value); };
    });
    $('[data-act="range"]', item)?.addEventListener("click", () => {
      const a = $(".rf", item).value;
      const b = $(".rt", item).value;
      if (!a || !b || a === b) return alert("乗った駅と降りた駅を選んでください");
      if (!net.rideSegments(l, a, b).length) return alert("この2駅の間の線路がデータ上つながっていません");
      withUndo(() => addRide({ line: l.key, a, b, an: net.stationName(l, a), bn: net.stationName(l, b) }), `${l.name} ${net.stationName(l, a)}〜${net.stationName(l, b)} を登録しました`);
    });
  });
}

function stationEditor(l) {
  const opts = `<option value="">—</option>` + l.st.map((s) => `<option value="${s.c}">${esc(s.n)}</option>`).join("");
  return `<div class="range">
      <label>乗った駅<select class="rf">${opts}</select></label>
      <label>降りた駅<select class="rt">${opts}</select></label>
      <button class="small" data-act="range">区間を追加</button>
    </div>
    <div class="row" style="margin-top:8px"><span class="hint">訪問した駅にチェック</span><button class="small" data-act="allst">全駅を切り替え</button></div>
    <label class="check extend-row"><input type="checkbox" class="extend" ${extendOn() ? "checked" : ""}> チェックした駅まで赤い線を伸ばす（この路線の一番近い乗車済み・訪問済みの駅から）</label>
    <div class="st-list">${l.st.map((s) => `<label><input type="checkbox" data-g="${s.g}" data-c="${s.c}" data-n="${esc(s.n)}" ${isVisited(s.g) ? "checked" : ""}>${esc(s.n)}</label>`).join("")}</div>`;
}

function extendOn() {
  try { return localStorage.getItem("railmap.extend") !== "0"; } catch (_) { return true; }
}

/**
 * 駅を訪問済みにし、同じ路線で一番近い「乗車済みの区間にかかる駅」または「訪問済みの駅」から
 * その駅までを乗車済みにする（見つからなければ訪問済みにするだけ）
 */
function extendToStation(l, code, g, name) {
  const target = "s:" + code;
  const anchors = new Set();
  for (const s2 of l.st) if (s2.c !== code && isVisited(s2.g)) anchors.add("s:" + s2.c);
  for (const [id, u, v] of l.seg) {
    if (!ridden.has(id)) continue;
    if (u.startsWith("s:")) anchors.add(u);
    if (v.startsWith("s:")) anchors.add(v);
  }
  anchors.delete(target);
  const already = ridden.size && l.seg.some(([id, u, v]) => ridden.has(id) && u === target && v === target);
  const { dist } = Network.dijkstra(net.graph(l), target);
  let from = null;
  let best = Infinity;
  for (const n of anchors) {
    const d = dist.get(n);
    if (d !== undefined && d < best) { best = d; from = n.slice(2); }
  }
  if (!from || already) {
    withUndo(() => setVisit(g, name, true), `${name} を訪問済みにしました`);
    return;
  }
  const fn = net.stationName(l, from);
  withUndo(() => {
    setVisit(g, name, true);
    addRide({ line: l.key, a: from, b: code, an: fn, bn: name });
  }, `${l.name} ${fn}〜${name} まで線を伸ばしました`);
}

// 記録一覧
function renderLog() {
  const rides = alive(store.data.rides).sort((a, b) => b[1].t - a[1].t);
  // 乗り継ぎで登録したものは旅行ごとにまとめる
  const trips = new Map();
  for (const [id, r] of rides) if (r.trip) { if (!trips.has(r.trip)) trips.set(r.trip, []); trips.get(r.trip).push([id, r]); }
  const shown = new Set();
  const rideItem = ([id, r]) => `<div class="log-item">
      <div class="head"><span>${esc(rideLabel(r))}</span>
        <span class="row" style="margin:0"><button class="small" data-memo="${id}">メモ</button><button class="small danger" data-del="${id}">削除</button></span></div>
      <div class="meta hint">${esc(r.line.split("|")[0])}</div>
      ${r.memo ? `<div class="memo">${esc(r.memo)}</div>` : ""}
      ${photoStrip("rides", id, r)}
    </div>`;
  const blocks = [];
  for (const entry of rides) {
    const r = entry[1];
    if (r.trip && trips.get(r.trip).length > 1) {
      if (shown.has(r.trip)) continue;
      shown.add(r.trip);
      const legs = trips.get(r.trip).sort((x, y) => (x[1].ti ?? 0) - (y[1].ti ?? 0));
      const title = r.tf && r.tt ? `${r.tf} → ${r.tt}` : `${legs[0][1].an} → ${legs[legs.length - 1][1].bn}`;
      blocks.push(`<div class="trip-block"><div class="head"><b>乗り継ぎ：${esc(title)}</b>
        <button class="small danger" data-deltrip="${esc(r.trip)}">まとめて削除</button></div>${legs.map(rideItem).join("")}</div>`);
    } else blocks.push(rideItem(entry));
  }
  $("#log-rides").innerHTML = blocks.length ? blocks.join("") : `<p class="hint">まだありません</p>`;
  const visits = alive(store.data.visits).sort((a, b) => b[1].t - a[1].t);
  $("#log-visits").innerHTML = visits.length ? visits.map(([g, v]) => `<div class="log-item">
      <div class="head"><a href="#" data-go="${g}">${esc(v.n)}</a>
        <span class="row" style="margin:0"><button class="small" data-vmemo="${g}">メモ</button><button class="small danger" data-vdel="${g}">削除</button></span></div>
      ${v.memo ? `<div class="memo">${esc(v.memo)}</div>` : ""}
      ${photoStrip("visits", g, v)}
    </div>`).join("") : `<p class="hint">まだありません</p>`;

  const el = $("#tab-log");
  bindPhotos(el);
  el.querySelectorAll("[data-deltrip]").forEach((b) => {
    b.onclick = () => {
      const ids = alive(store.data.rides).filter(([, r]) => r.trip === b.dataset.deltrip).map(([id]) => id);
      if (confirm(`この乗り継ぎの${ids.length}区間をまとめて削除しますか？`)) batch(() => ids.forEach((id) => removeRide(id)));
    };
  });
  el.querySelectorAll("[data-del]").forEach((b) => {
    b.onclick = () => { if (confirm("この乗車記録を削除しますか？")) removeRide(b.dataset.del); };
  });
  el.querySelectorAll("[data-memo]").forEach((b) => {
    b.onclick = () => {
      const r = store.data.rides[b.dataset.memo];
      const m = prompt("メモ", r.memo || "");
      if (m !== null) updateRide(b.dataset.memo, { memo: m });
    };
  });
  el.querySelectorAll("[data-vdel]").forEach((b) => {
    b.onclick = () => { const g = b.dataset.vdel; setVisit(g, store.data.visits[g].n, false); };
  });
  el.querySelectorAll("[data-vmemo]").forEach((b) => {
    b.onclick = () => {
      const g = b.dataset.vmemo;
      const v = store.data.visits[g];
      const m = prompt("メモ", v.memo || "");
      if (m !== null) setVisit(g, v.n, true, m);
    };
  });
  el.querySelectorAll("[data-go]").forEach((a) => {
    a.onclick = (ev) => { ev.preventDefault(); goStation(a.dataset.go); };
  });
}

// 達成率
function renderStats() {
  const bar = (label, a, b, unit = "km") => {
    const p = pct(a, b);
    const f = unit === "km" ? fmtKm : (x) => x.toLocaleString();
    return `<div class="stat"><div class="head"><span>${esc(label)}</span><span>${f(a)} / ${f(b)} ${unit}（${p.toFixed(1)}%）</span></div><div class="bar"><i style="width:${Math.min(100, p)}%"></i></div></div>`;
  };
  let km = 0;
  for (const v of riddenKmByLine.values()) km += v;
  const out = [`<h3>全国</h3>`, bar("乗車距離", km, net.totalKm), bar("訪問駅", alive(store.data.visits).length, Object.keys(net.stations).length, "駅")];

  out.push(`<h3>種別ごと</h3>`);
  for (const ok of ["1", "2", "3", "4", "5"]) {
    const ls = net.lines.filter((l) => l.ok === ok);
    const t = ls.reduce((a, l) => a + l.km, 0);
    const d = ls.reduce((a, l) => a + (riddenKmByLine.get(l.id) || 0), 0);
    out.push(bar(OK_NAME[ok], d, t));
  }

  out.push(`<h3 class="row" style="justify-content:space-between">都道府県ごと
    <span class="seg-switch small-switch"><button data-psort="code" class="${prefSort === "code" ? "on" : ""}">北から</button><button data-psort="pct" class="${prefSort === "pct" ? "on" : ""}">達成率順</button></span></h3>`);
  out.push(`<button class="small" id="pref-map-btn" style="margin-bottom:8px">${choroplethOn ? "地図の色分けを消す" : "地図を達成率で色分けする"}</button>`);
  out.push(prefStatsHtml());

  out.push(`<h3>事業者ごと（乗車したところ）</h3>`);
  const rows = [];
  for (const [op, ls] of operators) {
    const t = ls.reduce((a, l) => a + l.km, 0);
    const d = ls.reduce((a, l) => a + (riddenKmByLine.get(l.id) || 0), 0);
    if (d > 0) rows.push([op, d, t]);
  }
  rows.sort((a, b) => pct(b[1], b[2]) - pct(a[1], a[2]));
  out.push(rows.length ? rows.map(([op, d, t]) => bar(op, d, t)).join("") : `<p class="hint">まだありません</p>`);
  out.push(`<p class="hint">距離は地図データの線の長さから計算した概算です（営業キロとは一致しません）。</p>`);
  const el = $("#tab-stats");
  el.innerHTML = out.join("");
  $("#pref-map-btn", el).onclick = () => {
    setChoropleth(!choroplethOn);
    if (choroplethOn) map.fitBounds([[128.5, 30.5], [146, 45.6]], { padding: window.innerWidth <= 760 ? { top: 30, bottom: window.innerHeight * 0.58, left: 10, right: 10 } : { top: 30, bottom: 30, left: 430, right: 60 }, duration: 600 });
  };
  el.querySelectorAll("[data-psort]").forEach((b) => {
    b.onclick = () => { prefSort = b.dataset.psort; renderStats(); };
  });
  el.querySelectorAll("[data-pref]").forEach((r) => {
    r.onclick = () => fitPref(+r.dataset.pref);
  });
}

// ---------------- 都道府県 ----------------

const PREFS = ["", "北海道", "青森県", "岩手県", "宮城県", "秋田県", "山形県", "福島県", "茨城県", "栃木県", "群馬県",
  "埼玉県", "千葉県", "東京都", "神奈川県", "新潟県", "富山県", "石川県", "福井県", "山梨県", "長野県", "岐阜県",
  "静岡県", "愛知県", "三重県", "滋賀県", "京都府", "大阪府", "兵庫県", "奈良県", "和歌山県", "鳥取県", "島根県",
  "岡山県", "広島県", "山口県", "徳島県", "香川県", "愛媛県", "高知県", "福岡県", "佐賀県", "長崎県", "熊本県",
  "大分県", "宮崎県", "鹿児島県", "沖縄県"];
let prefSort = "code";
let prefTotals = null; // [{km, st}]

function prefStats() {
  if (!prefTotals) {
    prefTotals = PREFS.map(() => ({ km: 0, st: 0 }));
    for (const l of net.lines) for (const seg of l.seg) for (const [c, km] of seg[4] || []) prefTotals[c].km += km;
    for (const st of Object.values(net.stations)) if (st.pf) prefTotals[st.pf].st++;
  }
  const done = PREFS.map(() => ({ km: 0, st: 0 }));
  for (const id of ridden) {
    const l = net.segLine.get(id);
    const seg = l.seg.find((x) => x[0] === id);
    for (const [c, km] of seg[4] || []) done[c].km += km;
  }
  for (const [g] of alive(store.data.visits)) {
    const pf = net.stations[g]?.pf;
    if (pf) done[pf].st++;
  }
  return PREFS.map((name, c) => ({ c, name, km: done[c].km, kmAll: prefTotals[c].km, st: done[c].st, stAll: prefTotals[c].st })).slice(1);
}

function prefStatsHtml() {
  const rows = prefStats();
  if (prefSort === "pct") rows.sort((a, b) => pct(b.km, b.kmAll) - pct(a.km, a.kmAll) || a.c - b.c);
  return `<div class="pref-list">${rows.map((r) => {
    const p = pct(r.km, r.kmAll);
    return `<div class="stat pref" data-pref="${r.c}">
      <div class="head"><span>${r.name}</span><span>${fmtKm(r.km)} / ${fmtKm(r.kmAll)} km（${p.toFixed(1)}%）</span></div>
      <div class="bar"><i style="width:${Math.min(100, p)}%"></i></div>
      <div class="sub">訪問駅 ${r.st} / ${r.stAll}</div>
    </div>`;
  }).join("")}</div><p class="hint">県境をまたぐ区間は、線の長さを県ごとに按分しています。タップするとその都道府県へ移動します。</p>`;
}

// ---------------- 都道府県の色分け地図 ----------------

let choroplethOn = false;
let prefsLoaded = null;
const PREF_STEPS = [0, 10, 25, 50, 75, 100];

async function setChoropleth(on) {
  choroplethOn = on;
  try { localStorage.setItem("railmap.choropleth", on ? "1" : "0"); } catch (_) { /* noop */ }
  $("#pref-toggle")?.classList.toggle("on", on);
  $("#pref-legend").classList.toggle("hidden", !on);
  $("#pref-map-btn") && ($("#pref-map-btn").textContent = on ? "地図の色分けを消す" : "地図を達成率で色分けする");
  if (on && !prefsLoaded) {
    prefsLoaded = fetch("data/prefs.geojson?v=__V__").then((r) => r.json()).then((geo) => {
      map.addSource("pref", { type: "geojson", data: geo });
      const p = ["coalesce", ["feature-state", "p"], 0];
      map.addLayer({
        id: "pref-fill", type: "fill", source: "pref",
        paint: {
          "fill-color": ["case", ["<=", p, 0], "#d0d7de",
            ["interpolate", ["linear"], p, 0, "#fde4d8", 10, "#f9b99c", 25, "#f28a63", 50, "#e4572e", 75, "#b8401c", 100, "#7d2a10"]],
          "fill-opacity": ["case", ["<=", p, 0], 0.25, 0.6],
        },
      }, "seg-base");
      map.addLayer({
        id: "pref-line", type: "line", source: "pref",
        paint: { "line-color": "#57606a", "line-width": ["interpolate", ["linear"], ["zoom"], 4, 0.5, 9, 1.2], "line-opacity": 0.6 },
      }, "seg-base");
    });
  }
  if (prefsLoaded) await prefsLoaded;
  for (const id of ["pref-fill", "pref-line"]) {
    if (map.getLayer(id)) map.setLayoutProperty(id, "visibility", on ? "visible" : "none");
  }
  paintPrefs();
}

function paintPrefs() {
  if (!choroplethOn || !map?.getSource("pref")) return;
  for (const r of prefStats()) map.setFeatureState({ source: "pref", id: r.c }, { p: pct(r.km, r.kmAll) });
}

function showPrefPopup(c, lngLat) {
  const r = prefStats().find((x) => x.c === c);
  if (!r) return;
  openPopup(lngLat, `<div class="pop">
    <h4>${esc(r.name)}</h4>
    <div class="lines">乗車 ${fmtKm(r.km)} / ${fmtKm(r.kmAll)} km（${pct(r.km, r.kmAll).toFixed(1)}%）<br>訪問駅 ${r.st} / ${r.stAll}</div>
    <div class="row"><button class="small" id="pz">この都道府県へ移動</button></div>
  </div>`, (el) => {
    $("#pz", el).onclick = () => { popup.remove(); fitPref(c); };
  });
}

function fitPref(c) {
  let x0 = 180, y0 = 90, x1 = -180, y1 = -90;
  for (const st of Object.values(net.stations)) {
    if (st.pf !== c) continue;
    const [x, y] = st.p;
    if (x < x0) x0 = x; if (y < y0) y0 = y; if (x > x1) x1 = x; if (y > y1) y1 = y;
  }
  if (x0 > x1) return;
  selectLine(null);
  const mobile = window.innerWidth <= 760;
  map.fitBounds([[x0, y0], [x1, y1]], {
    padding: mobile ? { top: 40, bottom: window.innerHeight * 0.58, left: 30, right: 30 } : { top: 40, bottom: 40, left: 440, right: 60 },
    maxZoom: 12,
    duration: 600,
  });
}

// ---------------- 乗り継ぎ登録 ----------------

let rideMode = "single";
let tripLegs = null;

function setRideMode(mode) {
  rideMode = mode;
  document.querySelectorAll(".seg-switch button").forEach((b) => b.classList.toggle("on", b.dataset.mode === mode));
  $("#mode-single").classList.toggle("hidden", mode !== "single");
  $("#mode-trip").classList.toggle("hidden", mode !== "trip");
  $("#ride-add").textContent = mode === "trip" ? "この経路で乗車済みにする" : "この区間を乗車済みにする";
  $("#ride-hint").textContent = mode === "trip"
    ? "最短の経路を自動で探します。思った経路にならないときは経由駅を足してください。"
    : "地図上の駅や線をタップしても登録できます。";
  previewIds([]);
  if (mode === "trip") { selectLine(null); updateTrip(); }
}

function makePicker(box, onPick) {
  const input = $("input", box);
  const list = $(".pick-results", box);
  keyNav(input, list);
  input.oninput = () => {
    delete input.dataset.g;
    $(".picked", box)?.remove();
    list.innerHTML = input.value.trim() ? stationHitsHtml(findStations(input.value, 20)) : "";
    list.querySelectorAll("[data-g]").forEach((b) => {
      b.onclick = () => {
        const g = b.dataset.g;
        const st = net.stations[g];
        input.value = st.n;
        input.dataset.g = g;
        list.innerHTML = "";
        const hint = document.createElement("div");
        hint.className = "picked";
        hint.textContent = stationOps(st, g);
        box.appendChild(hint);
        onPick();
      };
    });
    onPick();
  };
  input.onblur = () => setTimeout(() => { list.innerHTML = ""; }, 200);
}

function initTrip() {
  document.querySelectorAll(".seg-switch button").forEach((b) => { b.onclick = () => setRideMode(b.dataset.mode); });
  makePicker($("#trip-from"), updateTrip);
  makePicker($("#trip-to"), updateTrip);
  $("#trip-shinkansen").onchange = updateTrip;
  $("#trip-add-via").onclick = () => {
    const box = document.createElement("div");
    box.className = "picker";
    box.innerHTML = `<div class="via-row"><label>経由駅<input type="search" placeholder="駅名" autocomplete="off"></label><button class="small" title="削除">×</button></div><div class="pick-results"></div>`;
    $("button", box).onclick = () => { box.remove(); updateTrip(); };
    $("#trip-vias").appendChild(box);
    makePicker(box, updateTrip);
    $("input", box).focus();
  };
}

function tripStations() {
  const boxes = [$("#trip-from"), ...document.querySelectorAll("#trip-vias .picker"), $("#trip-to")];
  return boxes.map((b) => $("input", b).dataset.g || null);
}

let tripCands = [];
let tripSel = 0;

function updateTrip() {
  tripLegs = null;
  tripCands = [];
  const out = $("#trip-result");
  const gs = tripStations();
  if (!gs[0] || !gs[gs.length - 1]) { out.innerHTML = ""; previewIds([]); return; }
  if (gs.includes(null)) { out.textContent = "経由駅を候補から選んでください"; previewIds([]); return; }
  tripCands = net.routes(gs, { shinkansen: $("#trip-shinkansen").checked });
  if (!tripCands.length) { out.textContent = "経路が見つかりませんでした（線路がつながっていない可能性があります）"; previewIds([]); return; }
  tripSel = 0;
  renderTrip(true);
}

function legSegs(x) { return net.segsOfRide(x.lineObj, x); }

function renderTrip(fit) {
  const out = $("#trip-result");
  const cand = tripCands[tripSel];
  tripLegs = cand.legs;
  cand.ids = [...new Set(tripLegs.flatMap(legSegs))];
  cand.km = cand.ids.reduce((a, id) => a + net.segLen.get(id), 0);
  const list = tripCands.length > 1 ? `<div class="cands">${tripCands.map((c, i) => `
    <label class="cand ${i === tripSel ? "on" : ""}"><input type="radio" name="cand" value="${i}" ${i === tripSel ? "checked" : ""}>
      <span><b>候補${i + 1}</b>（約${fmtKm(c.km)}km）<br><span class="hint">${esc(c.legs.map((x) => x.lineObj.name).join(" → "))}</span></span></label>`).join("")}</div>` : "";
  const items = tripLegs.map((x, i) => {
    const via = x.v && net.needsVia(x.lineObj, x) ? `（${esc(net.stationName(x.lineObj, x.v))}経由）` : "";
    const alt = net.altVia(x.lineObj, x);
    return `<li>${esc(x.lineObj.name)}　${esc(net.stationName(x.lineObj, x.a))} → ${esc(net.stationName(x.lineObj, x.b))}${via}<span class="hint">（${esc(x.lineObj.op)}）</span>
      ${alt ? `<button class="small" data-alt="${i}" data-v="${alt}">反対回り（${esc(net.stationName(x.lineObj, alt))}経由）</button>` : ""}</li>`;
  });
  out.innerHTML = `${list}<div>選んだ経路（約${fmtKm(cand.km)}km）</div><ol>${items.join("")}</ol>
    <p class="hint">思った経路と違うときは、候補を切り替えるか、「反対回り」や経由駅の追加で直せます。</p>`;
  out.querySelectorAll('input[name="cand"]').forEach((r) => {
    r.onchange = () => { tripSel = +r.value; renderTrip(true); };
  });
  out.querySelectorAll("[data-alt]").forEach((b) => {
    b.onclick = () => { tripLegs[+b.dataset.alt].v = b.dataset.v; renderTrip(false); };
  });
  previewIds(cand.ids);
  if (fit) fitSegs(cand.ids);
}

function addTrip() {
  if (!tripLegs) return alert("乗った駅と降りた駅を候補から選んでください");
  const memo = $("#ride-memo").value.trim();
  const trip = Date.now().toString(36);
  const first = tripLegs[0];
  const last = tripLegs[tripLegs.length - 1];
  const fromN = net.stationName(first.lineObj, first.a);
  const toN = net.stationName(last.lineObj, last.b);
  withUndo(() => {
    tripLegs.forEach((x, i) => {
      addRide({
        line: x.line, a: x.a, b: x.b,
        ...(x.v && net.needsVia(x.lineObj, x) ? { v: x.v } : {}),
        an: net.stationName(x.lineObj, x.a), bn: net.stationName(x.lineObj, x.b),
        memo: i === 0 ? memo : "", trip, ti: i, tf: fromN, tt: toN,
      });
    });
    if ($("#ride-visit").checked) {
      setVisit(net.codeGroup.get(`${first.lineObj.id}:${first.a}`), fromN, true);
      setVisit(net.codeGroup.get(`${last.lineObj.id}:${last.b}`), toN, true);
    }
  }, `${fromN}→${toN}（${tripLegs.length}区間）を登録しました`);
  $("#ride-memo").value = "";
  previewIds([]);
}

// ---------------- 取り消し ----------------

/** fn の中で増えた乗車記録・訪問駅を、トーストの「取り消す」で元に戻せるようにする */
function withUndo(fn, msg) {
  const ridesBefore = new Set(alive(store.data.rides).map(([id]) => id));
  const visitsBefore = new Set(alive(store.data.visits).map(([g]) => g));
  batch(fn);
  const newRides = alive(store.data.rides).map(([id]) => id).filter((id) => !ridesBefore.has(id));
  const newVisits = alive(store.data.visits).filter(([g]) => !visitsBefore.has(g));
  toast(msg, {
    label: "取り消す",
    run: () => {
      batch(() => {
        newRides.forEach((id) => removeRide(id));
        newVisits.forEach(([g, v]) => setVisit(g, v.n, false));
      });
      toast("取り消しました");
    },
  });
}

// ---------------- 写真 ----------------

function photoStrip(kind, id, rec) {
  const ps = rec?.photos || [];
  return `<div class="photos" data-kind="${kind}" data-id="${esc(id)}">
    ${ps.map((p, i) => `<img data-photo="${esc(p)}" data-i="${i}" alt="">`).join("")}
    <label class="addphoto" title="写真を追加">＋写真<input type="file" accept="image/*" multiple hidden></label>
  </div>`;
}

/** el の中の写真欄にイベントを付ける。name は訪問駅の駅名（未訪問なら写真追加で訪問済みにする） */
function bindPhotos(el, name, after) {
  el.querySelectorAll(".photos").forEach((box) => {
    const { kind, id } = box.dataset;
    hydrate(box);
    box.querySelectorAll("img[data-photo]").forEach((img) => {
      img.onclick = () => {
        const ps = store.data[kind][id]?.photos || [];
        viewer(ps, +img.dataset.i, async (path) => {
          try {
            await deletePhoto(path);
            removePhoto(kind, id, path);
            after?.();
          } catch (e) { alert(e.message); }
        });
      };
    });
    box.querySelector("input[type=file]").onchange = async (ev) => {
      const files = [...ev.target.files];
      ev.target.value = "";
      if (!files.length) return;
      if (!photosEnabled()) return alert("写真を保存するには、先に「設定」タブで同期を設定してください");
      toast(`写真をアップロード中…（${files.length}枚）`);
      try {
        for (const f of files) addPhoto(kind, id, await uploadPhoto(f), name);
        toast("写真を追加しました");
        after?.();
      } catch (e) { alert(e.message); }
    };
  });
}

// ---------------- 駅名検索 ----------------

const normName = (t) => t.normalize("NFKC").replace(/[ぁ-ゖ]/g, (c) => String.fromCharCode(c.charCodeAt(0) + 0x60));

/** 駅名で駅グループを探す（完全一致→前方一致→部分一致の順） */
function findStations(text, limit = 30) {
  const q = normName(text.trim());
  if (!q) return [];
  const hits = [];
  for (const [g, st] of Object.entries(net.stations)) {
    const n = normName(st.n);
    if (n.includes(q)) hits.push([n === q ? 0 : n.startsWith(q) ? 1 : 2, g, st]);
  }
  hits.sort((a, b) => a[0] - b[0] || a[2].n.length - b[2].n.length || b[2].l.length - a[2].l.length);
  // 同じ名前で近くにある駅（東京駅と京葉線の東京駅など）は1つにまとめる
  const out = [];
  const used = new Set();
  for (const [, g, st] of hits) {
    if (used.has(g)) continue;
    used.add(g);
    (net.near.get(g) || []).forEach((x) => used.add(x));
    out.push([g, st]);
    if (out.length >= limit) break;
  }
  return out;
}

function stationOps(st, g) {
  const ls = [...st.l, ...(net.near.get(g) || []).flatMap((x) => net.stations[x].l)];
  return [...new Set(ls.map((id) => net.lines[id].op))].join("・");
}

function stationHitsHtml(hits) {
  return hits.map(([g, st], i) => `<button data-g="${g}" tabindex="-1" class="${i === 0 ? "active" : ""}"><b>${esc(st.n)}</b> <span class="hint">${esc(stationOps(st, g))}</span>${isVisited(g) ? " ✔" : ""}</button>`).join("")
    || `<p class="hint">見つかりません</p>`;
}

/**
 * 駅名の候補リストをキーボードで選べるようにする。
 * ↑↓：候補を移動 / Enter・Tab：選んでいる候補（最初は一番上）に決定 / Esc：候補を閉じる
 * Tab は決定したうえで、そのまま次の入力欄へ進む。
 */
function keyNav(input, list) {
  input.addEventListener("keydown", (e) => {
    const items = [...list.querySelectorAll("[data-g]")];
    if (!items.length) return;
    let i = items.findIndex((x) => x.classList.contains("active"));
    const move = (d) => {
      e.preventDefault();
      i = Math.max(0, Math.min(items.length - 1, (i < 0 ? -1 : i) + d));
      items.forEach((x, k) => x.classList.toggle("active", k === i));
      items[i].scrollIntoView({ block: "nearest" });
    };
    if (e.key === "ArrowDown") move(1);
    else if (e.key === "ArrowUp") move(-1);
    else if (e.key === "Enter" && !e.isComposing) { e.preventDefault(); items[Math.max(i, 0)].click(); }
    else if (e.key === "Tab" && !e.shiftKey && !e.isComposing) items[Math.max(i, 0)].click();
    else if (e.key === "Escape") list.innerHTML = "";
  });
}

function initSearch() {
  const input = $("#search");
  const list = $("#search-results");
  keyNav(input, list);
  input.oninput = () => {
    if (!input.value.trim()) { list.innerHTML = ""; return; }
    list.innerHTML = stationHitsHtml(findStations(input.value));
    list.querySelectorAll("[data-g]").forEach((b) => {
      b.onclick = () => {
        const g = b.dataset.g;
        list.innerHTML = "";
        input.value = "";
        input.blur();
        goStation(g);
      };
    });
  };
}

function goStation(g) {
  const s = net.stations[g];
  if (!s) return;
  if (window.innerWidth <= 760) $("#panel").classList.add("collapsed");
  map.flyTo({ center: s.p, zoom: Math.max(map.getZoom(), 13) });
  map.once("moveend", () => showStationPopup(g, s.p));
}

let toastTimer;
function toast(msg, action) {
  let el = $("#toast");
  if (!el) {
    el = document.createElement("div");
    el.id = "toast";
    document.body.appendChild(el);
  }
  el.innerHTML = `<span>${esc(msg)}</span>${action ? `<button type="button">${esc(action.label)}</button>` : ""}`;
  if (action) $("button", el).onclick = () => { el.style.display = "none"; action.run(); };
  el.style.display = "flex";
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { el.style.display = "none"; }, action ? 8000 : 2500);
}

main().catch((e) => {
  $("#loading").textContent = "読み込みに失敗しました：" + e.message;
  console.error(e);
});
