// Shared helpers for the Field Console view and its data sources (specs/005 US9, data-model §11).
// No dependencies, no build step.

export const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
export const num = v => { const n = Number(v); return v === null || v === undefined || v === '' || Number.isNaN(n) ? null : n; };
// Unicode isolate: keeps numbers and units in order inside Hebrew (RTL) text, also in textContent
export const iso = s => `⁨${s}⁩`;
export const durRaw = s => (s < 60 ? `${Math.round(s)} s` : s < 3600 ? `${Math.floor(s / 60)}m ${String(Math.floor(s % 60)).padStart(2, '0')}s` : `${Math.floor(s / 3600)}h ${String(Math.floor(s / 60) % 60).padStart(2, '0')}m`);
export const dur = s => iso(durRaw(s));
export const pad2 = n => String(n).padStart(2, '0');
export const hms = d => `${pad2(d.getHours())}:${pad2(d.getMinutes())}:${pad2(d.getSeconds())}`;
export const toDate = v => { const d = v ? new Date(v) : null; return d && !Number.isNaN(d.getTime()) ? d : null; };
// a text in the page language from {en, he} (scenario files) or a plain string
export const pick = (v, lang) => (v && typeof v === 'object' ? v[lang] ?? v.en ?? '' : v ?? '');
export const fill = (s, vals) => { let out = String(s ?? ''); if (vals) for (const [k, v] of Object.entries(vals)) out = out.split(`{${k}}`).join(String(v)); return out; };

// Local flat projection around a centre: x east, y south, metres (the simulator's and area.json's).
export function projection(center) {
  const [lat0, lon0] = center, cosl = Math.cos(lat0 * Math.PI / 180);
  return {
    ll: (x, y) => [lat0 - y / 111320, lon0 + x / (111320 * cosl)],
    xy: (lat, lon) => [(lon - lon0) * 111320 * cosl, (lat0 - lat) * 111320],
  };
}

// a position from configuration: "lat,lon", [lat, lon] or {lat, lon}; null when absent or invalid
export function parseLatLon(v) {
  if (v === null || v === undefined || v === '') return null;
  const p = Array.isArray(v) ? v : typeof v === 'object' ? [v.lat, v.lon] : String(v).split(',');
  const lat = Number(p[0]), lon = Number(p[1]);
  return p.length === 2 && Number.isFinite(lat) && Number.isFinite(lon) && Math.abs(lat) <= 90 && Math.abs(lon) <= 180 ? [lat, lon] : null;
}

export const getJson = (base, path) => fetch(new URL(path, base).href, { cache: 'no-cache' }).then(r => (r.ok ? r.json() : null)).catch(() => null);
