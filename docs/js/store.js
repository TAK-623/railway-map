// 記録の保存（ブラウザ内）と GitHub 経由の同期
//
// 記録の形:
//   rides[id]  = { line: "事業者|路線", a: 駅コード, b: 駅コード, an, bn, memo, t, del? }
//                a === "*" のときは全線乗車
//   visits[g]  = { n: 駅名, memo, t, del? }   g は乗換駅グループのコード
// t は更新時刻（ミリ秒）。削除は del:true の墓標で残し、同期時に新しい方を採用する。

const KEY = "railmap.records.v1";
const CFG_KEY = "railmap.sync.v1";

const listeners = new Set();
export const store = { data: loadLocal() };

function empty() {
  return { version: 1, rides: {}, visits: {} };
}

function loadLocal() {
  try {
    const d = JSON.parse(localStorage.getItem(KEY));
    if (d && d.rides && d.visits) return d;
  } catch (_) { /* 読めなければ空から */ }
  return empty();
}

function persist() {
  try { localStorage.setItem(KEY, JSON.stringify(store.data)); } catch (_) { /* 容量不足など */ }
}

export function onChange(fn) { listeners.add(fn); }
function emit() { listeners.forEach((fn) => fn()); }

let batching = 0;
let dirty = false;

function commit() {
  if (batching) { dirty = true; return; }
  persist();
  emit();
  scheduleSync();
}

const uid = () => Date.now().toString(36) + Math.random().toString(36).slice(2, 7);

export const alive = (coll) => Object.entries(coll).filter(([, v]) => !v.del);

export function addRide(r) {
  const id = uid();
  store.data.rides[id] = { ...r, memo: r.memo || "", t: Date.now() };
  commit();
  return id;
}

export function updateRide(id, patch) {
  const r = store.data.rides[id];
  if (!r) return;
  Object.assign(r, patch, { t: Date.now() });
  commit();
}

export function removeRide(id) {
  const r = store.data.rides[id];
  if (!r) return;
  store.data.rides[id] = { line: r.line, a: r.a, b: r.b, del: true, t: Date.now() };
  commit();
}

export function isVisited(g) {
  const v = store.data.visits[g];
  return !!v && !v.del;
}

export function setVisit(g, name, on, memo) {
  const cur = store.data.visits[g];
  if (on) {
    const keep = cur && !cur.del ? cur : {};
    store.data.visits[g] = { n: name, memo: memo ?? keep.memo ?? "", ...(keep.photos ? { photos: keep.photos } : {}), t: Date.now() };
  } else if (cur && !cur.del) {
    store.data.visits[g] = { n: name, del: true, t: Date.now() };
  } else {
    return;
  }
  commit();
}

/** 写真のパスを記録に追加・削除する（kind は "rides" か "visits"） */
export function addPhoto(kind, id, path, name) {
  let r = store.data[kind][id];
  if (kind === "visits" && (!r || r.del)) r = store.data.visits[id] = { n: name, memo: "" };
  if (!r || r.del) return;
  r.photos = [...(r.photos || []), path];
  r.t = Date.now();
  commit();
}

export function removePhoto(kind, id, path) {
  const r = store.data[kind][id];
  if (!r || !r.photos) return;
  r.photos = r.photos.filter((p) => p !== path);
  r.t = Date.now();
  commit();
}

/** 複数の変更をまとめて1回で保存する */
export function batch(fn) {
  batching++;
  try { fn(); } finally {
    batching--;
    if (!batching && dirty) { dirty = false; commit(); }
  }
}

export function replaceAll(data) {
  if (!data || !data.rides || !data.visits) throw new Error("形式が違います");
  store.data = merge(store.data, data);
  commit();
}

export function merge(a, b) {
  const out = empty();
  for (const k of ["rides", "visits"]) {
    const keys = new Set([...Object.keys(a[k] || {}), ...Object.keys(b[k] || {})]);
    for (const id of keys) {
      const x = a[k]?.[id];
      const y = b[k]?.[id];
      out[k][id] = !x ? y : !y ? x : (y.t > x.t ? y : x);
    }
  }
  return out;
}

// ---------------- GitHub 同期 ----------------

export function getSyncConfig() {
  try { return JSON.parse(localStorage.getItem(CFG_KEY)) || {}; } catch (_) { return {}; }
}

export function setSyncConfig(cfg) {
  try { localStorage.setItem(CFG_KEY, JSON.stringify(cfg)); } catch (_) { /* noop */ }
}

let syncTimer = null;
let syncing = null;
export const syncState = { status: "", onStatus: () => {} };

function setStatus(s) {
  syncState.status = s;
  syncState.onStatus(s);
}

function scheduleSync() {
  const c = getSyncConfig();
  if (!c.repo || !c.token) return;
  clearTimeout(syncTimer);
  syncTimer = setTimeout(() => sync(), 2500);
}

const b64encode = (str) => {
  const bytes = new TextEncoder().encode(str);
  let bin = "";
  for (let i = 0; i < bytes.length; i += 0x8000) bin += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
  return btoa(bin);
};
const b64decode = (b64) => {
  const bin = atob(b64.replace(/\n/g, ""));
  const bytes = Uint8Array.from(bin, (c) => c.charCodeAt(0));
  return new TextDecoder().decode(bytes);
};

async function gh(cfg, method, body) {
  const path = (cfg.path || "records.json").split("/").map(encodeURIComponent).join("/");
  const res = await fetch(`https://api.github.com/repos/${cfg.repo}/contents/${path}`, {
    method,
    headers: {
      Authorization: `Bearer ${cfg.token}`,
      Accept: "application/vnd.github+json",
      "X-GitHub-Api-Version": "2022-11-28",
      ...(body ? { "Content-Type": "application/json" } : {}),
    },
    body: body ? JSON.stringify(body) : undefined,
    cache: "no-store",
  });
  return res;
}

export function sync() {
  if (syncing) return syncing;
  syncing = doSync().finally(() => { syncing = null; });
  return syncing;
}

async function doSync(retry = true) {
  const cfg = getSyncConfig();
  if (!cfg.repo || !cfg.token) {
    const miss = [!cfg.repo && "リポジトリ", !cfg.token && "アクセストークン"].filter(Boolean).join("と");
    setStatus(`同期は未設定です（${miss}が空欄です）`);
    return;
  }
  if (!/^[\w.-]+\/[\w.-]+$/.test(cfg.repo)) { setStatus("リポジトリは「ユーザー名/リポジトリ名」の形で入れてください（例：tak-623/railway-map-data）"); return; }
  setStatus("同期中…");
  try {
    const res = await gh(cfg, "GET");
    let remote = empty();
    let sha;
    if (res.status === 200) {
      const j = await res.json();
      sha = j.sha;
      remote = JSON.parse(b64decode(j.content || "")) || empty();
    } else if (res.status !== 404) {
      throw new Error(`読み込み失敗 (${res.status})`);
    }
    const merged = merge(store.data, remote);
    const mergedStr = JSON.stringify(merged);
    const localChanged = mergedStr !== JSON.stringify(store.data);
    if (localChanged) {
      store.data = merged;
      persist();
      emit();
    }
    if (mergedStr !== JSON.stringify(merge(empty(), remote)) || res.status === 404) {
      const put = await gh(cfg, "PUT", {
        message: "乗りつぶし記録を更新",
        content: b64encode(JSON.stringify(merged, null, 1)),
        ...(sha ? { sha } : {}),
      });
      if ((put.status === 409 || put.status === 422) && retry) return doSync(false);
      if (!put.ok) throw new Error(`保存失敗 (${put.status})`);
    }
    setStatus(`同期しました（${new Date().toLocaleTimeString("ja-JP")}）`);
  } catch (e) {
    setStatus(`同期エラー：${e.message}`);
  }
}
