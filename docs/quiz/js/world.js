// 世界地図あてゲームの画面（国・首都）。計算は world-game.js と game.js
/* global maplibregl */
import { $, esc, toast } from "../../common/ui.js?v=__V__";
import { QUESTIONS, MAX_POINTS, shuffled, seededRandom, dailyNumber, dailyItems, totalPoints, averagePoints, squareCounts, kmText, square } from "./game.js?v=__V__";
import { worldPoints, nearestOnEarth, shiftLon, countryChoices, capitalChoices, capitalMatches, normAnswer, worldRankOf, worldShareText } from "./world-game.js?v=__V__";
import { load, save, fetchJson, shareOrCopy, worldSwitch } from "./shell.js?v=__V__";

// { number, games: { ジャンル: [答え] } }。答えは、国（地図）{ p, a, km, points, in, sel }、国（名前）{ pick, ok, points }、
// 首都 { pick?, text?, ok, points, pn?, pp?, po?, pc? }（pn・pp・po・pc は、入れた都市の正しい名前と、選んだ・入れた都市の場所・国・首都か）
const DAILY_KEY = "chizuate.world.daily.v1";
const STATS_KEY = "chizuate.world.stats.v1"; // { ジャンル: { dailyBest, dailyCount }, "ジャンル.答え方": { freeCount, freePoints } }
const OPTIONS_KEY = "chizuate.world.options.v1"; // { genre, modes: { ジャンル: 答え方 }, hard }

/** ジャンルと答え方。今日の5問は、それぞれ最初の答え方で出す */
const GENRES = [
  {
    key: "countries", label: "国", about: "日本が承認している195か国と、日本の196か国",
    modes: [
      ["map", "地図で探す", "国の名前を見て、地図でその国をタップ。決める前に、選んだ国に色が付きます。小さな島国は、だいたいの場所をタップすれば選べます（バチカンのようにほかの国に囲まれた国は、地図を広げてから）。違う国でも、近ければ点がもらえます"],
      ["name", "名前を選ぶ", "色の付いた国の名前を、4つから選びます"],
    ],
  },
  {
    key: "capitals", label: "首都", about: "各国の首都（都市国家のシンガポール・モナコ・バチカンと、首都をめぐって争いのあるイスラエルは出ません）",
    modes: [
      ["choice", "4択", "色の付いた国の首都を、4つから選びます"],
      ["input", "入力", "色の付いた国の首都を、文字で答えます（ひらがなでもカタカナでも。漢字の首都は漢字でも）"],
    ],
  },
];
const HOME = [[20, -48], [290, 72]]; // 最初に見せる範囲（太平洋が真ん中の、日本でよく見る世界地図。東は経度180度を越える）
const EMPTY = { type: "FeatureCollection", features: [] };
const NONE = ["==", ["get", "id"], ""];
const FOCUS_ZOOM = 4.5; // 国に色を付けて見せるときに、寄りすぎない（まわりの国も見えるように）
const SMALL_FOCUS_ZOOM = 3.5; // 小さな国（島国など）は、どのあたりの海かが分かるように、もっと引いて見せる
// 小さな国は地図に印を描かず、代表点の近くをタップすれば選べるようにする（画面上の距離、px）
const PICK_AT_SEA_PX = 14; // 海の上：島国は広めに拾う
const PICK_ON_LAND_PX = 6; // 別の国の陸の上：大きな国の中や隣にある国（バチカン・サンマリノ・モナコなど）は、すぐ近くを押したときだけ
const PICK_ON_LAND_MIN_ZOOM = 4; // 陸の上でそうするのは、ここまで広げたときだけ（世界全体の縮尺だと、イタリアの真ん中を押してもバチカンになるため）

const options = load(OPTIONS_KEY, { genre: "countries", modes: {}, hard: false });
let map;
let countries = []; // 出題する国（world.json）
let byId = new Map(); // 国の記号 → 国
let shapes = new Map(); // 国の記号 → 形（出題しない陸も）
let others = {}; // 出題しない陸の名前
let game = null; // { genre, mode, number（何問でもは null）, items, pool, guesses, label, choices? }
let guess = null; // 国（地図）で、決める前に選んだもの { p: [経度, 緯度], id }
let answering = false;
let markers = [];

const genreOf = (key) => GENRES.find((g) => g.key === key) ?? GENRES[0];
const modeOf = (genre) => (genre.modes.some(([k]) => k === options.modes?.[genre.key]) ? options.modes[genre.key] : genre.modes[0][0]);
const modeInfo = (genre, mode) => genre.modes.find(([k]) => k === mode) ?? genre.modes[0];
const num = (n) => n.toLocaleString("ja-JP");
const EMPTY_STATS = { dailyBest: 0, dailyCount: 0, freeCount: 0, freePoints: 0 };
const statsOf = (key) => ({ ...EMPTY_STATS, ...load(STATS_KEY, {})[key] });
const dailyGuesses = (key, number) => {
  const saved = load(DAILY_KEY, {});
  return (saved.number === number && saved.games?.[key]) || [];
};
/** 陸の名前（出題しない陸も。海なら「海の上」） */
const landName = (id) => byId.get(id)?.n ?? others[id] ?? "海の上";
const wiki = (title) => `https://ja.wikipedia.org/wiki/${encodeURIComponent(title)}`;
const top = $("#top-card");
const bottom = $("#bottom-card");

// ---- 地図 ----

/** 地名のない白地図。小さな国の点（dots）は、選んだときと答えのときだけ丸で見せる */
function createWorldMap(land, dots) {
  const dark = matchMedia("(prefers-color-scheme: dark)");
  const colors = () => (dark.matches
    ? { sea: "#0d1b2a", land: "#33424f", border: "#7d8c99" }
    : { sea: "#cfe5f2", land: "#fbfaf4", border: "#98a4ad" });
  const c = colors();
  const dotRadius = ["interpolate", ["linear"], ["zoom"], 0, 3, 4, 4.5, 6, 6];
  const m = new maplibregl.Map({
    container: "map",
    style: {
      version: 8,
      sources: {
        land: { type: "geojson", data: land },
        dots: { type: "geojson", data: dots },
        lines: { type: "geojson", data: EMPTY },
      },
      layers: [
        { id: "sea", type: "background", paint: { "background-color": c.sea } },
        { id: "land", type: "fill", source: "land", paint: { "fill-color": c.land, "fill-outline-color": c.land } },
        { id: "sel-fill", type: "fill", source: "land", filter: NONE, paint: { "fill-color": "#1f6feb", "fill-opacity": 0.32 } },
        { id: "hit-fill", type: "fill", source: "land", filter: NONE, paint: { "fill-color": "#e4572e", "fill-opacity": 0.32 } },
        { id: "borders", type: "line", source: "land", paint: { "line-color": c.border, "line-width": 0.7 } },
        { id: "sel-line", type: "line", source: "land", filter: NONE, paint: { "line-color": "#1f6feb", "line-width": 1.6 } },
        { id: "hit-line", type: "line", source: "land", filter: NONE, paint: { "line-color": "#e4572e", "line-width": 1.6 } },
        { id: "dots-sel", type: "circle", source: "dots", filter: NONE, paint: { "circle-radius": dotRadius, "circle-color": "#1f6feb", "circle-stroke-color": "#fff", "circle-stroke-width": 1.5 } },
        { id: "dots-hit", type: "circle", source: "dots", filter: NONE, paint: { "circle-radius": dotRadius, "circle-color": "#e4572e", "circle-stroke-color": "#fff", "circle-stroke-width": 1.5 } },
        { id: "ring", type: "circle", source: "dots", filter: NONE, paint: { "circle-radius": 14, "circle-color": "rgba(0,0,0,0)", "circle-stroke-color": "#e4572e", "circle-stroke-width": 2.5 } },
        { id: "lines", type: "line", source: "lines", paint: { "line-color": "#e4572e", "line-width": 2, "line-dasharray": [2, 1.5] } },
      ],
    },
    bounds: HOME,
    fitBoundsOptions: { padding: padding() },
    minZoom: -1,
    maxZoom: 6,
    attributionControl: false, // 出典は world.html の #credit に出す（下の札に隠れるため）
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
  });
  m.on("click", (e) => {
    if (!answering || game?.mode !== "map") return;
    const id = pickCountry(e.point);
    guess = { p: [e.lngLat.wrap().lng, e.lngLat.lat], id };
    select(id ? [id] : []);
    clearMarkers();
    addMarker(guess.p, "guess");
    $("#decide").disabled = false;
    $("#decide").textContent = id ? "この国に決定" : "ここに決定";
  });
  return m;
}

/**
 * タップした場所の国。小さな国は印を描かないので、代表点の近くなら選べるようにする。
 * 小さな国の形の中ならその国。海の上は PICK_AT_SEA_PX 以内の、いちばん近い海に面した小さな国。
 * 別の国の陸の上は、PICK_ON_LAND_MIN_ZOOM 以上に広げていて PICK_ON_LAND_PX 以内のときだけ小さな国、それ以外はその陸の国
 */
function pickCountry(pt) {
  const onLand = map.queryRenderedFeatures(pt, { layers: ["land"] })[0]?.properties.id ?? null;
  if (onLand && byId.get(onLand)?.s) return onLand;
  if (!onLand) {
    const near = nearestSmall(pt, true);
    return near && near.px <= PICK_AT_SEA_PX ? near.id : null;
  }
  const near = nearestSmall(pt, false);
  return near && map.getZoom() >= PICK_ON_LAND_MIN_ZOOM && near.px <= PICK_ON_LAND_PX ? near.id : onLand;
}

/**
 * 画面上でいちばん近い小さな国の代表点 { id, px }。経度を ±360 ずらした写しも比べる。
 * atSea のときは、海に面していない国（inland：バチカンなど）は比べない
 */
function nearestSmall(pt, atSea) {
  let best = null;
  for (const c of countries) {
    if (!c.s || (atSea && c.inland)) continue;
    for (const shift of [-360, 0, 360]) {
      const q = map.project([c.p[0] + shift, c.p[1]]);
      const px = Math.hypot(q.x - pt.x, q.y - pt.y);
      if (!best || px < best.px) best = { id: c.id, px };
    }
  }
  return best;
}

/** 上と下の札に隠れない余白 */
function padding() {
  return { top: top.offsetHeight + 34, bottom: bottom.offsetHeight + 60, left: 28, right: 28 };
}

const idFilter = (ids) => (ids.length ? ["in", ["get", "id"], ["literal", ids]] : NONE);

/** 選んだ国（青） */
function select(ids) {
  for (const layer of ["sel-fill", "sel-line", "dots-sel"]) map.setFilter(layer, idFilter(ids));
}

/** 正解の国（赤）。小さな国には輪を付ける */
function paintHits(ids) {
  for (const layer of ["hit-fill", "hit-line", "dots-hit", "ring"]) map.setFilter(layer, idFilter(ids));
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

/**
 * 点がすべて見えるように寄せる。経度は、東西の幅がいちばん狭くなるように360度ずらしてそろえる
 * （日付変更線をまたぐときに、地球の反対側を回る広い範囲にならないように）
 */
function fit(points, maxZoom = FOCUS_ZOOM, duration = 700) {
  const spread = (ref) => {
    const xs = points.map(([x]) => shiftLon(x, ref));
    return Math.max(...xs) - Math.min(...xs);
  };
  const ref = points.map(([x]) => x).reduce((a, b) => (spread(b) < spread(a) ? b : a));
  const ps = points.map(([x, y]) => [shiftLon(x, ref), y]);
  const b = new maplibregl.LngLatBounds(ps[0], ps[0]);
  ps.forEach((p) => b.extend(p));
  map.fitBounds(b, { padding: padding(), maxZoom, duration });
}

/** 国が見える範囲の角（小さな国は、まわりも入れた範囲） */
const corners = (c) => c.b;

function resetMap() {
  clearMarkers();
  drawLines([]);
  select([]);
  paintHits([]);
  map.fitBounds(HOME, { padding: padding(), duration: 0 });
}

// ---- 画面 ----

function showMenu() {
  answering = false;
  game = null;
  const genre = genreOf(options.genre);
  const mode = modeOf(genre);
  const [, modeName, modeHint] = modeInfo(genre, mode);
  const number = dailyNumber();
  const played = dailyGuesses(genre.key, number).length;
  const daily = statsOf(genre.key);
  const free = statsOf(`${genre.key}.${mode}`);
  const label = played === QUESTIONS ? "今日の結果を見る" : played ? `今日の${QUESTIONS}問の続き（${played + 1}問目から）` : `今日の${QUESTIONS}問`;
  const genreButton = (g) => `<button data-genre="${g.key}" class="${g === genre ? "active" : ""}" aria-pressed="${g === genre}">${g.label}${dailyGuesses(g.key, number).length === QUESTIONS ? "<small>済</small>" : ""}</button>`;
  top.innerHTML = `${worldSwitch("world")}<h1>世界地図あてゲーム</h1>
    <p>国の場所や首都を当てるゲーム。地図は動かしたり、広げたりできます。</p>`;
  bottom.innerHTML = `
    <div class="genres">${GENRES.map(genreButton).join("")}</div>
    <p class="hint">${genre.about}</p>
    <button id="free" class="primary">${genre.label}（${modeName}）：何問でも遊ぶ</button>
    <button id="daily" class="wide">${label} <small>#${number}</small></button>
    <div class="options">
      <label class="pick">答え方 <select id="opt-mode">${genre.modes.map(([k, n]) => `<option value="${k}"${k === mode ? " selected" : ""}>${n}</option>`).join("")}</select></label>
      <p class="hint">${modeHint}</p>
      <label class="check"><input type="checkbox" id="opt-hard" ${options.hard ? "checked" : ""}> 小さな国もすべて出す（難しい）</label>
    </div>
    <p class="hint">「何問でも」は、やめるまで問題が続きます。上の設定が効くのは「何問でも」だけです。<br>今日の5問は、だれが遊んでも同じ問題です（ジャンルごとに1日1回、日本時間の0時に切り替わります。${genre.key === "countries" ? "「地図で探す」" : "「4択」"}で、小さな国は日本でよく知られた国だけ出ます）。${daily.dailyCount ? `<br>今日の5問：${daily.dailyCount}回・最高 ${num(daily.dailyBest)}点` : ""}${free.freeCount ? `<br>何問でも（${modeName}）：これまで${num(free.freeCount)}問・平均 ${num(Math.round(free.freePoints / free.freeCount))}点` : ""}</p>
    <p class="hint"><a href="./">日本地図あてゲーム</a>　<a href="../">乗りつぶしマップ</a></p>`;
  bottom.querySelectorAll("[data-genre]").forEach((b) => {
    b.onclick = () => { options.genre = b.dataset.genre; save(OPTIONS_KEY, options); showMenu(); };
  });
  $("#daily").onclick = () => startDaily(genre, number);
  $("#free").onclick = () => startFree(genre, mode);
  $("#opt-mode").onchange = (e) => { options.modes = { ...options.modes, [genre.key]: e.target.value }; save(OPTIONS_KEY, options); showMenu(); };
  $("#opt-hard").onchange = (e) => { options.hard = e.target.checked; save(OPTIONS_KEY, options); };
  resetMap();
}

/** 出題する国（難しいときは小さな国もすべて）。首都のクイズは、首都を出さない国を除く */
function poolOf(genre, hard) {
  const all = hard ? countries : countries.filter((c) => !c.hard);
  return genre.key === "capitals" ? all.filter((c) => c.cap) : all;
}

function startDaily(genre, number) {
  const pool = poolOf(genre, false);
  game = { genre, mode: genre.modes[0][0], number, pool, items: dailyItems(pool, number), guesses: dailyGuesses(genre.key, number), label: genre.label };
  next();
}

/** やめるまで続く「何問でも」 */
function startFree(genre, mode) {
  const pool = poolOf(genre, options.hard);
  const label = `${genre.label}・${modeInfo(genre, mode)[1]}${options.hard ? "・難しい" : ""}`;
  game = { genre, mode, number: null, pool, items: shuffled(pool), guesses: [], label };
  next();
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

/** 4択の並びを決める乱数。今日の5問は、だれが遊んでも（続きから遊んでも）同じ並びにする */
const choiceRandom = (i) => (game.number ? seededRandom(game.number * 1000 + i * 7 + (game.genre.key === "capitals" ? 500 : 0)) : Math.random);

function showQuestion() {
  const i = game.guesses.length;
  const c = game.items[i];
  const { mode } = game;
  guess = null;
  answering = true;
  const heading = mode === "map" ? `<h1>${esc(c.n)}</h1><p>地図で、この国をタップしてください</p>`
    : mode === "name" ? "<h1>色の付いた国は？</h1>"
      : `<h1>${esc(c.n)}の首都は？</h1>`;
  top.innerHTML = `<div class="step"><button id="quit" aria-label="${game.number ? "途中でやめて最初の画面へ戻る" : "終わって結果を見る"}">${game.number ? "← やめる" : "終わる"}</button><span>${esc(game.label)}　第${i + 1}問${game.number ? ` / ${QUESTIONS}` : ""}</span><span>${scoreText()}</span></div>${heading}`;
  $("#quit").onclick = quit;
  if (mode === "map") {
    bottom.innerHTML = `<button id="decide" class="primary" disabled>地図で国をタップしてください</button>`;
    $("#decide").onclick = () => decide(c);
  } else if (mode === "input") {
    bottom.innerHTML = `<form id="answer-form" class="answer-row" autocomplete="off">
        <input id="answer" type="text" enterkeyhint="done" placeholder="首都の名前" aria-label="首都の名前" autocapitalize="off" spellcheck="false">
        <button class="primary">答える</button></form>
      <button id="skip" class="wide">わからない</button>`;
    $("#answer-form").onsubmit = (e) => {
      e.preventDefault();
      const text = $("#answer").value.trim();
      if (!text) {
        toast("首都の名前を入れてください");
        return;
      }
      $("#answer").blur();
      decide(c, { text });
    };
    $("#skip").onclick = () => decide(c, { text: "" });
    if (matchMedia("(pointer: fine)").matches) $("#answer").focus(); // スマホは、地図が隠れないようにキーボードを自分で出してもらう
  } else {
    const choices = mode === "name" ? countryChoices(c, game.pool, choiceRandom(i)) : capitalChoices(c, game.pool, choiceRandom(i));
    game.choices = choices;
    bottom.innerHTML = `<div class="choices">${choices.map((x, k) => `<button data-k="${k}">${esc(x.n)}</button>`).join("")}</div>`;
    bottom.querySelectorAll("[data-k]").forEach((b) => { b.onclick = () => decide(c, { choice: choices[b.dataset.k] }); });
  }
  resetMap();
  if (mode !== "map") {
    paintHits([c.id]);
    fit(corners(c), c.s ? SMALL_FOCUS_ZOOM : FOCUS_ZOOM, 0);
  }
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

/** 入力した名前に合う都市（どこかの国の首都か、ひっかけの都市）。{ n: 正しい名前, p, of: 国の名前, cap: 首都か } か null */
function cityNamed(text) {
  const key = normAnswer(text);
  if (!key) return null;
  for (const x of countries) {
    if (!x.cap?.ok.includes(key)) continue;
    const alt = (x.cap.alt ?? []).find((a) => normAnswer(a.n) === key); // ハーグなど、ほかにも正解にしている首都
    return { n: (alt ?? x.cap).n, p: (alt ?? x.cap).p, of: x.n, cap: true };
  }
  for (const x of countries) {
    const t = (x.traps ?? []).find((y) => normAnswer(y.n) === key);
    if (t) return { n: t.n, p: t.p, of: x.n, cap: false };
  }
  return null;
}

/** 採点して答えを見せる */
function decide(c, answer = {}) {
  if (!answering) return;
  const { mode } = game;
  let g;
  if (mode === "map") {
    if (!guess) return;
    const correct = guess.id === c.id;
    const near = correct ? { at: guess.p, km: 0 } : nearestOnEarth(guess.p, shapes.get(c.id), c.s ? [c.p] : []);
    g = { p: guess.p, a: near.at, km: near.km, points: worldPoints(correct, near.km), in: correct, sel: guess.id };
  } else if (mode === "name") {
    const ok = answer.choice.id === c.id;
    g = { pick: answer.choice.id, ok, points: ok ? MAX_POINTS : 0 };
  } else if (mode === "choice") {
    const x = answer.choice;
    const ok = x.n === c.cap.n;
    g = { pick: x.n, ok, points: ok ? MAX_POINTS : 0, ...(ok ? {} : { pp: x.p, po: x.of, pc: x.cap }) };
  } else {
    const ok = Boolean(answer.text) && capitalMatches(c, answer.text);
    const city = ok ? null : cityNamed(answer.text);
    g = { text: answer.text, ok, points: ok ? MAX_POINTS : 0, ...(city ? { pn: city.n, pp: city.p, po: city.of, pc: city.cap } : {}) };
  }
  answering = false;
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
  const key = game.number ? game.genre.key : `${game.genre.key}.${game.mode}`;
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

/** 国の答えの説明（例：「ブラジル は 南アメリカ州（首都：ブラジリア）」） */
function countryNote(c) {
  const cap = c.cap ? `（首都：${esc(c.cap.n)}）` : c.noCap === "都市国家" ? "（都市国家）" : "";
  return `<b>${esc(c.n)}</b> は ${esc(c.r)}${cap}　<a href="${wiki(c.w ?? c.n)}" target="_blank" rel="noopener">Wikipedia</a>`;
}

/** 首都の答えの説明。違う都市を答えたときは、その都市がどこの国のものか */
function capitalNote(c, g) {
  const lines = [`${esc(c.n)}の首都は <b>${esc(c.cap.n)}</b>　<a href="${wiki(c.cap.w ?? c.cap.n)}" target="_blank" rel="noopener">Wikipedia</a>`];
  if (c.cap.note) lines.push(`<span class="hint">${esc(c.cap.note)}</span>`);
  const said = g.pn ?? g.pick ?? g.text;
  if (!g.ok && said) {
    lines.push(g.po ? `<span class="hint">${esc(said)} は、${esc(g.po)}の${g.pc ? "首都" : "都市"}です</span>`
      : `<span class="hint">あなたの答え：${esc(said)}</span>`);
  }
  return lines.map((x) => `<p>${x}</p>`).join("");
}

function showAnswer(c, g) {
  const last = game.number && game.guesses.length === QUESTIONS;
  const { mode } = game;
  const gap = mode === "map" ? (g.in ? "正解！" : `国境まで${kmText(g.km)}`) : g.ok ? "正解！" : "ざんねん";
  let body;
  if (game.genre.key === "countries") {
    const picked = mode === "map" ? g.sel : g.pick;
    body = `<p>${countryNote(c)}</p>${(mode === "map" ? !g.in : !g.ok) ? `<p class="hint">選んだのは ${esc(landName(picked))}</p>` : ""}`;
  } else {
    body = capitalNote(c, g);
  }
  bottom.innerHTML = `
    <div class="score"><b>${num(g.points)}<small> / ${num(MAX_POINTS)}点</small></b><span>${square(g.points)} ${gap}</span></div>
    ${mode === "name" || mode === "choice" ? `<div class="choices">${game.choices.map((x) => {
      const right = mode === "name" ? x.id === c.id : x.n === c.cap.n;
      const chosen = mode === "name" ? x.id === g.pick : x.n === g.pick;
      return `<button disabled class="${right ? "right" : chosen ? "wrong" : ""}">${esc(x.n)}</button>`;
    }).join("")}</div>` : ""}
    ${body}
    <button id="next" class="primary">${last ? "結果を見る" : "次の問題"}</button>`;
  $("#next").onclick = next;
  $(".step span:last-child", top).textContent = scoreText();
  clearMarkers();
  paintHits([c.id]);
  const points = [...corners(c)];
  if (game.genre.key === "countries") {
    if (mode === "map") {
      select(g.in || !g.sel ? [] : [g.sel]);
      addMarker(g.p, "guess");
      drawLines(g.in ? [] : [[g.p, g.a]]);
      points.push(g.p, g.a);
    } else if (!g.ok) {
      select([g.pick]);
      points.push(byId.get(g.pick).p);
    }
    addMarker(c.p, "answer", c.n);
  } else {
    if (g.pp) {
      addMarker(g.pp, "guess", g.pn ?? g.pick ?? g.text);
      points.push(g.pp);
    }
    addMarker(c.cap.p, "answer", c.cap.n);
    points.push(c.cap.p);
  }
  fit(points);
}

function showResult() {
  answering = false;
  const { genre, number, guesses, mode } = game;
  const items = game.items.slice(0, guesses.length);
  const total = totalPoints(guesses);
  const average = averagePoints(guesses);
  const right = (g) => (mode === "map" ? (g.in ? "正解" : kmText(g.km)) : g.ok ? "正解" : "✕");
  const sub = (c) => (genre.key === "countries" ? c.r : `首都：${c.cap.n}`);
  top.innerHTML = `<div class="step"><span>${esc(game.label)}　${number ? `今日の5問 #${number}` : `${num(guesses.length)}問`}</span><span>${number ? guesses.map((g) => square(g.points)).join("") : squareCounts(guesses)}</span></div>
    <h1>${number ? `${num(total)}<small> / ${num(QUESTIONS * MAX_POINTS)}点</small>` : `<small>平均 </small>${num(average)}<small> / ${num(MAX_POINTS)}点</small>`}</h1><p>称号：<b>${worldRankOf(number ? total : average * QUESTIONS)}</b></p>`;
  bottom.innerHTML = `
    <div class="row"><button id="again" class="primary">${number ? "何問でも遊ぶ" : "続ける"}</button><button id="share">結果を共有</button><button id="menu">最初の画面</button></div>
    <ol class="results">${items.map((c, i) => `<li><button data-i="${i}"><span>${square(guesses[i].points)} ${esc(c.n)}<small>${esc(sub(c))}</small></span><span>${right(guesses[i])}<small>${num(guesses[i].points)}点</small></span></button></li>`).join("")}</ol>`;
  $("#share").onclick = share;
  $("#again").onclick = number ? () => startFree(genre, modeOf(genre)) : next;
  $("#menu").onclick = showMenu;
  const spot = (c) => (genre.key === "capitals" ? c.cap.p : c.p);
  bottom.querySelectorAll("[data-i]").forEach((b) => {
    b.onclick = () => {
      const c = items[b.dataset.i];
      const g = guesses[b.dataset.i];
      fit([...corners(c), spot(c), ...(g.p ? [g.p] : [])]);
    };
  });
  clearMarkers();
  select([]);
  paintHits(items.map((c) => c.id));
  items.forEach((c, i) => {
    if (guesses[i].p) addMarker(guesses[i].p, "guess");
    addMarker(spot(c), "answer", guesses.length > 10 ? undefined : genre.key === "capitals" ? c.cap.n : c.n); // 多いと名前が重なって読めない
  });
  drawLines(guesses.filter((g) => g.p && !g.in).map((g) => [g.p, g.a]));
  const all = items.flatMap((c, i) => [spot(c), ...(guesses[i].p ? [guesses[i].p] : [])]);
  fit(all, FOCUS_ZOOM);
}

function share() {
  const params = new URLSearchParams({ g: game.genre.key });
  if (!game.number) params.set("m", game.mode);
  return shareOrCopy(worldShareText({
    genre: game.label,
    number: game.number,
    guesses: game.guesses,
    url: `${location.origin}${location.pathname}?${params}`, // 開くと同じジャンル・答え方が選ばれる
  }));
}

// ---- 始まり ----

async function start() {
  const [data, land] = await Promise.all([
    fetchJson("data/world.json?v=__V__"),
    fetchJson("data/world.geojson?v=__V__"),
  ]);
  countries = data.countries;
  others = data.others;
  byId = new Map(countries.map((c) => [c.id, c]));
  shapes = new Map(land.features.map((f) => [f.properties.id, f.geometry]));
  const dots = {
    type: "FeatureCollection",
    features: countries.filter((c) => c.s).map((c) => ({ type: "Feature", properties: { id: c.id }, geometry: { type: "Point", coordinates: c.p } })),
  };
  const params = new URLSearchParams(location.search); // 共有されたリンクのジャンル・答え方
  const asked = genreOf(params.get("g"));
  if (asked.key === params.get("g")) {
    options.genre = asked.key;
    if (asked.modes.some(([k]) => k === params.get("m"))) options.modes = { ...options.modes, [asked.key]: params.get("m") };
  }
  map = createWorldMap(land, dots);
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
