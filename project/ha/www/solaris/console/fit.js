// Framing of the Field Console map by device positions, and the choice of the area file
// (specs/005 FR-066, FR-067, data-model §11 "framing"). Pure functions, no imports, no DOM: the view
// uses them and ha/tests/test_console_fit.py runs them under Node.

export const FIT = {
  maxDistM: 20000,   // a position farther than this from the median is left out of the framing
  marginFrac: 0.15,  // the ring: devices' extent + 15 % ...
  marginM: 150,      // ... and at least 150 m
  minRingM: 300,     // the smallest ring (one device, or all in one spot)
  singleZoom: 16,    // one device: centred at this zoom
};

const R_EARTH = 6371000;
const rad = d => d * Math.PI / 180;

export function distM(a, b) {
  const dp = rad(b[0] - a[0]), dl = rad(b[1] - a[1]);
  const h = Math.sin(dp / 2) ** 2 + Math.cos(rad(a[0])) * Math.cos(rad(b[0])) * Math.sin(dl / 2) ** 2;
  return 2 * R_EARTH * Math.asin(Math.min(1, Math.sqrt(h)));
}

export function median(values) {
  const v = values.slice().sort((x, y) => x - y), n = v.length;
  if (!n) return null;
  return n % 2 ? v[(n - 1) / 2] : (v[n / 2 - 1] + v[n / 2]) / 2;
}

const valid = d => d && typeof d.lat === 'number' && typeof d.lon === 'number' && Number.isFinite(d.lat) && Number.isFinite(d.lon)
  && Math.abs(d.lat) <= 90 && Math.abs(d.lon) <= 180;
// no GPS fix: the 0,0 a receiver sends before its first fix (the contract has no satellites field)
const noFix = d => d.lat === 0 && d.lon === 0;
const usableLatLon = p => Array.isArray(p) && p.length === 2 && valid({ lat: p[0], lon: p[1] }) && !(p[0] === 0 && p[1] === 0);

// items: [{id, lat, lon, stale?}] (nodes and tags); opts.fallback: [[lat, lon] | null, ...]
// in order of preference (Gateway, HA home). Returns
//   {source: 'devices' | 'fallback' | 'none', center, bounds [[s, w], [n, e]] | null, ringM,
//    single, ids (framed), outliers [{id, lat, lon, distM}], skipped [{id, why: 'nofix' | 'stale'}]}
export function fitPoints(items, opts = {}) {
  const o = { ...FIT, ...opts };
  const skipped = [], fresh = [], stale = [];
  for (const d of items || []) {
    if (!valid(d)) continue;
    if (noFix(d)) { skipped.push({ id: d.id, why: 'nofix' }); continue; }
    (d.stale ? stale : fresh).push(d);
  }
  // stale positions are left out while anything fresh exists (the network as it is now)
  let pts = fresh;
  if (fresh.length) for (const d of stale) skipped.push({ id: d.id, why: 'stale' });
  else pts = stale;
  if (!pts.length) {
    const fb = (o.fallback || []).find(usableLatLon);
    return { source: fb ? 'fallback' : 'none', center: fb ? [fb[0], fb[1]] : null, bounds: null, ringM: 0, single: false, ids: [], outliers: [], skipped };
  }
  const mid = [median(pts.map(d => d.lat)), median(pts.map(d => d.lon))];
  const outliers = [], kept = [];
  for (const d of pts) {
    const dm = distM(mid, [d.lat, d.lon]);
    if (dm > o.maxDistM) outliers.push({ id: d.id, lat: d.lat, lon: d.lon, distM: Math.round(dm) });
    else kept.push(d);
  }
  // With two groups far apart the median lies between them and every point is "far": keep the
  // group of the point nearest the median (everything within maxDistM of that point).
  if (!kept.length) {
    const near = pts.slice().sort((a, b) => distM(mid, [a.lat, a.lon]) - distM(mid, [b.lat, b.lon]))[0];
    outliers.length = 0;
    for (const d of pts) {
      const dm = distM([near.lat, near.lon], [d.lat, d.lon]);
      if (dm > o.maxDistM) outliers.push({ id: d.id, lat: d.lat, lon: d.lon, distM: Math.round(dm) });
      else kept.push(d);
    }
    mid[0] = median(kept.map(d => d.lat)); mid[1] = median(kept.map(d => d.lon));
  }
  let s = Infinity, w = Infinity, n = -Infinity, e = -Infinity, far = 0;
  for (const d of kept) {
    s = Math.min(s, d.lat); n = Math.max(n, d.lat); w = Math.min(w, d.lon); e = Math.max(e, d.lon);
    far = Math.max(far, distM(mid, [d.lat, d.lon]));
  }
  const ringM = Math.max(o.minRingM, Math.round(far + Math.max(o.marginM, far * o.marginFrac)));
  const single = kept.length === 1 || far < 1;
  return { source: 'devices', center: single ? [kept[0].lat, kept[0].lon] : mid, bounds: [[s, w], [n, e]], ringM, single,
    ids: kept.map(d => d.id), outliers, skipped };
}

// index: [{file, name, center: [lat, lon], radius_m}] (areas/index.json). The area whose circle
// contains the centre; the smallest when several do (the most detailed). null when none.
export function pickArea(index, center) {
  if (!center || !Array.isArray(index)) return null;
  let best = null;
  for (const a of index) {
    if (!a || !usableLatLon(a.center) || !(a.radius_m > 0)) continue;
    if (distM(center, a.center) <= a.radius_m && (!best || a.radius_m < best.radius_m)) best = a;
  }
  return best;
}
