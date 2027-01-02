// 日本地図あてゲームの画面。計算は game.js
/* global maplibregl */
import { $, esc, PREFS, toast } from "../../common/ui.js?v=__V__";
import { loadTrivia } from "../../common/trivia.js?v=__V__";
import {
  QUESTIONS, MAX_POINTS, AREA_DECAY_KM, nearest, pointsOf, judgeArea, mainBounds, regionOf, officeOf, shuffled, dailyNumber, dailyItems,
  totalPoints, averagePoints, squareCounts, kmText, square, rankOf, shareText,
} from "./game.js?v=__V__";

// { number, games: { ジャンル: [{ p, a, pf, km, points, in?, r?, id? }] } }（p 答えた場所、a 正解の場所）
// 形で答えるジャンルは a が境のいちばん近い点（中なら答えた場所）、r が名前の札の場所、in が中だったか、id が正解の県・市区町村
const DAILY_KEY = "chizuate.daily.v2";
const STATS_KEY = "chizuate.stats.v2"; // { ジャンル: { dailyBest, dailyCount, freeCount, freePoints } }（free は「何問でも」の問題数と得点の合計）
const OPTIONS_KEY = "chizuate.options.v2"; // { genre, borders, hard, area }（area は市町村の出す範囲：cities・all・都道府県コード）

/**
 * ジャンル。group は最初の画面の段（place 名所、area 都道府県・市町村）。
 * place は正解の場所（点）からの距離で、area は県・市区町村の形の中か（外なら境までの距離）で採点する。
 * items は「今日の5問」とふだんの「何問でも」に出すもの、hard は「難しい問題も出す」のときに足して使うもの。
 * 1件は { id, n: 名前, y?: 読み, h?: 補足, pf: 都道府県コード, pt?: 県境のものの都道府県, city?, p: [経度, 緯度], w?: 記事名,
 *         alt?: 同じ名前の別の場所 [{ p, pf }] }。area では p が名前の札を立てる場所
 */
const GENRES = [
  { key: "castles", group: "place", label: "お城", about: "日本100名城（難しい問題は続100名城も）", hardLabel: "続100名城も出す" },
  { key: "stations", group: "place", label: "駅", about: "新幹線の駅や乗り換えの多い駅など、主な駅", hardLabel: "全国のすべての駅から出す（超難問）" },
  { key: "sights", group: "place", label: "観光地", about: "全国の名所・温泉・寺社など" },
  { key: "mountains", group: "place", label: "山", about: "日本百名山" },
  { key: "islands", group: "place", label: "島", about: "北海道から沖縄までの主な島" },
  { key: "prefs", group: "area", label: "都道府県", about: "47都道府県。県の中をタップすれば正解です" },
  { key: "designated", group: "area", label: "政令市", about: "20の政令指定都市。市の中をタップすれば正解です" },
  { key: "capitals", group: "area", label: "県庁所在地", about: "47都道府県の県庁所在地（東京都は都庁のある新宿区）。市の中をタップすれば正解です" },
  { key: "munis", group: "area", label: "市町村", about: "市町村と東京23区。中をタップすれば正解です。同じ名前がほかの県にもあれば、どちらでも正解です（県を選んだときを除く）" },
];
/** 市町村の出す範囲（このほかに都道府県コードで県を選ぶ）。[選ぶ欄の名前, 問題の上の札と共有の文の名前] */
const MUNI_AREAS = { cities: ["全国の市", "全国の市"], all: ["全国のすべての市町村（超難問）", "全国すべて"] };
const JAPAN = [[127.2, 30.2], [146.2, 45.8]]; // 最初に見せる範囲（沖縄は地図を動かすと見える）
const EMPTY = { type: "FeatureCollection", features: [] };

const load = (key, fallback) => {
  try {
    return { ...fallback, ...JSON.parse(localStorage.getItem(key)) };
  } catch {
    return { ...fallback };
  }
};
const save = (key, value) => {
  try {
    localStorage.setItem(key, JSON.stringify(value));
  } catch {
    // 保存できない設定のブラウザでも、遊ぶことはできる
  }
};

const options = load(OPTIONS_KEY, { genre: "castles", borders: true, hard: false, area: "cities" });
let map;
let pools = {}; // ジャンル → 問題の一覧
let hardPools = {}; // ジャンル → 難しい問題も入れた一覧（使うときに用意する）
let trivia = []; // お城の豆知識
let areaData = null; // 都道府県・市区町村の問題（areas.json）。都道府県・市町村のジャンルを初めて遊ぶときに読む
let prefShapes = new Map(); // 都道府県コード → 形（白地図の prefs.geojson。都道府県の判定にも使う）
const muniShapeCache = new Map(); // 都道府県コード → Promise<{ fc, byId }>（その県の市区町村の形）
let game = null; // { genre, number（何問でもは null）, items, pool, guesses, label, decay, local?（県を選んだ市町村）, home?, shapes? }
let guess = null; // 決める前に置いたピン [経度, 緯度]
let answering = false; // 地図のタップを受け付けるか
let markers = [];
let hitToken = 0; // 正解の形を塗る前に、次の画面へ変わっていないか
let screenNo = 0; // 画面が変わるたびに増やす（答え合わせ中に「終わる」などで画面が変わったら、その答え合わせは捨てる）

const genreOf = (key) => GENRES.find((g) => g.key === key) ?? GENRES[0];
const isArea = () => game?.genre.group === "area";
/** 市町村の出す範囲の名前（long は選ぶ欄、そうでなければ問題の上の札と共有の文） */
const muniAreaName = (area, long) => MUNI_AREAS[area]?.[long ? 0 : 1] ?? PREFS[Number(area)] ?? MUNI_AREAS.cities[0];
/** 正解の場所の説明。同じ名前の別の場所を答えたときは、そちらの都道府県。都道府県のジャンルは地方 */
const placeText = (c, g) => {
  if (isArea()) return c.pref ? regionOf(c.pf) : PREFS[g.pf];
  return g.a[0] === c.p[0] && g.a[1] === c.p[1] ? [c.pt || PREFS[c.pf], c.city].filter(Boolean).join(" ") : PREFS[g.pf];
};
/** 正解の名前の札を立てる場所 */
const answerPoint = (g) => g.r ?? g.a;
const num = (n) => n.toLocaleString("ja-JP");
const EMPTY_STATS = { dailyBest: 0, dailyCount: 0, freeCount: 0, freePoints: 0 };
const statsOf = (key) => ({ ...EMPTY_STATS, ...load(STATS_KEY, {})[key] });
/** 今日の答え（まだなら空） */
const dailyGuesses = (key, number) => {
  const saved = load(DAILY_KEY, {});
  return (saved.number === number && saved.games?.[key]) || [];
};
const top = $("#top-card");
const bottom = $("#bottom-card");

// ---- 地図 ----

/**
 * 地名のない白地図を作る（地理院タイルは地名が出て答えが見えるので使わない）
 * 県の形では湖も陸として塗られているので、湖（lakes）を海と同じ色で上に重ねる。
 * 湖の中を通る県境（十和田湖・中海など）は、海と同じく描かない。
 * 県を選んだ市町村では、その県だけ市区町村の形（munis）で塗り、境の線を出す。
 */
function createBlankMap(prefs, lakes) {
  const dark = matchMedia("(prefers-color-scheme: dark)");
  const colors = () => (dark.matches
    ? { sea: "#0d1b2a", land: "#33424f", border: "#7d8c99" }
    : { sea: "#cfe5f2", land: "#fbfaf4", border: "#98a4ad" });
  const c = colors();
  const m = new maplibregl.Map({
    container: "map",
    style: {
      version: 8,
      sources: {
        prefs: { type: "geojson", data: prefs },
        munis: { type: "geojson", data: EMPTY },
        lakes: { type: "geojson", data: lakes },
        hit: { type: "geojson", data: EMPTY },
        lines: { type: "geojson", data: EMPTY },
      },
      layers: [
        { id: "sea", type: "background", paint: { "background-color": c.sea } },
        { id: "land", type: "fill", source: "prefs", paint: { "fill-color": c.land, "fill-outline-color": c.land } },
        { id: "munis-fill", type: "fill", source: "munis", paint: { "fill-color": c.land, "fill-outline-color": c.land } },
        { id: "borders", type: "line", source: "prefs", paint: { "line-color": c.border, "line-width": 0.8 } },
        { id: "munis-line", type: "line", source: "munis", paint: { "line-color": c.border, "line-width": 0.6 } },
        { id: "lakes", type: "fill", source: "lakes", paint: { "fill-color": c.sea, "fill-outline-color": c.sea } },
        { id: "shores", type: "line", source: "lakes", paint: { "line-color": c.border, "line-width": 0.8 } },
        { id: "hit-fill", type: "fill", source: "hit", paint: { "fill-color": "#e4572e", "fill-opacity": 0.28 } },
        { id: "hit-line", type: "line", source: "hit", paint: { "line-color": "#e4572e", "line-width": 1.6 } },
        { id: "lines", type: "line", source: "lines", paint: { "line-color": "#e4572e", "line-width": 2, "line-dasharray": [2, 1.5] } },
      ],
    },
    bounds: JAPAN,
    fitBoundsOptions: { padding: padding() },
    minZoom: 2.5,
    maxZoom: 10,
    maxBounds: [[105, 15], [170, 54]],
    attributionControl: false, // 出典は index.html の #credit に出す（下の札に隠れるため）
    dragRotate: false,
    pitchWithRotate: false,
    maxPitch: 0,
  });
  m.touchZoomRotate.disableRotation();
  m.touchPitch.disable();
  m.keyboard.disableRotation();
  dark.addEventListener("change", () => {
    const n = colors();
    m.setPaintProperty("sea", "background-color", n.sea);
    for (const id of ["land", "munis-fill"]) {
      m.setPaintProperty(id, "fill-color", n.land);
      m.setPaintProperty(id, "fill-outline-color", n.land);
    }
    for (const id of ["borders", "munis-line", "shores"]) m.setPaintProperty(id, "line-color", n.border);
    m.setPaintProperty("lakes", "fill-color", n.sea);
    m.setPaintProperty("lakes", "fill-outline-color", n.sea);
  });
  m.on("click", (e) => {
    if (!answering) return;
    guess = [e.lngLat.lng, e.lngLat.lat];
    clearMarkers();
    addMarker(guess, "guess");
    $("#decide").disabled = false;
    $("#decide").textContent = "ここに決定";
  });
  return m;
}

/** 上と下の札に隠れない余白（下は、ピンの下に出る城名の分も空ける） */
function padding() {
  return { top: top.offsetHeight + 34, bottom: bottom.offsetHeight + 60, left: 28, right: 28 };
}

/** 境の線を出すか。消すと海岸線・湖岸の縁取りも消えるが、陸と水は色で分かる */
function showBorders(on) {
  for (const id of ["borders", "munis-line", "shores"]) map.setLayoutProperty(id, "visibility", on ? "visible" : "none");
}

function clearMarkers() {
  markers.forEach((m) => m.remove());
  markers = [];
}

function addMarker(p, kind, label = "") {
  const el = document.createElement("div");
  el.className = `pin ${kind}`;
  el.innerHTML = `<i></i>${label ? `<span>${esc(label)}</span>` : ""}`;
  markers.push(new maplibregl.Marker({ element: el }).setLngLat(p).addTo(map));
}

function drawLines(pairs) {
  map.getSource("lines").setData({
    type: "FeatureCollection",
    features: pairs.map((coordinates) => ({ type: "Feature", properties: {}, geometry: { type: "LineString", coordinates } })),
  });
}

/** 点がすべて見えるように寄せる（県を選んだ市町村は、小さな区も見えるように近くまで寄せる） */
function fit(points) {
  const b = new maplibregl.LngLatBounds(points[0], points[0]);
  points.forEach((p) => b.extend(p));
  map.fitBounds(b, { padding: padding(), maxZoom: game?.local ? 10 : 7.5, duration: 700 });
}

function resetMap() {
  clearMarkers();
  drawLines([]);
  clearHits();
  map.fitBounds(game?.home ?? JAPAN, { padding: padding(), duration: 0 });
}

// ---- 都道府県・市区町村の形 ----

/** 都道府県・市町村の問題を用意する（初めて遊ぶときに読む） */
async function ensureAreas() {
  if (areaData) return;
  const data = await fetchJson("data/areas.json?v=__V__");
  const prefs = data.prefs.map((p) => ({ ...p, id: String(p.pf), pref: true }));
  pools.prefs = prefs;
  pools.designated = data.munis.filter((m) => m.s);
  pools.capitals = data.munis.filter((m) => m.cap);
  pools.munis = data.munis.filter((m) => m.k === "市"); // 今日の5問と「全国の市」
  areaData = { prefs, munis: data.munis, byId: new Map([...prefs, ...data.munis].map((x) => [x.id, x])) };
}

/** その県の市区町村の形（読んだものは使い回す。失敗したら次に読み直す） */
function muniShapes(pf) {
  if (!muniShapeCache.has(pf)) {
    const p = fetchJson(`data/areas/${String(pf).padStart(2, "0")}.geojson?v=__V__`)
      .then((fc) => ({ fc, byId: new Map(fc.features.map((f) => [f.properties.c, f.geometry])) }));
    p.catch(() => muniShapeCache.delete(pf));
    muniShapeCache.set(pf, p);
  }
  return muniShapeCache.get(pf);
}

/** 県・市区町村の形 */
async function shapeOf(item) {
  const geometry = item.pref ? prefShapes.get(item.pf) : (await muniShapes(item.pf)).byId.get(item.id);
  if (!geometry) throw new Error(`${item.n} の形がありません`);
  return geometry;
}

/** 正解にしてよい県・市区町村（全国から出す市町村は、同じ名前のものをどれでも正解にする） */
function candidatesOf(c) {
  return game.genre.key === "munis" && !game.local ? areaData.munis.filter((m) => m.n === c.n) : [c];
}

/** 正解にしてよいものの形を読み始める（失敗は「ここに決定」のときに知らせる） */
function loadCandidates(c) {
  const p = Promise.all(candidatesOf(c).map(async (item) => ({ item, geometry: await shapeOf(item) })));
  p.catch(() => {});
  return p;
}

function clearHits() {
  hitToken += 1;
  map.getSource("hit").setData(EMPTY);
}

/** 答えた県・市区町村の形を塗る。読み終えたときに、まだ同じ画面なら形を返す（読めなかったものは塗らない） */
async function paintHits(guesses) {
  const token = ++hitToken;
  const shapes = [];
  for (const g of guesses) {
    const item = areaData.byId.get(g.id);
    try {
      if (item) shapes.push({ item, geometry: await shapeOf(item) });
    } catch (e) {
      console.error(e); // 塗れなくても遊べる
    }
  }
  if (token !== hitToken) return null;
  map.getSource("hit").setData({ type: "FeatureCollection", features: shapes.map(({ geometry }) => ({ type: "Feature", properties: {}, geometry })) });
  return shapes;
}

/** 形が見える範囲の角（都道府県は最初に見せる範囲、市区町村はいちばん大きい部分） */
const areaCorners = ({ item, geometry }) => (item.pref ? item.b : mainBounds(geometry));

/** 県を選んだ市町村：その県だけ市区町村の形で塗り、境の線を出す */
async function enterLocal(pf) {
  const { fc } = await muniShapes(pf);
  map.getSource("munis").setData(fc);
  map.setFilter("land", ["!=", ["get", "c"], pf]);
  map.setFilter("borders", ["!=", ["get", "c"], pf]);
}

function leaveLocal() {
  map.getSource("munis").setData(EMPTY);
  map.setFilter("land", null);
  map.setFilter("borders", null);
}

/** 市町村の出す範囲を選ぶ欄の中身 */
const areaOptions = () => [
  ...Object.keys(MUNI_AREAS).map((k) => `<option value="${k}"${options.area === k ? " selected" : ""}>${muniAreaName(k, true)}</option>`),
  `<optgroup label="県を選ぶ（その県の市町村だけ）">${PREFS.slice(1).map((n, i) => `<option value="${i + 1}"${options.area === String(i + 1) ? " selected" : ""}>${n}</option>`).join("")}</optgroup>`,
].join("");

// ---- 画面 ----

function showMenu() {
  screenNo += 1;
  answering = false;
  game = null;
  leaveLocal();
  const genre = genreOf(options.genre);
  const number = dailyNumber();
  const played = dailyGuesses(genre.key, number).length;
  const stats = statsOf(genre.key);
  const label = played === QUESTIONS ? "今日の結果を見る" : played ? `今日の${QUESTIONS}問の続き（${played + 1}問目から）` : `今日の${QUESTIONS}問`;
  const munis = genre.key === "munis";
  const genreButton = (g) => `<button data-genre="${g.key}" class="${g === genre ? "active" : ""}" aria-pressed="${g === genre}">${g.label}${dailyGuesses(g.key, number).length === QUESTIONS ? "<small>済</small>" : ""}</button>`;
  top.innerHTML = `<h1>日本地図あてゲーム</h1>
    <p>名前を見て、地図の「ここだ！」と思う場所をタップ。近いほど高得点です。沖縄や小笠原は、地図を動かすと出てきます。</p>`;
  bottom.innerHTML = `
    <div class="genres">${GENRES.filter((g) => g.group === "place").map(genreButton).join("")}</div>
    <div class="genres">${GENRES.filter((g) => g.group === "area").map(genreButton).join("")}</div>
    <p class="hint">${genre.about}</p>
    <button id="free" class="primary">${genre.label}${munis ? `（${esc(muniAreaName(options.area))}）` : ""}：何問でも遊ぶ</button>
    <button id="daily" class="wide">${label} <small>#${number}</small></button>
    <div class="options">
      ${munis ? `<label class="pick">出す範囲 <select id="opt-area">${areaOptions()}</select></label>` : ""}
      ${genre.hardLabel ? `<label class="check"><input type="checkbox" id="opt-hard" ${options.hard ? "checked" : ""}> ${genre.hardLabel}</label>` : ""}
      <label class="check"><input type="checkbox" id="opt-borders" ${options.borders ? "checked" : ""}> ${munis ? "境の線" : "県境の線"}を出す（消すと難しくなります）</label>
    </div>
    <p class="hint">「何問でも」は、やめるまで問題が続きます。上の設定が効くのは「何問でも」だけです。<br>今日の5問は、だれが遊んでも同じ問題です（ジャンルごとに1日1回、日本時間の0時に切り替わります${munis ? "。市町村は全国の市から出ます" : ""}）。${stats.dailyCount ? `<br>今日の5問：${stats.dailyCount}回・最高 ${num(stats.dailyBest)}点` : ""}${stats.freeCount ? `<br>何問でも：これまで${num(stats.freeCount)}問・平均 ${num(Math.round(stats.freePoints / stats.freeCount))}点` : ""}</p>
    <p class="hint"><a href="../">乗りつぶしマップ</a>　<a href="../castles/">百名城マップ</a></p>`;
  bottom.querySelectorAll("[data-genre]").forEach((b) => {
    b.onclick = () => { options.genre = b.dataset.genre; save(OPTIONS_KEY, options); showMenu(); };
  });
  $("#daily").onclick = () => startDaily(genre, number);
  $("#free").onclick = () => startFree(genre);
  if (genre.hardLabel) $("#opt-hard").onchange = (e) => { options.hard = e.target.checked; save(OPTIONS_KEY, options); };
  if (munis) $("#opt-area").onchange = (e) => { options.area = e.target.value; save(OPTIONS_KEY, options); showMenu(); };
  $("#opt-borders").onchange = (e) => { options.borders = e.target.checked; save(OPTIONS_KEY, options); showBorders(options.borders); };
  showBorders(options.borders);
  resetMap();
}

/** 都道府県・市町村の問題を読む。読めなければ知らせて false */
async function readyAreas() {
  try {
    await ensureAreas();
    return true;
  } catch (e) {
    toast("問題を読み込めませんでした");
    console.error(e);
    return false;
  }
}

async function startDaily(genre, number) {
  if (genre.group === "area" && !(await readyAreas())) return;
  const pool = pools[genre.key];
  game = { genre, number, pool, items: dailyItems(pool, number), guesses: dailyGuesses(genre.key, number), label: genre.label, decay: AREA_DECAY_KM.wide };
  showBorders(true); // 全員が同じ条件で競えるよう、今日の5問は必ず県境を出す
  next();
}

/** やめるまで続く「何問でも」 */
async function startFree(genre) {
  let pool = pools[genre.key];
  const extra = { label: genre.label, decay: AREA_DECAY_KM.wide };
  if (genre.group === "area") {
    if (!(await readyAreas())) return;
    pool = pools[genre.key];
    if (genre.key === "munis") {
      const pf = Number(options.area);
      if (PREFS[pf]) {
        try {
          await enterLocal(pf);
        } catch (e) {
          toast("地図を読み込めませんでした");
          console.error(e);
          return;
        }
        pool = areaData.munis.filter((m) => m.pf === pf);
        Object.assign(extra, { local: pf, home: areaData.prefs[pf - 1].b, decay: AREA_DECAY_KM.local });
      } else if (options.area === "all") {
        pool = areaData.munis;
      }
      extra.label = `${genre.label}（${muniAreaName(options.area)}）`;
    }
  } else if (genre.hardLabel && options.hard) {
    try {
      pool = await hardPool(genre.key);
    } catch (e) {
      toast("問題を読み込めませんでした");
      console.error(e);
      return;
    }
  }
  game = { genre, number: null, pool, items: shuffled(pool), guesses: [], ...extra };
  showBorders(options.borders);
  next();
}

/** 難しい問題も入れた一覧。全駅のデータは大きいので、使うときに初めて読む */
async function hardPool(key) {
  if (!hardPools[key]) {
    const all = await fetchJson("../data/stations.json?v=__V__");
    hardPools[key] = Object.entries(all).map(([id, s]) => ({ id, n: s.n, pf: s.pf, p: s.p }));
  }
  return hardPools[key];
}

function next() {
  if (game.number && game.guesses.length >= QUESTIONS) {
    showResult();
    return;
  }
  if (game.guesses.length >= game.items.length) game.items.push(...shuffled(game.pool)); // ひととおり出したら、また混ぜて続ける
  showQuestion();
}

/** 上の札に出す得点。何問でものときは平均 */
const scoreText = () => (game.number ? `${num(totalPoints(game.guesses))}点` : `平均 ${num(averagePoints(game.guesses))}点`);

/** 画面に出す名前。駅は「駅」を付ける */
const title = (c) => (game.genre.key === "stations" ? `${c.n}駅` : c.n);

function showQuestion() {
  screenNo += 1;
  const i = game.guesses.length;
  const c = game.items[i];
  guess = null;
  answering = true;
  if (isArea()) game.shapes = loadCandidates(c); // 考えているあいだに、答え合わせに使う形を読んでおく
  top.innerHTML = `<div class="step"><button id="quit" aria-label="${game.number ? "途中でやめて最初の画面へ戻る" : "終わって結果を見る"}">${game.number ? "← やめる" : "終わる"}</button><span>${esc(game.label)}　第${i + 1}問${game.number ? ` / ${QUESTIONS}` : ""}</span><span>${scoreText()}</span></div>
    <h1>${esc(title(c))}</h1>${c.y ? `<p>${esc(c.y)}</p>` : ""}${c.h ? `<p>（${esc(c.h)}）</p>` : ""}`;
  bottom.innerHTML = `<button id="decide" class="primary" disabled>地図をタップしてください</button>`;
  $("#decide").onclick = decide;
  $("#quit").onclick = quit;
  resetMap();
}

/** 途中でやめる。何問でもは結果へ、今日の5問は最初の画面へ（答えた分は保存されていて、あとで続きから遊べる） */
function quit() {
  if (!game.number && game.guesses.length) {
    showResult();
    return;
  }
  const left = game;
  showMenu();
  if (left.number && left.guesses.length && left.guesses.length < QUESTIONS) toast("ここまでの答えは保存しました。今日中なら続きから遊べます");
}

/**
 * 形で答えるジャンルの採点。形が読めなければ知らせて null（もう一度「ここに決定」を押せる）。
 * 形を読んでいるあいだに「終わる」などで画面が変わったら、何もせず null
 */
async function judgeShape(c) {
  const current = game;
  const view = screenNo;
  const at = guess;
  const button = $("#decide");
  button.disabled = true;
  button.textContent = "答え合わせ中…";
  try {
    const hit = judgeArea(at, await current.shapes, current.decay);
    if (screenNo !== view) return null;
    return { p: at, a: hit.at, r: hit.item.p, pf: hit.item.pf, km: hit.km, points: hit.points, in: hit.inside, id: hit.item.id };
  } catch (e) {
    console.error(e);
    if (screenNo !== view) return null;
    toast("地図の形を読み込めませんでした。電波の良いところで、もう一度「ここに決定」を押してください");
    game.shapes = loadCandidates(c); // 読み直す
    answering = true;
    button.disabled = false;
    button.textContent = "ここに決定";
    return null;
  }
}

async function decide() {
  if (!guess || !answering) return;
  answering = false;
  const c = game.items[game.guesses.length];
  let g;
  if (isArea()) {
    g = await judgeShape(c);
    if (!g) return;
  } else {
    const same = game.genre.key === "stations" ? game.pool.filter((x) => x.n === c.n) : [];
    const { place, km } = nearest(guess, [c, ...(c.alt ?? []), ...same]);
    g = { p: guess, a: place.p, pf: place.pf, km, points: pointsOf(km) };
  }
  game.guesses.push(g);
  if (game.number) {
    const saved = load(DAILY_KEY, {});
    const games = saved.number === game.number ? saved.games : {};
    save(DAILY_KEY, { number: game.number, games: { ...games, [game.genre.key]: game.guesses } });
  }
  if (!game.number || game.guesses.length === QUESTIONS) saveStats(g);
  showAnswer(c, g);
}

/** 成績を残す。今日の5問は5問目で、何問でもは1問ごとに呼ぶ */
function saveStats(g) {
  const { key } = game.genre;
  const stats = statsOf(key);
  if (game.number) {
    stats.dailyCount += 1;
    stats.dailyBest = Math.max(stats.dailyBest, totalPoints(game.guesses));
  } else {
    stats.freeCount += 1;
    stats.freePoints += g.points;
  }
  save(STATS_KEY, { ...load(STATS_KEY, {}), [key]: stats });
}

function triviaHtml(id) {
  if (game.genre.key !== "castles") return ""; // 番号がほかのジャンルと混ざらないように
  const hits = trivia.filter((t) => [].concat(t.on ?? t.go?.s ?? []).includes(id));
  return hits.map((t) => `<details><summary>💡 ${esc(t.t)}</summary><p>${esc(t.x)}</p>
    <p class="src">出典：${t.src.map(([label, url]) => `<a href="${esc(url)}" target="_blank" rel="noopener">${esc(label)}</a>`).join("、")}</p></details>`).join("");
}

/** 記事のページ。駅は記事名がデータにないので、名前で開く */
const wikiUrl = (c) => `https://ja.wikipedia.org/wiki/${encodeURIComponent(c.w ?? title(c))}`;

/** 県・市区町村の答えに添える説明（例：「（県庁所在地、政令指定都市）」「（同じ名前が広島県にも）」） */
function areaNote(hit) {
  if (hit.pref) return `（${officeOf(hit.n)}所在地：${hit.cap}）`;
  const tags = [hit.cap && `${officeOf(PREFS[hit.pf])}所在地`, hit.s && "政令指定都市"].filter(Boolean);
  const others = areaData.munis.filter((m) => m.n === hit.n && m.id !== hit.id).map((m) => PREFS[m.pf]);
  if (others.length) tags.push(`同じ名前が${others.join("・")}にも`);
  return tags.length ? `（${tags.join("、")}）` : "";
}

function showAnswer(c, g) {
  const last = game.number && game.guesses.length === QUESTIONS;
  const area = isArea();
  const hit = area ? areaData.byId.get(g.id) ?? c : c; // 同じ名前の別の市町村を答えたときは、そちら
  const gap = area ? (g.in ? "正解！" : `境まで${kmText(g.km)}`) : `${kmText(g.km)} ズレ`;
  bottom.innerHTML = `
    <div class="score"><b>${g.points.toLocaleString("ja-JP")}<small> / ${MAX_POINTS.toLocaleString("ja-JP")}点</small></b><span>${square(g.points)} ${gap}</span></div>
    <p>${esc(title(c))}は <b>${esc(placeText(c, g))}</b>${area ? esc(areaNote(hit)) : ""}　<a href="${wikiUrl(hit)}" target="_blank" rel="noopener">Wikipedia</a></p>
    ${triviaHtml(c.id)}
    <button id="next" class="primary">${last ? "結果を見る" : "次の問題"}</button>`;
  $("#next").onclick = next;
  $(".step span:last-child", top).textContent = scoreText();
  clearMarkers();
  addMarker(g.p, "guess");
  addMarker(answerPoint(g), "answer", title(c));
  drawLines(area && g.in ? [] : [[g.p, g.a]]);
  if (!area) {
    fit([g.p, g.a]);
    return;
  }
  fit([g.p, g.a, answerPoint(g)]);
  paintHits([g]).then((shapes) => {
    if (shapes?.length) fit([g.p, answerPoint(g), ...shapes.flatMap(areaCorners)]); // 正解の形が全部見えるように
  });
}

function showResult() {
  screenNo += 1;
  answering = false;
  const { genre, number, guesses } = game;
  const items = game.items.slice(0, guesses.length);
  const total = totalPoints(guesses);
  const average = averagePoints(guesses);
  top.innerHTML = `<div class="step"><span>${esc(game.label)}　${number ? `今日の5問 #${number}` : `${num(guesses.length)}問`}</span><span>${number ? guesses.map((g) => square(g.points)).join("") : squareCounts(guesses)}</span></div>
    <h1>${number ? `${num(total)}<small> / ${num(QUESTIONS * MAX_POINTS)}点</small>` : `<small>平均 </small>${num(average)}<small> / ${num(MAX_POINTS)}点</small>`}</h1><p>称号：<b>${rankOf(number ? total : average * QUESTIONS)}</b></p>`;
  bottom.innerHTML = `
    <div class="row"><button id="again" class="primary">${number ? "何問でも遊ぶ" : "続ける"}</button><button id="share">結果を共有</button><button id="menu">最初の画面</button></div>
    <ol class="results">${items.map((c, i) => `<li><button data-i="${i}"><span>${square(guesses[i].points)} ${esc(title(c))}<small>${esc(placeText(c, guesses[i]))}</small></span><span>${guesses[i].in ? "正解" : kmText(guesses[i].km)}<small>${guesses[i].points.toLocaleString("ja-JP")}点</small></span></button></li>`).join("")}</ol>`;
  $("#share").onclick = share;
  $("#again").onclick = number ? () => startFree(genre) : next;
  $("#menu").onclick = showMenu;
  bottom.querySelectorAll("[data-i]").forEach((b) => { b.onclick = () => fit([guesses[b.dataset.i].p, answerPoint(guesses[b.dataset.i])]); });
  clearMarkers();
  clearHits();
  items.forEach((c, i) => { addMarker(guesses[i].p, "guess"); addMarker(answerPoint(guesses[i]), "answer", guesses.length > 10 ? undefined : title(c)); }); // 多いと名前が重なって読めない
  drawLines(guesses.filter((g) => !g.in).map((g) => [g.p, g.a]));
  if (isArea()) paintHits(guesses);
  fit(guesses.flatMap((g) => [g.p, answerPoint(g)]));
}

async function share() {
  const text = shareText({
    genre: game.label,
    number: game.number,
    guesses: game.guesses,
    url: `${location.origin}${location.pathname}?g=${game.genre.key}`, // 開くと同じジャンルが選ばれる
  });
  // スマホは共有の画面、PC はコピー
  if (navigator.share && matchMedia("(pointer: coarse)").matches) {
    try {
      await navigator.share({ text });
      return;
    } catch (e) {
      if (e.name === "AbortError") return; // 自分で閉じた
    }
  }
  try {
    await navigator.clipboard.writeText(text);
    toast("結果をコピーしました");
  } catch {
    toast("コピーできませんでした");
  }
}

// ---- 始まり ----

async function fetchJson(url) {
  const res = await fetch(url);
  if (!res.ok) throw new Error(`${url}（${res.status}）`);
  return res.json();
}

async function start() {
  const [prefs, lakes, castleData, places, tv] = await Promise.all([
    fetchJson("../data/prefs.geojson?v=__V__"),
    fetchJson("data/lakes.geojson?v=__V__"),
    fetchJson("../castles/data/castles.json?v=__V__"),
    fetchJson("data/places.json?v=__V__"),
    loadTrivia("../castles/data/trivia.json?v=__V__"),
  ]);
  const castles = castleData.castles.map((c) => ({ ...c, id: String(c.no) })).sort((a, b) => a.no - b.no);
  pools = { castles: castles.filter((c) => c.s === 1), stations: places.stations, sights: places.sights, mountains: places.mountains, islands: places.islands };
  hardPools = { castles };
  prefShapes = new Map(prefs.features.map((f) => [f.properties.c, f.geometry]));
  const asked = new URLSearchParams(location.search).get("g"); // 共有されたリンクのジャンル
  if (GENRES.some((g) => g.key === asked)) options.genre = asked;
  trivia = tv;
  map = createBlankMap(prefs, lakes);
  await new Promise((resolve) => { map.once("load", resolve); });
  $("#loading").remove();
  top.hidden = false;
  bottom.hidden = false;
  showMenu();
}

start().catch((e) => {
  $("#loading").textContent = "読み込みに失敗しました：" + e.message;
  console.error(e);
});
