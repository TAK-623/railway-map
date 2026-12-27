// 日本地図あてゲームの計算（問題選び・距離・得点・共有の文）。画面には触らない。

export const QUESTIONS = 5;
export const MAX_POINTS = 1000;
/** これより近ければ満点（城の代表点のずれや、指でのタップの誤差を許す） */
const FULL_KM = 10;
/** 大きいほど、遠くても点が残る */
const DECAY_KM = 200;
const DAY_MS = 86400000;
const JST_MS = 9 * 3600000;
/** 「今日の5問」の第1回（2026-12-26）の通し日 */
const FIRST_DAY = Date.UTC(2026, 11, 26) / DAY_MS;

/** 2点（[経度, 緯度]）の間の距離（km） */
export function distanceKm(a, b) {
  const rad = Math.PI / 180;
  const dLat = (b[1] - a[1]) * rad;
  const dLng = (b[0] - a[0]) * rad;
  const h = Math.sin(dLat / 2) ** 2 + Math.cos(a[1] * rad) * Math.cos(b[1] * rad) * Math.sin(dLng / 2) ** 2;
  return 2 * 6371 * Math.asin(Math.min(1, Math.sqrt(h)));
}

/** ズレた距離から得点を出す（10kmまで満点、100kmで約640点、300kmで約230点） */
export function pointsOf(km) {
  return Math.round(MAX_POINTS * Math.exp(-Math.max(0, km - FULL_KM) / DECAY_KM));
}

/** 種（整数）で決まる乱数。同じ種なら、どの端末でも同じ並びになる */
export function seededRandom(seed) {
  let a = seed >>> 0;
  return () => {
    a = (a + 0x6d2b79f5) >>> 0;
    let t = a;
    t = Math.imul(t ^ (t >>> 15), t | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

/** 並べ替えた新しい配列を返す */
export function shuffled(items, random = Math.random) {
  const out = [...items];
  for (let i = out.length - 1; i > 0; i--) {
    const j = Math.floor(random() * (i + 1));
    [out[i], out[j]] = [out[j], out[i]];
  }
  return out;
}

/** 「今日の5問」が第何回か（どのジャンルも同じ番号。日本時間の0時に切り替わる。1から始まる） */
export function dailyNumber(now = Date.now()) {
  return Math.max(1, Math.floor((now + JST_MS) / DAY_MS) - FIRST_DAY + 1);
}

/** 第 number 回の5問。ひととおり出し終えるまで、同じものは出ない */
export function dailyItems(items, number) {
  const rounds = Math.floor(items.length / QUESTIONS);
  const cycle = Math.floor((number - 1) / rounds);
  const start = ((number - 1) % rounds) * QUESTIONS;
  return shuffled(items, seededRandom(20261226 + cycle)).slice(start, start + QUESTIONS);
}

/** 1問あたりの平均点（まだ答えていなければ0） */
export const averagePoints = (guesses) => (guesses.length ? Math.round(totalPoints(guesses) / guesses.length) : 0);

/** 四角ごとの数（問題が多いときに、並べる代わりに出す）。例：🟩7 🟨3 */
export function squareCounts(guesses) {
  const all = guesses.map((g) => square(g.points));
  return ["🟩", "🟨", "🟧", "🟥"].map((s) => [s, all.filter((x) => x === s).length]).filter(([, n]) => n).map(([s, n]) => `${s}${n}`).join(" ");
}

export const totalPoints = (guesses) => guesses.reduce((sum, g) => sum + g.points, 0);

/** 距離の表示（10km未満は小数1桁） */
export const kmText = (km) => `${km < 10 ? km.toFixed(1) : Math.round(km).toLocaleString("ja-JP")}km`;

/** 1問の得点を色の四角で表す */
export const square = (points) => (points >= 800 ? "🟩" : points >= 500 ? "🟨" : points >= 200 ? "🟧" : "🟥");

const RANKS = [
  [4500, "天下人"],
  [3800, "国持ち大名"],
  [3000, "城主"],
  [2000, "侍大将"],
  [1000, "足軽"],
  [0, "旅に出たばかり"],
];

/**
 * 正解の場所。同じ名前の場所がほかにもあれば、答えにいちばん近いものを正解にする。
 * @param {number[]} guess 答えた場所 [経度, 緯度]
 * @param {{p: number[], pf: number}[]} places 正解にしてよい場所
 */
export function nearest(guess, places) {
  return places
    .map((place) => ({ place, km: distanceKm(guess, place.p) }))
    .reduce((a, b) => (b.km < a.km ? b : a));
}

/** 5問の合計点の称号（何問でものときは、平均点×5で決める） */
export const rankOf = (total) => RANKS.find(([min]) => total >= min)[1];

/** 共有する文。答えの名前は入れない */
export function shareText({ genre, number, guesses, url }) {
  if (!number) {
    const average = averagePoints(guesses);
    return [
      `日本地図あてゲーム【${genre}】${guesses.length}問`,
      `${squareCounts(guesses)}　平均 ${average.toLocaleString("ja-JP")} / ${MAX_POINTS.toLocaleString("ja-JP")}点`,
      `称号：${rankOf(average * QUESTIONS)}`,
      url,
    ].join("\n");
  }
  const total = totalPoints(guesses);
  return [
    `日本地図あてゲーム【${genre}】#${number}`,
    `${guesses.map((g) => square(g.points)).join("")} ${total.toLocaleString("ja-JP")} / ${(QUESTIONS * MAX_POINTS).toLocaleString("ja-JP")}点`,
    `称号：${rankOf(total)}`,
    url,
  ].join("\n");
}
