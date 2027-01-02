// 世界地図あてゲームの計算（採点・選択肢・入力の答えのそろえ方・共有の文）。画面には触らない。
import { QUESTIONS, MAX_POINTS, AREA_MISS_MAX, polygonsOf, distanceKm, shuffled, averagePoints, totalPoints, squareCounts, square } from "./game.js?v=__V__";

/** 外れたときの点の減り方（km）。国境から500kmで約500点、1000kmで約360点、2000kmで約180点 */
export const WORLD_DECAY_KM = 1500;
const EARTH_KM = 6371;
const RAD = Math.PI / 180;

/** 国のクイズの採点。正しい国なら満点、違えば正しい国の境までの距離で減らす */
export const worldPoints = (correct, km) => (correct ? MAX_POINTS : Math.round(AREA_MISS_MAX * Math.exp(-km / WORLD_DECAY_KM)));

/** 経度を、near から180度以内になるように360度ずらす（日付変更線をまたぐ線を、短いほうで引くため） */
export function shiftLon(lon, near) {
  let x = lon;
  while (x - near > 180) x -= 360;
  while (x - near < -180) x += 360;
  return x;
}

const toVec = ([lon, lat]) => {
  const c = Math.cos(lat * RAD);
  return [c * Math.cos(lon * RAD), c * Math.sin(lon * RAD), Math.sin(lat * RAD)];
};
const toLngLat = ([x, y, z]) => [Math.atan2(y, x) / RAD, Math.asin(Math.max(-1, Math.min(1, z))) / RAD];
const dot = (a, b) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
const cross = (a, b) => [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]];
const angle = (a, b) => Math.atan2(Math.hypot(...cross(a, b)), dot(a, b));

/** 地図の上でまっすぐな線を、球の上でも同じ所を通るとみなせるように区切る間隔（度） */
const STEP_DEG = 1;

/**
 * 輪の2点目から最後までの点。長い辺は STEP_DEG ごとに区切る。
 * 地図（経度・緯度）でまっすぐな辺（北緯49度の国境など）を、球の上の最短の線とみなすと北へふくらんでずれるため
 */
function* densified(ring) {
  for (let i = 1; i < ring.length; i++) {
    const [x0, y0] = ring[i - 1];
    const [x1, y1] = ring[i];
    const n = Math.ceil(Math.max(Math.abs(x1 - x0), Math.abs(y1 - y0)) / STEP_DEG);
    for (let k = 1; k < n; k++) yield [x0 + ((x1 - x0) * k) / n, y0 + ((y1 - y0) * k) / n];
    yield ring[i];
  }
}

/**
 * 形の境と追加の点のうち、p にいちばん近い点と距離。地球を球として測るので、遠くても日付変更線をまたいでも測れる。
 * @param {number[]} p 答えた場所 [経度, 緯度]
 * @param {object} geometry 国の形（GeoJSON の Polygon・MultiPolygon）
 * @param {number[][]} extra 境のほかに近さを測る点（小さな国の印の場所）
 * @returns {{at: number[], km: number}} at の経度は p の近くにずらしてある
 */
export function nearestOnEarth(p, geometry, extra = []) {
  const v = toVec(p);
  let best = { a: Infinity, at: null };
  const tryPoint = (w) => {
    const a = angle(v, w);
    if (a < best.a) best = { a, at: w };
  };
  for (const rings of polygonsOf(geometry)) {
    for (const ring of rings) {
      let prev = toVec(ring[0]);
      tryPoint(prev);
      for (const q of densified(ring)) {
        const cur = toVec(q);
        tryPoint(cur);
        // 線分（大円の弧）の上で p にいちばん近い点：p を弧の面に下ろし、弧の両端のあいだにあれば候補にする
        const n = cross(prev, cur);
        const nn = dot(n, n);
        if (nn > 1e-18) {
          const t = dot(v, n) / nn;
          const c = [v[0] - t * n[0], v[1] - t * n[1], v[2] - t * n[2]];
          const len = Math.hypot(...c);
          if (len > 1e-12) {
            const u = [c[0] / len, c[1] / len, c[2] / len];
            if (dot(cross(prev, u), n) >= 0 && dot(cross(u, cur), n) >= 0) tryPoint(u);
          }
        }
        prev = cur;
      }
    }
  }
  extra.forEach((q) => tryPoint(toVec(q)));
  if (!best.at) return { at: p, km: Infinity };
  const [lon, lat] = toLngLat(best.at);
  return { at: [shiftLon(lon, p[0]), lat], km: best.a * EARTH_KM };
}

/** 代表点が近い順に並べた国（自分は除く） */
export function nearestCountries(c, pool) {
  return pool
    .filter((x) => x.id !== c.id)
    .map((x) => ({ x, km: distanceKm(c.p, x.p) }))
    .sort((a, b) => a.km - b.km)
    .map(({ x }) => x);
}

/**
 * 国の名前の4択。正解と、近くの国から3つ（近い6か国から選ぶ）。
 * @returns {{n: string, id: string}[]} 並べ替え済み
 */
export function countryChoices(c, pool, random = Math.random) {
  const near = shuffled(nearestCountries(c, pool).slice(0, 6), random).slice(0, 3);
  return shuffled([c, ...near].map((x) => ({ n: x.n, id: x.id })), random);
}

/**
 * 首都の4択。正解と、ひっかけの都市（その国の大きな都市）を1つまで、残りは近くの国の首都。
 * ほかにも正解にしている首都（ハーグなど）は出さない。
 * @returns {{n: string, p: number[], of: string, cap: boolean}[]} of はその都市の国の名前、cap はその国の首都か。並べ替え済み
 */
export function capitalChoices(c, pool, random = Math.random) {
  const accepted = new Set([c.cap.n, ...(c.cap.alt ?? []).map((a) => a.n)]);
  const out = [{ n: c.cap.n, p: c.cap.p, of: c.n, cap: true }];
  const traps = shuffled(c.traps ?? [], random).slice(0, 1);
  traps.forEach((t) => out.push({ n: t.n, p: t.p, of: c.n, cap: false }));
  const near = nearestCountries(c, pool.filter((x) => x.cap)).slice(0, 8);
  for (const x of shuffled(near, random)) {
    if (out.length >= 4) break;
    if (accepted.has(x.cap.n) || out.some((o) => o.n === x.cap.n)) continue;
    out.push({ n: x.cap.n, p: x.cap.p, of: x.n, cap: true });
  }
  return shuffled(out, random);
}

/**
 * 入力の答えのそろえ方（scripts/build_quiz_world.py の normalize と同じ）。
 * 全角・半角をそろえ、ひらがなをカタカナに、ヴ行をバ行にし、長音・小さい「ッ」・「・」・空白・記号と、最後の「シティ」「市」を取る
 */
export function normAnswer(text) {
  let t = String(text ?? "").normalize("NFKC").toUpperCase();
  t = t.replace(/[ぁ-ゖ]/g, (ch) => String.fromCharCode(ch.charCodeAt(0) + 0x60));
  for (const [a, b] of [["ヴァ", "バ"], ["ヴィ", "ビ"], ["ヴェ", "ベ"], ["ヴォ", "ボ"], ["ヴ", "ブ"]]) t = t.split(a).join(b);
  t = [...t].filter((ch) => !"ーッ・･=＝-‐–—.,，、。 '’()（）".includes(ch)).join("");
  for (const tail of ["シティ", "市"]) {
    if (t.endsWith(tail) && t.length > tail.length) t = t.slice(0, -tail.length);
  }
  return t;
}

/** 入力した答えが、その国の首都として正解か */
export const capitalMatches = (c, text) => c.cap.ok.includes(normAnswer(text));

const RANKS = [
  [4500, "地球博士"],
  [3800, "世界一周の旅人"],
  [3000, "外交官"],
  [2000, "留学生"],
  [1000, "パスポート取得"],
  [0, "旅に出たばかり"],
];

/** 5問の合計点の称号（何問でものときは、平均点×5で決める） */
export const worldRankOf = (total) => RANKS.find(([min]) => total >= min)[1];

/** 共有する文。答えの名前は入れない */
export function worldShareText({ genre, number, guesses, url }) {
  if (!number) {
    const average = averagePoints(guesses);
    return [
      `世界地図あてゲーム【${genre}】${guesses.length}問`,
      `${squareCounts(guesses)}　平均 ${average.toLocaleString("ja-JP")} / ${MAX_POINTS.toLocaleString("ja-JP")}点`,
      `称号：${worldRankOf(average * QUESTIONS)}`,
      url,
    ].join("\n");
  }
  const total = totalPoints(guesses);
  return [
    `世界地図あてゲーム【${genre}】#${number}`,
    `${guesses.map((g) => square(g.points)).join("")} ${total.toLocaleString("ja-JP")} / ${(QUESTIONS * MAX_POINTS).toLocaleString("ja-JP")}点`,
    `称号：${worldRankOf(total)}`,
    url,
  ].join("\n");
}
