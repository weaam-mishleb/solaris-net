// "Polling demo": live view of contract v0.2 polling (DRAFT, PR #53; SCRUM-59).
// Reads only sensor.solaris_poll_state (ha/packages/solaris.yaml, item 9 of the header): one card
// per node that has answered a poll (Online / missed polls / Offline, its last answer) and a
// timeline of the last 15 polls, each node's answer placed by its delay. It writes nothing.
// Data: simulator/tools/poll_feed.py (Yair's fake nodes) on the local dev broker, or the real
// Gateway once polling is on main. Strings: i18n.json, console.poll.*.

const BASE = new URL('.', import.meta.url).href;
const SENSOR = 'sensor.solaris_poll_state';
const COLORS = ['#2F7D5B', '#B0740A', '#3D6FB6', '#A4477A', '#6A5BB5', '#3B8C8C'];

const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const secs = ms => (ms / 1000).toFixed(1);

const CSS = `
  :host { display: block; min-height: 100vh; min-height: 100dvh; font: 14px/1.45 system-ui, sans-serif;
          --bg: #EDF0EB; --card: #FFFFFF; --text: #1E2520; --muted: #5E6A62; --line: #D5DBD3; --track: #E6EAE4;
          --ok: #2F7D5B; --warn: #B0740A; --bad: #B3261E; --bar: #2F5D4A; --bar-text: #FFFFFF;
          background: var(--bg); color: var(--text); }
  :host([data-theme=dark]) { --bg: #141815; --card: #1E2420; --text: #E4E9E4; --muted: #9AA59D; --line: #343C36;
          --track: #2A312C; --ok: #5BBF8E; --warn: #E0A53A; --bad: #F2867E; --bar: #1F3B30; }
  .bar { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; padding: 8px 14px; background: var(--bar); color: var(--bar-text); }
  .bar b { font-weight: 600; font-size: 15px; }
  .draft { font-size: 12px; padding: 2px 8px; border-radius: 10px; background: rgba(255,255,255,.18); }
  main { padding: 14px; display: grid; gap: 14px; max-width: 1100px; }
  .gw { display: flex; gap: 14px; flex-wrap: wrap; align-items: baseline; }
  .gw b { font-size: 15px; }
  .muted { color: var(--muted); }
  .warn { color: var(--warn); font-weight: 600; }
  .cards { display: grid; gap: 12px; grid-template-columns: repeat(auto-fill, minmax(270px, 1fr)); }
  .card { background: var(--card); border: 1px solid var(--line); border-radius: 10px; padding: 12px 14px;
          border-inline-start: 5px solid var(--c); }
  .card.stale { opacity: .6; }
  .head { display: flex; justify-content: space-between; gap: 8px; align-items: baseline; }
  .name { font-weight: 600; font-size: 15px; }
  .chip { font-size: 12px; font-weight: 600; padding: 2px 9px; border-radius: 10px; color: #fff; white-space: nowrap; }
  .chip.ok { background: var(--ok); } .chip.warn { background: var(--warn); } .chip.bad { background: var(--bad); }
  :host([data-theme=dark]) .chip { color: #141815; }
  dl { display: grid; grid-template-columns: auto 1fr; gap: 2px 12px; margin: 8px 0 0; }
  dt { color: var(--muted); } dd { margin: 0; font-variant-numeric: tabular-nums; white-space: nowrap; }
  section { background: var(--card); border: 1px solid var(--line); border-radius: 10px; padding: 12px 14px; }
  h2 { font-size: 15px; margin: 0 0 2px; }
  .row { display: grid; grid-template-columns: 9.5em 1fr minmax(12em, 34%); gap: 10px; align-items: center;
         padding: 5px 0; border-top: 1px solid var(--line); font-variant-numeric: tabular-nums; }
  .row.scale { border-top: 0; font-size: 12px; color: var(--muted); }
  .track { position: relative; height: 18px; background: var(--track); border-radius: 9px; }
  .scale .track { background: none; height: 14px; }
  .tick { position: absolute; top: 0; transform: translateX(-50%); white-space: nowrap; }
  :host([dir=rtl]) .tick { transform: translateX(50%); }
  .dot { position: absolute; top: 3px; width: 12px; height: 12px; margin-inline-start: -6px; border-radius: 50%;
         background: var(--c); border: 1px solid var(--card); }
  .answers { display: flex; flex-wrap: wrap; gap: 4px 10px; font-size: 13px; }
  .answers span::before { content: ''; display: inline-block; width: 8px; height: 8px; border-radius: 50%;
         background: var(--c); margin-inline-end: 4px; }
  .empty { padding: 18px; text-align: center; color: var(--muted); }
  @media (max-width: 640px) { .row { grid-template-columns: 6.5em 1fr; } .row .answers { grid-column: 1 / -1; } }
`;

class SolarisPollDemo extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: 'open' });
    this.shadowRoot.innerHTML = `<style>${CSS}</style><div class="bar"><span id="menu"></span><b id="title"></b>
      <span class="draft" id="draft"></span></div><main id="main"></main>`;
    this.I18N = null;
    this._lang = 'en';
  }

  connectedCallback() { this._tick = setInterval(() => this._render(), 1000); }
  disconnectedCallback() { clearInterval(this._tick); }

  set hass(h) {
    this._hass = h;
    if (this._menu) this._menu.hass = h;
    else if (customElements.get('ha-menu-button')) {
      this._menu = document.createElement('ha-menu-button');
      this._menu.hass = h; this._menu.narrow = this._narrow; this._menu.hidden = !this._narrow;
      this.shadowRoot.getElementById('menu').appendChild(this._menu);
    }
    const dark = h && h.themes ? !!h.themes.darkMode : matchMedia('(prefers-color-scheme: dark)').matches;
    this.setAttribute('data-theme', dark ? 'dark' : 'light');
    const lang = String((h && ((h.locale && h.locale.language) || h.language)) || 'en').toLowerCase().startsWith('he') ? 'he' : 'en';
    if (lang !== this._lang || !this._i18nAsked) {
      this._lang = lang; this._i18nAsked = true;
      this.setAttribute('dir', lang === 'he' ? 'rtl' : 'ltr');
      fetch(BASE + 'i18n.json', { cache: 'no-cache' }).then(r => (r.ok ? r.json() : null))
        .then(t => { if (t) { this.I18N = t; this._render(); } }).catch(() => {});
    }
    const st = h && h.states[SENSOR];
    if (st !== this._state) { this._state = st; this._render(); }
  }

  set narrow(v) { this._narrow = v; if (this._menu) { this._menu.narrow = v; this._menu.hidden = !v; } }

  t(key, vals) {
    const table = (this.I18N && (this.I18N[this._lang] || this.I18N.en)) || {};
    let s = table[key] ?? (this.I18N && this.I18N.en && this.I18N.en[key]) ?? key;
    if (vals) for (const [k, v] of Object.entries(vals)) s = s.split(`{${k}}`).join(String(v));
    return s;
  }

  ago(iso) {
    const s = Math.max(0, Math.round((Date.now() - Date.parse(iso)) / 1000));
    const t = s < 120 ? this.t('console.poll.sec', { n: s }) : this.t('console.poll.min', { n: Math.round(s / 60) });
    return this.t('console.ago', { t });
  }

  clock(iso) {
    const d = new Date(iso);
    return isNaN(d) ? '' : d.toLocaleTimeString(this._lang === 'he' ? 'he-IL' : 'en-GB', { hour12: false });
  }

  _render() {
    if (!this.I18N) return;
    const $ = id => this.shadowRoot.getElementById(id);
    $('title').textContent = this.t('console.poll.title');
    $('draft').textContent = this.t('console.poll.draft');
    const st = this._state;
    if (!st) { $('main').innerHTML = `<div class="empty">${esc(this.t('console.poll.no_sensor', { entity: SENSOR }))}</div>`; return; }
    const a = st.attributes || {};
    const gws = Object.entries(a.gateways || {});
    const nodes = a.nodes || {};
    const polls = a.polls || [];
    if (!gws.length && !Object.keys(nodes).length) {
      $('main').innerHTML = `<div class="empty">${esc(this.t('console.poll.no_polls'))}</div>`;
      return;
    }
    const ids = Object.keys(nodes).sort();
    const color = id => COLORS[Math.max(0, ids.indexOf(id)) % COLORS.length];
    const label = id => (nodes[id] && nodes[id].answer && nodes[id].answer.name) || id;
    const stale = gws.length > 0 && gws.every(([, g]) => (Date.now() - Date.parse(g.rx)) / 1000 > 2 * (g.interval_s || 20));
    $('main').innerHTML = this._gateways(gws) + this._cards(ids, nodes, color, label, stale) + this._timeline(polls, ids, color, label);
  }

  _gateways(gws) {
    return gws.map(([id, g]) => {
      const age = (Date.now() - Date.parse(g.rx)) / 1000;
      const next = Math.max(0, Math.round((g.interval_s || 20) - age));
      const late = age > 2 * (g.interval_s || 20);
      return `<div class="gw"><b>${esc(this.t('console.poll.gateway', { id }))}</b>
        <span>${esc(this.t('console.poll.poll_line', { id: g.poll_id, s: g.interval_s }))}</span>
        <span class="muted">${esc(this.t('console.poll.last_poll', { t: this.ago(g.rx) }))}</span>
        ${late ? `<span class="warn">${esc(this.t('console.poll.stopped'))}</span>`
               : `<span class="muted">${esc(this.t('console.poll.next_poll', { n: next }))}</span>`}</div>`;
    }).join('');
  }

  _cards(ids, nodes, color, label, stale) {
    if (!ids.length) return `<div class="empty">${esc(this.t('console.poll.no_nodes'))}</div>`;
    return `<div class="cards">${ids.map(id => {
      const n = nodes[id], ans = n.answer || {};
      const [cls, chip] = n.offline ? ['bad', this.t('console.poll.offline')]
        : n.missed > 0 ? ['warn', this.t('console.poll.missed', { n: n.missed })] : ['ok', this.t('console.poll.online')];
      const rows = [
        ['console.poll.delay', ans.response_delay_ms != null ? this.t('console.poll.sec_f', { n: secs(ans.response_delay_ms) }) : '—'],
        ['console.poll.at_gateway', ans.rssi != null ? `${ans.rssi} dBm · ${ans.snr} dB` : '—'],
      ];
      if (ans.node_rssi != null) rows.push(['console.poll.at_node', `${ans.node_rssi} dBm · ${ans.node_snr ?? '—'} dB`]);
      if (ans.percentage != null) rows.push(['console.poll.battery', `${ans.percentage}%`]);
      rows.push(['console.poll.last_answer', n.rx ? `${this.ago(n.rx)} · ${this.t('console.poll.to_poll', { id: n.last_poll_id ?? '—' })}` : '—']);
      return `<div class="card${stale ? ' stale' : ''}" style="--c:${color(id)}">
        <div class="head"><span class="name" dir="auto">${esc(label(id))}</span><span class="chip ${cls}">${esc(chip)}</span></div>
        <div class="muted">${esc(id)}</div>
        <dl>${rows.map(([k, v]) => `<dt>${esc(this.t(k))}</dt><dd>${esc(v)}</dd>`).join('')}</dl></div>`;
    }).join('')}</div>`;
  }

  _timeline(polls, ids, color, label) {
    if (!polls.length) return '';
    const span = Math.max(...polls.map(q => q.interval_s || 20));
    const pos = ms => Math.min(100, Math.max(0, (ms / 1000 / span) * 100));
    const ticks = [0, span / 4, span / 2, (3 * span) / 4, span]
      .map(s => `<span class="tick" style="inset-inline-start:${pos(s * 1000)}%">${esc(this.t('console.poll.sec', { n: Math.round(s) }))}</span>`).join('');
    const newest = polls[polls.length - 1];
    const rows = polls.slice().reverse().map(q => {
      const waiting = q === newest && (Date.now() - Date.parse(q.sent_ts)) / 1000 < (q.interval_s || 20);
      const dots = Object.entries(q.answers || {}).map(([id, x]) =>
        `<span class="dot" style="--c:${color(id)};inset-inline-start:${pos(x.delay_ms)}%" title="${esc(label(id))} ${secs(x.delay_ms)} s"></span>`).join('');
      const text = ids.map(id => {
        const x = (q.answers || {})[id];
        const v = x ? this.t('console.poll.sec_f', { n: secs(x.delay_ms) }) : this.t(waiting ? 'console.poll.waiting' : 'console.poll.no_answer');
        return `<span style="--c:${color(id)}" dir="auto">${esc(label(id))}: ${esc(v)}</span>`;
      }).join('');
      return `<div class="row"><span>#${esc(q.poll_id)} <span class="muted">${esc(this.clock(q.sent_ts))}</span></span>
        <div class="track">${dots}</div><div class="answers">${text}</div></div>`;
    }).join('');
    return `<section><h2>${esc(this.t('console.poll.timeline'))}</h2>
      <div class="muted">${esc(this.t('console.poll.timeline_note'))}</div>
      <div class="row scale"><span></span><div class="track">${ticks}</div><span></span></div>${rows}</section>`;
  }
}

if (!customElements.get('solaris-poll-demo')) customElements.define('solaris-poll-demo', SolarisPollDemo);
