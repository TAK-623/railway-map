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

  stationName(line, code) {
    return line.st.find((s) => s.c === code)?.n ?? "?";
  }
}
