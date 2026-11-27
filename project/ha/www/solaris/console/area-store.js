// Areas fetched live from Overpass, kept in the browser (IndexedDB) so they are there offline later
// (specs/005 FR-076, data-model §11): database `solaris-console`, store `areas`, key = the area's
// file name (`live-<lat>-<lon>-<radius>.json`). Best effort: without IndexedDB (private mode, a
// test runner) every call resolves empty and nothing is kept.

const DB = 'solaris-console', STORE = 'areas';
let dbP = null;

function open() {
  if (typeof indexedDB === 'undefined') return Promise.resolve(null);
  if (!dbP) {
    dbP = new Promise(resolve => {
      const req = indexedDB.open(DB, 1);
      req.onupgradeneeded = () => { if (!req.result.objectStoreNames.contains(STORE)) req.result.createObjectStore(STORE); };
      req.onsuccess = () => resolve(req.result);
      req.onerror = () => resolve(null);
      req.onblocked = () => resolve(null);
    });
  }
  return dbP;
}

function run(mode, fn) {
  return open().then(db => new Promise(resolve => {
    if (!db) return resolve(null);
    try {
      const tx = db.transaction(STORE, mode), req = fn(tx.objectStore(STORE));
      tx.oncomplete = () => resolve(req ? req.result : null);
      tx.onerror = tx.onabort = () => resolve(null);
    } catch (e) { resolve(null); }
  }));
}

// file name of a live area: rounded centre and radius, so the same place maps to the same key
export const liveKey = (lat, lon, radiusM) => `live-${lat.toFixed(4)}-${lon.toFixed(4)}-${Math.round(radiusM)}.json`;

export const putArea = (key, area) => run('readwrite', s => s.put({ ...area, saved_at: new Date().toISOString() }, key));
export const getArea = key => run('readonly', s => s.get(key));
export async function listAreas() {
  const keys = (await run('readonly', s => s.getAllKeys())) || [];
  const out = [];
  for (const k of keys) { const a = await getArea(k); if (a && a.center) out.push({ key: String(k), area: a }); }
  return out;
}
