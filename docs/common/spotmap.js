// 地点のマップ（百名城・道の駅など）の共通の画面：地図・一覧・記録・達成率・検索・設定。
// マップごとの違い（データの読み方・分け方・ふきだしの中身など）は startSpotMap に渡す設定で決める。
import { photoStrip, bindPhotoBoxes } from "./photos.js?v=__V__";
import { $, esc, pct, PREFS, normName, keyNav, toast } from "./ui.js?v=__V__";
import { createBaseMap, fitPadding, fitPopupOnOpen } from "./basemap.js?v=__V__";
import { loadTrivia, triviaIndex, renderTriviaTab, triviaLines } from "./trivia.js?v=__V__";

const COLOR_VISITED = "#e4572e";
const COLOR_SEL = "#1f6feb";
const MAX_LABELS = 400; // 一度に出す名前の数の上限（多いと地図の動きが重くなる）

export function today() {
  const d = new Date();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}

/** "2026-05-05" → "2026/5/5" */
export const fmtDate = (d) => (d ? d.replace(/^(\d{4})-0?(\d+)-0?(\d+)$/, "$1/$2/$3") : "");

/** 消すと失うもの（日付・メモ・写真）がある記録か */
const hasDetails = (v) => !!(v && (v.d || v.memo || v.photos?.length));

let cfg; // startSpotMap に渡された設定
let st; // 記録（spotstore.js）
let items = []; // 地点 [{ id, n: 名前, y?: 読み, pf: 都道府県コード, p: [経度, 緯度], ... }]
const byId = new Map();
let groups = []; // 一覧・達成率の分け方 [{ key, label, items, children?: [{ key, label, items }] }]
let map;
let popup;
let filterIdx = 0; // cfg.filters の何番目で絞り込んでいるか
const labels = new Map(); // id -> 地図に出している名前の Marker
let prefSort = "code";
let trivia = []; // 豆知識（common/trivia.js）
let triviaBy = new Map(); // 💡を出す相手（地点の ID など）→ 豆知識

/**
 * その相手（地点の ID・街道の ID など）の豆知識。
 * @param {string} key 相手
 * @returns {object[]|undefined}
 */
export const triviaFor = (key) => triviaBy.get(String(key));

const filterOk = (it) => !cfg.filters || !cfg.filters[filterIdx].test || cfg.filters[filterIdx].test(it);
const visitedCount = (xs) => xs.reduce((n, it) => n + (st.isVisited(it.id) ? 1 : 0), 0);
const unit = () => cfg.unit || "";

/**
 * 地点のマップを起動する。
 * @param {object} c 設定
 * @param {object} c.store        createSpotStore で作った記録
 * @param {string} c.dataUrl      地点のデータの URL
 * @param {(data) => object[]} c.items   データから地点の配列を取り出す（id は文字列）
 * @param {(data, items) => object[]} c.groups  一覧・達成率の分け方
 * @param {(data) => string} c.sourceHtml  設定タブの「データについて」の HTML
 * @param {string} c.attribution  地図の右下に出す出典
 * @param {string} c.unit         数える単位（"城"・"駅"）
 * @param {string} c.exportName   書き出すファイル名の頭
 * @param {number} [c.labelZoom]  名前を出し始めるズーム
 * @param {boolean} [c.labelCollide]  true なら、名前の枠が重なる地点は名前を出さない（引いた地図向け）
 * @param {(it: object) => number} [c.labelPriority]  labelCollide のとき、名前を先に出す順（小さいほど先）
 * @param {Array<{label, test?, expr?, group?}>} [c.filters] 一覧と地図の絞り込み（expr は地図の filter 式、group(key) は一覧に出す最上位のまとまり）
 * @param {(it) => object} [c.featureProps]  地図の地点に持たせる属性（paint で使う）
 * @param {(visited) => object} [c.paint]    地点の circle の paint（visited は訪問済みかの式）
 * @param {(items) => string} c.summary      上の行（行った数など）の HTML
 * @param {(it) => string} [c.badge]          名前の前に付ける札の HTML
 * @param {(it) => string} c.popupLines       ふきだしの名前の下の HTML
 * @param {(it) => string} c.popupLinks       ふきだしの下のリンクの HTML
 * @param {(it) => string} [c.rowTag]         一覧の行の名前の前の小さな文字
 * @param {(it) => string} c.rowHint          一覧の行の名前の後ろの小さな文字
 * @param {(it) => string} c.place            記録タブ・検索に出す所在地
 * @param {(items) => string} [c.statSub]     達成率の棒の下に出す内訳
 * @param {(bar, visitedCount, items) => string[]} [c.extraStats]  達成率の「全体」に足す棒
 * @param {string} [c.prefNote]               達成率の都道府県ごとの下の注意書き
 * @param {(it) => number|null} [c.numberOf]  検索で番号の完全一致を最優先にするときの番号
 * @param {(it) => string} [c.searchHint]     検索結果の名前の後ろの小さな文字（省くと所在地）
 * @param {(it) => string} [c.searchText]     検索で所在地と同じように探す言葉（旧街道の街道名など）
 * @param {string} [c.groupStatsTitle]        達成率のまとまりごとの見出し（省くと「地方ごと」）
 * @param {boolean} [c.statChildren]          達成率で、まとまりの中のまとまり（children）の棒も出す
 * @param {(map) => void} [c.onMapLoad]       地図の読み込み後、地点の層を足す前に呼ぶ（線を地点の下に描くため）
 * @param {(e, map) => void} [c.onMapClickEmpty]  地点のない所をタップしたときに呼ぶ
 * @param {(key: string, open: boolean) => void} [c.onGroupToggle]  一覧のまとまりを開いた・閉じたときに呼ぶ
 * @param {string} [c.triviaUrl]            豆知識（data/trivia.json）の URL。ページに #tab-trivia があれば「豆知識」タブに一覧を出す
 * @param {(go: object, o: {fit: boolean}) => void} [c.onTriviaGo]  豆知識の「地図で見る」で、地点（go.s）・位置（go.p）のほかの行き先（旧街道の go.r など）を開く。
 *   fit は、地点も位置もないので、その行き先の全体に地図を寄せてほしいとき true
 */
export async function startSpotMap(c) {
  cfg = c;
  st = c.store;
  const res = await fetch(cfg.dataUrl);
  if (!res.ok) throw new Error(`データを読めません (${res.status})`);
  const data = await res.json();
  items = cfg.items(data);
  items.forEach((it, i) => { it._i = i; byId.set(it.id, it); });
  groups = cfg.groups(data, items);
  if (cfg.triviaUrl) {
    trivia = await loadTrivia(cfg.triviaUrl);
    triviaBy = triviaIndex(trivia);
  }
  $("#data-source").innerHTML = cfg.sourceHtml(data);

  initMap();
  initPanel();
  initSearch();
  st.onChange(renderAll);
  st.syncState.onStatus = (s) => { $("#sync-status").textContent = s; };
  renderAll();
  $("#loading").remove();
  if (st.getSyncConfig().token) st.sync();
  document.addEventListener("visibilitychange", () => {
    if (document.visibilityState === "visible" && st.getSyncConfig().token) st.sync();
  });
}

function renderAll() {
  paintMap();
  renderSummary();
  renderList();
  renderLog();
  renderStats();
}

// ---------------- 地図 ----------------

function initMap() {
  map = createBaseMap({ attribution: cfg.attribution });
  const features = items.map((it) => ({
    type: "Feature", id: it._i,
    properties: { i: it._i, ...(cfg.featureProps ? cfg.featureProps(it) : {}) },
    geometry: { type: "Point", coordinates: it.p },
  }));

  map.on("load", () => {
    cfg.onMapLoad?.(map);
    map.addSource("spots", { type: "geojson", data: { type: "FeatureCollection", features } });
    const v = ["boolean", ["feature-state", "v"], false];
    map.addLayer({
      id: "spot", type: "circle", source: "spots",
      paint: cfg.paint ? cfg.paint(v) : {
        "circle-radius": ["interpolate", ["linear"], ["zoom"], 4, 3, 10, 7],
        "circle-color": ["case", v, COLOR_VISITED, "#ffffff"],
        "circle-stroke-color": ["case", v, "#ffffff", "#24292f"],
        "circle-stroke-width": ["case", v, 1.2, 1.6],
      },
    });
    map.addLayer({
      id: "spot-sel", type: "circle", source: "spots",
      filter: ["==", ["get", "i"], -1],
      paint: {
        "circle-radius": ["interpolate", ["linear"], ["zoom"], 4, 8, 10, 14],
        "circle-opacity": 0,
        "circle-stroke-color": COLOR_SEL,
        "circle-stroke-width": 3,
      },
    });
    applyFilter();
    paintMap();
    map.on("click", onMapClick);
    map.on("mouseenter", "spot", () => { map.getCanvas().style.cursor = "pointer"; });
    map.on("mouseleave", "spot", () => { map.getCanvas().style.cursor = ""; });
  });
  map.on("moveend", updateLabels);
}

function paintMap() {
  const ready = map?.getSource("spots");
  for (const it of items) {
    const on = st.isVisited(it.id);
    labels.get(it.id)?.getElement().classList.toggle("visited", on);
    if (ready) map.setFeatureState({ source: "spots", id: it._i }, { v: on });
  }
}

/** 拡大しているときだけ、画面に入っている地点の名前を出す */
function updateLabels() {
  const want = new Set();
  if (map.getZoom() >= (cfg.labelZoom ?? 7)) {
    const b = map.getBounds();
    const inView = items.filter((it) => filterOk(it) && b.contains(it.p));
    for (const it of cfg.labelCollide ? pickLabels(inView) : inView) {
      want.add(it.id);
      if (want.size >= MAX_LABELS) break;
    }
  }
  for (const [id, m] of labels) {
    if (!want.has(id)) { m.remove(); labels.delete(id); }
  }
  for (const id of want) {
    if (labels.has(id)) continue;
    const it = byId.get(id);
    const el = document.createElement("div");
    el.className = "spot-label";
    el.textContent = it.n;
    el.classList.toggle("visited", st.isVisited(id));
    labels.set(id, new maplibregl.Marker({ element: el, anchor: "left", offset: [8, 0] }).setLngLat(it.p).addTo(map));
  }
}

let measureCtx;
/** 名前の札の幅（px）。.spot-label の文字の大きさ（11px）と余白に合わせる */
function labelWidth(text) {
  measureCtx ??= document.createElement("canvas").getContext("2d");
  measureCtx.font = "11px sans-serif";
  return measureCtx.measureText(text).width + 10;
}

/**
 * 名前の札が重ならない地点だけを選ぶ（優先する地点から順に、空いている所に置く）。
 * 札は点の右（offset 8px）に、高さ約 16px で出る。点そのものとも重ならないようにする。
 */
function pickLabels(cands) {
  const prio = cfg.labelPriority || (() => 0);
  const sorted = cands.map((it) => ({ it, pt: map.project(it.p) }))
    .sort((a, b) => prio(a.it) - prio(b.it) || a.pt.y - b.pt.y);
  const boxes = [];
  const hit = (r) => boxes.some((o) => r.x1 < o.x2 && o.x1 < r.x2 && r.y1 < o.y2 && o.y1 < r.y2);
  const out = [];
  for (const { it, pt } of sorted) {
    const r = { x1: pt.x + 6, x2: pt.x + 10 + labelWidth(it.n), y1: pt.y - 9, y2: pt.y + 9 };
    if (hit(r)) continue;
    boxes.push(r, { x1: pt.x - 5, x2: pt.x + 5, y1: pt.y - 5, y2: pt.y + 5 });
    out.push(it);
    if (out.length >= MAX_LABELS) break;
  }
  return out;
}

/** 絞り込みを地図に反映する */
function applyFilter() {
  const f = cfg.filters?.[filterIdx];
  if (map.getLayer("spot")) map.setFilter("spot", f?.expr || null);
  updateLabels();
}

function onMapClick(e) {
  const pad = 10;
  const box = [[e.point.x - pad, e.point.y - pad], [e.point.x + pad, e.point.y + pad]];
  const hit = map.queryRenderedFeatures(box, { layers: ["spot"] });
  if (hit.length) {
    // 重なっているときは、タップした所に一番近い地点
    const near = hit.map((h) => items[h.properties.i])
      .sort((a, b) => dist2(map.project(a.p), e.point) - dist2(map.project(b.p), e.point))[0];
    return showPopup(near.id);
  }
  cfg.onMapClickEmpty?.(e, map);
  // 何もない所のタップでは動かさない（拡大はダブルタップかピンチ。タップで寄ると誤操作が多いため）
}

const dist2 = (a, b) => (a.x - b.x) ** 2 + (a.y - b.y) ** 2;

function openPopup(lngLat, html, bind) {
  if (popup) popup.remove();
  popup = new maplibregl.Popup({ maxWidth: "300px", focusAfterOpen: false }).setLngLat(lngLat).setHTML(html).addTo(map);
  bind(popup.getElement());
  // 豆知識を開いてふきだしが伸びたときも、上が画面の外や名札の下に隠れないようにする
  fitPopupOnOpen(map, popup);
}

function showPopup(id) {
  const it = byId.get(id);
  if (!it) return;
  const v = st.getVisit(id);
  const html = `<div class="pop">
    <h4>${cfg.badge ? cfg.badge(it) : ""}${esc(it.n)}</h4>
    <div class="lines">${cfg.popupLines(it)}</div>
    ${triviaLines(triviaBy.get(id), { fold: true })}
    <label class="check"><input type="checkbox" id="pv" ${v ? "checked" : ""}> 行った</label>
    <label>行った日<span class="date-row"><input type="date" id="pd" value="${esc(v?.d || "")}"><button class="small" type="button" id="ptoday">今日</button></span></label>
    <label>メモ<textarea id="pm" rows="2">${esc(v?.memo || "")}</textarea></label>
    ${photoStrip("visits", id, v)}
    <div class="row links">${cfg.popupLinks(it)}</div>
  </div>`;
  openPopup(it.p, html, (el) => {
    $("#pv", el).onchange = (ev) => {
      if (!ev.target.checked && hasDetails(st.getVisit(id)) && !confirm(`${it.n}の行った日・メモ・写真の記録も消えます。よろしいですか？`)) {
        ev.target.checked = true;
        return;
      }
      st.setVisit(id, it.n, ev.target.checked);
      if (!ev.target.checked) {
        $("#pd", el).value = "";
        $("#pm", el).value = "";
      }
    };
    const setDate = (d) => {
      st.updateVisit(id, it.n, { d });
      $("#pv", el).checked = true;
    };
    $("#pd", el).onchange = (ev) => setDate(ev.target.value);
    $("#ptoday", el).onclick = () => {
      $("#pd", el).value = today();
      setDate($("#pd", el).value);
    };
    $("#pm", el).onchange = (ev) => {
      st.updateVisit(id, it.n, { memo: ev.target.value });
      $("#pv", el).checked = true;
    };
    bindPhotos(el, () => showPopup(id));
  });
  map.setFilter("spot-sel", ["==", ["get", "i"], it._i]);
  popup.on("close", () => { if (map.getLayer("spot-sel")) map.setFilter("spot-sel", ["==", ["get", "i"], -1]); });
}

function goSpot(id) {
  const it = byId.get(id);
  if (!it) return;
  if (window.innerWidth <= 760) $("#panel").classList.add("collapsed");
  map.flyTo({ center: it.p, zoom: Math.max(map.getZoom(), 11) });
  map.once("moveend", () => showPopup(id));
}

/** 豆知識の「地図で見る」：地点が1つならそこへ寄ってふきだしを出し、複数なら全部が入るように寄せる */
function goTrivia(it) {
  const g = it.go || {};
  const ids = [].concat(g.s ?? []).map(String).filter((id) => byId.has(id));
  cfg.onTriviaGo?.(g, { fit: !ids.length && !g.p });
  if (ids.length === 1) return goSpot(ids[0]);
  if (!ids.length && !g.p) return;
  popup?.remove(); // 前に開いていた地点のふきだしは、別の場所へ動くので閉じる
  if (window.innerWidth <= 760) $("#panel").classList.add("collapsed");
  if (g.p) {
    map.flyTo({ center: g.p, zoom: g.z || 12 });
    return;
  }
  const xs = ids.map((id) => byId.get(id).p);
  const b = [Math.min(...xs.map((p) => p[0])), Math.min(...xs.map((p) => p[1])), Math.max(...xs.map((p) => p[0])), Math.max(...xs.map((p) => p[1]))];
  map.fitBounds([[b[0], b[1]], [b[2], b[3]]], { padding: fitPadding(), maxZoom: g.z || 12, duration: 600 });
}

// ---------------- パネル ----------------

function initPanel() {
  document.querySelectorAll("#tabs button").forEach((b) => {
    b.onclick = () => showTab(b.dataset.tab);
  });
  $("#panel-handle").onclick = () => $("#panel").classList.toggle("collapsed");

  // 一覧の絞り込み
  const sw = $("#filter-switch");
  if (sw && cfg.filters) {
    sw.innerHTML = cfg.filters.map((f, i) => `<button data-f="${i}" class="${i === filterIdx ? "on" : ""}">${esc(f.label)}</button>`).join("");
    sw.querySelectorAll("button").forEach((b) => {
      b.onclick = () => {
        filterIdx = +b.dataset.f;
        sw.querySelectorAll("button").forEach((x) => x.classList.toggle("on", x === b));
        applyFilter();
        renderList();
      };
    });
  } else if (sw) {
    sw.remove();
  }
  $("#only-todo").onchange = renderList;
  initListEvents();
  bindGo($("#tab-log"));
  const tv = document.getElementById("tab-trivia");
  if (tv) renderTriviaTab(tv, trivia, goTrivia);

  // 設定
  const conf = st.getSyncConfig();
  $("#sync-repo").value = conf.repo || "";
  $("#sync-path").value = st.filePath(conf);
  $("#sync-token").value = conf.token || "";
  $("#sync-save").onclick = () => {
    st.setSyncConfig({
      repo: $("#sync-repo").value.trim(),
      [st.pathField]: $("#sync-path").value.trim() || st.defaultPath,
      token: $("#sync-token").value.trim(),
    });
    st.sync();
  };
  $("#sync-now").onclick = () => st.sync();
  $("#export").onclick = () => {
    const blob = new Blob([JSON.stringify(st.store.data, null, 1)], { type: "application/json" });
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = `${cfg.exportName}-${today()}.json`;
    a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 1000);
  };
  $("#import").onchange = async (ev) => {
    const f = ev.target.files[0];
    if (!f) return;
    try {
      st.replaceAll(JSON.parse(await f.text()));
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
  $("#summary").innerHTML = cfg.summary(items);
}

/** 行ったのチェック（一覧から） */
function checkSpot(id, on) {
  const it = byId.get(id);
  if (on) {
    st.setVisit(id, it.n, true);
    toast(`${it.n}を「行った」にしました`, { label: "取り消す", run: () => { st.setVisit(id, it.n, false); toast("取り消しました"); } });
    return;
  }
  if (hasDetails(st.getVisit(id)) && !confirm(`${it.n}の行った日・メモ・写真の記録も消えます。よろしいですか？`)) {
    renderList();
    return;
  }
  st.setVisit(id, it.n, false);
}

function spotRow(it) {
  const v = st.getVisit(it.id);
  const tag = cfg.rowTag ? cfg.rowTag(it) : "";
  return `<div class="spot-row ${v ? "done" : ""} ${tag ? "" : "notag"}">
    <input type="checkbox" data-ck="${esc(it.id)}" ${v ? "checked" : ""} aria-label="${esc(it.n)}に行った">
    ${tag ? `<span class="no">${esc(tag)}</span>` : ""}
    <span class="cname"><a href="#" data-go="${esc(it.id)}">${esc(it.n)}</a><span class="hint">${esc(cfg.rowHint(it))}</span></span>
    <span class="date">${esc(fmtDate(v?.d))}</span>
  </div>`;
}

/** 一覧のまとまり（開いているときだけ中身を作る。道の駅は千件を超えるため） */
function groupHtml(g, open, level) {
  const xs = g.items.filter(filterOk);
  if (!xs.length) return ""; // 絞り込みで1件もないまとまりは出さない
  const isOpen = open.has(g.key);
  let body = "";
  if (isOpen) {
    if (g.children) {
      body = g.children.map((ch) => groupHtml(ch, open, level + 1)).join("");
    } else {
      const todo = $("#only-todo").checked;
      const shown = todo ? xs.filter((it) => !st.isVisited(it.id)) : xs;
      body = `<div class="spot-rows">${shown.map(spotRow).join("") || `<p class="hint">すべて行きました</p>`}</div>`;
    }
  }
  return `<details class="op region lv${level}" data-k="${esc(g.key)}" ${isOpen ? "open" : ""}>
    <summary><span>${esc(g.label)}</span><span class="pct">${visitedCount(xs)} / ${xs.length}</span></summary>
    <div class="group-body">${body}</div>
  </details>`;
}

const openKeys = new Set();

function renderList() {
  const f = cfg.filters?.[filterIdx];
  const top = f?.group ? groups.filter((g) => f.group(g.key)) : groups;
  $("#spot-list").innerHTML = top.map((g) => groupHtml(g, openKeys, 1)).join("");
}

function initListEvents() {
  const el = $("#spot-list");
  // 開いたときに中身を作る（toggle は泡立たないので capture で受ける）
  el.addEventListener("toggle", (ev) => {
    const d = ev.target;
    if (!(d instanceof HTMLDetailsElement) || !d.dataset.k) return;
    if (d.open === openKeys.has(d.dataset.k)) return;
    if (d.open) openKeys.add(d.dataset.k); else openKeys.delete(d.dataset.k);
    renderList();
    cfg.onGroupToggle?.(d.dataset.k, d.open);
  }, true);
  el.addEventListener("change", (ev) => {
    const ck = ev.target.closest("[data-ck]");
    if (ck) checkSpot(ck.dataset.ck, ck.checked);
  });
  bindGo(el);
}

function bindGo(el) {
  el.addEventListener("click", (ev) => {
    const a = ev.target.closest("[data-go]");
    if (!a) return;
    ev.preventDefault();
    goSpot(a.dataset.go);
  });
}

// 記録一覧（行った日の新しい順。日付のないものはデータの順で最後に）
function renderLog() {
  const vs = items.map((it) => [it, st.getVisit(it.id)]).filter(([, v]) => v)
    .sort(([a, x], [b, y]) => (y.d || "").localeCompare(x.d || "") || a._i - b._i);
  const el = $("#tab-log");
  el.innerHTML = vs.length ? vs.map(([it, v]) => `<div class="log-item">
      <div class="head"><span>${cfg.badge ? cfg.badge(it) : ""}<a href="#" data-go="${esc(it.id)}">${esc(it.n)}</a></span>
        <span class="row" style="margin:0"><button class="small" data-memo="${esc(it.id)}">メモ</button><button class="small danger" data-del="${esc(it.id)}">削除</button></span></div>
      <div class="meta hint">${v.d ? `${esc(fmtDate(v.d))}・` : "日付なし・"}${esc(cfg.place(it))}</div>
      ${v.memo ? `<div class="memo">${esc(v.memo)}</div>` : ""}
      ${photoStrip("visits", it.id, v)}
    </div>`).join("") + `<p class="hint">行った日は、名前をタップして地図のふきだしで変えられます。</p>`
    : `<p class="hint">まだありません。「一覧」タブでチェックを入れるか、地図の点をタップして記録します。</p>`;
  bindPhotos(el);
  el.querySelectorAll("[data-del]").forEach((b) => {
    b.onclick = () => {
      const it = byId.get(b.dataset.del);
      if (confirm(`${it.n}の記録を削除しますか？`)) st.setVisit(it.id, it.n, false);
    };
  });
  el.querySelectorAll("[data-memo]").forEach((b) => {
    b.onclick = () => {
      const it = byId.get(b.dataset.memo);
      const m = prompt("メモ", st.getVisit(it.id)?.memo || "");
      if (m !== null) st.updateVisit(it.id, it.n, { memo: m });
    };
  });
}

// 達成率
function renderStats() {
  const bar = (label, a, b, sub = "") => {
    const p = pct(a, b);
    return `<div class="stat"><div class="head"><span>${esc(label)}</span><span>${a} / ${b} ${unit()}（${p.toFixed(0)}%）</span></div><div class="bar"><i style="width:${Math.min(100, p)}%"></i></div>${sub ? `<div class="sub">${sub}</div>` : ""}</div>`;
  };
  const sub = (xs) => (cfg.statSub ? cfg.statSub(xs) : "");
  const out = [`<h3>全体</h3>`, bar("合計", visitedCount(items), items.length), ...(cfg.extraStats ? cfg.extraStats(bar, visitedCount, items) : [])];

  out.push(`<h3>${esc(cfg.groupStatsTitle || "地方ごと")}</h3>`);
  for (const g of groups) {
    out.push(bar(g.label, visitedCount(g.items), g.items.length, sub(g.items)));
    if (cfg.statChildren && g.children) {
      for (const ch of g.children) out.push(`<div class="stat-child">${bar(ch.label, visitedCount(ch.items), ch.items.length, sub(ch.items))}</div>`);
    }
  }

  out.push(`<h3 class="row" style="justify-content:space-between">都道府県ごと
    <span class="seg-switch small-switch"><button data-psort="code" class="${prefSort === "code" ? "on" : ""}">北から</button><button data-psort="pct" class="${prefSort === "pct" ? "on" : ""}">達成率順</button></span></h3>`);
  const rows = [];
  for (let pf = 1; pf < PREFS.length; pf++) {
    const xs = items.filter((it) => it.pf === pf);
    if (xs.length) rows.push({ pf, xs, done: visitedCount(xs) });
  }
  if (prefSort === "pct") rows.sort((a, b) => pct(b.done, b.xs.length) - pct(a.done, a.xs.length) || a.pf - b.pf);
  out.push(`<div class="pref-list">${rows.map((x) => `<div class="pref" data-pref="${x.pf}">${bar(PREFS[x.pf], x.done, x.xs.length, sub(x.xs))}</div>`).join("")}</div>
    <p class="hint">${cfg.prefNote ? `${esc(cfg.prefNote)}` : ""}タップするとその都道府県へ移動します。</p>`);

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
  for (const it of items) {
    if (it.pf !== pf) continue;
    const [x, y] = it.p;
    if (x < x0) x0 = x; if (y < y0) y0 = y; if (x > x1) x1 = x; if (y > y1) y1 = y;
  }
  if (x0 > x1) return;
  if (window.innerWidth <= 760) $("#panel").classList.add("collapsed");
  map.fitBounds([[x0, y0], [x1, y1]], { padding: fitPadding(), maxZoom: 10, duration: 600 });
}

// ---------------- 写真 ----------------

function bindPhotos(el, after) {
  bindPhotoBoxes(el, {
    photosOf: (kind, id) => st.getVisit(id)?.photos || [],
    add: (kind, id, path) => st.addPhoto(id, byId.get(id).n, path),
    remove: (kind, id, path) => st.removePhoto(id, path),
    toast,
    after,
  });
}

// ---------------- 検索 ----------------

/** 名前・読み・所在地・番号で探す（名前の一致→読みの一致→所在地の順） */
function findSpots(text, limit = 30) {
  const q = normName(text.trim());
  if (!q) return [];
  const hits = [];
  for (const it of items) {
    const n = normName(it.n);
    const y = normName(it.y || "");
    const loc = normName(`${PREFS[it.pf]}${cfg.place(it)}${cfg.searchText ? cfg.searchText(it) : ""}`);
    let rank = -1;
    if (cfg.numberOf && /^\d+$/.test(q) && +q === cfg.numberOf(it)) rank = 0;
    else if (n === q) rank = 0;
    else if (n.startsWith(q)) rank = 1;
    else if (n.includes(q)) rank = 2;
    else if (y.startsWith(q)) rank = 3;
    else if (y.includes(q)) rank = 4;
    else if (loc.includes(q)) rank = 5;
    if (rank >= 0) hits.push([rank, it]);
  }
  hits.sort((a, b) => a[0] - b[0] || a[1]._i - b[1]._i);
  return hits.slice(0, limit).map(([, it]) => it);
}

function initSearch() {
  const input = $("#search");
  const list = $("#search-results");
  keyNav(input, list);
  input.oninput = () => {
    if (!input.value.trim()) { list.innerHTML = ""; return; }
    const hits = findSpots(input.value);
    list.innerHTML = hits.map((it, i) => `<button data-g="${esc(it.id)}" tabindex="-1" class="${i === 0 ? "active" : ""}"><b>${esc(it.n)}</b> <span class="hint">${esc(cfg.searchHint ? cfg.searchHint(it) : cfg.place(it))}</span>${st.isVisited(it.id) ? " ✔" : ""}</button>`).join("")
      || `<p class="hint">見つかりません</p>`;
    list.querySelectorAll("[data-g]").forEach((b) => {
      b.onclick = () => {
        list.innerHTML = "";
        input.value = "";
        input.blur();
        goSpot(b.dataset.g);
      };
    });
  };
}
