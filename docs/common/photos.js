// 写真：ブラウザで縮小してから、同期用のプライベートリポジトリ photos/ に保存する（全マップ共通）
import { getSyncConfig, contentsApi } from "./sync.js?v=__V__";
import { esc } from "./ui.js?v=__V__";

const MAX_SIDE = 1600;
const QUALITY = 0.82;
const cache = new Map(); // path -> objectURL

export function photosEnabled() {
  const c = getSyncConfig();
  return !!(c.repo && c.token);
}

const api = (path, init = {}) => contentsApi(getSyncConfig(), path, init);

async function resize(file) {
  const bmp = await createImageBitmap(file, { imageOrientation: "from-image" }).catch(() => null);
  let img = bmp;
  if (!img) {
    img = new Image();
    img.src = URL.createObjectURL(file);
    await img.decode();
  }
  const w = img.width;
  const h = img.height;
  const s = Math.min(1, MAX_SIDE / Math.max(w, h));
  const canvas = document.createElement("canvas");
  canvas.width = Math.round(w * s);
  canvas.height = Math.round(h * s);
  canvas.getContext("2d").drawImage(img, 0, 0, canvas.width, canvas.height);
  return new Promise((res) => canvas.toBlob(res, "image/jpeg", QUALITY));
}

const blobToB64 = (blob) => new Promise((res, rej) => {
  const r = new FileReader();
  r.onload = () => res(String(r.result).split(",")[1]);
  r.onerror = rej;
  r.readAsDataURL(blob);
});

/** 写真をアップロードして保存パスを返す */
export async function uploadPhoto(file) {
  if (!photosEnabled()) throw new Error("写真を保存するには「設定」で同期を設定してください");
  const blob = await resize(file);
  const d = new Date();
  const ym = `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}`;
  const path = `photos/${ym}/${d.getTime().toString(36)}${Math.random().toString(36).slice(2, 6)}.jpg`;
  const res = await api(path, {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ message: "写真を追加", content: await blobToB64(blob) }),
  });
  if (!res.ok) throw new Error(`アップロード失敗 (${res.status})`);
  cache.set(path, URL.createObjectURL(blob));
  return path;
}

export async function deletePhoto(path) {
  const r = await api(path);
  if (r.status === 404) return;
  if (!r.ok) throw new Error(`削除失敗 (${r.status})`);
  const { sha } = await r.json();
  const d = await api(path, {
    method: "DELETE",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ message: "写真を削除", sha }),
  });
  if (!d.ok) throw new Error(`削除失敗 (${d.status})`);
  const u = cache.get(path);
  if (u) URL.revokeObjectURL(u);
  cache.delete(path);
}

/** 表示用のURL（プライベートリポジトリなのでトークン付きで取得してBlob URLにする） */
export async function photoUrl(path) {
  if (cache.has(path)) return cache.get(path);
  const r = await api(path, { headers: { Accept: "application/vnd.github.raw+json" } });
  if (!r.ok) throw new Error(`取得失敗 (${r.status})`);
  const u = URL.createObjectURL(await r.blob());
  cache.set(path, u);
  return u;
}

/** el の中の img[data-photo] に画像を読み込む */
export function hydrate(el) {
  el.querySelectorAll("img[data-photo]:not([src])").forEach((img) => {
    photoUrl(img.dataset.photo).then((u) => { img.src = u; }).catch(() => { img.alt = "読み込めません"; img.classList.add("broken"); });
  });
}

/** 写真の大きな表示 */
export function viewer(paths, index, onDelete) {
  let i = index;
  const el = document.createElement("div");
  el.id = "viewer";
  const draw = async () => {
    el.innerHTML = `<img alt=""><div class="vbar">
      <button data-v="prev" ${i === 0 ? "disabled" : ""}>‹</button>
      <span>${i + 1} / ${paths.length}</span>
      <button data-v="next" ${i === paths.length - 1 ? "disabled" : ""}>›</button>
      ${onDelete ? `<button data-v="del" class="danger">削除</button>` : ""}
      <button data-v="close">閉じる</button></div>`;
    photoUrl(paths[i]).then((u) => { el.querySelector("img").src = u; }).catch(() => {});
  };
  el.onclick = async (ev) => {
    const v = ev.target.dataset?.v;
    if (ev.target === el || v === "close") el.remove();
    else if (v === "prev") { i--; draw(); }
    else if (v === "next") { i++; draw(); }
    else if (v === "del" && confirm("この写真を削除しますか？")) {
      el.remove();
      onDelete(paths[i]);
    }
  };
  draw();
  document.body.appendChild(el);
}

// ---------------- 写真欄（記録の一覧やポップアップに置く） ----------------

/** 写真欄の HTML（kind は記録のコレクション名、rec は記録） */
export function photoStrip(kind, id, rec) {
  const ps = rec?.photos || [];
  return `<div class="photos" data-kind="${kind}" data-id="${esc(id)}">
    ${ps.map((p, i) => `<img data-photo="${esc(p)}" data-i="${i}" alt="">`).join("")}
    <label class="addphoto" title="写真を追加">＋写真<input type="file" accept="image/*" multiple hidden></label>
  </div>`;
}

/**
 * el の中の写真欄にイベントを付ける。
 * @param {Element} el
 * @param {object} o
 * @param {(kind: string, id: string) => string[]} o.photosOf  記録の写真のパス一覧
 * @param {(kind: string, id: string, path: string) => void} o.add     記録に写真を足す
 * @param {(kind: string, id: string, path: string) => void} o.remove  記録から写真を外す
 * @param {(msg: string) => void} o.toast
 * @param {() => void} [o.after]  追加・削除のあとに呼ぶ（ポップアップを開き直すなど）
 */
export function bindPhotoBoxes(el, { photosOf, add, remove, toast, after }) {
  el.querySelectorAll(".photos").forEach((box) => {
    const { kind, id } = box.dataset;
    hydrate(box);
    box.querySelectorAll("img[data-photo]").forEach((img) => {
      img.onclick = () => {
        viewer(photosOf(kind, id), +img.dataset.i, async (path) => {
          try {
            await deletePhoto(path);
            remove(kind, id, path);
            after?.();
          } catch (e) { alert(e.message); }
        });
      };
    });
    box.querySelector("input[type=file]").onchange = async (ev) => {
      const files = [...ev.target.files];
      ev.target.value = "";
      if (!files.length) return;
      if (!photosEnabled()) return alert("写真を保存するには、先に「設定」タブで同期を設定してください");
      toast(`写真をアップロード中…（${files.length}枚）`);
      try {
        for (const f of files) add(kind, id, await uploadPhoto(f));
        toast("写真を追加しました");
        after?.();
      } catch (e) { alert(e.message); }
    };
  });
}
