// 鉄道の記録（乗車区間・訪問駅）。保存と GitHub 同期は common/sync.js
//
// 記録の形:
//   rides[id]  = { line: "事業者|路線", a: 駅コード, b: 駅コード, an, bn, memo, t, del? }
//                a === "*" のときは全線乗車
//   visits[g]  = { n: 駅名, memo, t, del? }   g は乗換駅グループのコード
// t は更新時刻（ミリ秒）。削除は del:true の墓標で残し、同期時に新しい方を採用する。

import { createRecords, alive, getSyncConfig, setSyncConfig } from "../common/sync.js?v=__V__";

const rec = createRecords({
  storageKey: "railmap.records.v1",
  collections: ["rides", "visits"],
  pathField: "path",
  defaultPath: "records.json",
  message: "乗りつぶし記録を更新",
});

export const store = rec.store;
export const { onChange, batch, replaceAll, merge, sync, syncState } = rec;
export { alive, getSyncConfig, setSyncConfig };
const commit = rec.commit;

const uid = () => Date.now().toString(36) + Math.random().toString(36).slice(2, 7);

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
