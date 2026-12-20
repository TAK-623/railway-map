// 百名城の記録。保存と GitHub 同期は common/sync.js
//
// 記録の形:
//   visits[no] = { n: 城名, d: 行った日（"YYYY-MM-DD"、空なら未入力）, memo, photos?, t, del? }
//   no は日本100名城・続日本100名城の番号（1〜200）の文字列
// t は更新時刻（ミリ秒）。削除は del:true の墓標で残し、同期時に新しい方を採用する。

import { createRecords, alive, getSyncConfig, setSyncConfig } from "../../common/sync.js?v=__V__";

const rec = createRecords({
  storageKey: "castlemap.records.v1",
  collections: ["visits"],
  pathField: "castlesPath",
  defaultPath: "castles.json",
  message: "百名城の記録を更新",
  kind: "castles",
});

export const store = rec.store;
export const { onChange, batch, replaceAll, sync, syncState, filePath } = rec;
export { alive, getSyncConfig, setSyncConfig };
const commit = rec.commit;

const key = (no) => String(no);

export function getVisit(no) {
  const v = store.data.visits[key(no)];
  return v && !v.del ? v : null;
}

export const isVisited = (no) => !!getVisit(no);

/**
 * 行った・行っていないを切り替える。行ったにするとき、今の日付・メモ・写真は残す。
 * @returns {boolean} 変更があったか
 */
export function setVisit(no, name, on) {
  const cur = getVisit(no);
  if (on) {
    if (cur) return false;
    store.data.visits[key(no)] = { n: name, d: "", memo: "", t: Date.now() };
  } else {
    if (!cur) return false;
    store.data.visits[key(no)] = { n: name, del: true, t: Date.now() };
  }
  commit();
  return true;
}

/** 行った日・メモを変える（まだ行っていなければ行ったにする） */
export function updateVisit(no, name, patch) {
  const cur = getVisit(no) || { n: name, d: "", memo: "" };
  store.data.visits[key(no)] = { ...cur, ...patch, n: name, t: Date.now() };
  commit();
}

/** 写真のパスを記録に追加・削除する（写真を足すと行ったにする） */
export function addPhoto(no, name, path) {
  const cur = getVisit(no) || { n: name, d: "", memo: "" };
  store.data.visits[key(no)] = { ...cur, photos: [...(cur.photos || []), path], t: Date.now() };
  commit();
}

export function removePhoto(no, path) {
  const cur = getVisit(no);
  if (!cur || !cur.photos) return;
  store.data.visits[key(no)] = { ...cur, photos: cur.photos.filter((p) => p !== path), t: Date.now() };
  commit();
}
