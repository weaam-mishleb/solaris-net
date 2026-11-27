// "Network design (simulated)": the design simulator, unchanged, in a frame (specs/005 US9, FR-051).
// The simulator file is docs/design/mesh-field-console.html, mounted read-only by
// docker/docker-compose.yml at /config/www/solaris_design/ (one copy in the repository). It loads
// its own map library and fonts from the internet, so it needs a connection; the live Field
// Console does not.

const BASE = new URL('.', import.meta.url).href;
const SIMULATOR = '/local/solaris_design/mesh-field-console.html';

class SolarisNetworkDesign extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: 'open' });
    this.shadowRoot.innerHTML = `<style>
      /* HA's panel container has no fixed height: size to the viewport */
      :host { display: flex; flex-direction: column; height: 100vh; height: 100dvh; background: var(--primary-background-color, #EDF0EB); }
      .bar { display: flex; align-items: center; gap: 10px; padding: 6px 12px; font: 13px/1.4 system-ui, sans-serif;
             background: #B0740A; color: #fff; }
      .bar b { font-weight: 600; }
      iframe { flex: 1; width: 100%; border: 0; background: #fff; }
    </style><div class="bar"><span id="menu"></span><span><b id="title">Network design (simulated)</b> · <span id="note"></span></span></div>
    <iframe src="${SIMULATOR}" title="Mesh Field Console simulator (simulated example data)"></iframe>`;
  }

  set hass(h) {
    this._hass = h;
    if (this._menu) this._menu.hass = h;
    else if (customElements.get('ha-menu-button')) {
      this._menu = document.createElement('ha-menu-button');
      this._menu.hass = h; this._menu.narrow = this._narrow; this._menu.hidden = !this._narrow;
      this.shadowRoot.getElementById('menu').appendChild(this._menu);
    }
    const lang = String((h && ((h.locale && h.locale.language) || h.language)) || 'en').toLowerCase().startsWith('he') ? 'he' : 'en';
    if (lang !== this._lang) {
      this._lang = lang;
      this.setAttribute('dir', lang === 'he' ? 'rtl' : 'ltr');
      fetch(BASE + 'i18n.json', { cache: 'no-cache' }).then(r => (r.ok ? r.json() : null)).then(t => {
        if (!t) return;
        const tab = t[lang] || t.en;
        this.shadowRoot.getElementById('title').textContent = tab['console.design_title'];
        this.shadowRoot.getElementById('note').textContent = tab['console.design_note'];
      }).catch(() => {});
    }
  }

  set narrow(v) { this._narrow = v; if (this._menu) { this._menu.narrow = v; this._menu.hidden = !v; } }
}

if (!customElements.get('solaris-network-design')) customElements.define('solaris-network-design', SolarisNetworkDesign);
