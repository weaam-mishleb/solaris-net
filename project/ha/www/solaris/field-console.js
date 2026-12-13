// Solaris Field Console: the view (layout, styles, map, panels) with the look of the Mesh Field
// Console simulator (docs/design/mesh-field-console.html). specs/005 User Story 9, FR-050 to FR-062,
// research R16, data-model §11.
//
// One web component, no build step, no npm, no HACS. The data comes from a data source chosen by
// configuration, never from this file:
//   source: ha   HaSource (console/ha-source.js): live, from the `hass` object HA gives every panel
//   source: sim  SimSource (console/sim-source.js): the design simulator's engine, on a scenario
// Configuration: the panel_custom `config` (ha/packages/solaris.yaml), or URL parameters on the
// standalone page console.html. Keys: source, areas (index of area files), area (pin one area file),
// center (sim: gateway | home | lat,lon), gateway (lat,lon), scenario (sim), online_fallback,
// hq_label, lang, theme. Site- and demo-specific data lives in data files: site maps
// (areas/*.json), device kinds and sensors (console/catalog.json), scenarios
// (console/scenarios/*.json), labels (i18n.json). Leaflet and the fonts are vendored, so the page
// works without internet. Nothing here is configured per node or per tag (constitution VII).
//
// The map follows the devices (FR-066, FR-067): it frames every current position (console/fit.js),
// and the base map is the area file whose circle contains the devices' centre.

// HA serves /local/ with a 31-day browser cache: the ?v= of this module's URL (panel_custom
// module_url) is passed on to every module and data file it loads.
const VER = new URL(import.meta.url).search;
const { esc, iso, hms, getJson, parseLatLon } = await import(`./console/util.js${VER}`);
const { fitPoints, pickArea, distM, FIT } = await import(`./console/fit.js${VER}`);
const { fetchArea } = await import(`./console/osm-area.js${VER}`);
const store = await import(`./console/area-store.js${VER}`);

const BASE = new URL('.', import.meta.url).href;
const LEAFLET = 'vendor/leaflet-1.9.4/';
const DEFAULTS = { source: null, profile: null, areas: 'areas/index.json', area: null, center: null, gateway: null,
  scenario: 'console/scenarios/design.json', online_fallback: true };
const AREA_RECHECK_M = 500;    // look for another area file when the devices' centre moved this far
const WORLD = [[20, 0], 2];    // nothing known at all: the whole map
// Optional online layers (FR-058, FR-075): used when the operator picks them, or as the fallback
// when no area covers the devices, and only while the tiles load. "Map" = OpenStreetMap's standard
// tiles, or Esri World Street Map when OSM refuses (two-tile check); "Satellite" = Esri World
// Imagery. Tiles only for the current view, loaded when panning stops: no prefetch, no bulk
// download (OSM tile policy). Every tile request sends the page's origin as Referer, and every
// layer carries its attribution. Not CARTO (an API key since 2026).
const TILE_OPTS = { referrerPolicy: 'strict-origin-when-cross-origin', updateWhenIdle: true, updateWhenZooming: false, keepBuffer: 1 };
const ESRI = 'https://server.arcgisonline.com/ArcGIS/rest/services/';
const SOURCES = {
  osm: { name: 'OpenStreetMap', url: 'https://tile.openstreetmap.org/{z}/{x}/{y}.png',
    opts: { maxZoom: 19, attribution: '© <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors' } },
  esri_street: { name: 'Esri World Street Map', url: `${ESRI}World_Street_Map/MapServer/tile/{z}/{y}/{x}`,
    opts: { maxZoom: 19, attribution: 'Tiles © Esri — Sources: Esri, HERE, Garmin, USGS, Intermap, INCREMENT P, NRCan, Esri Japan, METI, Esri China (Hong Kong), Esri Korea, Esri (Thailand), NGCC, © OpenStreetMap contributors, and the GIS User Community' } },
  esri_imagery: { name: 'Esri World Imagery', url: `${ESRI}World_Imagery/MapServer/tile/{z}/{y}/{x}`,
    opts: { maxZoom: 18, attribution: 'Imagery © Esri, Maxar, Earthstar Geographics, and the GIS User Community' } },
};
const BASES = { map: ['osm', 'esri_street'], sat: ['esri_imagery'] };   // in order of preference
const LIVE_MIN_M = 2000, LIVE_MAX_M = 15000;  // live area radius: devices' extent + 2 km (2–15 km, Overpass fair use)
const LIVE_COOLDOWN_MS = 60_000;              // ≥ 60 s between background Overpass fetches, one at a time
const NET_CHECK_MS = 60_000;                  // re-check online/offline every minute
const TAG_NEAR_M = 5;          // a tag this close to its hearing node is drawn beside it (SCRUM-61)
const TAG_DX = 34, TAG_DY = 15, TAG_COL = 10;   // ... in columns of 10, px from the node
const RING_RADII_M = [50, 100, 150, 200, 300, 500, 750, 1000];  // FT-01 §5 distance rings around Gateway
const reduceMotion = () => matchMedia('(prefers-reduced-motion: reduce)').matches;

// ---------- fonts: @font-face must live in the document, not in a shadow root ----------
function installFonts() {
  if (document.getElementById('solaris-console-fonts')) return;
  const f = (family, file, weight, range) => `@font-face{font-family:'${family}';font-style:normal;font-display:swap;font-weight:${weight};src:url(${BASE}vendor/fonts/${file}) format('woff2')${range ? `;unicode-range:${range}` : ''}}`;
  const he = 'U+0307-0308,U+0590-05FF,U+200C-2010,U+20AA,U+25CC,U+FB1D-FB4F';
  const css = [
    f('IBM Plex Sans', 'ibm-plex-sans-latin-400-normal.woff2', 400), f('IBM Plex Sans', 'ibm-plex-sans-latin-500-normal.woff2', 500), f('IBM Plex Sans', 'ibm-plex-sans-latin-600-normal.woff2', 600),
    f('IBM Plex Sans Condensed', 'ibm-plex-sans-condensed-latin-500-normal.woff2', 500), f('IBM Plex Sans Condensed', 'ibm-plex-sans-condensed-latin-600-normal.woff2', 600),
    f('IBM Plex Mono', 'ibm-plex-mono-latin-400-normal.woff2', 400), f('IBM Plex Mono', 'ibm-plex-mono-latin-500-normal.woff2', 500),
    f('IBM Plex Sans Hebrew', 'ibm-plex-sans-hebrew-hebrew-400-normal.woff2', 400, he), f('IBM Plex Sans Hebrew', 'ibm-plex-sans-hebrew-hebrew-500-normal.woff2', 500, he), f('IBM Plex Sans Hebrew', 'ibm-plex-sans-hebrew-hebrew-600-normal.woff2', 600, he),
  ].join('\n');
  const s = document.createElement('style');
  s.id = 'solaris-console-fonts';
  s.textContent = css;
  document.head.appendChild(s);
}

let leafletPromise = null;
function loadLeaflet() {
  if (window.L && window.L.version) return Promise.resolve(window.L);
  if (!leafletPromise) {
    leafletPromise = new Promise((resolve, reject) => {
      const s = document.createElement('script');
      s.src = BASE + LEAFLET + 'leaflet.js';
      s.onload = () => resolve(window.L);
      s.onerror = () => reject(new Error('leaflet.js could not be loaded'));
      document.head.appendChild(s);
    });
  }
  return leafletPromise;
}

// ---------- styles: the simulator's variables, palettes and layout, scoped to the panel ----------
const LIGHT = `--bg: #EDF0EB; --panel: #FFFFFF; --panel-2: #F4F6F2; --ink: #17211D; --muted: #5C6962; --line: #D3DAD2;
  --map-bg: #E9EDE4; --field: #CFE0BE; --field-2: #E8DCB8; --field-3: #D7E6DE; --yard: #DDD6CC; --water: #BFD7E6; --grid: #A9BAA2;
  --road: #C9C0AE; --road-major: #B3A68C; --c915: #0D7686; --c433: #6646C2; --lte: #A0640E;
  --ok: #2A8656; --warn: #B0740A; --crit: #BE3F28; --on-strong: #FFFFFF; --sat-line: rgba(255, 255, 255, .85); color-scheme: light;`;
const DARK = `--bg: #0D1311; --panel: #141C19; --panel-2: #19231F; --ink: #DAE4DE; --muted: #8D9B94; --line: #28342F;
  --map-bg: #111916; --field: #1E3326; --field-2: #33301F; --field-3: #1A2E2B; --yard: #2A2722; --water: #1B3140; --grid: #3A4C42;
  --road: #3A3830; --road-major: #55503F; --c915: #3CB3C4; --c433: #A28AF2; --lte: #E3A24C;
  --ok: #4BC289; --warn: #E7B044; --crit: #EE7356; --on-strong: #0D1311; --sat-line: rgba(255, 255, 255, .85); color-scheme: dark;`;
const CSS = `
:host { ${LIGHT}
  --font-ui: "IBM Plex Sans", "IBM Plex Sans Hebrew", system-ui, -apple-system, "Segoe UI", sans-serif;
  --font-head: "IBM Plex Sans Condensed", "IBM Plex Sans", "IBM Plex Sans Hebrew", system-ui, sans-serif;
  --font-data: "IBM Plex Mono", ui-monospace, "SF Mono", Menlo, Consolas, monospace;
  display: block; height: 100%; overflow: auto; background: var(--bg); color: var(--ink);
  font-family: var(--font-ui); font-size: 14px; line-height: 1.4; -webkit-font-smoothing: antialiased; }
:host([data-theme="dark"]) { ${DARK} }
* { box-sizing: border-box; }
.wrap { padding-block: 14px 32px; padding-inline: max(16px, env(safe-area-inset-left, 0px)) max(16px, env(safe-area-inset-right, 0px)); }
.app { max-width: 1680px; margin: 0 auto; display: grid; gap: 12px; }
.bar { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 12px 24px; }
.brand { display: flex; align-items: center; gap: 8px; }
.brand h1 { font-family: var(--font-head); font-weight: 600; font-size: 24px; margin: 0; letter-spacing: .01em; text-wrap: balance; }
.brand h1 .chip { vertical-align: middle; margin-inline-start: 8px; font-size: 11.5px; }
.brand p { margin: 2px 0 0; color: var(--muted); font-size: 12.5px; }
.controls { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; }
.clock { font-family: var(--font-data); font-size: 15px; font-variant-numeric: tabular-nums; padding: 6px 10px; border: 1px solid var(--line); border-radius: 6px; background: var(--panel); min-width: 128px; text-align: center; }
button { font: inherit; font-size: 13px; color: var(--ink); background: var(--panel); border: 1px solid var(--line); border-radius: 6px; padding: 6px 10px; cursor: pointer; }
button:hover { border-color: var(--muted); }
button:focus-visible, tr:focus-visible { outline: 2px solid var(--c915); outline-offset: 1px; }
button[aria-pressed="true"] { background: var(--ink); color: var(--panel); border-color: var(--ink); }
button[disabled] { opacity: .45; cursor: default; }
button.primary { background: var(--c915); border-color: var(--c915); color: var(--on-strong); }
.seg { display: inline-flex; border: 1px solid var(--line); border-radius: 6px; overflow: hidden; }
.seg button { border: 0; border-radius: 0; border-inline-end: 1px solid var(--line); font-size: 12px; }
.seg button:last-child { border-inline-end: 0; }
.seg.mono button { font-family: var(--font-data); }
.row2 { display: flex; flex-wrap: wrap; gap: 8px 20px; align-items: center; justify-content: flex-end; }
.faults { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; }
.lbl { font-size: 11px; text-transform: uppercase; letter-spacing: .08em; color: var(--muted); }
button.fault[aria-pressed="true"] { background: var(--crit); border-color: var(--crit); color: var(--on-strong); }
.kpis { display: grid; grid-template-columns: repeat(auto-fit, minmax(165px, 1fr)); gap: 8px; }
.kpi { background: var(--panel); border: 1px solid var(--line); border-radius: 8px; padding: 10px 12px; display: grid; gap: 2px; min-width: 0; }
.kpi .k { font-size: 11px; text-transform: uppercase; letter-spacing: .08em; color: var(--muted); }
.kpi .v { font-family: var(--font-data); font-size: 22px; font-weight: 500; font-variant-numeric: tabular-nums; }
.kpi .s { font-size: 12px; color: var(--muted); }
.kpi[data-state="warn"] .v { color: var(--warn); } .kpi[data-state="crit"] .v { color: var(--crit); } .kpi[data-state="ok"] .v { color: var(--ok); }
.main { display: grid; grid-template-columns: minmax(0, 1.8fr) minmax(320px, 1fr); gap: 12px; align-items: start; }
@media (max-width: 1040px) { .main { grid-template-columns: minmax(0, 1fr); } }
.side { display: grid; gap: 12px; min-width: 0; }
.panel { background: var(--panel); border: 1px solid var(--line); border-radius: 8px; min-width: 0; }
.panel > header { display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: 8px; padding: 8px 12px; border-bottom: 1px solid var(--line); }
.panel h2 { font-family: var(--font-head); font-size: 13.5px; font-weight: 600; margin: 0; letter-spacing: .06em; text-transform: uppercase; }
.panel .hint { font-size: 12px; color: var(--muted); }
#map { height: clamp(420px, 66vh, 760px); width: 100%; background: var(--map-bg); font-family: var(--font-ui); }
.map-note { font-size: 12px; padding: 6px 12px; border-bottom: 1px solid var(--line); color: var(--warn); }
.fld { stroke: var(--grid); stroke-width: 1; fill-opacity: .9; }
.fld-crop { fill: var(--field); } .fld-orchard, .fld-vineyard { fill: var(--field-2); }
.fld-pasture { fill: var(--field-3); } .fld-greenhouse, .fld-yard { fill: var(--yard); }
.wtr { fill: var(--water); stroke: none; fill-opacity: 1; }
.rd { fill: none; stroke: var(--road); stroke-width: 1.2; } .rd-major { stroke: var(--road-major); stroke-width: 2.2; } .rd-track { stroke-dasharray: 3 3; }
.area-ring { fill: none; stroke: var(--ink); stroke-opacity: .5; stroke-width: 1.5; stroke-dasharray: 8 6; }
.dist-ring { fill: none; stroke: var(--c915); stroke-opacity: .45; stroke-width: 1; stroke-dasharray: 4 4; }
.dist-lbl { background: none; border: 0; font: 500 10.5px/1 var(--font-data); color: var(--c915); white-space: nowrap; text-shadow: 0 0 3px var(--panel), 0 0 3px var(--panel); pointer-events: none; }
.prep-bar { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; padding: 8px 12px; border-bottom: 1px solid var(--line); background: var(--panel-2); font-size: 12px; }
.prep-bar[hidden] { display: none; }   /* display:flex above would otherwise beat the hidden attribute */
.prep-bar label { display: inline-flex; align-items: center; gap: 4px; color: var(--muted); }
.prep-bar input { width: 92px; padding: 4px 6px; border: 1px solid var(--line); border-radius: 4px; background: var(--panel); color: var(--ink); font-family: var(--font-data); font-size: 12px; }
.prep-bar input.rad { width: 58px; }
.sensor .st { font-size: 10.5px; color: var(--muted); }
.sensor.failed { border-color: var(--crit); } .sensor.failed .st { color: var(--crit); }
.sensor.stale { border-color: var(--warn); opacity: .82; } .sensor.stale .st { color: var(--warn); }
.sensor.never { border-style: dashed; opacity: .55; }
.tiles .fld { fill-opacity: .25; } .tiles .wtr, .tiles .rd { opacity: 0; }
.sat .fld { fill-opacity: 0; stroke: var(--sat-line); stroke-width: 1.3; } .sat .area-ring { stroke: var(--sat-line); stroke-opacity: .9; }
.cov915 { fill: var(--c915); fill-opacity: .05; stroke: var(--c915); stroke-opacity: .5; stroke-width: 1; stroke-dasharray: 5 4; }
.sat .cov915 { fill-opacity: .08; stroke-opacity: .9; }
.bb { fill: none; stroke: var(--c433); stroke-width: 2.5; stroke-opacity: .75; stroke-dasharray: 9 6; }
.bb.off { stroke: var(--muted); stroke-opacity: .45; }
.lteline { fill: none; stroke: var(--lte); stroke-width: 2.5; stroke-dasharray: 6 6; }
.usbline { fill: none; stroke: var(--ink); stroke-width: 2; stroke-opacity: .6; }
.pathhl { fill: none; stroke: var(--ink); stroke-width: 3.5; stroke-opacity: .7; stroke-linejoin: round; stroke-linecap: round; }
.sat .pathhl { stroke: #FFFFFF; }
.pkt915 { fill: var(--c915); stroke: var(--panel); stroke-width: 1; fill-opacity: 1; }
.pkt433 { fill: var(--c433); stroke: var(--panel); stroke-width: 1; fill-opacity: 1; }
.pktlte { fill: var(--lte); stroke: var(--panel); stroke-width: 1; fill-opacity: 1; }
.pktusb { fill: var(--ink); stroke: var(--panel); stroke-width: 1; fill-opacity: 1; }
.pkttag { fill: var(--muted); stroke: var(--panel); stroke-width: 1; fill-opacity: 1; }
.tagcirc { fill: var(--muted); fill-opacity: .08; stroke: var(--muted); stroke-opacity: .55; stroke-width: 1; stroke-dasharray: 3 3; }
.tagcirc.sel { fill: var(--c915); fill-opacity: .14; stroke: var(--c915); stroke-opacity: .9; stroke-dasharray: none; }
.dev-icon { background: none; border: 0; }
.dev-icon svg { position: absolute; left: -18px; top: -18px; overflow: visible; }
.dev-icon .body { fill: var(--panel); stroke: var(--ink); stroke-width: 2; }
.dev-icon.rep .body { fill: var(--ink); stroke: var(--panel); stroke-width: 1.5; }
.dev-icon.mule .body { fill: var(--c915); stroke: var(--panel); }
.dev-icon .ring { fill: none; stroke-width: 2.5; }
.dev-icon .ring.ok { stroke: var(--ok); } .dev-icon .ring.warn { stroke: var(--warn); } .dev-icon .ring.crit { stroke: var(--crit); stroke-dasharray: 4 3; } .dev-icon .ring.off { stroke: var(--muted); stroke-dasharray: 2 3; }
.dev-icon .halo { fill: var(--c915); fill-opacity: .2; stroke: var(--c915); stroke-width: 2; }
.dev-icon .dl { position: absolute; left: 14px; top: -6px; font: 500 11px/1 var(--font-ui); color: var(--ink); white-space: nowrap; text-shadow: 0 0 3px var(--panel), 0 0 3px var(--panel), 0 0 3px var(--panel); pointer-events: none; }
.dev-icon .dl.below { left: 0; top: 14px; transform: translateX(-50%); }
.dev-icon .db { position: absolute; left: 2px; top: -26px; min-width: 18px; padding: 1px 4px; border-radius: 9px; background: var(--warn); color: var(--on-strong); font: 600 10px/1.3 var(--font-data); text-align: center; }
/* SCRUM-61: a tag is a small hexagon (nodes are circles/triangles, the Gateway a square), with its name */
.tag-mk { background: none; border: 0; }
.tag-mk svg { position: absolute; left: -11px; top: -11px; overflow: visible; }
.tag-mk .tbody { fill: var(--c915); stroke: var(--panel); stroke-width: 1.5; }
.tag-mk .tdot { fill: var(--panel); }
.tag-mk .halo { fill: var(--c915); fill-opacity: .2; stroke: var(--c915); stroke-width: 1.5; }
.tag-mk .tl { position: absolute; left: 9px; top: -6px; font: 500 10.5px/1 var(--font-ui); color: var(--c915); white-space: nowrap; text-shadow: 0 0 3px var(--panel), 0 0 3px var(--panel), 0 0 3px var(--panel); pointer-events: none; }
.tag-mk.stale svg, .tag-mk.stale .tl { opacity: .45; } .tag-mk.stale .tbody { fill: var(--muted); } .tag-mk.stale .tl { color: var(--muted); }
.tag-mk.ign .tbody { fill: var(--panel); stroke: var(--muted); stroke-dasharray: 2 2; } .tag-mk.ign .tdot { fill: var(--muted); } .tag-mk.ign .tl { color: var(--muted); font-style: italic; }
.tagline { fill: none; stroke: var(--c915); stroke-width: 1.2; stroke-opacity: .85; stroke-dasharray: 3 4; }
.tagline.stale, .tagline.ign { stroke: var(--muted); stroke-opacity: .5; }
.tag-mk .tlink { stroke: var(--c915); stroke-width: 1.2; stroke-opacity: .85; stroke-dasharray: 3 3; }
.tag-mk.stale .tlink, .tag-mk.ign .tlink { stroke: var(--muted); }
.sat .tag-mk .tlink { stroke: #FFFFFF; }
.dev-icon.stale svg, .dev-icon.stale .dl { opacity: .45; } .tagcirc.stale { opacity: .4; }
.dev-icon.ign .body { stroke-dasharray: 2 2; } .dev-icon.ign .dl { font-style: italic; color: var(--muted); }
.place-icon { background: none; border: 0; font: 500 11.5px/1 var(--font-head); color: var(--muted); white-space: nowrap; text-transform: uppercase; letter-spacing: .06em; text-shadow: 0 0 3px var(--panel), 0 0 3px var(--panel); }
.sat .place-icon, .sat .dev-icon .dl, .sat .tag-mk .tl { color: #FFFFFF; text-shadow: 0 0 3px #000, 0 0 3px #000; }
.sat .tagline { stroke: #FFFFFF; }
.hqbox { background: var(--panel); border: 2px solid var(--ink); border-radius: 8px; padding: 6px 10px; font-family: var(--font-ui); color: var(--ink); box-shadow: 0 1px 4px rgba(0, 0, 0, .25); }
.hqbox.lte { border-color: var(--lte); }
.hqbox b { font-family: var(--font-head); font-size: 13px; display: block; }
.hqbox span { font-family: var(--font-data); font-size: 11px; color: var(--muted); }
.hqbox.flash { background: var(--ink); color: var(--panel); } .hqbox.flash span { color: var(--panel); }
.hqbox.lte.flash { background: var(--lte); color: var(--on-strong); } .hqbox.lte.flash span { color: var(--on-strong); }
.leaflet-container .leaflet-control-attribution { background: var(--panel); color: var(--muted); }
.leaflet-container .leaflet-control-attribution a { color: var(--c915); }
.leaflet-control-scale-line { background: var(--panel); color: var(--ink); border-color: var(--muted); text-shadow: none; }
.leaflet-bar a { background: var(--panel); color: var(--ink); border-color: var(--line); }
.leaflet-bar a:hover, .leaflet-bar a:focus { background: var(--panel-2); }
.legend { display: flex; flex-wrap: wrap; gap: 6px 16px; padding: 8px 12px; border-top: 1px solid var(--line); font-size: 12px; color: var(--muted); }
.legend span { display: inline-flex; align-items: center; gap: 6px; }
.sw { width: 18px; height: 0; border-top: 3px solid; display: inline-block; } .sw.d { border-top-style: dashed; }
.chip { display: inline-flex; align-items: center; gap: 5px; font-size: 11.5px; line-height: 1; padding: 3px 8px; border-radius: 999px; border: 1px solid currentColor; white-space: nowrap; font-family: var(--font-ui); }
.chip::before { content: ""; width: 6px; height: 6px; border-radius: 50%; background: currentColor; }
.ok { color: var(--ok); } .warn { color: var(--warn); } .crit { color: var(--crit); } .relay { color: var(--c433); } .mute { color: var(--muted); }
.detail { padding: 12px; display: grid; gap: 12px; }
.dtitle { display: flex; flex-wrap: wrap; align-items: baseline; justify-content: space-between; gap: 6px 10px; }
.dtitle b { font-family: var(--font-data); font-size: 18px; font-weight: 500; }
.dtitle small { color: var(--muted); font-size: 12.5px; }
.sensors { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 8px; }
.sensor { border: 1px solid var(--line); border-radius: 6px; padding: 8px 10px; display: grid; gap: 2px; background: var(--panel-2); min-width: 0; }
.sensor .n { font-size: 10.5px; color: var(--muted); text-transform: uppercase; letter-spacing: .07em; }
.sensor .val { font-family: var(--font-data); font-size: 18px; font-variant-numeric: tabular-nums; }
.sensor .val small { font-size: 12px; color: var(--muted); margin-inline-start: 3px; }
.sensor svg { width: 100%; height: 30px; display: block; }
.spark-line { fill: none; stroke: var(--c915); stroke-width: 1.5; vector-effect: non-scaling-stroke; }
.spark-area { fill: var(--c915); fill-opacity: .12; }
.spark-dot { fill: var(--c915); }
.facts { display: grid; grid-template-columns: max-content minmax(0, 1fr); gap: 5px 14px; font-size: 12.5px; margin: 0; }
.facts dt { color: var(--muted); }
.facts dd { margin: 0; font-family: var(--font-data); font-variant-numeric: tabular-nums; overflow-wrap: anywhere; }
.ltr { direction: ltr; unicode-bidi: isolate; }
.idsub { font-family: var(--font-data); font-size: 11.5px; color: var(--muted); margin-inline-start: 6px; direction: ltr; unicode-bidi: isolate; }
.edit { padding: 0 12px 12px; }
.edit form { display: flex; flex-wrap: wrap; gap: 8px 12px; align-items: center; padding-top: 10px; border-top: 1px solid var(--line); font-size: 12.5px; }
.edit label { display: inline-flex; align-items: center; gap: 6px; color: var(--muted); }
.edit input[type="text"] { width: 190px; padding: 5px 7px; border: 1px solid var(--line); border-radius: 4px; background: var(--panel); color: var(--ink); font: inherit; }
.edit input[aria-invalid="true"] { border-color: var(--crit); }
.edit .msg { font-size: 12px; color: var(--muted); } .edit .msg.err { color: var(--crit); } .edit .msg.ok { color: var(--ok); }
tbody tr.ign td { opacity: .55; }
.names-note { font-size: 12px; color: var(--muted); }
.empty { color: var(--muted); font-size: 13px; padding: 12px; }
.log { max-height: 330px; overflow: auto; font-family: var(--font-data); font-size: 12px; }
.logrow { display: grid; grid-template-columns: 62px 46px minmax(0, 1fr) auto; gap: 8px; align-items: center; padding: 5px 12px; border-bottom: 1px solid var(--line); font-variant-numeric: tabular-nums; }
.logrow .t { color: var(--muted); }
.logrow .p { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; color: var(--muted); direction: ltr; text-align: start; }
.logrow .p b { color: var(--ink); font-weight: 500; }
.logrow .r { display: flex; gap: 6px; align-items: center; justify-content: end; }
.sf { font-family: var(--font-ui); font-size: 10.5px; padding: 1px 6px; border-radius: 4px; background: var(--warn); color: var(--on-strong); font-weight: 600; letter-spacing: .03em; }
.al { background: var(--crit); } .okb { background: var(--ok); }
.tablewrap { overflow-x: auto; }
table { width: 100%; border-collapse: collapse; font-size: 12.5px; min-width: 880px; }
th { text-align: start; font-weight: 500; font-size: 11px; text-transform: uppercase; letter-spacing: .07em; color: var(--muted); padding: 8px 12px; border-bottom: 1px solid var(--line); white-space: nowrap; }
td { padding: 7px 12px; border-bottom: 1px solid var(--line); white-space: nowrap; }
td.num, td.mono { font-family: var(--font-data); font-variant-numeric: tabular-nums; }
td.num, th.num { text-align: end; }
tbody tr { cursor: pointer; }
tbody tr:hover { background: var(--panel-2); }
tbody tr.sel { background: var(--panel-2); } tbody tr.sel td:first-child { box-shadow: inset 2px 0 0 var(--c915); }
:host([dir="rtl"]) tbody tr.sel td:first-child { box-shadow: inset -2px 0 0 var(--c915); }
.bat { display: inline-block; width: 34px; height: 8px; border: 1px solid var(--muted); border-radius: 2px; position: relative; vertical-align: middle; margin-inline-end: 6px; }
.bat i { position: absolute; inset-block: 1px; inset-inline-start: 1px; background: var(--ok); border-radius: 1px; }
.bat.low i { background: var(--crit); }
.filters { display: inline-flex; gap: 6px; flex-wrap: wrap; }
.note { font-size: 12px; color: var(--muted); margin: 0; }
.err { color: var(--crit); padding: 16px; }
.tour-dots { display: flex; gap: 6px; }
.tour-dots i { width: 22px; height: 4px; border-radius: 2px; background: var(--line); }
.tour-dots i.done { background: var(--muted); } .tour-dots i.now { background: var(--c915); }
.tour-body { display: grid; grid-template-columns: minmax(0, 1.6fr) minmax(260px, 1fr); gap: 12px 20px; padding: 12px; }
@media (max-width: 800px) { .tour-body { grid-template-columns: minmax(0, 1fr); } }
.tour-text { min-width: 0; max-width: 72ch; }
.tour-text h3 { font-family: var(--font-head); font-size: 17px; font-weight: 600; margin: 0 0 4px; text-wrap: balance; }
.tour-text p { margin: 0 0 6px; }
.tour-text ul { margin: 0; padding-inline-start: 18px; color: var(--muted); display: grid; gap: 2px; }
.tour-text b { color: var(--ink); font-weight: 500; }
.tour-watch { display: grid; gap: 8px; align-content: start; justify-items: start; padding: 10px 12px; border: 1px solid var(--line); border-radius: 6px; background: var(--panel-2); min-width: 0; }
.tour-live { font-family: var(--font-data); font-size: 13px; font-variant-numeric: tabular-nums; display: grid; gap: 2px; min-height: 2.8em; overflow-wrap: anywhere; }
.tour-nav { display: flex; flex-wrap: wrap; gap: 8px; margin-top: 2px; }
@media (prefers-reduced-motion: reduce) { .leaflet-zoom-anim .leaflet-zoom-animated { transition: none; } }
`;

const HEX = 'M7 1.5 11.8 4.25V9.75L7 12.5 2.2 9.75V4.25Z';   // the tag's hexagon in a 14 px legend icon
const TAG_HEX = 'M0 -6.5 5.6 -3.25V3.25L0 6.5 -5.6 3.25V-3.25Z';   // ... and on the map
const SH = (inner) => `<svg width="14" height="14" viewBox="0 0 14 14" aria-hidden="true">${inner}</svg>`;
// legend entries: key -> [icon html, label key]
const LEGEND = {
  node: [SH('<circle cx="7" cy="7" r="5" fill="none" stroke="currentColor" stroke-width="2"/>'), 'console.legend.node'],
  mobile: [SH('<path d="M7 1 13 13H1z" fill="none" stroke="currentColor" stroke-width="2"/>'), 'console.legend.mobile'],
  gateway: [SH('<rect x="2" y="2" width="10" height="10" fill="currentColor"/>'), 'console.legend.gateway'],
  an: [SH('<rect x="2" y="2" width="10" height="10" fill="currentColor"/>'), 'console.legend.an'],
  relay: [SH('<path d="M7 1 13 7 7 13 1 7z" fill="currentColor"/>'), 'console.legend.relay'],
  tag: [SH(`<path d="${HEX}" fill="var(--c915)"/>`), 'console.legend.tag'],
  tag_stale: [SH(`<path d="${HEX}" fill="currentColor" opacity=".45"/>`), 'console.legend.tag_stale'],
  tag_ignored: [SH(`<path d="${HEX}" fill="none" stroke="currentColor" stroke-dasharray="2 2"/>`), 'console.legend.tag_ignored'],
  tagline: ['<span class="sw d" style="border-color:var(--c915);border-top-width:2px"></span>', 'console.legend.tagline'],
  link433: ['<span class="sw d" style="border-color:var(--c433)"></span>', 'console.legend.link433'],
  hop915: ['<span class="sw" style="border-color:var(--c915)"></span>', 'console.legend.hop915'],
  backbone433: ['<span class="sw d" style="border-color:var(--c433)"></span>', 'console.legend.backbone433'],
  lte: ['<span class="sw d" style="border-color:var(--lte)"></span>', 'console.legend.lte'],
  usb: ['<span class="sw" style="border-color:var(--ink);opacity:.6"></span>', 'console.legend.usb'],
};

function spark(arr) {
  if (!arr || arr.length < 2) return '';
  const lo = Math.min(...arr), hi = Math.max(...arr), r = hi - lo || 1;
  const pts = arr.map((v, i) => [i / (arr.length - 1) * 98 + 1, 27 - (v - lo) / r * 24]);
  const line = pts.map(p => p.map(n => n.toFixed(1)).join(',')).join(' ');
  const [ex, ey] = pts[pts.length - 1];
  return `<svg viewBox="0 0 100 30" preserveAspectRatio="none" aria-hidden="true"><polygon class="spark-area" points="1,29 ${line} 99,29"/><polyline class="spark-line" points="${line}"/><circle class="spark-dot" cx="${ex.toFixed(1)}" cy="${ey.toFixed(1)}" r="1.8"/></svg>`;
}

class SolarisFieldConsole extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: 'open' });
    // auto: the map frames the devices until the operator pans or zooms (FR-066)
    this.S = { selected: null, filter: 'all', base: 'fields', auto: true, rings: false, setGw: false, showIgnored: false };
    this._markers = {}; this._tagLayers = {}; this._links = {}; this._cov = {}; this._up = {}; this._pkts = [];
    this._framed = new Set(); this._areaCache = {}; this._areaFile = undefined;
    this._online = null; this._liveLastAt = 0; this._ringsUserSet = false;
  }

  // ----- HA panel API (also used by the standalone page console.html) -----
  set hass(h) {
    this._hass = h;
    if (h) {
      this._applyTheme();
      if (this._menu) this._menu.hass = h;
      if (this.source && this.source.kind === 'ha') this.source.setHass(h);
    }
    this._start();
  }
  set narrow(v) { this._narrow = v; if (this._menu) { this._menu.narrow = v; this._menu.hidden = !v; } }
  set panel(p) { this._panel = p; if (this.isConnected && this._explicit()) this._start(); }

  connectedCallback() {
    // HA may create the element before this module finished loading (it awaits its imports):
    // properties set before the upgrade sit on the instance and hide the setters; replay them.
    for (const k of ['panel', 'narrow', 'hass']) {
      if (Object.prototype.hasOwnProperty.call(this, k)) { const v = this[k]; delete this[k]; this[k] = v; }
    }
    // In HA the page starts when `hass` arrives (it may come after the element is attached). The
    // standalone page has no hass: it starts from its explicit config (console.html).
    if (this._explicit()) setTimeout(() => this._start(), 0);
    if (this._ready) { this._loop(); setTimeout(() => this.map && this.map.invalidateSize(), 50); }
  }
  disconnectedCallback() {
    clearInterval(this._timer); this._timer = null;
    clearInterval(this._clockTimer); this._clockTimer = null;
    clearInterval(this._netTimer); this._netTimer = null;
    if (this._raf) { cancelAnimationFrame(this._raf); this._raf = null; }
  }

  // a source chosen by configuration, not inferred (the standalone page sets source: sim)
  _explicit() { const c = (this._panel && this._panel.config) || {}; return !!(c.source || (c.config && c.config.source)); }

  // defaults < profile (console/profiles/<name>.json: dev, field-test) < the panel's own keys
  config() {
    const c = (this._panel && this._panel.config) || {};
    const raw = { ...c, ...(c.config || {}) };
    delete raw._panel_custom; delete raw.config;
    for (const k of Object.keys(raw)) if (raw[k] === null || raw[k] === undefined || raw[k] === '') delete raw[k];
    const out = { ...DEFAULTS, ...(this._profile || {}), ...raw };
    if (!out.source) out.source = this._hass ? 'ha' : 'sim';
    return out;
  }
  async _loadProfile() {
    const name = String(this.config().profile || '');
    if (!name) return;
    if (!/^[a-z0-9-]+$/.test(name)) { console.warn(`Field Console: profile "${name}" is not a file name`); return; }
    this._profile = await getJson(BASE, `console/profiles/${name}.json`);
    if (!this._profile) console.warn(`Field Console: profile console/profiles/${name}.json could not be loaded`);
  }

  _applyTheme() {
    const c = this.config(), h = this._hass;
    const dark = c.theme ? c.theme === 'dark' : h && h.themes ? !!h.themes.darkMode : matchMedia('(prefers-color-scheme: dark)').matches;
    this.setAttribute('data-theme', dark ? 'dark' : 'light');
    const raw = c.lang || (h && ((h.locale && h.locale.language) || h.language)) || navigator.language || 'en';
    const lang = String(raw).toLowerCase().startsWith('he') ? 'he' : 'en';
    if (lang !== this.lang) { this.lang = lang; this.setAttribute('dir', lang === 'he' ? 'rtl' : 'ltr'); if (this._ready) this._applyStatic(); }
  }

  t(key, vals) {
    const table = (this.I18N && (this.I18N[this.lang] || this.I18N.en)) || {};
    let s = table[key] ?? (this.I18N && this.I18N.en && this.I18N.en[key]) ?? key;
    if (vals) for (const [k, v] of Object.entries(vals)) s = s.split(`{${k}}`).join(String(v));
    return s;
  }
  $(id) { return this.shadowRoot.getElementById(id); }

  // ----- start-up: config, assets and data files, the source, then the page -----
  _start() {
    if (this._startP) return this._startP;
    this._startP = this._init();
    return this._startP;
  }
  async _init() {
    const view = this;
    installFonts();
    this._applyTheme();
    matchMedia('(prefers-color-scheme: dark)').addEventListener('change', () => this._applyTheme());
    this.shadowRoot.innerHTML = `<link rel="stylesheet" href="${BASE}${LEAFLET}leaflet.css"><style>${CSS}</style><div class="wrap"><p class="note">…</p></div>`;
    await this._loadProfile();
    const c = this.cfg = this.config();
    const fail = msg => { this.shadowRoot.querySelector('.wrap').innerHTML = `<p class="err">Field Console: ${esc(msg)}</p>`; };
    let Source;
    try {
      const [L, i18n, catalog, index, pinned, mod] = await Promise.all([
        loadLeaflet(), getJson(BASE, 'i18n.json'), getJson(BASE, 'console/catalog.json'),
        c.areas ? getJson(BASE, c.areas) : null, c.area ? getJson(BASE, c.area) : null,
        c.source === 'sim' ? import(`./console/sim-source.js${VER}`) : c.source === 'ha' ? import(`./console/ha-source.js${VER}`) : null,
      ]);
      this.L = L; this.I18N = i18n || { en: {}, he: {} };
      // the area files the console may show; `area` pins one (its circle is then the only one)
      this._indexBase = new URL(c.areas || '.', BASE).href;
      this.INDEX = (index && Array.isArray(index.areas) ? index.areas : []).filter(a => a && a.file && a.center);
      if (c.area && pinned && pinned.center) {
        const file = new URL(c.area, BASE).href;
        this._areaCache[file] = pinned;
        this.PIN = { file, name: pinned.name, center: pinned.center, radius_m: pinned.radius_m, gateway: pinned.gateway };
      } else if (c.area) console.warn(`Field Console: area file ${c.area} could not be loaded`);
      // areas fetched live earlier and kept in this browser (FR-076): usable offline like area files
      for (const { key, area } of await store.listAreas()) {
        this.INDEX.push({ file: `idb:${key}`, name: area.name, center: area.center, radius_m: area.radius_m, gateway: area.gateway, live: true });
        this._areaCache[`idb:${key}`] = area;
      }
      this.DEFAULT_AREA = this.PIN || this.INDEX.find(a => a.file === (index && index.default)) || this.INDEX[0] || null;
      if (!mod) return fail(this.t('console.no_source', { source: c.source }));
      if (!catalog) return fail('console/catalog.json could not be loaded');
      Source = mod.SimSource || mod.HaSource;
      const ctx = { t: (k, v) => this.t(k, v), get lang() { return view.lang; }, catalog, config: c };
      if (c.source === 'sim') {
        ctx.scenario = await getJson(BASE, c.scenario);
        if (!ctx.scenario) return fail(`scenario ${c.scenario} could not be loaded`);
        ctx.center = this._simCenter();
        if (!ctx.center) return fail(this.t('console.sim.no_center'));
        const entry = this.PIN || pickArea(this.INDEX, ctx.center);
        ctx.area = entry ? await this._loadArea(entry) : null;
      }
      this.source = new Source();
      await this.source.start(ctx);
    } catch (e) {
      return fail(e.message);
    }
    this.source.on(ev => this._onSource(ev));
    if (this.source.kind === 'ha' && this._hass) this.source.setHass(this._hass);
    this._build();
    this._ready = true;
    if (this.source.initialSelection) this.S.selected = this.source.initialSelection();
    this._render();
    this._loop();
  }

  // ----- where the map is (FR-066, FR-067, FR-069) -----
  _homeLL() {
    const cf = this._hass && this._hass.config;
    return cf && Number.isFinite(cf.latitude) && Number.isFinite(cf.longitude) ? [cf.latitude, cf.longitude] : null;
  }
  // the simulation's centre: config center = gateway | home | lat,lon; default the default area's
  // Gateway (or its centre)
  _simCenter() {
    const c = this.cfg, home = this._homeLL(), gw = parseLatLon(c.gateway);
    const mode = String(c.center || '').trim().toLowerCase();
    if (mode === 'home') { if (home) return home; console.warn('Field Console: center=home needs HA\'s home location; using the default area'); }
    else if (mode === 'gateway') { if (gw) return gw; }
    else if (mode) { const p = parseLatLon(c.center); if (p) return p; console.warn(`Field Console: center "${c.center}" is not lat,lon; using the default area`); }
    const A = this.DEFAULT_AREA;
    return (A && (A.gateway ? [A.gateway.lat, A.gateway.lon] : A.center)) || gw || home;
  }
  // with no device position: the Gateway if known, else HA's home location (else the sim's centre)
  _fallback() {
    const s = this.source;
    return [s.gateway ? s.gateway() : parseLatLon(this.cfg.gateway), s.home ? s.home() : this._homeLL(), s.center ? s.center() : null];
  }
  _fallbackKind() { const [gw, home] = this._fallback(); return gw ? 'gateway' : home ? 'home' : 'center'; }
  _areaUrl(entry) { return entry.file.startsWith('idb:') ? entry.file : new URL(entry.file, this._indexBase).href; }
  async _loadArea(entry) {
    const url = this._areaUrl(entry);
    if (url.startsWith('idb:') && !(url in this._areaCache)) this._areaCache[url] = await store.getArea(url.slice(4));
    if (!(url in this._areaCache)) {
      const a = await getJson(this._indexBase, entry.file);
      this._areaCache[url] = a && a.center ? a : null;
      if (!this._areaCache[url]) console.warn(`Field Console: area file ${url} could not be loaded`);
    }
    return this._areaCache[url];
  }

  _onSource(ev) {
    if (ev.type === 'packet') this._packet(ev);
    else if (ev.type === 'reset') { this._clearMap(); this.S.selected = this.source.initialSelection ? this.source.initialSelection() : null; this._sigReset(); this._applyStatic(); }
    else if (ev.type === 'change') this._schedule();
  }

  _sigReset() { this._sig = { table: '', detail: '', log: -1, kpi: '', tour: '' }; }

  _build() {
    const wrap = this.shadowRoot.querySelector('.wrap'), src = this.source, C = src.controls;
    wrap.innerHTML = `
<div class="app">
  <div class="bar">
    <div class="brand"><span id="menu"></span><div><h1><span id="title"></span>${src.kind === 'sim' ? '<span class="chip warn" id="simbadge"></span>' : ''}</h1><p id="subtitle"></p></div></div>
    <div class="controls"><div class="clock" id="clock" aria-live="off">--:--:--</div>
      ${C ? `<button id="play" type="button" aria-pressed="false"></button>
      <div class="seg mono" role="group" id="speeds">${C.speeds.map(v => `<button type="button" data-speed="${v}">${v}×</button>`).join('')}</div>
      <button id="cov" type="button" aria-pressed="${C.coverage}"></button>` : ''}
    </div>
  </div>
  ${C ? `<div class="row2"><div class="faults" id="faults"></div></div>
  <section class="panel tour" id="tour" hidden><header><h2 id="tour-step"></h2><div class="tour-dots" id="tour-dots" aria-hidden="true"></div></header>
    <div class="tour-body"><div class="tour-text"><h3 id="tour-title"></h3><p id="tour-desc"></p><ul id="tour-points"></ul></div>
      <div class="tour-watch"><span class="lbl" id="tour-watch"></span><div class="tour-live" id="tour-live" aria-live="polite"></div><span class="chip mute" id="tour-chip"></span>
        <div class="tour-nav"><button type="button" id="tour-back"></button><button type="button" id="tour-next" class="primary"></button><button type="button" id="tour-end" hidden></button></div></div></div>
  </section>` : ''}
  <section class="kpis" id="kpis"></section>
  <div class="main">
    <section class="panel">
      <header><h2 id="h-map"></h2>
        <div class="controls">
          <span class="chip mute" id="map-badge"></span>
          ${src.canEditNames ? '<button type="button" id="show-ign" aria-pressed="false"></button>' : ''}
          <button type="button" id="rings" aria-pressed="false"></button>
          <button type="button" id="my-loc"></button>
          <button type="button" id="set-gw" aria-pressed="false"></button>
          <button type="button" id="prep-site"></button>
          <button type="button" id="save-area" hidden></button>
          <button type="button" id="fit" aria-pressed="true"></button>
          <div class="seg" role="group" id="bases">${['fields', 'map', 'sat'].map(b => `<button type="button" data-base="${b}" aria-pressed="${b === 'fields'}"></button>`).join('')}</div>
        </div>
      </header>
      <div class="prep-bar" id="prep-bar" hidden>
        <label><span id="prep-lat-lbl"></span><input id="prep-lat" type="number" step="0.0001" placeholder="32.1054"></label>
        <label><span id="prep-lon-lbl"></span><input id="prep-lon" type="number" step="0.0001" placeholder="35.1742"></label>
        <label><span id="prep-rad-lbl"></span><input id="prep-rad" class="rad" type="number" min="1" max="15" step="0.5" value="2"></label>
        <button type="button" id="prep-go" class="primary"></button>
        <button type="button" id="prep-cancel"></button>
      </div>
      <div class="map-note" id="map-note" hidden></div>
      <div class="map-note" id="fit-note" hidden></div>
      <div id="map" dir="ltr" role="application"></div>
      <div class="legend" id="legend"></div>
    </section>
    <div class="side">
      <section class="panel"><header><h2 id="h-device"></h2><span class="hint" id="d-hint"></span></header><div class="detail" id="detail"></div><div class="edit" id="edit" hidden></div></section>
      <section class="panel"><header><h2 id="h-log"></h2><span class="hint" id="log-count"></span></header><div class="log" id="log" aria-live="off"></div></section>
    </div>
  </div>
  <section class="panel">
    <header><h2 id="h-devices"></h2>
      <div class="controls">
        <div class="filters" role="group" id="filters">${src.filters.map(f => `<button type="button" data-filter="${f}" aria-pressed="${f === 'all'}"></button>`).join('')}</div>
        ${src.canEditNames ? '<button type="button" id="names-reset"></button><span class="names-note" id="names-note" role="status"></span>' : ''}
      </div>
    </header>
    <div class="tablewrap"><table><thead><tr id="thead"></tr></thead><tbody id="rows"></tbody></table></div>
  </section>
  <p class="note" id="footnote"></p>
</div>`;
    // menu button for narrow screens (HA's own element, present in every HA frontend)
    if (customElements.get('ha-menu-button')) {
      this._menu = document.createElement('ha-menu-button');
      this._menu.hass = this._hass; this._menu.narrow = this._narrow; this._menu.hidden = !this._narrow;
      this.$('menu').appendChild(this._menu);
    }
    this.$('bases').addEventListener('click', e => { const b = e.target.closest('[data-base]'); if (b) { this._userBase = true; this._setBase(b.dataset.base); } });
    if (this._offline()) this.shadowRoot.querySelectorAll('[data-base="map"], [data-base="sat"]').forEach(b => { b.hidden = true; });
    this.$('rings').addEventListener('click', () => { this._ringsUserSet = true; this.S.rings = !this.S.rings; this.$('rings').setAttribute('aria-pressed', String(this.S.rings)); this._drawRings(); });
    this.$('my-loc').addEventListener('click', () => this._myLocation());
    this.$('set-gw').addEventListener('click', () => {
      this.S.setGw = !this.S.setGw;
      this.$('set-gw').setAttribute('aria-pressed', String(this.S.setGw));
      const n = this.$('map-note');
      if (this.S.setGw) { n.dataset.kind = 'gw'; n.textContent = this.t('console.set_gw_prompt'); n.hidden = false; }
      else if (n.dataset.kind === 'gw') n.hidden = true;
    });
    this.$('prep-site').addEventListener('click', () => {
      const bar = this.$('prep-bar'); bar.hidden = !bar.hidden;
      if (!bar.hidden && !this.$('prep-lat').value) {
        const c = (this._fit && this._fit.center) || this._homeLL();
        if (c) { this.$('prep-lat').value = c[0].toFixed(5); this.$('prep-lon').value = c[1].toFixed(5); }
      }
    });
    this.$('prep-cancel').addEventListener('click', () => { this.$('prep-bar').hidden = true; });
    this.$('prep-go').addEventListener('click', () => this._prepareSite());
    this.$('save-area').addEventListener('click', () => this._saveArea());
    this.$('fit').addEventListener('click', () => { this._setAuto(true); if (this._m) this._frame(this._m, true); });
    this.$('filters').addEventListener('click', e => {
      const b = e.target.closest('[data-filter]'); if (!b) return;
      this.S.filter = b.dataset.filter;
      this.shadowRoot.querySelectorAll('[data-filter]').forEach(x => x.setAttribute('aria-pressed', String(x === b)));
      this._sig.table = ''; this._render();
    });
    if (src.canEditNames) {
      this.$('show-ign').addEventListener('click', () => {
        this.S.showIgnored = !this.S.showIgnored;
        this.$('show-ign').setAttribute('aria-pressed', String(this.S.showIgnored));
        this._sig.table = ''; this._render();
      });
      this.$('names-reset').addEventListener('click', () => this._resetNames());
      this.$('edit').addEventListener('submit', e => { e.preventDefault(); this._saveName(); });
    }
    this.$('rows').addEventListener('click', e => { const tr = e.target.closest('tr[data-id]'); if (tr) this._select(tr.dataset.id, true); });
    this.$('rows').addEventListener('keydown', e => { const tr = e.target.closest('tr[data-id]'); if (tr && (e.key === 'Enter' || e.key === ' ')) { e.preventDefault(); this._select(tr.dataset.id, true); } });
    if (C) {
      this.$('play').addEventListener('click', () => { C.toggle(); this._applyControls(); });
      this.$('speeds').addEventListener('click', e => { const b = e.target.closest('[data-speed]'); if (b) { C.setSpeed(+b.dataset.speed); this._applyControls(); } });
      this.$('cov').addEventListener('click', () => { C.setCoverage(!C.coverage); this._applyControls(); this._renderMap(); });
      this.$('faults').addEventListener('click', e => {
        const b = e.target.closest('button'); if (!b || b.disabled) return;
        if (b.dataset.fault) C.setFault(b.dataset.fault, b.getAttribute('aria-pressed') !== 'true');
        else if (b.id === 'f-reset') { C.reset(); }
        this._applyControls(); this._renderMap();
      });
      const go = i => { const sel = C.tourGo(i); if (sel) this._select(sel, true, true); this._applyControls(); this._sig.tour = ''; this._renderTour(true); };
      this.$('tour-next').addEventListener('click', () => go('next'));
      this.$('tour-back').addEventListener('click', () => go('back'));
      this.$('tour-end').addEventListener('click', () => go('end'));
    }
    this._sigReset();
    this._buildMap();
    this._applyStatic();
    // a panel that was hidden or resized: keep the devices framed while auto-fit is on
    new ResizeObserver(() => { if (!this.map) return; this.map.invalidateSize(); if (this.S.auto && this._fit) this._fitMap(this._fit); }).observe(this.$('map'));
  }

  _applyStatic() {
    const t = k => this.t(k), src = this.source;
    this.$('title').textContent = t('console.title');
    if (this.$('simbadge')) this.$('simbadge').textContent = t('console.sim.badge');
    this.$('subtitle').textContent = src.subtitle();
    this.$('h-map').textContent = t('console.map');
    this.$('h-device').textContent = t('console.device');
    this.$('h-log').textContent = t('console.log');
    this.$('h-devices').textContent = t('console.devices');
    this.$('footnote').textContent = src.footnote();
    this.shadowRoot.querySelectorAll('[data-base]').forEach(b => { b.textContent = t(`console.base.${b.dataset.base}`); });
    this.shadowRoot.querySelectorAll('[data-filter]').forEach(b => { b.textContent = t(`console.filter.${b.dataset.filter}`); });
    this.$('thead').innerHTML = src.columns.map(c => `<th${['rssi', 'tags', 'queue', 'delivered'].includes(c) ? ' class="num"' : ''}>${esc(t(`console.col.${c}`))}</th>`).join('');
    this._legendKey = '';
    this._renderLegend();
    if (this._hqCtl) this._hqCtl.getContainer().querySelector('b').textContent = this._hqLabel();
    this.$('fit').textContent = t('console.fit');
    this.$('save-area').textContent = t('console.save_area');
    this.$('save-area').title = t('console.save_area_hint');
    this.$('fit').title = t('console.fit_hint');
    if (src.canEditNames) {
      this.$('show-ign').textContent = t('console.names.show_ignored');
      this.$('show-ign').title = t('console.names.show_ignored_hint');
      this.$('names-reset').textContent = t('console.names.reset');
      this.$('names-reset').title = t('console.names.reset_hint');
      this._editKey = '';
    }
    this.$('rings').textContent = t('console.rings');
    this.$('rings').title = t('console.rings_hint');
    this.$('my-loc').textContent = t('console.my_loc');
    this.$('my-loc').title = t('console.my_loc_hint');
    this.$('set-gw').textContent = t('console.set_gw');
    this.$('set-gw').title = t('console.set_gw_hint');
    this.$('prep-site').textContent = t('console.prep_site');
    this.$('prep-site').title = t('console.prep_site_hint');
    this.$('prep-lat-lbl').textContent = t('console.prep_lat');
    this.$('prep-lon-lbl').textContent = t('console.prep_lon');
    this.$('prep-rad-lbl').textContent = t('console.prep_radius');
    this.$('prep-go').textContent = t('console.prep_fetch');
    this.$('prep-cancel').textContent = t('console.prep_cancel');
    this._updateMapBadge();
    this._areaNote();
    this._fitNoteKey = null;
    if (src.controls) {
      this.$('cov').textContent = t('console.sim.coverage');
      this.$('speeds').setAttribute('aria-label', t('console.sim.speed'));
      this.$('tour-watch').textContent = t('console.sim.tour_watch');
      this.$('tour-back').textContent = t('console.sim.tour_back');
      this.$('tour-end').textContent = t('console.sim.tour_end');
      this._applyControls();
    }
    this._sigReset();
    if (this._ready) this._render();
  }
  _hqLabel() { return (this.source.hqLabel && this.source.hqLabel()) || this.cfg.hq_label || this.t('console.hq'); }

  _applyControls() {
    const C = this.source.controls; if (!C) return;
    this.$('play').textContent = this.t(C.running ? 'console.sim.pause' : 'console.sim.play');
    this.$('play').setAttribute('aria-pressed', String(!C.running));
    this.shadowRoot.querySelectorAll('[data-speed]').forEach(b => b.setAttribute('aria-pressed', String(+b.dataset.speed === C.speed)));
    this.$('cov').setAttribute('aria-pressed', String(C.coverage));
    this.$('faults').innerHTML = `<span class="lbl">${esc(this.t('console.sim.faults'))}</span>`
      + C.faults().map(f => `<button class="fault" type="button" data-fault="${esc(f.id)}" aria-pressed="${f.active}"${f.disabled ? ' disabled' : ''}>${esc(f.label)}</button>`).join('')
      + `<button type="button" id="f-reset">${esc(this.t('console.sim.reset'))}</button>`;
  }

  _renderLegend() {
    const keys = [...this.source.legend()];
    if (this.S.showIgnored && this._m && this._m.hasIgnored) keys.splice(keys.indexOf('tag') + 1 || keys.length, 0, 'tag_ignored');
    const key = this.lang + keys.join(',');
    if (key === this._legendKey) return;
    this._legendKey = key;
    this.$('legend').innerHTML = keys.map(k => {
      if (k.startsWith('chip:')) { const [, cls, name] = k.split(':'); return `<span><span class="chip ${cls}">${esc(this.t(`console.legend.${name}`))}</span></span>`; }
      const [icon, label] = LEGEND[k] || ['', k];
      return `<span>${icon}${esc(this.t(label))}</span>`;
    }).join('');
    this._hqCtl && this._hqCtl.getContainer().classList.toggle('lte', this.source.uplinks().some(u => u.type === 'lte'));
  }

  // ----- map -----
  _buildMap() {
    const L = this.L;
    // maxZoom: with only vector layers Leaflet would allow unlimited zoom
    const map = this.map = L.map(this.$('map'), { zoomSnap: 0.25, zoomControl: true, attributionControl: true, maxZoom: 19 });
    map.attributionControl.setPrefix(false);
    L.control.scale({ metric: true, imperial: false }).addTo(map);
    const self = this;
    const HQ = L.Control.extend({ onAdd() { const d = L.DomUtil.create('div', 'hqbox'); d.innerHTML = `<b>${esc(self._hqLabel())}</b><span id="hq-count">–</span>`; return d; } });
    this._hqCtl = new HQ({ position: 'topright' }).addTo(map);
    this.gArea = L.layerGroup().addTo(map);
    this.gRings = L.layerGroup().addTo(map);
    this._ring = L.circle([0, 0], { radius: 1, className: 'area-ring', interactive: false });   // the devices' extent
    this.gCov = L.layerGroup().addTo(map);
    this.gLinks = L.layerGroup().addTo(map);
    this.gUp = L.layerGroup().addTo(map);
    this.pathLine = L.polyline([], { className: 'pathhl', interactive: false }).addTo(map);
    this.gTags = L.layerGroup().addTo(map);
    this.gDevs = L.layerGroup().addTo(map);
    this.gPkt = L.layerGroup().addTo(map);
    this._fitting = true;
    map.setView(...WORLD, { animate: false });   // until the first frame (_frame)
    this._fitting = false;
    // a pan or zoom by the operator (drag, wheel, keys, zoom buttons, a pan to a selected device)
    // ends auto-fit; the console's own fits are flagged by _fitting
    map.on('movestart', () => { if (!this._fitting) this._setAuto(false); });
    map.on('moveend zoomend resize', () => { this._drawUplinks(); this._drawPath(); });
    map.on('click', e => {
      if (!this.S.setGw) return;
      this.S.setGw = false;
      this.$('set-gw').setAttribute('aria-pressed', 'false');
      const n = this.$('map-note'); if (n && n.dataset.kind === 'gw') n.hidden = true;
      if (this.source && this.source.setUserGateway) this.source.setUserGateway([e.latlng.lat, e.latlng.lng]);
      this._drawRings();
    });
    this._checkOnline();
    this._netTimer = setInterval(() => this._checkOnline(), NET_CHECK_MS);
  }

  // ----- the base map: the area file whose circle contains the devices' centre (FR-067) -----
  _drawArea(A) {
    const L = this.L, map = this.map;
    this.gArea.clearLayers();
    if (this._attr) { map.attributionControl.removeAttribution(this._attr); this._attr = null; }
    if (!A) return;
    const [lat0, lon0] = A.center, cosl = Math.cos(lat0 * Math.PI / 180);
    const ll = (x, y) => [lat0 - y / 111320, lon0 + x / (111320 * cosl)];
    for (const w of A.water || []) L.polygon(w.map(([x, y]) => ll(x, y)), { className: 'wtr', interactive: false }).addTo(this.gArea);
    for (const f of A.fields || []) L.polygon(f.p.map(([x, y]) => ll(x, y)), { className: `fld fld-${f.c}`, interactive: false }).addTo(this.gArea);
    for (const r of A.roads || []) L.polyline(r.p.map(([x, y]) => ll(x, y)), { className: `rd rd-${r.c}`, interactive: false }).addTo(this.gArea);
    for (const p of A.places || []) L.marker(ll(p.x, p.y), { icon: L.divIcon({ className: 'place-icon', html: esc(p.n), iconSize: null }), interactive: false, keyboard: false }).addTo(this.gArea);
    if (A.attribution) { this._attr = esc(A.attribution); map.attributionControl.addAttribution(this._attr); }
    if (map.hasLayer(this._ring)) this._ring.bringToFront();   // the ring above the fields
  }
  // pick (or keep) the area file for this centre; loads it once, redraws only when it changes
  _checkArea(center) {
    if (!center) return;
    if (this._areaAt && distM(center, this._areaAt) < AREA_RECHECK_M) return;
    this._areaAt = center;
    const entry = this.PIN || pickArea(this.INDEX, center);
    const file = entry ? this._areaUrl(entry) : null;
    if (file === this._areaFile) return;
    this._areaFile = file;
    const token = this._areaToken = (this._areaToken || 0) + 1;
    (entry ? this._loadArea(entry) : Promise.resolve(null)).then(A => {
      if (token !== this._areaToken) return;   // a newer choice was made meanwhile
      this.AREA = A;
      this._drawArea(A);
      if (this.source.setArea) this.source.setArea(A);
      this.$('subtitle').textContent = this.source.subtitle();
      this._areaNote();
      const save = this.$('save-area'); if (save) save.hidden = !(A && String(file).startsWith('idb:'));
      // no area here: Map, else Satellite, else the plain background, and the area fetched live
      // from Overpass (never with online_fallback off: the field-test profile requests nothing)
      if (!A && !this._offline() && !this._triedTiles && this.S.base === 'fields') {
        this._triedTiles = true;
        this._autoFallback();
      }
      if (!A && !this._offline()) this._liveArea(center);
      // an area file matches now: back to Fields if the online map was only the fallback
      if (A && this._autoBase && this.S.base !== 'fields') this._setBase('fields');
      this._sigReset(); this._render();
    });
  }
  // online_fallback off (field-test profile): no tile is ever requested, the online bases are hidden
  _offline() { return this.cfg.online_fallback === false || String(this.cfg.online_fallback) === 'false'; }
  async _autoFallback() {
    for (const name of ['map', 'sat']) {
      const src = await this._resolve(name);
      if (this.AREA || this.S.base !== 'fields' || this._userBase) return;   // an area matched, or the operator chose
      if (src) { this._setBase(name, true); return; }
    }
  }
  // FR-076: online, no area here: fetch it from Overpass once per place, keep it in the browser
  async _liveArea(center, explicitRadiusM = null) {
    if (this._liveBusy || (typeof navigator !== 'undefined' && navigator.onLine === false)) return;
    const now = Date.now();
    if (!explicitRadiusM) {
      if (this._liveAt && distM(center, this._liveAt) < AREA_RECHECK_M) return;
      if (this._liveLastAt && now - this._liveLastAt < LIVE_COOLDOWN_MS) return;
    }
    this._liveAt = center; this._liveBusy = true; this._liveLastAt = now;
    const f = this._fit, ring = f && f.source === 'devices' ? f.ringM : 0;
    const radius = explicitRadiusM || Math.min(LIVE_MAX_M, Math.max(LIVE_MIN_M, Math.ceil((ring + 2000) / 100) * 100));
    const [lat, lon] = [Number(center[0].toFixed(5)), Number(center[1].toFixed(5))];
    try {
      const area = await fetchArea(lat, lon, radius, this.t('console.live_area', { pos: `${lat.toFixed(4)}, ${lon.toFixed(4)}` }));
      const key = store.liveKey(lat, lon, radius);
      await store.putArea(key, area);
      this._areaCache[`idb:${key}`] = area;
      this.INDEX.push({ file: `idb:${key}`, name: area.name, center: area.center, radius_m: area.radius_m, live: true });
      this._areaAt = null;   // look again: the new area contains this centre
      this._checkArea(explicitRadiusM ? [lat, lon] : (this._fit ? this._fit.center : center));
      return area;
    } catch (e) {
      console.warn(`Field Console: live area from OpenStreetMap failed (${e.message}); plain background`);
      const n = this.$('map-note');
      if (n) { n.dataset.kind = 'area'; n.textContent = this.t('console.prep_err', { err: e.message }); n.hidden = false; }
      return null;
    } finally { this._liveBusy = false; this._updateMapBadge(); }
  }
  async _prepareSite() {
    const lat = Number(this.$('prep-lat').value), lon = Number(this.$('prep-lon').value);
    const radKm = Math.min(15, Math.max(1, Number(this.$('prep-rad').value) || 2));
    if (!Number.isFinite(lat) || !Number.isFinite(lon) || Math.abs(lat) > 90 || Math.abs(lon) > 180) return;
    const n = this.$('map-note');
    if (n) { n.dataset.kind = 'prep'; n.textContent = this.t('console.prep_busy'); n.hidden = false; }
    const area = await this._liveArea([lat, lon], Math.round(radKm * 1000));
    if (area) {
      this.$('prep-bar').hidden = true;
      if (n) { n.dataset.kind = 'prep'; n.textContent = this.t('console.prep_done', { name: area.name }); n.hidden = false; }
      this._fitting = true; this.map.setView([lat, lon], 14, { animate: false }); this._fitting = false;
    }
  }
  _myLocation() {
    if (typeof navigator === 'undefined' || !navigator.geolocation) return;
    navigator.geolocation.getCurrentPosition(pos => {
      this._setAuto(false);
      this._fitting = true;
      this.map.setView([pos.coords.latitude, pos.coords.longitude], 15, { animate: true });
      this._fitting = false;
    }, () => {}, { enableHighAccuracy: true, timeout: 8000 });
  }
  async _checkOnline() {
    // Field-test profile skips tile probes when a saved area already covers the devices
    if (this._offline() && this.AREA) { this._online = false; this._applyNetState(); return; }
    if (typeof navigator !== 'undefined' && navigator.onLine === false) { this._online = false; this._applyNetState(); return; }
    if (this._offline()) { this._online = false; this._applyNetState(); return; }
    const probeOne = async url => {
      const ctrl = new AbortController();
      const timer = setTimeout(() => ctrl.abort(), 4000);
      try {
        const r = await fetch(url, { referrerPolicy: TILE_OPTS.referrerPolicy, signal: ctrl.signal });
        return r.ok;
      } catch { return false; } finally { clearTimeout(timer); }
    };
    let ok = await probeOne(SOURCES.osm.url.replace('{z}', '0').replace('{x}', '0').replace('{y}', '0'));
    if (!ok) ok = await probeOne(SOURCES.esri_street.url.replace('{z}', '0').replace('{x}', '0').replace('{y}', '0'));
    this._online = ok;
    this._applyNetState();
  }
  _applyNetState() {
    if (this._online === false && !this._ringsUserSet && !this.S.rings) {
      this.S.rings = true;
      const rb = this.$('rings'); if (rb) rb.setAttribute('aria-pressed', 'true');
    }
    this._updateMapBadge();
    this._drawRings();
  }
  _updateMapBadge() {
    const b = this.$('map-badge'); if (!b) return;
    let key = 'console.map_badge.none', cls = 'warn';
    if (this._online === true && (this._tileOk || this.S.base !== 'fields' || this.AREA)) { key = 'console.map_badge.online'; cls = 'ok'; }
    else if (this.AREA) { key = 'console.map_badge.offline'; cls = 'mute'; }
    else if (this._online === true) { key = 'console.map_badge.online'; cls = 'ok'; }
    b.className = `chip ${cls}`;
    b.textContent = this.t(key);
  }
  _drawRings() {
    if (!this.gRings || !this.L) return;
    this.gRings.clearLayers();
    if (!this.S.rings) return;
    const gw = (this.source && this.source.gateway && this.source.gateway()) || this._homeLL();
    if (!gw) return;
    const [lat, lon] = gw, cosl = Math.cos(lat * Math.PI / 180);
    for (const r of RING_RADII_M) {
      this.L.circle([lat, lon], { radius: r, className: 'dist-ring', interactive: false }).addTo(this.gRings);
      const lbl = r >= 1000 ? `${r / 1000} km` : `${r} m`;
      const pt = [lat + r / 111320, lon + 0 / (111320 * cosl)];
      this.L.marker(pt, { icon: this.L.divIcon({ className: 'dist-lbl', html: esc(lbl), iconSize: null }), interactive: false, keyboard: false }).addTo(this.gRings);
    }
  }
  // "Save area for offline": the shown live area as an area file to add to ha/www/solaris/areas/
  _saveArea() {
    const A = this.AREA; if (!A) return;
    const { saved_at, ...area } = A;
    const name = String(this._areaFile || 'area.json').replace(/^idb:/, '');
    const url = URL.createObjectURL(new Blob([JSON.stringify(area)], { type: 'application/json' }));
    const a = document.createElement('a'); a.href = url; a.download = name;
    this.shadowRoot.appendChild(a); a.click(); a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }
  _areaNote() {
    const note = this.$('map-note');
    if (!note) return;
    if (this.AREA || this._areaFile === undefined) { if (note.dataset.kind === 'area') note.hidden = true; return; }
    if (this._tile && this._tileOk) return;   // online tiles are showing
    note.dataset.kind = 'area';
    note.textContent = this.t('console.no_area');
    note.hidden = false;
  }

  // ----- framing (FR-066) -----
  _setAuto(on) {
    if (this.S.auto === on) return;
    this.S.auto = on;
    const b = this.$('fit'); if (b) b.setAttribute('aria-pressed', String(on));
  }
  _fitMap(f) {
    const map = this.map;
    if (!f || !map) return false;
    const size = map.getSize();
    if (!size.x || !size.y) return false;   // no size yet (panel hidden or still laid out): retried
    this._fitting = true;
    try {
      if (f.source === 'devices' && f.single) map.setView(f.center, FIT.singleZoom, { animate: false });
      else if (f.source === 'devices') map.fitBounds(f.bounds, { padding: [40, 40], maxZoom: 17, animate: false });
      else if (f.center) map.setView(f.center, 13, { animate: false });
      else map.setView(...WORLD, { animate: false });
    } finally { this._fitting = false; }
    return true;
  }
  // every render: framing, the ring, the outlier note, the area file
  _frame(m, force) {
    const items = [...m.devices, ...m.tags].filter(d => d.lat !== null && d.lon !== null && d.lat !== undefined)
      .map(d => ({ id: d.key || d.id, lat: d.lat, lon: d.lon, stale: !!d.stale }));
    const f = this._fit = fitPoints(items, { fallback: this._fallback() });
    // refit on a device not framed before (or when the fallback changes), while auto-fit is on
    const fresh = f.ids.filter(id => !this._framed.has(id));
    const key = f.source + (f.source === 'devices' ? '' : String(f.center));
    const need = force || (this.S.auto && (fresh.length || key !== this._fitKey));
    // a fit skipped for lack of a map size is not recorded: the next render tries again
    if (!need || this._fitMap(f)) { this._fitKey = key; for (const id of f.ids) this._framed.add(id); }
    // the dashed ring: the devices' extent plus a margin
    if (f.source === 'devices') {
      const c = this._ring.getLatLng();
      if (!this.map.hasLayer(this._ring)) { this._ring.addTo(this.map); this._ring.bringToFront(); }
      if (Math.abs(c.lat - f.center[0]) > 1e-6 || Math.abs(c.lng - f.center[1]) > 1e-6) this._ring.setLatLng(f.center);
      if (this._ring.getRadius() !== f.ringM) this._ring.setRadius(f.ringM);
    } else if (this.map.hasLayer(this._ring)) this.map.removeLayer(this._ring);
    // positions far from the others: named in a note and in the browser log, once per set
    const ok = f.outliers.map(o => o.id).sort().join(','), noteKey = ok || (f.source === 'devices' ? '' : `none:${f.source}:${this._fallbackKind()}`);
    if (noteKey !== this._fitNoteKey) {
      this._fitNoteKey = noteKey;
      const note = this.$('fit-note');
      if (!ok && noteKey) {   // no device yet: say what the map shows instead
        note.textContent = this.t(`console.no_devices_${f.source === 'none' ? 'none' : this._fallbackKind()}`);
        note.hidden = false;
      } else if (ok) {
        for (const o of f.outliers) console.warn(`Field Console: ${o.id} at ${o.lat}, ${o.lon} is ${(o.distM / 1000).toFixed(1)} km from the others; left out of the framing`);
        note.textContent = this.t('console.fit_outliers', { n: f.outliers.length, ids: iso(f.outliers.map(o => o.id).join(', ')), km: FIT.maxDistM / 1000 });
        note.hidden = false;
      } else note.hidden = true;
    }
    this._checkArea(f.center);
  }

  _clearMap() {
    for (const g of [this.gCov, this.gLinks, this.gUp, this.gTags, this.gDevs, this.gPkt]) g.clearLayers();
    this._markers = {}; this._tagLayers = {}; this._links = {}; this._cov = {}; this._up = {}; this._pkts = [];
  }

  // A tile server can answer 200 with a placeholder for every tile (as CARTO does without an API
  // key: "API KEY REQUIRED"). Two different world tiles with the same bytes mean the layer is unusable.
  // Checked once, when the layer is first wanted (never with online_fallback off and Fields shown).
  async _probe(src) {
    this._usable = this._usable || {};
    if (src in this._usable) return this._usable[src];
    const tpl = SOURCES[src].url;
    const get = (z, x, y) => fetch(tpl.replace('{z}', z).replace('{x}', x).replace('{y}', y), { referrerPolicy: TILE_OPTS.referrerPolicy })
      .then(r => (r.ok ? r.arrayBuffer() : null));
    let ok = false;
    try {
      const [a, b] = await Promise.all([get(0, 0, 0), get(1, 1, 0)]);
      const ua = a && new Uint8Array(a), ub = b && new Uint8Array(b);
      ok = !!(ua && ub) && (ua.length !== ub.length || ua.some((v, i) => v !== ub[i]));
    } catch (e) { ok = false; }
    if (!ok) console.warn(`Field Console: ${SOURCES[src].name} tiles refused or a placeholder; not used`);
    return (this._usable[src] = ok);
  }
  // the source a base uses: the first whose check passes (Map: OSM, else Esri); null hides the button
  async _resolve(name) {
    this._src = this._src || {};
    if (name in this._src) return this._src[name];
    let found = null;
    for (const src of BASES[name]) if (await this._probe(src)) { found = src; break; }
    this._src[name] = found;
    const btn = this.shadowRoot.querySelector(`[data-base="${name}"]`);
    if (btn) {
      btn.hidden = !found;   // only bases whose check failed are hidden
      if (found) btn.title = this.t('console.base.via', { provider: SOURCES[found].name });
    }
    if (found) console.info(`Field Console: ${name} layer = ${SOURCES[found].name}`);
    return found;
  }

  // auto: chosen by the console (no area file here), not by the operator; Fields comes back by
  // itself when an area file matches the devices (FR-067)
  _setBase(name, auto = false) {
    this._wantBase = name;
    if (name !== 'fields' && !(this._src && name in this._src)) {
      // decide once, then come back (unless another layer was picked meanwhile)
      this._resolve(name).then(() => { if (this._wantBase === name) this._setBase(name, auto); });
      return;
    }
    if (name !== 'fields' && !this._src[name]) {
      const btn = this.shadowRoot.querySelector(`[data-base="${name}"]`); if (btn) btn.hidden = true;
      if (this.S.base !== 'fields' || !auto) this._setBase('fields');
      if (!auto) { const n = this.$('map-note'); n.textContent = this.t('console.tiles_unavailable'); n.dataset.kind = 'tiles'; n.hidden = false; }
      return;
    }
    const L = this.L;
    if (this._tile) { this.map.removeLayer(this._tile); this._tile = null; }
    this.S.base = name; this._autoBase = auto;
    const c = this.map.getContainer();
    c.classList.toggle('tiles', name !== 'fields');
    c.classList.toggle('sat', name === 'sat');
    this.shadowRoot.querySelectorAll('[data-base]').forEach(b => b.setAttribute('aria-pressed', String(b.dataset.base === name)));
    this._tileOk = false;
    if (name === 'fields') { this.$('map-note').hidden = true; this._areaNote(); return; }
    const def = SOURCES[this._src[name]];
    let ok = 0, err = 0;
    this._tile = L.tileLayer(def.url, { ...TILE_OPTS, ...def.opts });
    this._tile.on('tileload', () => { ok++; this._tileOk = true; this.$('map-note').hidden = true; });
    this._tile.on('tileerror', e => {
      if (e.tile) e.tile.style.visibility = 'hidden';   // never a wall of error tiles
      err++;
      if (err >= 4 && ok === 0 && this.S.base === name) {
        this._setBase('fields');   // first: switching to Fields hides the note
        this.$('map-note').textContent = this.t('console.tiles_unavailable') + (this.AREA ? '' : ' ' + this.t('console.no_area'));
        this.$('map-note').dataset.kind = 'tiles';
        this.$('map-note').hidden = false;
      }
    });
    this._tile.addTo(this.map); this._tile.bringToBack();
  }

  _hqLatLng() {
    const el = this._hqCtl.getContainer(), mr = this.map.getContainer().getBoundingClientRect(), r = el.getBoundingClientRect();
    return this.map.containerPointToLatLng([r.left - mr.left + r.width / 2, r.bottom - mr.top]);
  }

  _icon({ id, shape, ring, sel, label, badge, stale, ign }) {
    let body;
    if (shape === 'an' || shape === 'gw') body = '<rect class="body" x="-7" y="-7" width="14" height="14"/>';
    else if (shape === 'r') body = '<path class="body" d="M0 -8 L8 0 L0 8 L-8 0Z"/>';
    else if (shape === 'mule') body = '<path class="body" d="M0 -9 L8 6 L-8 6Z"/>';
    else if (shape === 'mobile') body = '<path class="body" d="M0 -7 L6 5 L-6 5Z"/>';
    else body = '<circle class="body" r="5"/>';
    const b = badge > 0 ? `<span class="db">${badge > 99 ? '99+' : badge}</span>` : '';
    const html = `<svg width="36" height="36" viewBox="-18 -18 36 36">${sel ? '<circle class="halo" r="16"/>' : ''}<circle class="ring ${ring}" r="10.5"/>${body}</svg><span class="dl${shape === 'gw' ? ' below' : ''}" dir="auto">${esc(label || id)}</span>${b}`;
    const rep = shape === 'an' || shape === 'r' || shape === 'gw';
    return this.L.divIcon({ className: 'dev-icon' + (rep ? ' rep' : '') + (shape === 'mule' ? ' mule' : '') + (stale ? ' stale' : '') + (ign ? ' ign' : ''), html, iconSize: [0, 0], iconAnchor: [0, 0] });
  }

  // ----- the model the view draws: whatever the source returns -----
  _model() {
    const allDev = this.source.devices(), allTags = this.source.tags(), byId = {};
    for (const d of allDev) byId[d.id] = d;
    for (const g of allTags) byId[g.key] = g;
    // ignored ids (SCRUM-50) are hidden in the console only, unless "show ignored" is on
    const hasIgnored = allDev.some(d => d.ignored) || allTags.some(g => g.ignored);
    const show = x => this.S.showIgnored || !x.ignored;
    const devices = allDev.filter(show), tags = allTags.filter(show);
    if (this.S.selected && byId[this.S.selected] && !show(byId[this.S.selected])) this.S.selected = null;
    return { devices, tags, byId, hasIgnored };
  }
  // what the console shows for an id: the display name when there is one (SCRUM-50)
  _name(d) { return (d && (d.name || d.label)) || (d && (d.key ? d.key : d.id)) || ''; }
  _pos(id) {
    const d = this._m && this._m.byId[id];
    return d && d.lat !== null && d.lon !== null && d.lat !== undefined ? [d.lat, d.lon] : null;
  }
  _kindName(k) { const K = this.source.ctx.catalog.kinds[k]; return this.t((K && K.name_key) || `kind.${k}`); }
  _routeText(ids, plain) {
    if (!ids || !ids.length) return '—';
    const by = (this._m && this._m.byId) || {};
    const name = x => (x === 'gateway' ? this.t('console.kind.gateway') : (by[x] && by[x].name) || x);
    return ids.map((x, i) => (i === 0 && !plain ? `<b>${esc(name(x))}</b>` : esc(name(x)))).join(' › ');
  }
  _fmt() {
    return {
      ago: ms => (ms ? this.t('console.ago', { t: iso(this._durS((this.source.now() - ms) / 1000)) }) : '—'),
      latlon: d => (d.lat === null || d.lon === null ? this.t('console.status.nopos') : iso(`${d.lat.toFixed(6)}, ${d.lon.toFixed(6)}`)),
      route: ids => `<span class="ltr">${this._routeText(ids)}</span>`,
      kindName: k => this._kindName(k),
    };
  }
  _durS(s) { return s < 60 ? `${Math.round(s)} s` : s < 3600 ? `${Math.floor(s / 60)}m ${String(Math.floor(s % 60)).padStart(2, '0')}s` : `${Math.floor(s / 3600)}h ${String(Math.floor(s / 60) % 60).padStart(2, '0')}m`; }

  // ----- render loop -----
  _loop() {
    clearInterval(this._timer); clearInterval(this._clockTimer);
    if (this.source.animated) {
      let last = performance.now(), acc = 0, slow = 0;
      const frame = now => {
        if (!this.isConnected) { this._raf = null; return; }
        const dt = Math.min(0.25, (now - last) / 1000); last = now;
        this.source.tick(dt);
        this._m = this._model();
        this._renderMap(); this._animate(now);
        acc += dt; slow += dt;
        if (acc > 0.4) { acc = 0; this._renderKpis(); this._renderDetail(); this._renderLog(); this._renderTour(); this.$('clock').textContent = this.source.controls.clock(); }
        if (slow > 1.2) { slow = 0; this._renderTable(); }
        this._raf = requestAnimationFrame(frame);
      };
      if (!this._raf) this._raf = requestAnimationFrame(frame);
    } else {
      this._timer = setInterval(() => this._render(), 15000);       // stale rings change with time
      this._clockTimer = setInterval(() => { this.$('clock').textContent = hms(new Date()); }, 1000);
    }
  }
  _schedule() {
    if (!this._ready || this._pending || this.source.animated) return;
    this._pending = true;
    setTimeout(() => { this._pending = false; this._render(); }, 400);
  }
  _render() {
    if (!this._ready) return;
    this._m = this._model();
    this._renderLegend();
    this._renderMap();
    this._renderKpis();
    this._renderDetail();
    this._renderEdit();
    this._renderLog();
    this._renderTable();
    if (this.source.controls) { this._renderTour(); this.$('clock').textContent = this.source.controls.clock(); }
  }

  _renderMap() {
    const L = this.L, m = this._m, seen = new Set(), seenTags = new Set();
    for (const n of m.devices) {
      if (n.lat === null || n.lon === null) continue;
      seen.add(n.id);
      const sel = this.S.selected === n.id, badge = n.badge || 0, stale = !!n.stale;
      const label = n.name || n.label, ign = !!n.ignored;
      const sig = `${n.ring}|${n.shape}|${sel}|${badge}|${label || ''}|${stale}|${ign}`;
      let mk = this._markers[n.id];
      if (!mk) {
        mk = L.marker([n.lat, n.lon], { icon: this._icon({ id: n.id, shape: n.shape, ring: n.ring, sel, label, badge, stale, ign }), title: `${label || n.id}${label && label !== n.id ? ` (${n.id})` : ''} · ${this._kindName(n.kind)}`, riseOnHover: true }).addTo(this.gDevs);
        mk.on('click', () => this._select(n.id));
        mk.on('keypress', e => { if (e.originalEvent.key === 'Enter') this._select(n.id); });
        mk._sig = sig; this._markers[n.id] = mk;
      } else {
        const p = mk.getLatLng();
        if (p.lat !== n.lat || p.lng !== n.lon) mk.setLatLng([n.lat, n.lon]);
        if (mk._sig !== sig) { mk._sig = sig; mk.setIcon(this._icon({ id: n.id, shape: n.shape, ring: n.ring, sel, label, badge, stale, ign })); }
      }
    }
    for (const id of Object.keys(this._markers)) if (!seen.has(id)) { this.gDevs.removeLayer(this._markers[id]); delete this._markers[id]; }
    // links (433 MHz), coverage circles
    const seenL = new Set();
    for (const ln of this.source.links()) {
      seenL.add(ln.id);
      let p = this._links[ln.id];
      if (!p) { p = this._links[ln.id] = L.polyline([ln.a, ln.b], { className: ln.cls, interactive: false }).addTo(this.gLinks); p._cls = ln.cls; }
      else { p.setLatLngs([ln.a, ln.b]); if (p._cls !== ln.cls) { p._cls = ln.cls; p.getElement() && p.getElement().setAttribute('class', ln.cls); } }
    }
    for (const id of Object.keys(this._links)) if (!seenL.has(id)) { this.gLinks.removeLayer(this._links[id]); delete this._links[id]; }
    const seenC = new Set();
    for (const c of this.source.coverage()) {
      seenC.add(c.id);
      let k = this._cov[c.id];
      if (!k) k = this._cov[c.id] = L.circle(c.at, { radius: c.r, className: 'cov915', interactive: false }).addTo(this.gCov);
      else { k.setLatLng(c.at); if (k.getRadius() !== c.r) k.setRadius(c.r); }
    }
    for (const id of Object.keys(this._cov)) if (!seenC.has(id)) { this.gCov.removeLayer(this._cov[id]); delete this._cov[id]; }
    // tags (SCRUM-61): hexagon + name, accuracy circle, dashed line to the node that heard it last.
    // A tag's position is its hearing node's (contract 3.5): such tags are fanned out around the
    // node in screen pixels, the dashed link drawn in the tag's own icon (same at every zoom).
    const offs = {}, fan = {};
    for (const g of m.tags) {
      const h = g.heardBy && this._pos(g.heardBy);
      if (h && g.lat !== null && g.lon !== null && distM(h, [g.lat, g.lon]) < TAG_NEAR_M) (fan[g.heardBy] = fan[g.heardBy] || []).push(g.key);
    }
    // a column left of the node (labels end at the tag), then one right of it below the node's label
    for (const keys of Object.values(fan)) {
      const left = keys.sort().slice(0, TAG_COL), right = keys.slice(TAG_COL);
      left.forEach((k, i) => { offs[k] = [-TAG_DX, Math.round((i - (left.length - 1) / 2) * TAG_DY)]; });
      right.forEach((k, i) => { offs[k] = [TAG_DX, TAG_DY + i * TAG_DY]; });
    }
    for (const g of m.tags) {
      if (g.lat === null || g.lon === null) continue;
      const key = g.key; seenTags.add(key);
      const sel = this.S.selected === key, stale = !!g.stale, ign = !!g.ignored, label = g.name || g.id;
      const cls = base => base + (sel ? ' sel' : '') + (stale ? ' stale' : '') + (ign ? ' ign' : '');
      const heard = g.heardBy ? this._pos(g.heardBy) : null, off = offs[key] || null;
      const line = heard && !off ? [heard, [g.lat, g.lon]] : [];
      const sig = `${sel}|${stale}|${ign}|${label}|${off}`;
      let ly = this._tagLayers[key];
      if (!ly) {
        const circ = L.circle([g.lat, g.lon], { radius: Math.max(g.acc || 0, 1), className: cls('tagcirc'), interactive: false }).addTo(this.gTags);
        const ln = L.polyline(line, { className: cls('tagline'), interactive: false }).addTo(this.gTags);
        const dot = L.marker([g.lat, g.lon], { icon: this._tagIcon(label, cls, sel, off), title: `${label}${label !== g.id ? ` (tag:${g.id})` : ''}`, keyboard: false, riseOnHover: true }).addTo(this.gTags);
        dot.on('click', () => this._select(key));
        ly = this._tagLayers[key] = { circ, dot, ln, sig };
      } else {
        ly.circ.setLatLng([g.lat, g.lon]); ly.circ.setRadius(Math.max(g.acc || 0, 1)); ly.dot.setLatLng([g.lat, g.lon]);
        ly.ln.setLatLngs(line);   // follows a handover to another node
        if (ly.sig !== sig) {
          ly.sig = sig;
          ly.dot.setIcon(this._tagIcon(label, cls, sel, off));
          for (const [layer, base] of [[ly.circ, 'tagcirc'], [ly.ln, 'tagline']]) { const el = layer.getElement(); if (el) el.setAttribute('class', cls(base)); }
        }
      }
    }
    for (const k of Object.keys(this._tagLayers)) if (!seenTags.has(k)) { const ly = this._tagLayers[k]; for (const x of [ly.circ, ly.dot, ly.ln]) this.gTags.removeLayer(x); delete this._tagLayers[k]; }
    this._frame(m);
    this._drawRings();
    this._updateMapBadge();
    this._drawUplinks();
    this._drawPath();
  }

  // inline SVG, no image or font file: works offline (SCRUM-61)
  // off: [dx, dy] px from the hearing node, with a dashed link to it (tags at their node's position)
  _tagIcon(label, cls, sel, off) {
    const [dx, dy] = off || [0, 0];
    const link = off ? `<line class="tlink" x1="0" y1="0" x2="${dx}" y2="${dy}"/>` : '';
    const html = `<svg width="22" height="22" viewBox="-11 -11 22 22">${link}<g transform="translate(${dx} ${dy})">${sel ? '<circle class="halo" r="10"/>' : ''}<path class="tbody" d="${TAG_HEX}"/><circle class="tdot" r="1.8"/></g></svg>`
      + `<span class="tl" dir="auto" style="transform:translate(${dx < 0 ? `calc(${dx}px - 100% - 18px)` : `${dx}px`}, ${dy}px)">${esc(label)}</span>`;
    return this.L.divIcon({ className: cls('tag-mk'), html, iconSize: [0, 0], iconAnchor: [0, 0] });
  }

  // a sink's uplink to the HQ box: USB (solid, always) or LTE-M (dashed, while uploading)
  _drawUplinks() {
    if (!this._m || !this._hqCtl) return;
    const hq = this._hqLatLng(), seen = new Set();
    let flashing = false;
    for (const u of this.source.uplinks()) {
      const p = this._pos(u.id); if (!p) continue;
      seen.add(u.id);
      const cls = u.type === 'lte' ? 'lteline' : 'usbline';
      let ln = this._up[u.id];
      if (!ln) ln = this._up[u.id] = this.L.polyline([p, hq], { className: cls, interactive: false }).addTo(this.gUp);
      ln.setLatLngs(u.active ? [p, hq] : []);
      if (u.type === 'lte' && u.active) flashing = true;
    }
    for (const id of Object.keys(this._up)) if (!seen.has(id)) { this.gUp.removeLayer(this._up[id]); delete this._up[id]; }
    if (this.source.animated) this._hqCtl.getContainer().classList.toggle('flash', flashing);
    const hc = this.shadowRoot.getElementById('hq-count');
    if (hc) hc.textContent = this.source.hqCount();
  }

  _drawPath() {
    if (!this._m) return;
    const sel = this._m.byId[this.S.selected];
    const ids = sel ? sel.route || [] : [];
    const pts = ids.map(id => (id === 'HQ' ? (this._hqCtl ? (q => [q.lat, q.lng])(this._hqLatLng()) : null) : this._pos(id))).filter(Boolean);
    const key = pts.map(p => p.map(n => n.toFixed(5)).join(',')).join(';');
    if (key === this._pathKey) return;
    this._pathKey = key;
    this.pathLine.setLatLngs(pts.length > 1 ? pts : []);
    if (pts.length > 1) this.pathLine.bringToFront();   // links and uplink lines are drawn later
  }

  _renderKpis() {
    const list = this.source.kpis(), box = this.$('kpis');
    const ids = list.map(k => k.id).join(',');
    if (box.dataset.ids !== ids) {
      box.dataset.ids = ids;
      box.innerHTML = list.map(k => `<div class="kpi" id="k-${esc(k.id)}"><span class="k"></span><span class="v">–</span><span class="s">–</span></div>`).join('');
    }
    for (const k of list) {
      const e = this.$(`k-${k.id}`);
      e.querySelector('.k').textContent = k.label; e.querySelector('.v').textContent = k.value; e.querySelector('.s').textContent = k.sub; e.dataset.state = k.state || '';
    }
  }

  _renderDetail() {
    const d = this._m.byId[this.S.selected];
    if (!d) {
      if (this._sig.detail === 'none' + this.lang) return;
      this._sig.detail = 'none' + this.lang;
      this.$('detail').innerHTML = `<p class="empty">${esc(this.t('console.select'))}</p>`; this.$('d-hint').textContent = '';
      return;
    }
    const v = this.source.detail(d, this._fmt());
    const title = d.name || (d.key ? `tag:${d.id}` : d.label || d.id);
    const ign = d.ignored ? ` <span class="chip mute">${esc(this.t('console.names.ignored_chip'))}</span>` : '';
    const html0 = `<div class="dtitle"><div><b dir="auto">${esc(title)}</b>${d.name ? `<span class="idsub">${esc(d.key ? `tag:${d.id}` : d.id)}</span>` : ''} <small>${esc(v.sub)}</small>${ign}</div><span class="chip ${d.chip.cls}">${esc(d.chip.text)}</span></div>`
      + (v.readings.length ? '<div class="sensors">' + v.readings.map(r => {
        const val = r.value === undefined || r.value === null ? '—' : r.dp !== undefined ? Number(r.value).toFixed(r.dp) : Number.isInteger(r.value) ? r.value : Number(r.value).toFixed(2);
        const stCls = r.state && r.state !== 'ok' ? ` ${r.state}` : '';
        const stLbl = r.state === 'failed' ? `<span class="st">${esc(this.t('console.sensor.failed'))}</span>`
          : r.state === 'stale' ? `<span class="st">${esc(this.t('console.sensor.stale', { t: iso(this._durS((r.ageMs || 0) / 1000)) }))}</span>`
          : r.state === 'never' ? `<span class="st">${esc(this.t('console.sensor.never'))}</span>` : '';
        return `<div class="sensor${stCls}"><span class="n">${esc(r.label)}</span><span class="val">${esc(val)}<small>${esc(r.unit)}</small></span>${stLbl}${spark(r.hist)}</div>`;
      }).join('') + '</div>' : '')
      + '<dl class="facts">' + v.facts.map(([a, b]) => `<dt>${esc(a)}</dt><dd>${b}</dd>`).join('') + '</dl>';
    if (html0 === this._sig.detail) return;
    this._sig.detail = html0;
    this.$('detail').innerHTML = html0;
    this.$('d-hint').textContent = v.hint;
  }

  // ----- rename / ignore / reset numbering (SCRUM-50) through the source (HA scripts) -----
  _editable(d) { return !!(this.source.canEditNames && d && (d.key || (d.kind !== 'gateway' && d.inRegistry !== false))); }
  _renderEdit() {
    const box = this.$('edit'); if (!box) return;
    const d = this._m.byId[this.S.selected];
    if (!this._editable(d)) { box.hidden = true; this._editKey = ''; return; }
    const key = `${this.S.selected}|${d.name || ''}|${!!d.ignored}|${this.lang}`;
    // never rebuild under the operator's hands: the form stays while it has focus or a save runs
    if (key === this._editKey || this._saving || box.contains(this.shadowRoot.activeElement)) return;
    this._editKey = key;
    box.hidden = false;
    box.innerHTML = `<form novalidate><label>${esc(this.t('console.names.name'))}<input type="text" id="ed-name" maxlength="64" dir="auto" autocomplete="off" value="${esc(d.name || '')}"></label>`
      + `<label><input type="checkbox" id="ed-ign"${d.ignored ? ' checked' : ''}>${esc(this.t('console.names.ignore'))}</label>`
      + `<button type="submit" class="primary" id="ed-save">${esc(this.t('console.names.save'))}</button><span class="msg" id="ed-msg" role="status"></span></form>`;
  }
  async _saveName() {
    const d = this._m.byId[this.S.selected]; if (!this._editable(d) || this._saving) return;
    const input = this.$('ed-name'), msg = this.$('ed-msg'), kind = d.key ? 'tag' : 'node';
    const name = input.value.trim(), ignored = this.$('ed-ign').checked;
    const say = (text, cls) => { msg.textContent = text; msg.className = `msg ${cls || ''}`; };
    // the same rule as the names store (ha/scripts/solaris_names.py): 1-32 characters
    const bad = !name ? 'console.names.err_empty' : [...name].length > 32 ? 'console.names.err_long' : null;
    input.setAttribute('aria-invalid', String(!!bad));
    if (bad) { say(this.t(bad), 'err'); input.focus(); return; }
    this._saving = true; this.$('ed-save').disabled = true; say(this.t('console.names.saving'));
    try {
      let r = { ok: true };
      if (name !== (d.name || '')) r = await this.source.names('set', { kind, item_id: d.id, name });
      if (r.ok && ignored !== !!d.ignored) r = await this.source.names('ignore', { kind, item_id: d.id, ignored });
      if (r.ok) say(this.t('console.names.saved'), 'ok');
      else say(this.t('console.names.err_server', { error: r.error || '?' }), 'err');
    } finally {
      this._saving = false;
      const b = this.$('ed-save'); if (b) b.disabled = false;
      this._editKey = '';    // show the stored name once HA has it
    }
  }
  async _resetNames() {
    if (!window.confirm(this.t('console.names.reset_confirm'))) return;
    const note = this.$('names-note'), b = this.$('names-reset');
    b.disabled = true; note.textContent = this.t('console.names.saving');
    try {
      const r = await this.source.names('reset', {});
      note.textContent = r.ok ? this.t('console.names.reset_done', { n: (r.removed || []).length }) : this.t('console.names.err_server', { error: r.error || '?' });
    } finally { b.disabled = false; this._editKey = ''; }
  }

  _renderTable() {
    const m = this._m, f = this.S.filter, t = k => this.t(k), cols = this.source.columns;
    const withTags = this.source.filters.includes('tags');
    const rows = [...m.devices.filter(d => d.list !== false), ...(withTags ? m.tags.map(g => ({ ...g, isTag: true })) : [])].filter(d =>
      f === 'all' || (f === 'fixed' && !d.isTag && !d.mobile && !d.infra) || (f === 'mobile' && !d.isTag && d.mobile) ||
      (f === 'infra' && !d.isTag && d.infra) || (f === 'tags' && d.isTag) ||
      (f === 'attn' && !d.isTag && (['crit', 'warn'].includes(d.chip.cls) || (d.battery !== null && d.battery !== undefined && d.battery < 20))));
    const now = this.source.now();
    const cell = (d, c) => {
      switch (c) {
        case 'id': {
          const id = d.isTag ? `tag:${d.id}` : d.label || d.id;
          return d.name ? `<td><span dir="auto">${esc(d.name)}</span><span class="idsub">${esc(id)}</span></td>` : `<td class="mono ltr">${esc(id)}</td>`;
        }
        case 'type': return `<td>${esc(d.isTag ? t('console.kind.tag') : this._kindName(d.kind))}</td>`;
        case 'mobility': return `<td>${esc(t(d.isTag ? 'console.mobility.tag' : d.mobile ? 'console.mobility.mobile' : 'console.mobility.fixed'))}</td>`;
        case 'status': return `<td><span class="chip ${d.chip.cls}">${esc(d.chip.text)}</span></td>`;
        case 'last': { const ms = d.isTag ? (d.updated || d.time) : d.lastRx; return `<td class="mono">${d.noLast || !ms ? '—' : esc(this.t('console.ago', { t: iso(this._durS((now - ms) / 1000)) }))}</td>`; }
        case 'route': return `<td class="mono"><span class="ltr">${this._routeText(d.route || [], true)}</span></td>`;
        case 'rssi': return `<td class="num">${d.rssi === null || d.rssi === undefined ? '—' : esc(Math.round(d.rssi))}</td>`;
        case 'queue': return `<td class="num">${d.queue ?? '—'}</td>`;
        case 'delivered': return `<td class="num">${d.delivered === undefined ? '—' : esc(d.delivered.toLocaleString())}</td>`;
        case 'tags': return `<td class="num">${d.isTag ? '—' : (d.tagsHeard || []).length}</td>`;
        case 'battery': {
          const b = d.isTag ? null : d.battery;
          if (b === null || b === undefined) return `<td><span class="mono">${esc(d.batteryNote || '—')}</span></td>`;
          return `<td><span class="bat${b < 20 ? ' low' : ''}"><i style="width:${Math.max(2, b * 0.3).toFixed(0)}px"></i></span><span class="mono">${b.toFixed(0)}%</span></td>`;
        }
        default: return '<td></td>';
      }
    };
    const html = rows.map(d => {
      const key = d.isTag ? d.key : d.id;
      return `<tr data-id="${esc(key)}" tabindex="0" class="${this.S.selected === key ? 'sel' : ''}${d.ignored ? ' ign' : ''}">${cols.map(c => cell(d, c)).join('')}</tr>`;
    }).join('');
    if (html === this._sig.table) return;
    this._sig.table = html;
    this.$('rows').innerHTML = html;
  }

  _select(id, pan, keep) {
    this.S.selected = this.S.selected === id && !pan && !keep ? null : id;
    if (pan) { const p = this._pos(id); if (p) this.map.panTo(p); }
    this._sig.table = ''; this._sig.detail = ''; this._pathKey = '';
    this._render();
  }

  _renderLog() {
    const src = this.source, rows = src.log();
    const key = `${this.lang}|${src.logKey ? src.logKey() : rows.length + '|' + (rows[0] ? rows[0].t : 0) + '|' + src.logCount()}`;
    if (key === this._sig.log) return;
    this._sig.log = key;
    this.$('log').innerHTML = rows.length ? rows.map(r => {
      const badges = (r.badges || []).map(([cls, text]) => `<span class="sf${cls ? ' ' + cls : ''}">${esc(text)}</span>`).join('');
      const route = this._routeText(r.route);
      return `<div class="logrow"><span class="t">${hms(new Date(r.t))}</span><span>${esc(r.type)}</span><span class="p" title="${esc(this._routeText(r.route, true).replace(/&[^;]+;/g, ' '))}">${route}${r.value ? ` · ${esc(r.value)}` : ''}</span><span class="r">${badges}${r.right ? `<span class="ltr">${esc(r.right)}</span>` : ''}</span></div>`;
    }).join('') : `<p class="empty">${esc(this.t('console.log_empty'))}</p>`;
    this.$('log-count').textContent = src.logCount();
  }

  _renderTour(full) {
    const C = this.source.controls; if (!C) return;
    const v = C.tour();
    this.$('tour').hidden = !v;
    if (!v) return;
    const key = JSON.stringify(v) + this.lang;
    if (key === this._sig.tour && !full) return;
    this._sig.tour = key;
    this.$('tour-dots').innerHTML = Array.from({ length: v.n }, (_, k) => `<i class="${k < v.i ? 'done' : k === v.i ? 'now' : ''}"></i>`).join('');
    this.$('tour-step').textContent = v.step;
    this.$('tour-title').textContent = v.title;
    this.$('tour-desc').innerHTML = v.desc;           // scenario text; values are escaped by the source
    this.$('tour-points').innerHTML = v.points.map(p => `<li>${p}</li>`).join('');
    this.$('tour-live').innerHTML = v.live.map(l => `<span>${esc(l)}</span>`).join('');
    this.$('tour-chip').className = `chip ${v.chip.cls}`; this.$('tour-chip').textContent = v.chip.text;
    this.$('tour-next').textContent = v.next;
    this.$('tour-back').disabled = v.i <= 0;
    this.$('tour-end').hidden = v.i < 0;
  }

  // ----- packets: a dot along a route; the segment to HQ in the uplink's colour -----
  _packet(ev) {
    if (reduceMotion() || !this._m) return;
    if (!this.source.animated) {   // HA: flash the HQ box on every update
      const el = this._hqCtl && this._hqCtl.getContainer();
      if (el) { el.classList.add('flash'); clearTimeout(this._flashT); this._flashT = setTimeout(() => el.classList.remove('flash'), 700); }
    }
    const max = this.source.animated ? 140 : 60;
    if (this._pkts.length > max) return;
    const hq = this._hqLatLng();
    const pts = (ev.route || []).map(id => (id === 'HQ' ? [hq.lat, hq.lng] : this._pos(id))).filter(Boolean);
    if (pts.length < 2) return;
    const toHq = ev.route[ev.route.length - 1] === 'HQ';
    this._pkts.push({ pts, toHq, t0: performance.now(), dur: (ev.dur || 650) * (pts.length - 1), cls: ev.cls, hqCls: ev.hqCls || 'pktusb', m: null });
    if (!this.source.animated && !this._rafP) this._rafP = requestAnimationFrame(now => this._animate(now));
  }
  _animate(now) {
    this._rafP = null;
    this._pkts = this._pkts.filter(p => {
      // rAF's timestamp can be slightly older than the packet's start time: clamp at 0
      const k = Math.max(0, (now - p.t0) / p.dur);
      if (k >= 1) { if (p.m) this.gPkt.removeLayer(p.m); return false; }
      const segs = p.pts.length - 1, f = k * segs, i = Math.min(Math.floor(f), segs - 1), u = f - i;
      const a = p.pts[i], b = p.pts[i + 1], pos = [a[0] + (b[0] - a[0]) * u, a[1] + (b[1] - a[1]) * u];
      const cls = p.toHq && i === segs - 1 ? p.hqCls : p.cls;
      if (!p.m || p.m._cls !== cls) { if (p.m) this.gPkt.removeLayer(p.m); p.m = this.L.circleMarker(pos, { radius: 4.5, className: cls, interactive: false }).addTo(this.gPkt); p.m._cls = cls; }
      else p.m.setLatLng(pos);
      return true;
    });
    if (this._pkts.length && !this.source.animated) this._rafP = requestAnimationFrame(n => this._animate(n));
  }
}

if (!customElements.get('solaris-field-console')) customElements.define('solaris-field-console', SolarisFieldConsole);
