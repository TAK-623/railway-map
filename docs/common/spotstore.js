// 地点のマップ（百名城・道の駅など）の記録。保存と GitHub 同期は sync.js
//
// 記録の形:
//   visits[id] = { n: 名前, d: 行った日（"YYYY-MM-DD"、空なら未入力）, memo, photos?, t, del? }
//   id は地点の ID（百名城は番号、道の駅はウィキデータの ID など）の文字列
// t は更新時刻（ミリ秒）。削除は del:true の墓標で残し、同期時に新しい方を採用する。

import { createRecords, alive, getSyncConfig, setSyncConfig } from "./sync.js?v=__V__";

/**
 * 地点のマップの記録を作る。
 * @param {object} o
 * @param {string} o.storageKey  ブラウザ内の保存先のキー
 * @param {string} o.pathField   同期の設定で、このマップのファイルパスを入れる項目名
 * @param {string} o.defaultPath ファイルパスの既定値
 * @param {string} o.message     同期のコミットメッセージ
 * @param {string} o.kind        どのマップの記録か（別のマップのファイルと混ざらないように確かめる）
 */
export function createSpotStore({ storageKey, pathField, defaultPath, message, kind }) {
  const rec = createRecords({ storageKey, collections: ["visits"], pathField, defaultPath, message, kind });
  const { store, commit } = rec;
  const key = (id) => String(id);

  function getVisit(id) {
    const v = store.data.visits[key(id)];
    return v && !v.del ? v : null;
  }

  /**
   * 行った・行っていないを切り替える。行ったにするとき、今の日付・メモ・写真は残す。
   * @returns {boolean} 変更があったか
   */
  function setVisit(id, name, on) {
    const cur = getVisit(id);
    if (on) {
      if (cur) return false;
      store.data.visits[key(id)] = { n: name, d: "", memo: "", t: Date.now() };
    } else {
      if (!cur) return false;
      store.data.visits[key(id)] = { n: name, del: true, t: Date.now() };
    }
    commit();
    return true;
  }

  /** 行った日・メモを変える（まだ行っていなければ行ったにする） */
  function updateVisit(id, name, patch) {
    const cur = getVisit(id) || { n: name, d: "", memo: "" };
    store.data.visits[key(id)] = { ...cur, ...patch, n: name, t: Date.now() };
    commit();
  }

  /** 写真のパスを記録に追加する（写真を足すと行ったにする） */
  function addPhoto(id, name, path) {
    const cur = getVisit(id) || { n: name, d: "", memo: "" };
    store.data.visits[key(id)] = { ...cur, photos: [...(cur.photos || []), path], t: Date.now() };
    commit();
  }

  function removePhoto(id, path) {
    const cur = getVisit(id);
    if (!cur || !cur.photos) return;
    store.data.visits[key(id)] = { ...cur, photos: cur.photos.filter((p) => p !== path), t: Date.now() };
    commit();
  }

  return {
    ...rec, pathField, defaultPath, alive, getSyncConfig, setSyncConfig,
    getVisit, isVisited: (id) => !!getVisit(id), setVisit, updateVisit, addPhoto, removePhoto,
  };
}
