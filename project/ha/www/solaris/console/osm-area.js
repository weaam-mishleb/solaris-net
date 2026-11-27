// Live area fetch from OpenStreetMap (Overpass) in the browser: the same queries, land-use classes,
// simplification and output as simulator/fetch_osm_area.py, so a live area and an area file are the
// same object (specs/005 FR-076, data-model §11). Pure functions plus one fetch; no imports.
// ha/tests/test_console_osm_area.py runs convert() under Node against the Python version.

export const OVERPASS = ['https://overpass-api.de/api/interpreter', 'https://overpass.kumi.systems/api/interpreter'];
export const FIELD_CLASS = { farmland: 'crop', orchard: 'orchard', vineyard: 'vineyard', meadow: 'pasture', grass: 'pasture',
  greenhouse_horticulture: 'greenhouse', plant_nursery: 'greenhouse', farmyard: 'yard' };
export const ROAD_CLASS = { motorway: 'major', trunk: 'major', primary: 'major', secondary: 'major', tertiary: 'major', unclassified: 'minor' };
export const ATTRIBUTION = 'Fields, roads, villages © OpenStreetMap contributors (ODbL)';
const M_PER_DEG = 111320;

// Python's round(): half to even, so both tools write the same integers
export function pyRound(v) {
  const f = Math.floor(v), d = v - f;
  if (d > 0.5) return f + 1;
  if (d < 0.5) return f;
  return f % 2 === 0 ? f : f + 1;
}

export function projection(lat0, lon0) {
  const cosl = Math.cos(lat0 * Math.PI / 180);
  return { toXY: (lat, lon) => [(lon - lon0) * M_PER_DEG * cosl, (lat0 - lat) * M_PER_DEG] };
}

export function polyArea(p) {
  let s = 0;
  for (let i = 0; i < p.length; i++) { const [x1, y1] = p[i], [x2, y2] = p[(i + 1) % p.length]; s += x1 * y2 - x2 * y1; }
  return s / 2;
}

// Douglas-Peucker, as in the simulator (keeps the first and last point)
export function simplify(pts, tol) {
  if (pts.length < 3) return pts.slice();
  const [x1, y1] = pts[0], [x2, y2] = pts[pts.length - 1];
  const dx = x2 - x1, dy = y2 - y1, len = Math.hypot(dx, dy) || 1e-9;
  let best = -1, idx = 0;
  for (let i = 1; i < pts.length - 1; i++) {
    const [x, y] = pts[i], d = Math.abs(dy * x - dx * y + x2 * y1 - y2 * x1) / len;
    if (d > best) { best = d; idx = i; }
  }
  if (best <= tol) return [pts[0], pts[pts.length - 1]];
  return [...simplify(pts.slice(0, idx + 1), tol).slice(0, -1), ...simplify(pts.slice(idx), tol)];
}

export function ringOf(geom, proj, tol) {
  let pts = geom.map(p => proj.toXY(p.lat, p.lon));
  if (pts.length > 2 && pts[0][0] === pts[pts.length - 1][0] && pts[0][1] === pts[pts.length - 1][1]) pts.pop();
  if (pts.length > 3) {
    const [x0, y0] = pts[0];
    let k = 0, kd = -1;
    for (let i = 0; i < pts.length; i++) { const d = (pts[i][0] - x0) ** 2 + (pts[i][1] - y0) ** 2; if (d > kd) { kd = d; k = i; } }
    pts = [...simplify(pts.slice(0, k + 1), tol).slice(0, -1), ...simplify([...pts.slice(k), pts[0]], tol).slice(0, -1)];
  }
  return pts.map(([x, y]) => [pyRound(x), pyRound(y)]);
}

export function queries(lat, lon, radiusM) {
  const a = `(around:${radiusM},${lat},${lon})`, lu = Object.keys(FIELD_CLASS).join('|');
  const q1 = `[out:json][timeout:170];(way["landuse"~"^(${lu})$"]${a};relation["landuse"~"^(${lu})$"]${a};`
    + `way["natural"="water"]${a};way["landuse"="reservoir"]${a};`
    + `node["place"~"^(city|town|village|hamlet|isolated_dwelling)$"]${a};);out geom;`;
  const q2 = `[out:json][timeout:170];way["highway"~"^(${Object.keys(ROAD_CLASS).join('|')})$"]${a};out geom;`;
  return [q1, q2];
}

export function convert(elements, lat, lon, radiusM, name) {
  const proj = projection(lat, lon);
  const out = { name, center: [lat, lon], radius_m: radiusM, fields: [], roads: [], water: [], places: [], attribution: ATTRIBUTION };
  for (const el of elements) {
    const t = el.tags || {};
    if (el.type === 'node') {
      const n = t['name:en'] || t.name;
      if (n) { const [x, y] = proj.toXY(el.lat, el.lon); out.places.push({ n, k: t.place ?? null, x: pyRound(x), y: pyRound(y) }); }
      continue;
    }
    let geoms = [];
    if (el.type === 'way' && el.geometry) geoms = [el.geometry];
    else if (el.type === 'relation') geoms = (el.members || []).filter(m => m.role === 'outer' && m.geometry).map(m => m.geometry);
    if (t.landuse in FIELD_CLASS) {
      for (const g of geoms) {
        const p = ringOf(g, proj, 6);
        if (p.length >= 3 && Math.abs(polyArea(p)) >= 10000) {
          const f = { c: FIELD_CLASS[t.landuse], p };
          const n = t.crop || t['name:en'] || t.name;
          if (n) f.n = n;
          out.fields.push(f);
        }
      }
    } else if (t.natural === 'water' || t.landuse === 'reservoir') {
      for (const g of geoms) { const p = ringOf(g, proj, 6); if (p.length >= 3 && Math.abs(polyArea(p)) >= 2000) out.water.push(p); }
    } else if (t.highway in ROAD_CLASS) {
      for (const g of geoms) {
        const p = simplify(g.map(q => proj.toXY(q.lat, q.lon)), 10);
        if (p.length >= 2) out.roads.push({ c: ROAD_CLASS[t.highway], p: p.map(([x, y]) => [pyRound(x), pyRound(y)]) });
      }
    }
  }
  return out;
}

// One Overpass query: each mirror in turn, with exponential backoff while a server says it is busy
// (429/502/503/504: "at capacity, retry with exponential backoff"); the page's origin goes as Referer.
const BUSY = new Set([429, 502, 503, 504]);
const sleep = (ms, signal) => new Promise((resolve, reject) => {
  const t = setTimeout(resolve, ms);
  if (signal) signal.addEventListener('abort', () => { clearTimeout(t); reject(new Error('aborted')); }, { once: true });
});
async function overpass(q, fetchFn, signal, delays, timeoutMs) {
  let last = null;
  for (const wait of [0, ...delays]) {
    if (wait) await sleep(wait, signal);
    for (const url of OVERPASS) {
      let r;
      const ctl = new AbortController(), timer = setTimeout(() => ctl.abort(), timeoutMs);   // a mirror can hang
      const stop = () => ctl.abort();
      if (signal) signal.addEventListener('abort', stop, { once: true });
      try {
        r = await fetchFn(url, { method: 'POST', body: new URLSearchParams({ data: q }), referrerPolicy: 'strict-origin-when-cross-origin', signal: ctl.signal });
        if (r.ok) return await r.json();
      } catch (e) {   // network error or timeout: try the next mirror
        if (signal && signal.aborted) throw e;
        last = e; continue;
      } finally { clearTimeout(timer); if (signal) signal.removeEventListener('abort', stop); }
      last = new Error(`Overpass ${r.status}`);
      if (!BUSY.has(r.status)) throw last;   // a real error (bad query): no point retrying
    }
  }
  throw last || new Error('Overpass unreachable');
}

// fields, water, places and roads in ONE request (the two queries of fetch_osm_area.py merged), to
// take one Overpass slot instead of two
export function combinedQuery(lat, lon, radiusM) {
  const [q1, q2] = queries(lat, lon, radiusM);
  const roads = q2.slice(q2.indexOf('way['), q2.lastIndexOf('out geom;'));
  return q1.replace(');out geom;', `${roads});out geom;`);
}

export async function fetchArea(lat, lon, radiusM, name, { fetchFn = fetch, signal, delays = [4000, 8000, 16000], timeoutMs = 60000 } = {}) {
  const a = await overpass(combinedQuery(lat, lon, radiusM), fetchFn, signal, delays, timeoutMs);
  return convert(a.elements || [], lat, lon, radiusM, name);
}
