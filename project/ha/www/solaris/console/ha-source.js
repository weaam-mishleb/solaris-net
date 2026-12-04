// HaSource: the Field Console's live data source, read from the `hass` object Home Assistant gives
// every panel (specs/005 US9, data-model §11). It never talks to the broker: node and tag devices
// are found by their identifiers `solaris_<device_id>` / `solaris_tag:<tag_id>`, the registry is
// sensor.solaris_node_registry, KPIs are sensor.solaris_kpi_<field>, the report interval of a kind
// is input_number.solaris_interval_<kind>_min. Nothing here is configured per node (constitution VII).
//
// Interface (shared with SimSource): start(ctx), stop(), devices(), tags(), kpis(), links(),
// coverage(), uplinks(), log(), area(), now(), on(fn) -> events {type: 'change' | 'packet'}.

const { esc, num, iso, dur, hms, toDate, parseLatLon } = await import(`./util.js${new URL(import.meta.url).search}`);   // same ?v= as this module

const STALE_INTERVALS = 2.5;          // ring turns "stale" after 2.5 report intervals (FR-057)
const LOG_ROWS = 80;                  // ingest log length (FR-056)
const TAG_RECENT_MS = 15 * 60e3;      // "Tags seen" KPI: heard in the last 15 min
const HIST_MS = 6 * 3600e3;           // sparkline history loaded from HA for a reading (US11, FR-085)
const HIST_POINTS = 60;               // ... thinned to this many points, then live values appended
const MAX_TILES = 20;                 // all 20 edge_demo sensor channels in the device panel (FT-01 F03)
// Expected edge_demo sensor channels (edge/docs/field-demo.md): 20 channels per node.
const EDGE_DEMO_CHANNELS = [
  [1, 'Temperature 1', '°C'], [2, 'Humidity 2', '%'], [3, 'Pressure 3', 'hPa'], [4, 'Altitude 4', 'm'],
  [10, 'Voltage 10', 'V'], [11, 'Voltage 11', 'V'], [12, 'Temperature 12', '°C'], [13, 'Temperature 13', '°C'],
  [20, 'Acceleration 20', 'g'], [21, 'Acceleration 21', 'g'], [22, 'Acceleration 22', 'g'],
  [23, 'Angular rate 23', 'deg/s'], [24, 'Angular rate 24', 'deg/s'], [25, 'Angular rate 25', 'deg/s'],
  [26, 'Tilt 26', 'deg'], [27, 'Temperature 27', '°C'],
  [30, 'Magnetic field 30', 'µT'], [31, 'Magnetic field 31', 'µT'], [32, 'Magnetic field 32', 'µT'],
  [33, 'Heading 33', 'deg'],
];
const EDGE_DEMO_IDS = new Set(EDGE_DEMO_CHANNELS.map(c => c[0]));
// a tag not heard for tag_stale_s (profile; default 90 s, SCRUM-61) is faded and left out of the framing
const TAG_STALE_S = 90;
const REGISTRY = 'sensor.solaris_node_registry';
// display names (SCRUM-50): HA's mirror of names.json, {"<kind>:<id>": {name, ignored, ...}}
const NAMES = 'sensor.solaris_names';
const NAME_SCRIPTS = { set: 'solaris_set_name', ignore: 'solaris_set_ignored', reset: 'solaris_names_reset' };
const KPI = id => `sensor.solaris_kpi_${id}`;   // data-model §6
const usable = st => st && st.state !== 'unavailable' && st.state !== 'unknown';

export class HaSource {
  constructor() {
    this.kind = 'ha';
    this.animated = false;
    this.columns = ['id', 'type', 'mobility', 'status', 'last', 'route', 'rssi', 'battery', 'tags'];
    this.filters = ['all', 'fixed', 'mobile', 'infra', 'tags', 'attn'];
    this.controls = null;
    this.canEditNames = true;   // rename / ignore / reset numbering through the HA scripts (SCRUM-50)
    this._fns = new Set();
    this._log = []; this._updates = 0; this._lastUpdate = null;
    this._hist = {}; this._histPending = new Set();
  }

  // ctx: {t, lang, catalog, config}. The view picks the area file from the devices' centre and
  // hands it over with setArea(); the Gateway is the configured one, else the shown area's (FR-067).
  async start(ctx) {
    this.ctx = ctx;
    this.cfgGw = parseLatLon(ctx.config && ctx.config.gateway);
    // profile report interval in seconds (field-test.json: 30): nodes and tags stale after 2.5 of them
    const iv = num(ctx.config && ctx.config.report_interval_s);
    this.ivMin = iv && iv > 0 ? iv / 60 : null;
    const ts = num(ctx.config && ctx.config.tag_stale_s);
    this.tagStaleMs = (ts && ts > 0 ? ts : TAG_STALE_S) * 1000;
    this.gw = this.cfgGw;
    this._area = null;
  }
  setArea(area) {
    this._area = area || null;
    this._syncGateway();
  }
  setUserGateway(ll) {
    this._userGw = ll || null;
    this._syncGateway();
  }
  _syncGateway() {
    const g = this._area && this._area.gateway;
    const gw = this._gwNodePos || this._userGw || this.cfgGw || (g ? [g.lat, g.lon] : null) || this.home();
    if (String(gw) !== String(this.gw)) { this.gw = gw; this._model = null; this._emit({ type: 'change' }); }
  }
  stop() { if (this._unsub) { this._unsub.then(u => u && u()).catch(() => {}); this._unsub = null; } }
  on(fn) { this._fns.add(fn); return () => this._fns.delete(fn); }
  _emit(ev) { for (const f of this._fns) f(ev); }
  now() { return Date.now(); }
  area() { return this._area; }
  gateway() { return this.gw; }
  // HA's home location (Settings → System → General), the last fallback for the map's centre
  home() { const c = this.h && this.h.config; return c && num(c.latitude) !== null && num(c.longitude) !== null ? [num(c.latitude), num(c.longitude)] : null; }
  subtitle() { return this.ctx.t('console.ha.subtitle', { site: iso((this._area && this._area.name) || '—') }); }
  footnote() { return this.ctx.t('console.ha.footnote'); }
  ready() { return !!this.h; }

  // ----- names (SCRUM-50): the operator's HA session runs the HA scripts; no endpoint of our own -----
  // op: set {kind, item_id, name} | ignore {kind, item_id, ignored} | reset {}. Resolves to the
  // script's result {ok, error?, ...}; another console sees the change through sensor.solaris_names.
  async names(op, data) {
    const service = NAME_SCRIPTS[op];
    if (!service || !this.h || !this.h.callWS) return { ok: false, error: 'not connected to Home Assistant' };
    try {
      const r = await this.h.callWS({ type: 'call_service', domain: 'script', service, service_data: data || {}, return_response: true });
      return (r && r.response) || { ok: false, error: 'no response' };
    } catch (e) {
      return { ok: false, error: (e && (e.message || e.code)) || String(e) };
    }
  }
  _names() { const st = this.h && this.h.states[NAMES]; return (st && st.attributes && st.attributes.names) || {}; }

  setHass(h) {
    const first = !this.h;
    this.h = h;
    this._model = null;
    if (first) this._seedLog();
    if (!this._unsub && h && h.connection) {
      this._unsub = h.connection.subscribeEvents(ev => this._onState(ev.data), 'state_changed').catch(() => null);
    }
    this._emit({ type: 'change' });
  }

  // ----- index of Solaris devices and their entities -----
  _index() {
    const h = this.h;
    if (this._ix && this._ix.dev === h.devices && this._ix.ent === h.entities) return this._ix;
    const devs = {};   // HA device id -> {type: 'node'|'tag', id, devName}
    for (const [did, d] of Object.entries(h.devices || {})) {
      let hit = null;
      for (const pair of d.identifiers || []) {
        const ident = String(pair[1] || '');
        if (ident.startsWith('solaris_tag:')) hit = { type: 'tag', id: ident.slice(12) };
        else if (ident.startsWith('solaris_')) hit = { type: 'node', id: ident.slice(8) };
      }
      if (!hit) {   // fallback: the names the HA package gives (data-model §4 and §10)
        const n = String(d.name || ''), m1 = /^Tag ([0-9a-f]{8})$/.exec(n), m2 = /^Solaris ([a-z0-9][a-z0-9_-]{0,31})$/.exec(n);
        if (m1) hit = { type: 'tag', id: m1[1] }; else if (m2) hit = { type: 'node', id: m2[1] };
      }
      if (hit) devs[did] = { ...hit, devName: String(d.name_by_user || d.name || '') };
    }
    const byEntity = {}, items = {};
    for (const e of Object.values(h.entities || {})) {
      const hit = e.device_id && devs[e.device_id];
      if (!hit) continue;
      const domain = e.entity_id.split('.')[0];
      byEntity[e.entity_id] = { type: hit.type, id: hit.id, domain, category: e.entity_category || null, uid: e.unique_id || '' };
      const key = `${hit.type}:${hit.id}`, it = items[key] || (items[key] = { type: hit.type, id: hit.id, devName: hit.devName, sensors: [] });
      if (domain === 'device_tracker') it.tracker = e.entity_id;
      else if (domain === 'binary_sensor') it.online = e.entity_id;
      else if (domain === 'sensor') it.sensors.push(e.entity_id);
    }
    this._ix = { dev: h.devices, ent: h.entities, byEntity, items };
    return this._ix;
  }

  _kind(k) { return this.ctx.catalog.kinds[k] || this.ctx.catalog.kinds.unknown || {}; }

  // ----- the view model (data-model §11) -----
  _build() {
    if (this._model) return this._model;
    const h = this.h, t = this.ctx.t, now = Date.now(), ix = this._index();
    const regState = h.states[REGISTRY];
    const reg = (regState && regState.attributes && regState.attributes.nodes) || {};
    // FT-01 F06: share the exact two HA helpers so HA and Field Console never disagree on stale/offline
    const ivSecSt = h.states['input_number.solaris_report_interval_s'];
    const missedSt = h.states['input_number.solaris_offline_missed_reports'];
    const globalIvSec = (ivSecSt && num(ivSecSt.state)) || (this.ivMin ? this.ivMin * 60 : 30);
    const missedReports = (missedSt && num(missedSt.state)) || 3;
    const staleFactor = Math.min(STALE_INTERVALS, Math.max(1.5, missedReports - 0.5));
    const nodes = [], tags = [], names = this._names();
    const nameOf = (kind, id) => (names[`${kind}:${id}`] || {}).name || null;
    const ignored = (kind, id) => !!(names[`${kind}:${id}`] || {}).ignored;
    const ids = new Set([...Object.keys(reg), ...Object.values(ix.items).filter(i => i.type === 'node').map(i => i.id)]);
    let gwNodePos = null;
    for (const id of ids) {
      const rec = reg[id] || {}, it = ix.items[`node:${id}`] || { sensors: [] };
      const kind = rec.kind || 'unknown', K = this._kind(kind);
      const tr = it.tracker && h.states[it.tracker];
      const lat = tr ? num(tr.attributes.latitude) : null, lon = tr ? num(tr.attributes.longitude) : null;
      const fixAgeS = tr ? num(tr.attributes.fix_age_s) : null;
      const satellites = tr ? num(tr.attributes.satellites) : null;
      if ((id === 'gateway' || id.startsWith('gw-')) && lat !== null && lon !== null) gwNodePos = [lat, lon];
      let battery = null, rssi = num(rec.rssi), snr = num(rec.snr), hops = num(rec.hops), seqNum = num(rec.seq_num);
      let rssiEid = null, snrEid = null;
      const seenBySid = {}, extraReadings = [];
      for (const eid of it.sensors) {
        const st = h.states[eid]; if (!st) continue;
        const meta = ix.byEntity[eid] || {}, dc = st.attributes.device_class, uid = meta.uid || '';
        const suffix = uid.startsWith(`solaris_${id}_`) ? uid.slice(`solaris_${id}_`.length) : '';
        if (suffix === 'battery_percentage' || (dc === 'battery' && !suffix)) { if (usable(st)) battery = num(st.state); continue; }
        if (suffix === 'battery_voltage' || suffix === 'last_seen' || dc === 'timestamp') continue;
        if (suffix === 'rssi' || (dc === 'signal_strength' && !suffix)) { rssiEid = eid; if (usable(st)) rssi = num(st.state); continue; }
        if (suffix === 'snr') { snrEid = eid; if (usable(st)) snr = num(st.state); continue; }
        if (suffix === 'hops') { if (usable(st)) hops = num(st.state); continue; }
        if (suffix === 'seq_num') { if (usable(st)) seqNum = num(st.state); continue; }
        if (st.state === 'unavailable') continue;
        // friendly name = device name + reading; the device name is the display name after a rename
        const fname = String(st.attributes.friendly_name || eid), dn = it.devName;
        const label = dn && fname.startsWith(`${dn} `) ? fname.slice(dn.length + 1) : fname.replace(/^Solaris \S+ /, '');
        const sidAttr = num(st.attributes.sensor_id);
        const sid = sidAttr !== null ? sidAttr : Number((/(\d+)$/.exec(label) || [0, 9999])[1]);
        const inLast = st.attributes.in_last_frame;
        const lastUpdated = toDate(st.last_changed || st.last_updated);
        const val = num(st.state);
        let state = 'ok';
        if (inLast === false) state = 'stale';
        else if (st.state === 'unknown' || val === null) state = 'failed';
        const entry = {
          eid, sid, label, order: sid, value: val, unit: st.attributes.unit_of_measurement || '',
          state, ageMs: lastUpdated ? Math.max(0, now - lastUpdated.getTime()) : null,
          hist: this._hist[eid] ? this._hist[eid].slice() : null,
        };
        if (EDGE_DEMO_IDS.has(sid)) seenBySid[sid] = entry;
        else extraReadings.push(entry);
      }
      const channelsSeen = Object.keys(seenBySid).length;
      const readings = [];
      for (const [sid, label, unit] of EDGE_DEMO_CHANNELS) {
        if (seenBySid[sid]) readings.push(seenBySid[sid]);
        else if (channelsSeen > 0) readings.push({ eid: null, sid, label, order: sid, value: null, unit, state: 'never', ageMs: null, hist: null });
      }
      readings.push(...extraReadings);
      readings.sort((a, b) => a.order - b.order || a.label.localeCompare(b.label));
      const intervalSec = globalIvSec;
      const interval = intervalSec / 60;
      const lastRx = toDate(rec.last_rx) || (tr ? toDate(tr.last_updated) : null);
      const online = it.online && h.states[it.online];
      let status;
      if (rec.offline === true || (!reg[id] && online && online.state === 'off')) status = 'offline';
      else if (intervalSec && lastRx && now - lastRx.getTime() > staleFactor * intervalSec * 1000) status = 'stale';
      else status = 'ok';
      const chip = status === 'offline' ? { cls: 'crit', text: t('console.status.offline') } : status === 'stale' ? { cls: 'warn', text: t('console.status.stale') } : { cls: 'ok', text: t('console.status.ok') };
      const an = rec.an_id || null;
      nodes.push({ id, kind, name: nameOf('node', id), ignored: ignored('node', id), shape: K.shape || 'node', mobile: !!K.mobile, infra: !!K.infra, list: true,
        interval, intervalSec, missedReports, status, chip,
        ring: status === 'offline' ? 'crit' : status === 'stale' ? 'warn' : 'ok',
        lat, lon, fixAgeS, satellites, stale: status !== 'ok',
        battery, rssi, snr, hops, seqNum, rssiEid, snrEid,
        readings, channelsSeen, channelsTotal: EDGE_DEMO_CHANNELS.length,
        lastRx: lastRx ? lastRx.getTime() : null, an, inRegistry: !!reg[id], route: [id, ...(an ? [an] : []), 'gateway', 'HQ'] });
    }
    if (String(gwNodePos) !== String(this._gwNodePos)) {
      this._gwNodePos = gwNodePos;
      this.gw = gwNodePos || this._userGw || this.cfgGw || (this._area && this._area.gateway ? [this._area.gateway.lat, this._area.gateway.lon] : null) || this.home();
    }
    const tagStaleMs = this.tagStaleMs || TAG_STALE_S * 1000;
    for (const it of Object.values(ix.items)) {
      if (it.type !== 'tag') continue;
      const tr = it.tracker && h.states[it.tracker];
      const a = (tr && tr.attributes) || {};
      const path = String(a.path || '').split(' › ').filter(Boolean);
      const heardBy = a.heard_by || null;
      let route = path.length ? path.map(p => (/^tag:/.test(p) ? `tag:${it.id}` : p)) : [`tag:${it.id}`, heardBy, 'gateway'].filter(Boolean);
      if (!route.includes('gateway') && this.gw) route.push('gateway');
      route = [...route, 'HQ'];
      const time = toDate(a.timestamp), updated = tr ? toDate(tr.last_updated) : null;
      const seen = (time || updated) ? (time || updated).getTime() : null;
      const heardByName = heardBy ? nameOf('node', heardBy) : null;
      tags.push({ id: it.id, key: `tag:${it.id}`, name: nameOf('tag', it.id), ignored: ignored('tag', it.id), heardByName, lat: num(a.latitude), lon: num(a.longitude), acc: num(a.gps_accuracy), heardBy,
        stale: seen === null || now - seen > tagStaleMs,
        rssi: num(a.rssi), hops: num(a.hops), timeSource: a.timestamp_source || 'node',
        time: time ? time.getTime() : null, updated: updated ? updated.getTime() : null, route,
        chip: { cls: 'relay', text: heardBy ? t('console.status.heard', { node: heardByName || heardBy }) : t('console.kind.tag') } });
    }
    nodes.sort((a, b) => a.id.localeCompare(b.id)); tags.sort((a, b) => a.id.localeCompare(b.id));
    for (const n of nodes) n.tagsHeard = tags.filter(g => g.heardBy === n.id).map(g => g.id);
    for (const n of nodes) n.tagsHeardNames = tags.filter(g => g.heardBy === n.id).map(g => g.name || g.id);
    const gwPos = this.gw || this.home();
    if (gwPos) nodes.push({ id: 'gateway', kind: 'gateway', shape: 'gw', label: t('console.kind.gateway'), infra: true, list: false, ring: 'ok', chip: { cls: 'ok', text: t('console.status.ok') }, lat: gwPos[0], lon: gwPos[1], route: ['gateway', 'HQ'], tagsHeard: [], readings: [] });
    this._model = { nodes, tags, now };
    return this._model;
  }

  devices() { return this.h ? this._build().nodes : []; }
  tags() { return this.h ? this._build().tags : []; }

  // detail panel content for a device or tag (labels translated, values isolated for RTL)
  detail(d, fmt) {
    const t = this.ctx.t, facts = [];
    if (d.key) {
      facts.push([t('console.fact.id'), `<span class="ltr">${esc(d.id)}</span>`]);
      facts.push([t('console.fact.heard_by'), d.heardBy ? `${d.heardByName ? `<span dir="auto">${esc(d.heardByName)}</span> · ` : ''}<span class="ltr">${esc(d.heardBy)}</span>` : '—']);
      facts.push([t('console.fact.rssi'), d.rssi === null ? '—' : iso(`${d.rssi} dBm`)]);
      facts.push([t('console.fact.time'), d.time ? `${iso(hms(new Date(d.time)))} · ${fmt.ago(d.time)}` : '—']);
      facts.push([t('console.fact.accuracy'), d.acc === null ? '—' : iso(`${d.acc} m`)]);
      if (d.hops !== null) facts.push([t('console.fact.hops'), String(d.hops)]);
      facts.push([t('console.fact.position'), fmt.latlon(d)]);
      facts.push([t('console.fact.route'), fmt.route(d.route)]);
      return { sub: t('console.kind.tag'), hint: t('console.hint_tag'), facts, readings: [] };
    }
    if (d.kind !== 'gateway') facts.push([t('console.fact.id'), `<span class="ltr">${esc(d.id)}</span>`]);
    facts.push([t('console.fact.kind'), esc(fmt.kindName(d.kind))]);
    facts.push([t('console.fact.position'), fmt.latlon(d)]);
    if (d.kind !== 'gateway') {
      if (d.fixAgeS !== null && d.fixAgeS !== undefined) facts.push([t('console.fact.fix_age'), iso(`${Math.round(d.fixAgeS)} s`)]);
      if (d.satellites !== null && d.satellites !== undefined) facts.push([t('console.fact.satellites'), String(d.satellites)]);
      facts.push([t('console.fact.last'), fmt.ago(d.lastRx)]);
      facts.push([t('console.fact.interval'), d.intervalSec ? iso(`${d.intervalSec} s (offline ${d.missedReports || 3}×)`) : '—']);
      facts.push([t('console.fact.route'), fmt.route(d.route)]);
      facts.push([t('console.fact.battery'), d.battery === null ? '—' : iso(`${d.battery}%`)]);
      if (d.rssi !== null && d.rssi !== undefined) facts.push([t('console.fact.rssi'), iso(`${Math.round(d.rssi)} dBm`)]);
      if (d.snr !== null && d.snr !== undefined) facts.push([t('console.fact.snr'), iso(`${Number(d.snr).toFixed(1)} dB`)]);
      if (d.hops !== null && d.hops !== undefined) facts.push([t('console.fact.hops'), String(d.hops)]);
      if (d.seqNum !== null && d.seqNum !== undefined) facts.push([t('console.fact.seq'), String(d.seqNum)]);
      if (d.channelsTotal) facts.push([t('console.fact.channels'), iso(`${d.channelsSeen || 0}/${d.channelsTotal}`)]);
      if (d.an) facts.push([t('console.fact.via'), esc(d.an)]);
      if (d.tagsHeard.length) facts.push([t('console.fact.tags'), `<span dir="auto">${d.tagsHeardNames.map(esc).join(', ')}</span>`]);
    }
    const linkTiles = [];
    if (d.rssiEid && d.rssi !== null) linkTiles.push({ eid: d.rssiEid, label: 'RSSI', value: d.rssi, unit: 'dBm', dp: 0, state: 'ok', hist: this._hist[d.rssiEid] ? this._hist[d.rssiEid].slice() : null });
    if (d.snrEid && d.snr !== null) linkTiles.push({ eid: d.snrEid, label: 'SNR', value: d.snr, unit: 'dB', dp: 1, state: 'ok', hist: this._hist[d.snrEid] ? this._hist[d.snrEid].slice() : null });
    const tiles = [...linkTiles, ...d.readings.slice(0, MAX_TILES)];
    return { sub: `${fmt.kindName(d.kind)} · ${t(d.mobile ? 'console.mobility.mobile' : 'console.mobility.fixed')}`, hint: t('console.hint_node'), facts, readings: this._withHistory(tiles) };
  }

  kpis() {
    const h = this.h, t = (k, v) => this.ctx.t(k, v);
    if (!h) return [];
    const m = this._build(), known = m.nodes.filter(n => n.inRegistry);
    const off = known.filter(n => n.status === 'offline').length, stale = known.filter(n => n.status === 'stale').length;
    const up = known.length - off;   // FR-008's rule: registry records not offline
    const k = id => { const st = h.states[KPI(id)]; return usable(st) ? num(st.state) : null; };
    const waiting = t('console.kpi.waiting');
    // reporting rate at HQ: LOCATION cycles received / expected (kpi-topic.md); not a radio PDR (#29)
    const pdr = k('reporting_rate_pct'), p50 = k('latency_p50_s'), p95 = k('latency_p95_s'), sf = k('store_forward_count');
    const shown = m.tags.filter(g => !g.ignored);   // ignored ids (e.g. foreign BLE devices) are not counted
    const recent = shown.filter(g => (g.time || g.updated) && m.now - (g.time || g.updated) < TAG_RECENT_MS).length;
    const last = this._lastUpdate;
    return [
      { id: 'nodes', label: t('console.kpi.nodes'), value: known.length ? `${up}/${known.length}` : '–',
        sub: known.length ? t('console.kpi.nodes_sub', { stale, offline: off }) : t('console.kpi.nodes_none'),
        state: !known.length ? '' : off === 0 && stale === 0 ? 'ok' : off > 0 ? 'crit' : 'warn' },
      { id: 'delivery', label: t('console.kpi.delivery'), value: pdr === null ? '–' : `${pdr.toFixed(1)}%`,
        sub: pdr === null ? waiting : t('console.kpi.delivery_sub', { received: k('cycles_received') ?? '–', expected: k('cycles_expected') ?? '–' }),
        state: pdr === null ? '' : pdr >= 99 ? 'ok' : pdr >= 97 ? 'warn' : 'crit' },
      { id: 'latency', label: t('console.kpi.latency'), value: p50 === null ? '–' : dur(p50), sub: p50 === null ? waiting : t('console.kpi.latency_sub', { p95: p95 === null ? '–' : dur(p95) }) },
      { id: 'sf', label: t('console.kpi.sf'), value: sf === null ? '–' : String(sf), sub: sf === null ? waiting : t('console.kpi.sf_sub'), state: sf > 0 ? 'warn' : '' },
      { id: 'tags', label: t('console.kpi.tags'), value: String(shown.length), sub: t('console.kpi.tags_sub', { recent }) },
      { id: 'hq', label: t('console.kpi.hq'), value: last ? t('console.ago', { t: dur((m.now - last) / 1000) }) : '–', sub: t('console.kpi.hq_sub', { n: this._updates }) },
    ];
  }
  hqCount() { return this.ctx.t('console.hq_sub', { n: this._updates }); }
  logCount() { return this.ctx.t('console.kpi.hq_sub', { n: this._updates }); }

  // 433 MHz link of each node to its Advanced Node (when the network has them) or the Gateway
  links() {
    const m = this.h ? this._build() : { nodes: [] }, pos = {}, out = [];
    for (const n of m.nodes) if (n.lat !== null && n.lon !== null) pos[n.id] = [n.lat, n.lon];
    for (const n of m.nodes) {
      if (n.kind === 'gateway' || !pos[n.id]) continue;
      const to = (n.an && pos[n.an]) || pos.gateway;
      if (to) out.push({ id: n.id, a: pos[n.id], b: to, cls: 'bb' + (n.status === 'ok' ? '' : ' off') });
    }
    return out;
  }
  coverage() { return []; }
  uplinks() { return this.gw ? [{ id: 'gateway', type: 'usb', active: true }] : []; }
  legend() {
    const kinds = new Set(this.devices().map(n => n.kind));
    const lg = ['node', 'mobile', 'gateway', 'tag', 'tag_stale', 'tagline', 'link433', 'usb'];
    if (kinds.has('an')) lg.push('an', 'lte');   // ready for the full network (FR-060)
    if (kinds.has('r')) lg.push('relay');
    return [...lg, 'chip:warn:stale', 'chip:crit:offline'];
  }
  log() { return this._log; }

  // ----- ingest log: state_changed of Solaris node and tag entities (FR-056) -----
  _row(entityId, st, old, when) {
    const ix = this._index(), hit = ix.byEntity[entityId];
    if (!hit || !st) return null;
    const a = st.attributes || {}, dc = a.device_class;
    let type, value = '', badges = [];
    if (hit.type === 'tag') {
      if (hit.domain !== 'device_tracker' || a.latitude === undefined) return null;
      type = 'TAG'; value = a.rssi !== undefined ? `${a.rssi} dBm` : '';
    } else if (hit.domain === 'device_tracker') {
      if (a.latitude === undefined) return null;
      type = 'LOC';
    } else if (hit.domain === 'binary_sensor') {
      if (st.state !== 'on' && st.state !== 'off') return null;
      if (old && old.state === st.state) return null;
      type = st.state === 'on' ? 'UP' : 'DOWN'; badges = [st.state === 'on' ? ['okb', 'ONLINE'] : ['al', 'OFFLINE']];
    } else if (hit.domain === 'sensor') {
      if (!usable(st)) return null;
      if (dc === 'battery') { type = 'BAT'; value = `${st.state}%`; if (num(st.state) !== null && num(st.state) < 20) badges = [['al', 'LOW']]; }
      else if (dc === 'timestamp') { type = 'SEEN'; }
      else if (dc === 'voltage') return null;   // same message as BAT
      else { type = 'DATA'; value = `${st.state}${a.unit_of_measurement ? ' ' + a.unit_of_measurement : ''}`; }
    } else return null;
    const m = this._build();
    const src = hit.type === 'tag' ? `tag:${hit.id}` : hit.id;
    const item = hit.type === 'tag' ? m.tags.find(g => g.id === hit.id) : m.nodes.find(n => n.id === hit.id);
    const route = item ? item.route : [src, 'gateway', 'HQ'];
    return { t: when.getTime(), type, src, route, value, badges };
  }

  _seedLog() {
    const h = this.h, ix = this._index(), rows = [];
    for (const eid of Object.keys(ix.byEntity)) {
      const st = h.states[eid]; if (!st) continue;
      const r = this._row(eid, st, null, toDate(st.last_updated) || new Date());
      if (r) rows.push(r);
    }
    rows.sort((a, b) => b.t - a.t);
    this._log = rows.slice(0, LOG_ROWS);
    if (rows.length) this._lastUpdate = rows[0].t;
  }

  // ----- sparklines: HA's recorded history of a reading, loaded once when it is first shown -----
  _withHistory(readings) {
    const missing = readings.map(r => r.eid).filter(e => e && !(e in this._hist) && !this._histPending.has(e));
    if (missing.length && this.h && this.h.callWS) {
      missing.forEach(e => this._histPending.add(e));
      this.h.callWS({ type: 'history/history_during_period', start_time: new Date(Date.now() - HIST_MS).toISOString(),
        entity_ids: missing, minimal_response: true, no_attributes: true, significant_changes_only: false })
        .then(res => {
          for (const e of missing) {
            const vals = ((res && res[e]) || []).map(x => num(x.s)).filter(v => v !== null);
            const step = Math.max(1, Math.ceil(vals.length / HIST_POINTS));
            this._hist[e] = vals.filter((_, i) => i % step === 0 || i === vals.length - 1);
          }
        })
        .catch(() => { for (const e of missing) this._hist[e] = []; })
        .finally(() => { missing.forEach(e => this._histPending.delete(e)); this._model = null; this._emit({ type: 'change' }); });
    }
    return readings;
  }

  _onState(data) {
    if (!data || !data.new_state) return;
    this._model = null;
    const hist = this._hist[data.entity_id];
    if (hist) { const v = num(data.new_state.state); if (v !== null) { hist.push(v); if (hist.length > 2 * HIST_POINTS) hist.shift(); } }
    const r = this._row(data.entity_id, data.new_state, data.old_state, new Date());
    if (!r) return;
    this._log.unshift(r);
    if (this._log.length > LOG_ROWS) this._log.length = LOG_ROWS;
    this._updates++; this._lastUpdate = Date.now();
    this._emit({ type: 'packet', route: r.route, cls: r.type === 'TAG' ? 'pkttag' : 'pkt433' });
    this._emit({ type: 'change' });
  }
}
