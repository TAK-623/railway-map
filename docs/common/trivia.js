// 豆知識（うんちく）：マップごとの data/trivia.json を読み、「豆知識」タブの一覧・ふきだしなどの💡の行・
// 選んだ国道や街道の名札の下に出す小さな札を作る。
import { esc } from "./ui.js?v=__V__";

/**
 * data/trivia.json の形
 *
 *   {
 *     "checked": "2026-12-25",               // 出典で確かめた日
 *     "items": [{
 *       "t": "日本一短い国道",                 // 見出し
 *       "x": "国道174号は…187.1m。",          // 本文（1〜3文）
 *       "go": { "r": 174, "p": [経度, 緯度], "z": 15, "s": "地点ID" または ["地点ID", …] },
 *                                            // 「地図で見る」の行き先。どの鍵を使うかはマップごとに違う。省くとボタンを出さない
 *       "on": ["174"],                       // 💡を出す相手（省くと go の s、s がなければ go の r）
 *       "src": [["Wikipedia「国道174号」", "https://ja.wikipedia.org/wiki/国道174号"]]
 *     }]
 *   }
 *
 * @param {string} url trivia.json の URL
 * @returns {Promise<object[]>} 豆知識（ファイルがない・読めないときは空）。_i に並び順を入れる
 */
export async function loadTrivia(url) {
  try {
    const res = await fetch(url);
    if (!res.ok) return [];
    const d = await res.json();
    return (d.items || []).map((it, i) => ({ ...it, _i: i }));
  } catch (e) {
    console.warn("豆知識を読めません", e);
    return [];
  }
}

/**
 * 💡を出す相手（文字列）ごとの豆知識。
 * @param {object[]} items loadTrivia の結果
 * @returns {Map<string, object[]>}
 */
export function triviaIndex(items) {
  const m = new Map();
  for (const it of items) {
    // 地点（s）へ行く話はその地点に、地点がなければ路線・街道（r）に出す
    const keys = it.on || (it.go?.s != null ? [].concat(it.go.s) : [].concat(it.go?.r ?? []));
    for (const k of keys) {
      const s = String(k);
      if (!m.has(s)) m.set(s, []);
      m.get(s).push(it);
    }
  }
  return m;
}

const srcHtml = (it) =>
  (it.src || []).map(([label, url]) => `<a href="${esc(url)}" target="_blank" rel="noopener">${esc(label)}</a>`).join("・");

/**
 * 「豆知識」タブの中身を描く。
 * @param {HTMLElement} el タブの要素
 * @param {object[]} items loadTrivia の結果
 * @param {(item: object) => void} onGo 「地図で見る」を押したとき
 */
export function renderTriviaTab(el, items, onGo) {
  if (!items.length) {
    el.innerHTML = '<p class="hint">豆知識はまだありません。</p>';
    return;
  }
  el.innerHTML = '<p class="hint">「地図で見る」を押すと、その場所が地図に出ます。出典のリンクで詳しく読めます。</p>' +
    items.map((it) => `<div class="tv-card">
      <h4>💡 ${esc(it.t)}</h4>
      <p>${esc(it.x)}</p>
      <div class="tv-foot">${it.go ? `<button type="button" class="small" data-tv="${it._i}">地図で見る</button>` : ""}<span class="tv-src">出典：${srcHtml(it)}</span></div>
    </div>`).join("");
  el.onclick = (e) => {
    const b = e.target.closest("[data-tv]");
    if (b) onGo(items[+b.dataset.tv]);
  };
}

/**
 * ふきだしや「選んだ◯◯」の欄に出す💡の行。
 * @param {object[]|undefined} list その相手の豆知識
 * @param {{fold?: boolean}} [o] fold: 見出しだけ出し、押すと本文が開く形にする（記録の欄があるふきだし用。長くしないため）
 * @returns {string} HTML（なければ空）
 */
export function triviaLines(list, { fold = false } = {}) {
  if (!list?.length) return "";
  const body = (it) => `${esc(it.x)} <span class="tv-src">（${srcHtml(it)}）</span>`;
  if (fold) {
    return `<div class="tv-lines fold">${list.map((it) =>
      `<details><summary>💡 ${esc(it.t)}</summary><p>${body(it)}</p></details>`).join("")}</div>`;
  }
  return `<div class="tv-lines">${list.map((it) => `<p><b>💡 ${esc(it.t)}</b><br>${body(it)}</p>`).join("")}</div>`;
}

/**
 * 選んだ国道・街道の名札の下に、豆知識の見出しの札を出す（押すと本文が開く。× で閉じる）。
 * @param {object[]|undefined|null} list その相手の豆知識（なければ札を消す）
 */
export function showTriviaBanner(list) {
  let el = document.getElementById("tv-banner");
  if (!list?.length) {
    el?.remove();
    return;
  }
  if (!el) {
    el = document.createElement("div");
    el.id = "tv-banner";
    document.body.appendChild(el);
  }
  el.innerHTML = `<button type="button" class="tv-head" aria-expanded="false">💡 ${esc(list.map((it) => it.t).join("／"))}</button>` +
    '<button type="button" class="tv-x" aria-label="豆知識を閉じる">×</button>' +
    `<div class="tv-body" hidden>${triviaLines(list)}</div>`;
  const head = el.querySelector(".tv-head");
  head.onclick = () => {
    const body = el.querySelector(".tv-body");
    body.hidden = !body.hidden;
    head.setAttribute("aria-expanded", String(!body.hidden));
  };
  el.querySelector(".tv-x").onclick = () => el.remove();
}
