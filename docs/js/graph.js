// 路線グラフ（駅・分岐点をノード、駅間を辺とする）と乗車区間の計算

// 区間の端は駅コード（"009331"）か分岐点（"j:経度,緯度"）
const nodeKey = (c) => (c.startsWith("j:") ? c : "s:" + c);
const codeOf = (n) => (n.startsWith("s:") ? n.slice(2) : n);

export class Network {
  constructor(linesJson, stationsJson) {
    this.lines = linesJson.lines;
    this.stations = stationsJson; // group -> {n, p, l}
    this.byKey = new Map();
    this.segLine = new Map(); // segId -> line
    this.segLen = new Map();
    this.codeGroup = new Map(); // `${lineId}:${code}` -> group
    for (const l of this.lines) {
      l.key = `${l.op}|${l.name}`;
      this.byKey.set(l.key, l);
      for (const [id, , , len] of l.seg) {
        this.segLine.set(id, l);
        this.segLen.set(id, len);
      }
      for (const s of l.st) this.codeGroup.set(`${l.id}:${s.c}`, s.g);
    }
    // 駅でない分岐点で別の路線につながる箇所（例：三岐線と近鉄連絡線）
    this.links = new Map(); // `${lineId}|${node}` -> [[lineId, node]]
    const addLink = (a, na, b, nb) => {
      const k = `${a}|${na}`;
      if (!this.links.has(k)) this.links.set(k, []);
      this.links.get(k).push([b, nb]);
    };
    for (const [a, na, b, nb] of linesJson.links || []) { addLink(a, na, b, nb); addLink(b, nb, a, na); }
    // 同じ名前で近く（800m以内）にある別の駅（例：東京駅と京葉線の東京駅）。経路検索では乗り換えできるものとして扱う
    this.near = new Map(); // group -> [group]
    const byName = new Map();
    for (const [g, st] of Object.entries(this.stations)) {
      if (!byName.has(st.n)) byName.set(st.n, []);
      byName.get(st.n).push(g);
    }
    for (const gs of byName.values()) {
      for (const a of gs) for (const b of gs) {
        if (a === b) continue;
        const [x1, y1] = this.stations[a].p;
        const [x2, y2] = this.stations[b].p;
        const km = Math.hypot((x1 - x2) * 111.32 * Math.cos((y1 * Math.PI) / 180), (y1 - y2) * 110.57);
        if (km <= 0.8) {
          if (!this.near.has(a)) this.near.set(a, []);
          this.near.get(a).push(b);
        }
      }
    }
    this.graphs = new Map();
    this.cache = new Map();
    this.totalKm = this.lines.reduce((a, l) => a + l.km, 0);
  }

  graph(line) {
    let g = this.graphs.get(line.id);
    if (g) return g;
    g = new Map();
    const add = (u, v, id, len) => {
      if (!g.has(u)) g.set(u, []);
      g.get(u).push([v, id, len]);
    };
    for (const [id, a, b, len] of line.seg) {
      add(a, b, id, len);
      add(b, a, id, len);
    }
    this.graphs.set(line.id, g);
    return g;
  }

  static dijkstra(g, src) {
    const dist = new Map([[src, 0]]);
    const prev = new Map();
    const done = new Set();
    // ノード数は路線あたり数百なので単純な選択で十分
    const open = new Set([src]);
    while (open.size) {
      let u = null;
      let du = Infinity;
      for (const n of open) {
        const d = dist.get(n);
        if (d < du) { du = d; u = n; }
      }
      open.delete(u);
      done.add(u);
      for (const [v, id, len] of g.get(u) || []) {
        if (done.has(v)) continue;
        const nd = du + len;
        if (nd < (dist.get(v) ?? Infinity)) {
          dist.set(v, nd);
          prev.set(v, [u, id]);
          open.add(v);
        }
      }
    }
    return { dist, prev };
  }

  /** a駅からb駅までに通る区間IDの配列。並行して描かれた線（貨物線など）も含める */
  rideSegments(line, a, b) {
    const ck = `${line.id}|${a}|${b}`;
    if (this.cache.has(ck)) return this.cache.get(ck);
    let res = [];
    if (a === "*") {
      res = line.seg.map((s) => s[0]);
    } else {
      const g = this.graph(line);
      const A = nodeKey(a);
      const B = nodeKey(b);
      const da = Network.dijkstra(g, A);
      const D = da.dist.get(B);
      if (D !== undefined) {
        const db = Network.dijkstra(g, B);
        // 最短経路上の駅
        const onPath = new Set([A, B]);
        for (let n = B; n !== A; n = da.prev.get(n)[0]) if (n.startsWith("s:")) onPath.add(n);
        const tol = D * 1.1 + 0.3;
        for (const [id, u, v, len] of line.seg) {
          if ((u.startsWith("s:") && !onPath.has(u)) || (v.startsWith("s:") && !onPath.has(v))) continue;
          const x = Math.min(
            (da.dist.get(u) ?? Infinity) + len + (db.dist.get(v) ?? Infinity),
            (da.dist.get(v) ?? Infinity) + len + (db.dist.get(u) ?? Infinity),
          );
          if (x <= tol) res.push(id);
        }
      }
    }
    this.cache.set(ck, res);
    return res;
  }

  /** 区間の両側で一番近い駅（地図で線をタップしたとき用） */
  nearestStations(segId) {
    const line = this.segLine.get(segId);
    const seg = line.seg.find((s) => s[0] === segId);
    const g = this.graph(line);
    const find = (start, ban) => {
      if (start.startsWith("s:")) return start.slice(2);
      const seen = new Set([start, ban]);
      let frontier = [[start, 0]];
      let best = null;
      while (frontier.length) {
        const next = [];
        for (const [n, d] of frontier) {
          for (const [v, , len] of g.get(n) || []) {
            if (seen.has(v)) continue;
            seen.add(v);
            if (v.startsWith("s:")) {
              if (!best || d + len < best[1]) best = [v.slice(2), d + len];
            } else next.push([v, d + len]);
          }
        }
        frontier = next;
      }
      return best ? best[0] : null;
    };
    return [find(seg[1], seg[2]), find(seg[2], seg[1]), line];
  }

  /** 記録1件（{a, b, v?}）が通る区間ID。v（経由駅）があれば a→v→b の順に通る（環状線などの向きを保つため） */
  segsOfRide(line, r) {
    if (!r.v || r.a === "*") return this.rideSegments(line, r.a, r.b);
    return [...new Set([...this.rideSegments(line, r.a, r.v), ...this.rideSegments(line, r.v, r.b)])];
  }

  /** 経由駅 v を記録しないと向きが変わってしまう区間か（環状線など） */
  needsVia(line, r) {
    if (!r.v) return false;
    const a = new Set(this.rideSegments(line, r.a, r.b));
    const b = this.segsOfRide(line, r);
    return a.size !== b.length || b.some((id) => !a.has(id));
  }

  /** 同じ路線の a→b で、今の通り方（r.v）と違う通り方があれば、その途中の駅（新しい v）を返す */
  altVia(line, r) {
    if (r.a === "*" || r.a === r.b) return null;
    const cur = new Set(this.segsOfRide(line, r));
    const g = this.graph(line);
    const A = nodeKey(r.a);
    const B = nodeKey(r.b);
    // 今の区間を通りにくくして探し直す
    const dist = new Map([[A, 0]]);
    const prev = new Map();
    const heap = new Heap();
    heap.push(0, A);
    while (heap.size) {
      const [d, u] = heap.pop();
      if (d > dist.get(u)) continue;
      if (u === B) break;
      for (const [v, id, len] of g.get(u) || []) {
        const nd = d + len * (cur.has(id) ? 50 : 1);
        if (nd < (dist.get(v) ?? Infinity)) { dist.set(v, nd); prev.set(v, [u, id]); heap.push(nd, v); }
      }
    }
    if (!prev.has(B)) return null;
    const ids = [];
    const sts = [];
    for (let n = B; n !== A; n = prev.get(n)[0]) {
      ids.push(prev.get(n)[1]);
      if (n !== B && n.startsWith("s:")) sts.push(n.slice(2));
    }
    const newLen = ids.reduce((x, id) => x + this.segLen.get(id), 0);
    const shared = ids.filter((id) => cur.has(id)).reduce((x, id) => x + this.segLen.get(id), 0);
    if (!sts.length || shared > newLen * 0.6) return null;
    const curLen = [...cur].reduce((x, id) => x + this.segLen.get(id), 0);
    if (newLen > curLen * 4 + 10) return null;
    return sts[Math.floor(sts.length / 2)];
  }

  /**
   * 複数路線をまたぐ経路検索。groups は [乗車駅, 経由駅..., 降車駅] の駅グループコード。
   * 返り値は路線ごとの区間 [{line, lineObj, a, b, v?}] の配列（見つからなければ null）。
   * opts.shinkansen: 新幹線を使うか / opts.sameOp: 事業者の乗り換えを避けるか
   * opts.pen: 区間ID→距離の倍率（別の経路候補を探すときに使う）
   */
  route(groups, opts = {}) {
    const legs = [];
    for (let i = 0; i + 1 < groups.length; i++) {
      const part = this.routeOne(groups[i], groups[i + 1], opts);
      if (!part) return null;
      legs.push(...part);
    }
    return legs;
  }

  /** 経路の候補を最大 k 件（1件目が最短）。通った区間に重みを付けて探し直し、違う経路だけ残す */
  routes(groups, opts = {}, k = 3) {
    const out = [];
    const seen = new Set();
    const pen = new Map();
    let best = Infinity;
    let ops = null; // 2件目以降は1件目と同じ事業者の路線だけで探す
    for (let tries = 0; tries < k * 3 && out.length < k; tries++) {
      const legs = this.route(groups, { ...opts, pen, ops });
      if (legs && !ops) ops = new Set(legs.map((x) => x.lineObj.op));
      if (!legs) break;
      const ids = [...new Set(legs.flatMap((x) => this.segsOfRide(x.lineObj, x)))];
      const km = ids.reduce((s, id) => s + this.segLen.get(id), 0);
      const sig = ids.slice().sort((x, y) => x - y).join(",");
      if (!seen.has(sig)) {
        seen.add(sig);
        best = Math.min(best, km);
        if (km <= best * 1.8 + 5) out.push({ legs, ids, km });
      }
      for (const id of ids) pen.set(id, (pen.get(id) || 1) * 2.5);
    }
    return out;
  }

  routeOne(gFrom, gTo, { shinkansen = false, sameOp = true, pen = null, ops = null } = {}) {
    if (gFrom === gTo) return [];
    const usable = (l) => (shinkansen || l.ok !== "1") && (!ops || ops.has(l.op));
    const key = (l, n) => `${l.id}|${n}`;
    const dist = new Map();
    const prev = new Map(); // key -> 直前のkey
    const heap = new Heap();
    const lineOf = (k) => this.lines[+k.slice(0, k.indexOf("|"))];
    const nodeOf = (k) => k.slice(k.indexOf("|") + 1);

    const fromSet = new Set([gFrom, ...(this.near.get(gFrom) || [])]);
    const toSet = new Set([gTo, ...(this.near.get(gTo) || [])]);
    for (const gf of fromSet) {
      for (const lid of this.stations[gf]?.l || []) {
        const l = this.lines[lid];
        if (!usable(l)) continue;
        for (const st of l.st) {
          if (st.g !== gf) continue;
          const k = key(l, "s:" + st.c);
          dist.set(k, 0);
          heap.push(0, k);
        }
      }
    }
    let goal = null;
    while (heap.size) {
      const [d, k] = heap.pop();
      if (d > dist.get(k)) continue;
      const l = lineOf(k);
      const n = nodeOf(k);
      const relax = (k2, nd) => {
        if (nd < (dist.get(k2) ?? Infinity)) {
          dist.set(k2, nd);
          prev.set(k2, k);
          heap.push(nd, k2);
        }
      };
      if (n.startsWith("s:")) {
        const g = this.codeGroup.get(`${l.id}:${n.slice(2)}`);
        if (toSet.has(g)) { goal = k; break; }
        // 乗り換え（同じ駅グループの別路線へ。同じ名前の近くの駅へは少し重めに）
        for (const [g2, walk] of [[g, 0], ...(this.near.get(g) || []).map((x) => [x, 2])]) {
          for (const lid of this.stations[g2]?.l || []) {
            if (lid === l.id && g2 === g) continue;
            const l2 = this.lines[lid];
            if (!usable(l2)) continue;
            const penalty = 1 + walk + (sameOp && l2.op !== l.op ? 15 : 0);
            for (const st of l2.st) if (st.g === g2) relax(key(l2, "s:" + st.c), d + penalty);
          }
        }
      }
      // 分岐点で別の路線へ（直通）
      for (const [lid, n2] of this.links.get(`${l.id}|${n}`) || []) {
        const l2 = this.lines[lid];
        if (usable(l2)) relax(key(l2, n2), d + 0.05 + (sameOp && l2.op !== l.op ? 15 : 0));
      }
      for (const [v, id, len] of this.graph(l).get(n) || []) relax(key(l, v), d + len * (pen?.get(id) || 1));
    }
    if (!goal) return null;

    // 経路をたどって路線ごとに区切る（各区間の途中の駅を覚えておき、真ん中の駅を経由駅 v にする）
    const path = [];
    for (let k = goal; k; k = prev.get(k)) path.push(k);
    path.reverse();
    const legs = [];
    let cur = null;
    const close = () => {
      if (!cur) return;
      const mids = cur.sts.slice(1, -1);
      if (mids.length) cur.v = mids[Math.floor(mids.length / 2)];
      delete cur.sts;
      if (cur.a !== cur.b) legs.push(cur);
    };
    let last = null;
    for (const k of path) {
      const l = lineOf(k);
      const n = nodeOf(k);
      if (!cur || cur.line !== l.key) {
        // 分岐点で直通したときは、その分岐点を区間の端にする
        if (cur && last && last.startsWith("j:")) cur.b = last;
        close();
        cur = { line: l.key, lineObj: l, a: codeOf(n), b: codeOf(n), sts: [codeOf(n)] };
      } else if (n.startsWith("s:")) {
        cur.b = n.slice(2);
        cur.sts.push(n.slice(2));
      }
      last = n;
    }
    close();
    return legs;
  }

  stationName(line, code) {
    if (code?.startsWith("j:")) return "分岐点";
    return line.st.find((s) => s.c === code)?.n ?? "?";
  }
}

class Heap {
  constructor() { this.a = []; }
  get size() { return this.a.length; }
  push(p, v) {
    const a = this.a;
    a.push([p, v]);
    let i = a.length - 1;
    while (i > 0) {
      const j = (i - 1) >> 1;
      if (a[j][0] <= a[i][0]) break;
      [a[i], a[j]] = [a[j], a[i]];
      i = j;
    }
  }
  pop() {
    const a = this.a;
    const top = a[0];
    const last = a.pop();
    if (a.length) {
      a[0] = last;
      let i = 0;
      for (;;) {
        const l = 2 * i + 1;
        const r = l + 1;
        let m = i;
        if (l < a.length && a[l][0] < a[m][0]) m = l;
        if (r < a.length && a[r][0] < a[m][0]) m = r;
        if (m === i) break;
        [a[i], a[m]] = [a[m], a[i]];
        i = m;
      }
    }
    return top;
  }
}
