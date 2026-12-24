// 地図の土台：地理院タイル（淡色地図）＋北向き固定＋拡大縮小・現在地ボタン（全マップ共通）
/* global maplibregl */

const GSI_LINK = '<a href="https://maps.gsi.go.jp/development/ichiran.html" target="_blank">地理院タイル</a>';

/**
 * 地図を作る。
 * @param {object} [o]
 * @param {string} [o.container]   地図を置く要素の id
 * @param {string} [o.attribution] 地理院タイルのあとに並べる出典
 */
export function createBaseMap({ container = "map", attribution = "" } = {}) {
  const map = new maplibregl.Map({
    container,
    style: {
      version: 8,
      sources: {
        gsi: {
          type: "raster",
          tiles: ["https://cyberjapandata.gsi.go.jp/xyz/pale/{z}/{x}/{y}.png"],
          tileSize: 256,
          maxzoom: 18,
          attribution: attribution ? `${GSI_LINK} | ${attribution}` : GSI_LINK,
        },
      },
      layers: [{ id: "gsi", type: "raster", source: "gsi", paint: { "raster-saturation": -0.6, "raster-opacity": 0.85 } }],
    },
    center: [137.5, 37.2],
    zoom: window.innerWidth < 760 ? 3.8 : 4.6,
    minZoom: 3,
    maxZoom: 17,
    attributionControl: { compact: true },
    // 北向き固定（回転・傾きを無効化）
    dragRotate: false,
    pitchWithRotate: false,
    maxPitch: 0,
  });
  map.touchZoomRotate.disableRotation();
  map.touchPitch.disable();
  map.keyboard.disableRotation();
  map.addControl(new maplibregl.NavigationControl({ showCompass: false }), "top-right");
  map.addControl(new maplibregl.GeolocateControl({ positionOptions: { enableHighAccuracy: true } }), "top-right");
  return map;
}

/** fitBounds の余白（スマホは下のパネル、PC は左のパネルの分をあける） */
export function fitPadding() {
  if (window.innerWidth > 760) return { top: 40, bottom: 40, left: 440, right: 60 };
  // スマホ：たたんだパネル（168px）なら、その上だけを使う。開いているときは画面の下 58% を空ける
  const collapsed = document.getElementById("panel")?.classList.contains("collapsed");
  return { top: 40, bottom: collapsed ? 190 : window.innerHeight * 0.58, left: 30, right: 30 };
}

/**
 * ふきだしの上の端が、地図の上（選んだ路線・街道の名札や豆知識の札があればその下）より上に出ていたら、地図を下へずらす。
 * ふきだしを開いた直後と、ふきだしの中の豆知識を開いたときに呼ぶ。
 * @param {maplibregl.Map} map 地図
 * @param {maplibregl.Popup|null|undefined} popup ふきだし
 */
export function keepPopupInView(map, popup) {
  const el = popup?.getElement();
  if (!el?.isConnected) return;
  let top = map.getContainer().getBoundingClientRect().top + 8;
  for (const id of ["sel-chip", "tv-banner"]) {
    const o = document.getElementById(id);
    if (o && !o.hidden && !o.classList.contains("hidden")) top = Math.max(top, o.getBoundingClientRect().bottom + 6);
  }
  const over = top - el.getBoundingClientRect().top;
  if (over > 0) map.panBy([0, -over], { duration: 300 });
}

/**
 * ふきだしを開いたあと、はみ出さないように整える（中の豆知識を開いたときも）。
 * @param {maplibregl.Map} map 地図
 * @param {maplibregl.Popup} popup 開いたふきだし
 */
export function fitPopupOnOpen(map, popup) {
  const el = popup.getElement();
  el.querySelectorAll(".tv-lines details").forEach((d) => d.addEventListener("toggle", () => keepPopupInView(map, popup)));
  requestAnimationFrame(() => keepPopupInView(map, popup));
}
