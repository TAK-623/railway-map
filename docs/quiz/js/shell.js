// 日本・世界の地図あてゲームで共通の小さな部品（保存・読み込み・共有）
import { toast } from "../../common/ui.js?v=__V__";

/** 保存した値を読む（なければ fallback。fallback にない項目も足して返す） */
export const load = (key, fallback) => {
  try {
    return { ...fallback, ...JSON.parse(localStorage.getItem(key)) };
  } catch {
    return { ...fallback };
  }
};

export const save = (key, value) => {
  try {
    localStorage.setItem(key, JSON.stringify(value));
  } catch {
    // 保存できない設定のブラウザでも、遊ぶことはできる
  }
};

export async function fetchJson(url) {
  const res = await fetch(url);
  if (!res.ok) throw new Error(`${url}（${res.status}）`);
  return res.json();
}

/** 結果の文を、スマホは共有の画面で、PC はコピーで渡す */
export async function shareOrCopy(text) {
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

/** 最初の画面の上に出す「日本／世界」の切り替え */
export const worldSwitch = (current) => `<nav class="worlds" aria-label="地図の切り替え">
  <a href="./"${current === "japan" ? ' aria-current="page"' : ""}>日本</a><a href="world.html"${current === "world" ? ' aria-current="page"' : ""}>世界</a></nav>`;
