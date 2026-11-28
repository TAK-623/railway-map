// 路線グラフ（駅・分岐点をノード、駅間を辺とする）と乗車区間の計算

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
      const A = "s:" + a;
      const B = "s:" + b;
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

  /**
   * 複数路線をまたぐ経路検索。groups は [乗車駅, 経由駅..., 降車駅] の駅グループコード。
   * 返り値は路線ごとの区間 [{line, a, b}] の配列（見つからなければ null）。
   * opts.shinkansen: 新幹線を使うか / opts.sameOp: 事業者の乗り換えを避けるか
   */
  route(groups, opts = {}) {
    const legs = [];
    for (let i = 0; i + 1 < groups.length; i++) {
      const part = this.routeOne(groups[i], groups[i + 1], opts);
      if (!part) return null;
      for (const leg of part) {
        const prev = legs[legs.length - 1];
        // 経由駅をはさんで同じ路線を同じ向きに乗り続ける場合はひとつにまとめる
        if (prev && prev.line === leg.line && prev.b === leg.a && prev.a !== leg.b) prev.b = leg.b;
        else legs.push(leg);
      }
    }
    return legs;
  }

  routeOne(gFrom, gTo, { shinkansen = false, sameOp = true } = {}) {
    if (gFrom === gTo) return [];
    const usable = (l) => shinkansen || l.ok !== "1";
    const key = (l, n) => `${l.id}|${n}`;
    const dist = new Map();
    const prev = new Map(); // key -> 直前のkey
    const heap = new Heap();
    const lineOf = (k) => this.lines[+k.slice(0, k.indexOf("|"))];
    const nodeOf = (k) => k.slice(k.indexOf("|") + 1);

    for (const lid of this.stations[gFrom]?.l || []) {
      const l = this.lines[lid];
      if (!usable(l)) continue;
      for (const st of l.st) {
        if (st.g !== gFrom) continue;
        const k = key(l, "s:" + st.c);
        dist.set(k, 0);
        heap.push(0, k);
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
        if (g === gTo) { goal = k; break; }
        // 乗り換え（同じ駅グループの別路線へ）
        for (const lid of this.stations[g]?.l || []) {
          if (lid === l.id) continue;
          const l2 = this.lines[lid];
          if (!usable(l2)) continue;
          const penalty = 1 + (sameOp && l2.op !== l.op ? 15 : 0);
          for (const st of l2.st) if (st.g === g) relax(key(l2, "s:" + st.c), d + penalty);
        }
      }
      for (const [v, , len] of this.graph(l).get(n) || []) relax(key(l, v), d + len);
    }
    if (!goal) return null;

    // 経路をたどって路線ごとに区切る
    const path = [];
    for (let k = goal; k; k = prev.get(k)) path.push(k);
    path.reverse();
    const legs = [];
    let cur = null;
    for (const k of path) {
      const l = lineOf(k);
      const n = nodeOf(k);
      if (!cur || cur.line !== l.key) {
        if (cur) legs.push(cur);
        cur = { line: l.key, lineObj: l, a: n.slice(2), b: n.slice(2) };
      } else if (n.startsWith("s:")) {
        cur.b = n.slice(2);
      }
    }
    if (cur) legs.push(cur);
    return legs.filter((x) => x.a !== x.b);
  }

  stationName(line, code) {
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
