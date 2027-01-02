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

// ---- 都道府県・市区町村のクイズ（正解が点ではなく形） ----

/** 外れたときの最高点。中をタップした満点と区別する */
export const AREA_MISS_MAX = 700;
/** 外れたときの点の減り方（km。大きいほど遠くても点が残る）。wide は全国から、local は県を選んで答えるとき */
export const AREA_DECAY_KM = { wide: 100, local: 30 };

/**
 * 形の中なら満点、外なら境までの距離で減らす
 * （全国：境から10kmで約630点・100kmで約260点。県を選んだとき：10kmで約500点）
 */
export function areaPoints(inside, km, decayKm = AREA_DECAY_KM.wide) {
  return inside ? MAX_POINTS : Math.round(AREA_MISS_MAX * Math.exp(-km / decayKm));
}

/** GeoJSON の Polygon・MultiPolygon を、[外周, 穴, …] の一覧にする */
export const polygonsOf = (geometry) => {
  if (geometry?.type === "Polygon") return [geometry.coordinates];
  if (geometry?.type === "MultiPolygon") return geometry.coordinates;
  throw new Error("形がありません");
};

/** 点が輪の中か（横に線を引いて、輪と交わる回数の偶奇で決める） */
function inRing([x, y], ring) {
  let inside = false;
  for (let i = 0, j = ring.length - 1; i < ring.length; j = i++) {
    const [xi, yi] = ring[i];
    const [xj, yj] = ring[j];
    if (yi > y !== yj > y && x < ((xj - xi) * (y - yi)) / (yj - yi) + xi) inside = !inside;
  }
  return inside;
}

/** 点（[経度, 緯度]）が形の中か。穴（湖の中の島など）の中は外 */
export function insideArea(p, geometry) {
  return polygonsOf(geometry).some(([outer, ...holes]) => inRing(p, outer) && !holes.some((h) => inRing(p, h)));
}

/**
 * 形の境のうち、点にいちばん近いところ（[経度, 緯度]）。
 * 点のまわりを平面とみなして探す（距離は distanceKm で測り直す）
 */
export function nearestEdge(p, geometry) {
  const kx = 111.32 * Math.cos((p[1] * Math.PI) / 180);
  const ky = 110.57;
  let best = { d: Infinity, at: p };
  for (const rings of polygonsOf(geometry)) {
    for (const ring of rings) {
      for (let i = 1; i < ring.length; i++) {
        const ax = (ring[i - 1][0] - p[0]) * kx;
        const ay = (ring[i - 1][1] - p[1]) * ky;
        const dx = (ring[i][0] - p[0]) * kx - ax;
        const dy = (ring[i][1] - p[1]) * ky - ay;
        const len = dx * dx + dy * dy;
        const t = len ? Math.max(0, Math.min(1, -(ax * dx + ay * dy) / len)) : 0;
        const x = ax + t * dx;
        const y = ay + t * dy;
        const d = x * x + y * y;
        if (d < best.d) best = { d, at: [p[0] + x / kx, p[1] + y / ky] };
      }
    }
  }
  return best.at;
}

/**
 * 形で答えるクイズの採点。同じ名前の場所がいくつかあれば、いちばん点の高いものを正解にする
 * @param {number[]} guess 答えた場所 [経度, 緯度]
 * @param {{item: object, geometry: object}[]} candidates 正解にしてよい場所と、その形
 * @param {number} decayKm 外れたときの点の減り方
 * @returns {{item: object, geometry: object, inside: boolean, km: number, at: number[], points: number}}
 *          at は、外れたときは境のいちばん近い点、中のときは答えた場所
 */
export function judgeArea(guess, candidates, decayKm = AREA_DECAY_KM.wide) {
  return candidates
    .map(({ item, geometry }) => {
      const inside = insideArea(guess, geometry);
      const at = inside ? guess : nearestEdge(guess, geometry);
      const km = inside ? 0 : distanceKm(guess, at);
      return { item, geometry, inside, km, at, points: areaPoints(inside, km, decayKm) };
    })
    .reduce((a, b) => (b.points > a.points || (b.points === a.points && b.km < a.km) ? b : a));
}

/** 形のうち、いちばん大きい部分を囲む範囲 [[西, 南], [東, 北]]（離島まで入れると地図が引きすぎるため） */
export function mainBounds(geometry) {
  let best = null;
  let bestSize = -1;
  for (const [outer] of polygonsOf(geometry)) {
    const xs = outer.map((c) => c[0]);
    const ys = outer.map((c) => c[1]);
    const b = [[Math.min(...xs), Math.min(...ys)], [Math.max(...xs), Math.max(...ys)]];
    const size = (b[1][0] - b[0][0]) * (b[1][1] - b[0][1]);
    if (size > bestSize) [best, bestSize] = [b, size];
  }
  return best;
}

/** 学校で習う8地方区分（各地方の最後の都道府県コード。沖縄県は九州地方） */
const REGIONS = [[1, "北海道"], [7, "東北"], [14, "関東"], [23, "中部"], [30, "近畿"], [35, "中国"], [39, "四国"], [47, "九州"]];
/** 都道府県コードの地方（例：20 → 中部地方） */
export const regionOf = (pf) => `${REGIONS.find(([last]) => pf <= last)[1]}地方`;

/** 都道府県庁の呼び方（北海道 → 道庁、東京都 → 都庁、京都府 → 府庁、ほかは県庁） */
export const officeOf = (prefName) => `${prefName.slice(-1)}庁`;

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
