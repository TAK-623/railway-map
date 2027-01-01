// 日本地図あてゲームの画面。計算は game.js
/* global maplibregl */
import { $, esc, PREFS, toast } from "../../common/ui.js?v=__V__";
import { loadTrivia } from "../../common/trivia.js?v=__V__";
import {
  QUESTIONS, MAX_POINTS, nearest, pointsOf, shuffled, dailyNumber, dailyItems, totalPoints, averagePoints, squareCounts, kmText, square, rankOf, shareText,
} from "./game.js?v=__V__";

const DAILY_KEY = "chizuate.daily.v2"; // { number, games: { ジャンル: [{ p, a, pf, km, points }] } }（p 答えた場所、a 正解の場所）
const STATS_KEY = "chizuate.stats.v2"; // { ジャンル: { dailyBest, dailyCount, freeCount, freePoints } }（free は「何問でも」の問題数と得点の合計）
const OPTIONS_KEY = "chizuate.options.v2"; // { genre, borders, hard }

/**
 * ジャンル。items は「今日の5問」とふだんの「何問でも」に出すもの、hard は「難しい問題も出す」のときに足して使うもの。
 * 1件は { id, n: 名前, y?: 読み, h?: 補足, pf: 都道府県コード, pt?: 県境のものの都道府県, city?, p: [経度, 緯度], w?: 記事名,
 *         alt?: 同じ名前の別の場所 [{ p, pf }] }
 */
const GENRES = [
  { key: "castles", label: "お城", about: "日本100名城（難しい問題は続100名城も）", hardLabel: "続100名城も出す" },
  { key: "stations", label: "駅", about: "新幹線の駅や乗り換えの多い駅など、主な駅", hardLabel: "全国のすべての駅から出す（超難問）" },
  { key: "sights", label: "観光地", about: "全国の名所・温泉・寺社など" },
  { key: "mountains", label: "山", about: "日本百名山" },
  { key: "islands", label: "島", about: "北海道から沖縄までの主な島" },
];
const JAPAN = [[127.2, 30.2], [146.2, 45.8]]; // 最初に見せる範囲（沖縄は地図を動かすと見える）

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

const options = load(OPTIONS_KEY, { genre: "castles", borders: true, hard: false });
let map;
let pools = {}; // ジャンル → 問題の一覧
let hardPools = {}; // ジャンル → 難しい問題も入れた一覧（使うときに用意する）
let trivia = []; // お城の豆知識
let game = null; // { genre, number（何問でもは null）, items, pool, guesses }
let guess = null; // 決める前に置いたピン [経度, 緯度]
let answering = false; // 地図のタップを受け付けるか
let markers = [];

const genreOf = (key) => GENRES.find((g) => g.key === key) ?? GENRES[0];
/** 正解の場所の説明。同じ名前の別の場所を答えたときは、そちらの都道府県 */
const placeText = (c, g) => (g.a[0] === c.p[0] && g.a[1] === c.p[1] ? [c.pt || PREFS[c.pf], c.city].filter(Boolean).join(" ") : PREFS[g.pf]);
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
        lakes: { type: "geojson", data: lakes },
        lines: { type: "geojson", data: { type: "FeatureCollection", features: [] } },
      },
      layers: [
        { id: "sea", type: "background", paint: { "background-color": c.sea } },
        { id: "land", type: "fill", source: "prefs", paint: { "fill-color": c.land, "fill-outline-color": c.land } },
        { id: "borders", type: "line", source: "prefs", paint: { "line-color": c.border, "line-width": 0.8 } },
        { id: "lakes", type: "fill", source: "lakes", paint: { "fill-color": c.sea, "fill-outline-color": c.sea } },
        { id: "shores", type: "line", source: "lakes", paint: { "line-color": c.border, "line-width": 0.8 } },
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
    m.setPaintProperty("land", "fill-color", n.land);
    m.setPaintProperty("land", "fill-outline-color", n.land);
    m.setPaintProperty("borders", "line-color", n.border);
    m.setPaintProperty("lakes", "fill-color", n.sea);
    m.setPaintProperty("lakes", "fill-outline-color", n.sea);
    m.setPaintProperty("shores", "line-color", n.border);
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

/** 県境の線を出すか。消すと海岸線・湖岸の縁取りも消えるが、陸と水は色で分かる */
function showBorders(on) {
  for (const id of ["borders", "shores"]) map.setLayoutProperty(id, "visibility", on ? "visible" : "none");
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

function fit(points) {
  const b = new maplibregl.LngLatBounds(points[0], points[0]);
  points.forEach((p) => b.extend(p));
  map.fitBounds(b, { padding: padding(), maxZoom: 7.5, duration: 700 });
}

function resetMap() {
  clearMarkers();
  drawLines([]);
  map.fitBounds(JAPAN, { padding: padding(), duration: 0 });
}

// ---- 画面 ----

function showMenu() {
  answering = false;
  game = null;
  const genre = genreOf(options.genre);
  const number = dailyNumber();
  const played = dailyGuesses(genre.key, number).length;
  const stats = statsOf(genre.key);
  const label = played === QUESTIONS ? "今日の結果を見る" : played ? `今日の${QUESTIONS}問の続き（${played + 1}問目から）` : `今日の${QUESTIONS}問`;
  top.innerHTML = `<h1>日本地図あてゲーム</h1>
    <p>名前を見て、地図の「ここだ！」と思う場所をタップ。近いほど高得点です。沖縄や小笠原は、地図を動かすと出てきます。</p>`;
  bottom.innerHTML = `
    <div class="genres">${GENRES.map((g) => `<button data-genre="${g.key}" class="${g === genre ? "active" : ""}" aria-pressed="${g === genre}">${g.label}${dailyGuesses(g.key, number).length === QUESTIONS ? "<small>済</small>" : ""}</button>`).join("")}</div>
    <p class="hint">${genre.about}</p>
    <button id="free" class="primary">${genre.label}：何問でも遊ぶ</button>
    <button id="daily" class="wide">${label} <small>#${number}</small></button>
    <div class="options">
      ${genre.hardLabel ? `<label class="check"><input type="checkbox" id="opt-hard" ${options.hard ? "checked" : ""}> ${genre.hardLabel}</label>` : ""}
      <label class="check"><input type="checkbox" id="opt-borders" ${options.borders ? "checked" : ""}> 県境の線を出す（消すと難しくなります）</label>
    </div>
    <p class="hint">「何問でも」は、やめるまで問題が続きます。上の設定が効くのは「何問でも」だけです。<br>今日の5問は、だれが遊んでも同じ問題です（ジャンルごとに1日1回、日本時間の0時に切り替わります）。${stats.dailyCount ? `<br>今日の5問：${stats.dailyCount}回・最高 ${num(stats.dailyBest)}点` : ""}${stats.freeCount ? `<br>何問でも：これまで${num(stats.freeCount)}問・平均 ${num(Math.round(stats.freePoints / stats.freeCount))}点` : ""}</p>
    <p class="hint"><a href="../">乗りつぶしマップ</a>　<a href="../castles/">百名城マップ</a></p>`;
  bottom.querySelectorAll("[data-genre]").forEach((b) => {
    b.onclick = () => { options.genre = b.dataset.genre; save(OPTIONS_KEY, options); showMenu(); };
  });
  $("#daily").onclick = () => startDaily(genre, number);
  $("#free").onclick = () => startFree(genre);
  if (genre.hardLabel) $("#opt-hard").onchange = (e) => { options.hard = e.target.checked; save(OPTIONS_KEY, options); };
  $("#opt-borders").onchange = (e) => { options.borders = e.target.checked; save(OPTIONS_KEY, options); showBorders(options.borders); };
  showBorders(options.borders);
  resetMap();
}

function startDaily(genre, number) {
  const pool = pools[genre.key];
  game = { genre, number, pool, items: dailyItems(pool, number), guesses: dailyGuesses(genre.key, number) };
  showBorders(true); // 全員が同じ条件で競えるよう、今日の5問は必ず県境を出す
  next();
}

/** やめるまで続く「何問でも」 */
async function startFree(genre) {
  let pool = pools[genre.key];
  if (genre.hardLabel && options.hard) {
    try {
      pool = await hardPool(genre.key);
    } catch (e) {
      toast("問題を読み込めませんでした");
      console.error(e);
      return;
    }
  }
  game = { genre, number: null, pool, items: shuffled(pool), guesses: [] };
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
  const i = game.guesses.length;
  const c = game.items[i];
  guess = null;
  answering = true;
  top.innerHTML = `<div class="step"><button id="quit" aria-label="${game.number ? "途中でやめて最初の画面へ戻る" : "終わって結果を見る"}">${game.number ? "← やめる" : "終わる"}</button><span>${game.genre.label}　第${i + 1}問${game.number ? ` / ${QUESTIONS}` : ""}</span><span>${scoreText()}</span></div>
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

function decide() {
  if (!guess || !answering) return;
  answering = false;
  const c = game.items[game.guesses.length];
  const same = game.genre.key === "stations" ? game.pool.filter((x) => x.n === c.n) : [];
  const { place, km } = nearest(guess, [c, ...(c.alt ?? []), ...same]);
  const g = { p: guess, a: place.p, pf: place.pf, km, points: pointsOf(km) };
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

function showAnswer(c, g) {
  const last = game.number && game.guesses.length === QUESTIONS;
  bottom.innerHTML = `
    <div class="score"><b>${g.points.toLocaleString("ja-JP")}<small> / ${MAX_POINTS.toLocaleString("ja-JP")}点</small></b><span>${square(g.points)} ${kmText(g.km)} ズレ</span></div>
    <p>${esc(title(c))}は <b>${esc(placeText(c, g))}</b>　<a href="${wikiUrl(c)}" target="_blank" rel="noopener">Wikipedia</a></p>
    ${triviaHtml(c.id)}
    <button id="next" class="primary">${last ? "結果を見る" : "次の問題"}</button>`;
  $("#next").onclick = next;
  $(".step span:last-child", top).textContent = scoreText();
  clearMarkers();
  addMarker(g.p, "guess");
  addMarker(g.a, "answer", title(c));
  drawLines([[g.p, g.a]]);
  fit([g.p, g.a]);
}

function showResult() {
  answering = false;
  const { genre, number, guesses } = game;
  const items = game.items.slice(0, guesses.length);
  const total = totalPoints(guesses);
  const average = averagePoints(guesses);
  top.innerHTML = `<div class="step"><span>${genre.label}　${number ? `今日の5問 #${number}` : `${num(guesses.length)}問`}</span><span>${number ? guesses.map((g) => square(g.points)).join("") : squareCounts(guesses)}</span></div>
    <h1>${number ? `${num(total)}<small> / ${num(QUESTIONS * MAX_POINTS)}点</small>` : `<small>平均 </small>${num(average)}<small> / ${num(MAX_POINTS)}点</small>`}</h1><p>称号：<b>${rankOf(number ? total : average * QUESTIONS)}</b></p>`;
  bottom.innerHTML = `
    <div class="row"><button id="again" class="primary">${number ? "何問でも遊ぶ" : "続ける"}</button><button id="share">結果を共有</button><button id="menu">最初の画面</button></div>
    <ol class="results">${items.map((c, i) => `<li><button data-i="${i}"><span>${square(guesses[i].points)} ${esc(title(c))}<small>${esc(placeText(c, guesses[i]))}</small></span><span>${kmText(guesses[i].km)}<small>${guesses[i].points.toLocaleString("ja-JP")}点</small></span></button></li>`).join("")}</ol>`;
  $("#share").onclick = share;
  $("#again").onclick = number ? () => startFree(genre) : next;
  $("#menu").onclick = showMenu;
  bottom.querySelectorAll("[data-i]").forEach((b) => { b.onclick = () => fit([guesses[b.dataset.i].p, guesses[b.dataset.i].a]); });
  clearMarkers();
  items.forEach((c, i) => { addMarker(guesses[i].p, "guess"); addMarker(guesses[i].a, "answer", guesses.length > 10 ? undefined : title(c)); }); // 多いと名前が重なって読めない
  drawLines(guesses.map((g) => [g.p, g.a]));
  fit(guesses.flatMap((g) => [g.p, g.a]));
}

async function share() {
  const text = shareText({
    genre: game.genre.label,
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
  const asked = new URLSearchParams(location.search).get("g"); // 共有されたリンクのジャンル
  if (pools[asked]) options.genre = asked;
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
