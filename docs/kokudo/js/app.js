// 国道マップ：国道を選ぶと、その国道が通っている所を地図で強調する（走った記録は付けない）
import { $, esc, PREFS, normName, keyNav } from "../../common/ui.js?v=__V__";
import { createBaseMap, fitPadding } from "../../common/basemap.js?v=__V__";
import { loadTrivia, triviaIndex, renderTriviaTab, triviaLines, showTriviaBanner } from "../../common/trivia.js?v=__V__";

const COLOR_ALL = "#3d6fd1";
const COLOR_SEL = "#e4572e";
const OSM_LINK = '<a href="https://www.openstreetmap.org/copyright" target="_blank">© OpenStreetMap contributors</a>';
const GROUPS = [
  { label: "1〜58号", lo: 1, hi: 58 },
  { label: "101〜199号", lo: 101, hi: 199 },
  { label: "200〜299号", lo: 200, hi: 299 },
  { label: "300〜399号", lo: 300, hi: 399 },
  { label: "400〜507号", lo: 400, hi: 507 },
];
const NONE = ["==", ["get", "r"], ""]; // 何にも当てはまらない filter

let data;
let map;
let popup;
const byN = new Map(); // 番号 -> 国道 { n, from?, to?, pf: [都道府県コード], w?, wd? }
const bounds = new Map(); // 番号 -> [西, 南, 東, 北]
const partners = new Map(); // 番号 -> 重複区間で一緒になる国道の番号の Set
let selected = null;
let trivia = []; // 豆知識（data/trivia.json）
let triviaBy = new Map(); // 国道の番号（文字列） -> 豆知識
let prefFilter = 0;
const openGroups = new Set();

const routeName = (n) => `国道${n}号`;
const fromTo = (r) => (r.from || r.to ? `${r.from || "?"}〜${r.to || "?"}` : "");
const has = (n) => ["in", `,${n},`, ["get", "r"]];

start().catch((e) => {
  $("#loading").textContent = `読み込みに失敗しました：${e.message}`;
  console.error(e);
});

async function start() {
  const res = await fetch("data/routes.json?v=__V__");
  if (!res.ok) throw new Error(`データを読めません (${res.status})`);
  data = await res.json();
  data.routes.forEach((r) => byN.set(r.n, r));
  const features = decodeLines(data);
  trivia = await loadTrivia("data/trivia.json?v=__V__");
  triviaBy = triviaIndex(trivia);

  initMap(features);
  initPanel();
  initSearch();
  renderAll();
  renderTriviaTab($("#tab-trivia"), trivia, goTrivia);
  $("#loading").remove();

  const n = parseInt(location.hash.slice(1), 10);
  if (byN.has(n)) map.once("load", () => select(n, { fit: true }));
}

/** 差分の整数で入っている線をほどき、地図の地物にする（あわせて国道ごとの範囲と重複区間を数える） */
function decodeLines(d) {
  const s = d.scale;
  return d.lines.map((l) => {
    const coords = [];
    let x = 0;
    let y = 0;
    for (let i = 0; i < l.c.length; i += 2) {
      x += l.c[i];
      y += l.c[i + 1];
      coords.push([x / s, y / s]);
    }
    for (const n of l.r) {
      let b = bounds.get(n);
      if (!b) bounds.set(n, (b = [180, 90, -180, -90]));
      for (const [cx, cy] of coords) {
        if (cx < b[0]) b[0] = cx;
        if (cy < b[1]) b[1] = cy;
        if (cx > b[2]) b[2] = cx;
        if (cy > b[3]) b[3] = cy;
      }
      if (l.r.length > 1) {
        if (!partners.has(n)) partners.set(n, new Set());
        l.r.forEach((m) => m !== n && partners.get(n).add(m));
      }
    }
    return {
      type: "Feature",
      properties: { r: `,${l.r.join(",")},`, f: l.f ? 1 : 0 },
      geometry: { type: "LineString", coordinates: coords },
    };
  });
}

// ---------------- 地図 ----------------

function initMap(features) {
  map = createBaseMap({ attribution: OSM_LINK });
  map.on("load", () => {
    map.addSource("kd", { type: "geojson", data: { type: "FeatureCollection", features } });
    const road = ["==", ["get", "f"], 0];
    const ferry = ["==", ["get", "f"], 1];
    map.addLayer({
      id: "kd-all", type: "line", source: "kd", filter: road,
      layout: { "line-cap": "round", "line-join": "round" },
      paint: {
        "line-color": COLOR_ALL,
        "line-opacity": ["interpolate", ["linear"], ["zoom"], 4, 0.35, 10, 0.6],
        "line-width": ["interpolate", ["linear"], ["zoom"], 4, 0.6, 8, 1.2, 12, 2.5],
      },
    });
    map.addLayer({
      id: "kd-all-ferry", type: "line", source: "kd", filter: ferry,
      paint: { "line-color": COLOR_ALL, "line-opacity": 0.5, "line-width": 1, "line-dasharray": [2, 2] },
    });
    map.addLayer({
      id: "kd-sel-casing", type: "line", source: "kd", filter: NONE,
      layout: { "line-cap": "round", "line-join": "round" },
      paint: { "line-color": "#ffffff", "line-width": ["interpolate", ["linear"], ["zoom"], 4, 4.5, 8, 6.5, 12, 9] },
    });
    map.addLayer({
      id: "kd-sel", type: "line", source: "kd", filter: NONE,
      layout: { "line-cap": "round", "line-join": "round" },
      paint: { "line-color": COLOR_SEL, "line-width": ["interpolate", ["linear"], ["zoom"], 4, 2.5, 8, 4, 12, 6] },
    });
    map.addLayer({
      id: "kd-sel-ferry", type: "line", source: "kd", filter: NONE,
      paint: { "line-color": COLOR_SEL, "line-width": 2.5, "line-dasharray": [2, 1.5] },
    });
    // タップしやすいように、見えない太い線を重ねる
    map.addLayer({
      id: "kd-hit", type: "line", source: "kd",
      paint: { "line-color": "#000000", "line-opacity": 0, "line-width": 14 },
    });
    applyPrefFilter();
    map.on("click", onMapClick);
    map.on("mouseenter", "kd-hit", () => { map.getCanvas().style.cursor = "pointer"; });
    map.on("mouseleave", "kd-hit", () => { map.getCanvas().style.cursor = ""; });
  });
}

/** 都道府県で絞り込んでいるときは、地図もその都道府県を通る国道だけにする */
function applyPrefFilter() {
  if (!map.getLayer("kd-all")) return;
  const ns = prefFilter ? data.routes.filter((r) => r.pf.includes(prefFilter)).map((r) => r.n) : null;
  const only = ns ? (ns.length ? ["any", ...ns.map(has)] : NONE) : true;
  map.setFilter("kd-all", ["all", ["==", ["get", "f"], 0], only]);
  map.setFilter("kd-all-ferry", ["all", ["==", ["get", "f"], 1], only]);
  map.setFilter("kd-hit", ns ? only : null);
}

function onMapClick(e) {
  const pad = 8;
  const box = [[e.point.x - pad, e.point.y - pad], [e.point.x + pad, e.point.y + pad]];
  const hits = map.queryRenderedFeatures(box, { layers: ["kd-hit"] });
  const ns = [...new Set(hits.flatMap((f) => f.properties.r.split(",").filter(Boolean).map(Number)))]
    .filter((n) => byN.has(n))
    .sort((a, b) => a - b);
  // 何もない所のタップでは動かさない（拡大はダブルタップかピンチ）
  if (!ns.length) return;
  if (ns.length === 1) {
    select(ns[0]);
    return;
  }
  // 重なっている所では、どの国道かを選んでもらう
  const html = `<div class="pop"><h4>どの国道を表示しますか</h4><div class="choices">${ns
    .map((n) => `<button type="button" data-n="${n}"><span class="shield">${n}</span>${esc(fromTo(byN.get(n)))}</button>`)
    .join("")}</div></div>`;
  popup?.remove();
  popup = new maplibregl.Popup({ maxWidth: "300px" }).setLngLat(e.lngLat).setHTML(html).addTo(map);
  popup.getElement().querySelectorAll("[data-n]").forEach((b) => {
    b.onclick = () => {
      popup.remove();
      select(+b.dataset.n);
    };
  });
}

/**
 * 国道を選んで強調する。
 * @param {number|null} n 番号（null で選ぶのをやめる）
 * @param {{fit?: boolean}} [o] fit: その国道の全体が入るように地図を動かす
 */
function select(n, { fit = false } = {}) {
  selected = n;
  const f = n ? has(n) : NONE;
  if (map.getLayer("kd-sel")) {
    map.setFilter("kd-sel-casing", n ? ["all", ["==", ["get", "f"], 0], f] : NONE);
    map.setFilter("kd-sel", n ? ["all", ["==", ["get", "f"], 0], f] : NONE);
    map.setFilter("kd-sel-ferry", n ? ["all", ["==", ["get", "f"], 1], f] : NONE);
  }
  const chip = $("#sel-chip");
  if (n) {
    const r = byN.get(n);
    $("span", chip).textContent = `${routeName(n)}${fromTo(r) ? `（${fromTo(r)}）` : ""}`;
    chip.hidden = false;
    history.replaceState(null, "", `#${n}`);
    if (fit) fitRoute(n);
    showTriviaBanner(triviaBy.get(String(n)));
  } else {
    chip.hidden = true;
    showTriviaBanner(null);
    history.replaceState(null, "", location.pathname + location.search);
  }
  renderList();
  renderRoute();
}

/** 豆知識の「地図で見る」：その国道を選び、場所があればそこへ寄る（なければ国道の全体） */
function goTrivia(it) {
  const g = it.go || {};
  if (g.r && byN.has(g.r)) select(g.r, { fit: !g.p });
  if (g.p) {
    if (window.innerWidth <= 760) $("#panel").classList.add("collapsed");
    map.flyTo({ center: g.p, zoom: g.z || 14 });
  }
}

function fitRoute(n) {
  const b = bounds.get(n);
  if (!b) return;
  if (window.innerWidth <= 760) $("#panel").classList.add("collapsed");
  // 上に選んだ国道の名札が出るので、その分だけ上の余白を足す
  const pad = fitPadding();
  map.fitBounds([[b[0], b[1]], [b[2], b[3]]], { padding: { ...pad, top: pad.top + 44 }, maxZoom: 12, duration: 600 });
}

// ---------------- パネル ----------------

function initPanel() {
  document.querySelectorAll("#tabs button").forEach((b) => {
    b.onclick = () => showTab(b.dataset.tab);
  });
  $("#panel-handle").onclick = () => $("#panel").classList.toggle("collapsed");
  $("#sel-chip button").onclick = () => select(null);

  const sel = $("#pref-filter");
  sel.insertAdjacentHTML("beforeend", PREFS.slice(1).map((p, i) => `<option value="${i + 1}">${esc(p)}</option>`).join(""));
  sel.onchange = () => setPrefFilter(+sel.value);

  // 一覧・選んだ国道のタブのボタン（描き直しても効くように、外側でまとめて受ける）
  for (const el of [$("#route-list"), $("#tab-route")]) {
    el.addEventListener("click", (e) => {
      const go = e.target.closest("[data-go]");
      if (go) {
        select(+go.dataset.go, { fit: true });
        return;
      }
      const pf = e.target.closest("[data-pf]");
      if (pf) {
        setPrefFilter(+pf.dataset.pf);
        showTab("list");
        return;
      }
      if (e.target.closest("#fit-route") && selected) fitRoute(selected);
    });
  }
  $("#route-list").addEventListener("toggle", (e) => {
    const d = e.target.closest?.("details[data-k]");
    if (!d) return;
    if (d.open) openGroups.add(+d.dataset.k);
    else openGroups.delete(+d.dataset.k);
  }, true);

  const missing = (data.missing || []).map(routeName).join("・");
  $("#data-source").innerHTML = [
    `国道の線は ${OSM_LINK} のデータ（OpenStreetMap の「国道◯号」のルート、${esc(data.built)} 取得）から作りました。起点・終点もそのルートに書かれているものです。`,
    "バイパス・支線も、その国道として表示します。2つ以上の国道が重なる区間（重用区間）は、どちらを選んでも強調されます。工事中の区間と旧道は含みません。",
    "細かい形は間引いてあるので、拡大すると道路から少しずれて見える所があります。",
    missing ? `OpenStreetMap にルートがないため、表示できない国道があります：${esc(missing)}。` : "",
  ].filter(Boolean).join("<br>");
}

function showTab(name) {
  document.querySelectorAll("#tabs button").forEach((b) => b.classList.toggle("active", b.dataset.tab === name));
  document.querySelectorAll(".tab").forEach((t) => t.classList.toggle("hidden", t.id !== `tab-${name}`));
  $("#panel").classList.remove("collapsed");
}

function setPrefFilter(c) {
  prefFilter = c;
  $("#pref-filter").value = String(c);
  applyPrefFilter();
  renderAll();
}

function renderAll() {
  renderSummary();
  renderList();
  renderRoute();
}

function visibleRoutes() {
  return data.routes.filter((r) => !prefFilter || r.pf.includes(prefFilter));
}

function renderSummary() {
  const n = visibleRoutes().length;
  $("#summary").innerHTML = prefFilter
    ? `${esc(PREFS[prefFilter])}を通る国道 <b>${n}</b> 路線`
    : `国道 <b>${n}</b> 路線`;
}

function renderList() {
  const rs = visibleRoutes();
  const html = GROUPS.map((g, k) => {
    const xs = rs.filter((r) => r.n >= g.lo && r.n <= g.hi);
    if (!xs.length) return "";
    const open = prefFilter || openGroups.has(k) || xs.some((r) => r.n === selected);
    const rows = xs.map((r) => `<button type="button" class="route-row${r.n === selected ? " on" : ""}" data-go="${r.n}">
      <span class="shield">${r.n}</span><span class="rt">${esc(fromTo(r))}</span></button>`).join("");
    return `<details class="op" data-k="${k}"${open ? " open" : ""}><summary><span>${esc(g.label)}</span><span class="pct">${xs.length}路線</span></summary>${rows}</details>`;
  }).join("");
  $("#route-list").innerHTML = html || '<p class="hint">当てはまる国道がありません。</p>';
}

function renderRoute() {
  const el = $("#tab-route");
  if (!selected) {
    el.innerHTML = '<p class="hint">一覧か地図の線から国道を選ぶと、ここに起点・終点や通る都道府県が出ます。</p>';
    return;
  }
  const r = byN.get(selected);
  const pfs = r.pf.map((c) => `<button type="button" data-pf="${c}">${esc(PREFS[c])}</button>`).join("");
  const others = [...(partners.get(selected) || [])].filter((m) => byN.has(m)).sort((a, b) => a - b);
  const links = [
    r.w ? `<a href="https://ja.wikipedia.org/wiki/${encodeURIComponent(r.w)}" target="_blank" rel="noopener">Wikipedia</a>` : "",
  ].filter(Boolean).join("");
  el.innerHTML = `
    <h3><span class="shield big">${r.n}</span>${esc(routeName(r.n))}</h3>
    ${triviaLines(triviaBy.get(String(r.n)))}
    <p class="kv">起点：${esc(r.from || "不明")}<br>終点：${esc(r.to || "不明")}</p>
    <h3>通る都道府県（${r.pf.length}）</h3>
    <div class="pf-chips">${pfs || '<span class="hint">不明</span>'}</div>
    <p class="hint">都道府県をタップすると、その都道府県を通る国道の一覧になります。</p>
    ${others.length ? `<h3>重なる区間がある国道</h3><div class="pf-chips">${others.map((m) => `<button type="button" data-go="${m}"><span class="shield">${m}</span></button>`).join("")}</div>` : ""}
    <div class="row" style="margin-top:14px"><button type="button" id="fit-route">この国道の全体を表示</button>${links}</div>`;
}

// ---------------- 検索 ----------------

function initSearch() {
  const input = $("#search");
  const out = $("#search-results");
  keyNav(input, out);
  input.addEventListener("input", () => {
    const q = normName(input.value.trim()).replace(/^国道/, "").replace(/号$/, "");
    if (!q) {
      out.innerHTML = "";
      return;
    }
    const rows = [];
    if (/^\d+$/.test(q)) {
      const exact = byN.get(+q);
      if (exact) rows.push(exact);
      for (const r of data.routes) if (r !== exact && String(r.n).startsWith(q)) rows.push(r);
    } else {
      PREFS.forEach((p, c) => {
        if (c && normName(p).includes(q)) rows.push({ pref: c });
      });
      for (const r of data.routes) if (normName(fromTo(r)).includes(q)) rows.push(r);
    }
    out.innerHTML = rows.length
      ? rows.slice(0, 30).map((r) => (r.pref
        ? `<button type="button" data-g="p${r.pref}">${esc(PREFS[r.pref])}を通る国道で絞り込む</button>`
        : `<button type="button" data-g="${r.n}"><span class="shield">${r.n}</span>${esc(fromTo(r))}</button>`)).join("")
      : "<p class=\"hint\">見つかりません</p>";
    out.querySelectorAll("[data-g]").forEach((b) => {
      b.onclick = () => {
        out.innerHTML = "";
        input.value = "";
        input.blur();
        const g = b.dataset.g;
        if (g.startsWith("p")) {
          setPrefFilter(+g.slice(1));
          showTab("list");
        } else {
          select(+g, { fit: true });
        }
      };
    });
  });
}
