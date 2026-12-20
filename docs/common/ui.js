// 画面まわりの小さな共通部品（全マップ共通）

export const $ = (s, el = document) => el.querySelector(s);
export const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
export const pct = (a, b) => (b ? (a / b) * 100 : 0);

/** 都道府県名（添字が都道府県コード） */
export const PREFS = ["", "北海道", "青森県", "岩手県", "宮城県", "秋田県", "山形県", "福島県", "茨城県", "栃木県", "群馬県",
  "埼玉県", "千葉県", "東京都", "神奈川県", "新潟県", "富山県", "石川県", "福井県", "山梨県", "長野県", "岐阜県",
  "静岡県", "愛知県", "三重県", "滋賀県", "京都府", "大阪府", "兵庫県", "奈良県", "和歌山県", "鳥取県", "島根県",
  "岡山県", "広島県", "山口県", "徳島県", "香川県", "愛媛県", "高知県", "福岡県", "佐賀県", "長崎県", "熊本県",
  "大分県", "宮崎県", "鹿児島県", "沖縄県"];

/** 検索用の正規化（全角・半角をそろえ、ひらがなをカタカナにする） */
export const normName = (t) => t.normalize("NFKC").replace(/[ぁ-ゖ]/g, (c) => String.fromCharCode(c.charCodeAt(0) + 0x60));

/**
 * 候補リストをキーボードで選べるようにする（候補は list の中の [data-g] のボタン）。
 * ↑↓：候補を移動 / Enter・Tab：選んでいる候補（最初は一番上）に決定 / Esc：候補を閉じる
 * Tab は決定したうえで、そのまま次の入力欄へ進む。
 */
export function keyNav(input, list) {
  input.addEventListener("keydown", (e) => {
    const items = [...list.querySelectorAll("[data-g]")];
    if (!items.length) return;
    let i = items.findIndex((x) => x.classList.contains("active"));
    const move = (d) => {
      e.preventDefault();
      i = Math.max(0, Math.min(items.length - 1, (i < 0 ? -1 : i) + d));
      items.forEach((x, k) => x.classList.toggle("active", k === i));
      items[i].scrollIntoView({ block: "nearest" });
    };
    if (e.key === "ArrowDown") move(1);
    else if (e.key === "ArrowUp") move(-1);
    else if (e.key === "Enter" && !e.isComposing) { e.preventDefault(); items[Math.max(i, 0)].click(); }
    else if (e.key === "Tab" && !e.shiftKey && !e.isComposing) items[Math.max(i, 0)].click();
    else if (e.key === "Escape") list.innerHTML = "";
  });
}

let toastTimer;
/** 画面上部に短いメッセージを出す。action（{label, run}）を渡すとボタンも付ける */
export function toast(msg, action) {
  let el = $("#toast");
  if (!el) {
    el = document.createElement("div");
    el.id = "toast";
    document.body.appendChild(el);
  }
  el.innerHTML = `<span>${esc(msg)}</span>${action ? `<button type="button">${esc(action.label)}</button>` : ""}`;
  if (action) $("button", el).onclick = () => { el.style.display = "none"; action.run(); };
  el.style.display = "flex";
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { el.style.display = "none"; }, action ? 8000 : 2500);
}
