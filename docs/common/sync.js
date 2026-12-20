// 記録の保存（ブラウザ内）と、GitHub のプライベートリポジトリにある JSON ファイルとの同期。
// 鉄道の乗りつぶしマップと百名城マップで共通に使う。
//
// 記録の形: { version: 1, kind?: "castles", <コレクション名>: { <ID>: { ..., t: 更新時刻(ms), del?: true } } }
// 削除は del:true の墓標で残し、同期のときは ID ごとに t の新しい方を採用する。
// kind はどのマップの記録かを表す（鉄道は付けない）。別のマップのファイルと混ざらないように確かめる。

// 同期の設定（リポジトリ・トークン・マップごとのファイルパス）。同じサイトのマップ同士で共有する
const CFG_KEY = "railmap.sync.v1";

export function getSyncConfig() {
  try { return JSON.parse(localStorage.getItem(CFG_KEY)) || {}; } catch (_) { return {}; }
}

/** 同期の設定を更新する（patch にない項目は残す。別のマップのファイルパスを消さないため） */
export function setSyncConfig(patch) {
  try { localStorage.setItem(CFG_KEY, JSON.stringify({ ...getSyncConfig(), ...patch })); } catch (_) { /* noop */ }
}

/** 削除されていない記録の [ID, 記録] の一覧 */
export const alive = (coll) => Object.entries(coll || {}).filter(([, v]) => !v.del);

/**
 * 2つの記録を統合する。コレクションは ID ごとに更新時刻の新しい方を採用し、
 * 知らない項目は消さずに残す。
 */
export function mergeRecords(a, b, collections) {
  const out = { version: 1 };
  for (const k of collections) {
    out[k] = {};
    const keys = new Set([...Object.keys(a?.[k] || {}), ...Object.keys(b?.[k] || {})]);
    for (const id of keys) {
      const x = a?.[k]?.[id];
      const y = b?.[k]?.[id];
      out[k][id] = !x ? y : !y ? x : (y.t > x.t ? y : x);
    }
  }
  for (const k of Object.keys({ ...(b || {}), ...(a || {}) }).sort()) {
    if (!(k in out)) out[k] = a && k in a ? a[k] : b[k];
  }
  return out;
}

/** GitHub の Contents API を呼ぶ */
export function contentsApi(cfg, path, init = {}) {
  const p = path.split("/").map(encodeURIComponent).join("/");
  return fetch(`https://api.github.com/repos/${cfg.repo}/contents/${p}`, {
    ...init,
    headers: {
      Authorization: `Bearer ${cfg.token}`,
      Accept: "application/vnd.github+json",
      "X-GitHub-Api-Version": "2022-11-28",
      ...(init.headers || {}),
    },
    cache: "no-store",
  });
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

/**
 * 記録の入れ物を作る。
 * @param {object} o
 * @param {string} o.storageKey   ブラウザ内の保存先（localStorage のキー）
 * @param {string[]} o.collections 記録のコレクション名
 * @param {string} o.pathField    同期の設定で、このマップのファイルパスを入れる項目名
 * @param {string} o.defaultPath  ファイルパスの既定値
 * @param {string} o.message      GitHub に保存するときのコミットメッセージ
 * @param {string} [o.kind]       どのマップの記録か（別のマップのファイルと混ざらないように確かめる）
 */
export function createRecords({ storageKey, collections, pathField, defaultPath, message, kind }) {
  const empty = () => ({ version: 1, ...(kind ? { kind } : {}), ...Object.fromEntries(collections.map((k) => [k, {}])) });
  const sameKind = (d) => (d?.kind || null) === (kind || null);
  const valid = (d) => !!d && sameKind(d) && collections.every((k) => d[k] && typeof d[k] === "object");
  const merge = (a, b) => mergeRecords(a, b, collections);

  const loadLocal = () => {
    try {
      const d = JSON.parse(localStorage.getItem(storageKey));
      if (valid(d)) return d;
    } catch (_) { /* 読めなければ空から */ }
    return empty();
  };
  const store = { data: loadLocal() };
  const persist = () => {
    try { localStorage.setItem(storageKey, JSON.stringify(store.data)); } catch (_) { /* 容量不足など */ }
  };

  const listeners = new Set();
  const onChange = (fn) => { listeners.add(fn); };
  const emit = () => listeners.forEach((fn) => fn());

  let batching = 0;
  let dirty = false;

  /** 変更を保存し、画面に知らせ、少し後に同期する */
  function commit() {
    if (batching) { dirty = true; return; }
    persist();
    emit();
    scheduleSync();
  }

  /** 複数の変更をまとめて1回で保存する */
  function batch(fn) {
    batching++;
    try { fn(); } finally {
      batching--;
      if (!batching && dirty) { dirty = false; commit(); }
    }
  }

  /** 読み込んだ JSON を今の記録と統合する */
  function replaceAll(data) {
    if (!valid(data)) throw new Error(sameKind(data) ? "形式が違います" : "別のマップの記録です");
    store.data = merge(store.data, data);
    commit();
  }

  const filePath = (cfg = getSyncConfig()) => cfg[pathField] || defaultPath;

  // ---------------- GitHub 同期 ----------------

  let syncTimer = null;
  let syncing = null;
  const syncState = { status: "", onStatus: () => {} };
  const setStatus = (s) => { syncState.status = s; syncState.onStatus(s); };

  function scheduleSync() {
    const c = getSyncConfig();
    if (!c.repo || !c.token) return;
    clearTimeout(syncTimer);
    syncTimer = setTimeout(() => sync(), 2500);
  }

  function sync() {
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
    const path = filePath(cfg);
    setStatus("同期中…");
    try {
      const res = await contentsApi(cfg, path);
      let remote = empty();
      let sha;
      if (res.status === 200) {
        const j = await res.json();
        sha = j.sha;
        remote = JSON.parse(b64decode(j.content || "")) || empty();
        if (!sameKind(remote)) throw new Error(`${path} は別のマップの記録です。ファイルパスを確認してください`);
      } else if (res.status !== 404) {
        throw new Error(`読み込み失敗 (${res.status})`);
      }
      const merged = merge(store.data, remote);
      const mergedStr = JSON.stringify(merged);
      if (mergedStr !== JSON.stringify(store.data)) {
        store.data = merged;
        persist();
        emit();
      }
      if (mergedStr !== JSON.stringify(merge(empty(), remote)) || res.status === 404) {
        const put = await contentsApi(cfg, path, {
          method: "PUT",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ message, content: b64encode(JSON.stringify(merged, null, 1)), ...(sha ? { sha } : {}) }),
        });
        if ((put.status === 409 || put.status === 422) && retry) return doSync(false);
        if (!put.ok) throw new Error(`保存失敗 (${put.status})`);
      }
      setStatus(`同期しました（${new Date().toLocaleTimeString("ja-JP")}）`);
    } catch (e) {
      setStatus(`同期エラー：${e.message}`);
    }
  }

  return { store, onChange, commit, batch, replaceAll, merge, empty, sync, syncState, filePath };
}
