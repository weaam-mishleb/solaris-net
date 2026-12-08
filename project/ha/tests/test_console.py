"""Field Console (specs/005 US9, task T081). Run from project/:

    python -m pytest -q ha/tests

Checks what can be checked without a browser: vendored files unchanged, no external host at run
time, the site file, the OSM converter, the translations and the panel registration. The page
itself is validated in a browser (quickstart V21-V25).
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import re
import sys
from pathlib import Path

import pytest
import yaml

HERE = Path(__file__).resolve().parent
PROJECT = HERE.parent.parent
WWW = PROJECT / "ha" / "www" / "solaris"
VENDOR = WWW / "vendor"
SIMULATOR_HTML = PROJECT / "docs" / "design" / "mesh-field-console.html"
SIMULATOR_SHA256 = "efefa1ec761f05fb8aec5058be5dc43d9d3e7ea123bdd325f9347db24a5c4e25"   # as received 2026-11-24
MODULES = ("field-console.js", "network-design.js", "console/util.js", "console/fit.js", "console/ha-source.js",
           "console/sim-source.js", "console/osm-area.js", "console/area-store.js")
AREAS = WWW / "areas"
AREA_FILES = sorted(p for p in AREAS.glob("*.json") if p.name != "index.json")
SCENARIOS = sorted((WWW / "console" / "scenarios").glob("*.json"))
# Only the optional online layers may name an outside host (FR-058).
ALLOWED_HOSTS = {"tile.openstreetmap.org", "server.arcgisonline.com", "www.openstreetmap.org", "overpass-api.de",
                 "overpass.kumi.systems"}

spec = importlib.util.spec_from_file_location("fetch_osm_area", PROJECT / "simulator" / "fetch_osm_area.py")
osm = importlib.util.module_from_spec(spec)
sys.modules["fetch_osm_area"] = osm
spec.loader.exec_module(osm)


def test_design_simulator_is_unchanged():
    assert hashlib.sha256(SIMULATOR_HTML.read_bytes()).hexdigest() == SIMULATOR_SHA256


def test_vendor_files_match_manifest():
    listed = {}
    for line in (VENDOR / "MANIFEST.sha256").read_text(encoding="utf-8").splitlines():
        digest, name = line.split("  ", 1)
        listed[name] = digest
    present = {p.relative_to(VENDOR).as_posix() for p in VENDOR.rglob("*") if p.is_file()} - {"MANIFEST.sha256", "README.md"}
    assert present == set(listed), "files added or removed without updating MANIFEST.sha256"
    for name, digest in listed.items():
        assert hashlib.sha256((VENDOR / name).read_bytes()).hexdigest() == digest, name


def test_vendor_versions_are_the_pinned_ones():
    assert "Leaflet 1.9.4" in (VENDOR / "leaflet-1.9.4" / "leaflet.js").read_text(encoding="utf-8")[:300]
    readme = (VENDOR / "README.md").read_text(encoding="utf-8")
    for item in ("| Leaflet | 1.9.4 |", "| IBM Plex Sans | 5.3.0 |", "| IBM Plex Sans Hebrew | 5.3.0 |"):
        assert item in readme
    for fam in ("sans", "sans-condensed", "mono", "sans-hebrew"):
        assert "SIL Open Font License" in (VENDOR / "fonts" / f"OFL-ibm-plex-{fam}.txt").read_text(encoding="utf-8")


@pytest.mark.parametrize("module", MODULES)
def test_modules_load_nothing_from_outside(module):
    text = (WWW / module).read_text(encoding="utf-8")
    hosts = set(re.findall(r"https?://([^/'\"`\s]+)", text))
    assert hosts <= ALLOWED_HOSTS, hosts - ALLOWED_HOSTS
    assert "fonts.googleapis" not in text and "cdnjs" not in text and "unpkg" not in text
    assert "cartocdn" not in text   # CARTO basemaps need an API key since 2026


def test_console_uses_vendored_files_that_exist():
    text = (WWW / "field-console.js").read_text(encoding="utf-8")
    leaflet = re.search(r"const LEAFLET = '([^']+)'", text).group(1)
    assert (WWW / leaflet / "leaflet.js").is_file() and (WWW / leaflet / "leaflet.css").is_file()
    for font in re.findall(r"'(ibm-plex-[a-z-]+-\d00-normal\.woff2)'", text):
        assert (VENDOR / "fonts" / font).is_file(), font


@pytest.mark.parametrize("path", AREA_FILES, ids=lambda p: p.name)
def test_area_files_are_valid(path):
    area = json.loads(path.read_text(encoding="utf-8"))
    assert osm.check(area) == []
    assert area["fields"] and "OpenStreetMap" in area["attribution"]


def test_check_rejects_a_bad_site_file():
    bad = {"name": "x", "center": [95, 0], "radius_m": 50, "fields": [{"c": "lawn", "p": [[0, 0]]}], "roads": [],
           "water": [], "places": [], "attribution": "", "gateway": {"lat": 1}}
    problems = " ".join(osm.check(bad))
    for word in ("center", "radius_m", "fields[0]", "gateway"):
        assert word in problems


def test_from_html_reads_the_simulator_area():
    area = osm.from_html(SIMULATOR_HTML)
    assert area["center"] == [31.275241, 34.524839] and area["radius_m"] == 10000
    assert len(area["fields"]) == 103


def test_simplify_keeps_ends_and_drops_collinear_points():
    assert osm.simplify([(0, 0), (5, 0.1), (10, 0)], 1) == [(0, 0), (10, 0)]
    assert osm.simplify([(0, 0), (5, 8), (10, 0)], 1) == [(0, 0), (5, 8), (10, 0)]


def test_convert_classifies_like_the_simulator():
    lat, lon = 31.0, 34.0
    d = 0.002   # about 190 m
    square = [{"lat": lat, "lon": lon}, {"lat": lat + d, "lon": lon}, {"lat": lat + d, "lon": lon + d},
              {"lat": lat, "lon": lon + d}, {"lat": lat, "lon": lon}]
    tiny = [{"lat": lat, "lon": lon}, {"lat": lat + d / 10, "lon": lon}, {"lat": lat, "lon": lon + d / 10}, {"lat": lat, "lon": lon}]
    els = [
        {"type": "way", "tags": {"landuse": "orchard", "name": "North block"}, "geometry": square},
        {"type": "way", "tags": {"landuse": "farmland"}, "geometry": tiny},                  # < 1 ha, dropped
        {"type": "way", "tags": {"natural": "water"}, "geometry": square},
        {"type": "way", "tags": {"highway": "tertiary"}, "geometry": square[:2]},
        {"type": "node", "tags": {"place": "village", "name:en": "Testville"}, "lat": lat, "lon": lon},
        {"type": "relation", "tags": {"landuse": "meadow"}, "members": [{"role": "outer", "geometry": square}]},
    ]
    area = osm.convert(els, lat, lon, 3000, "Test")
    assert [f["c"] for f in area["fields"]] == ["orchard", "pasture"]
    assert area["fields"][0]["n"] == "North block"
    assert len(area["water"]) == 1 and area["roads"][0]["c"] == "major"
    assert area["places"] == [{"n": "Testville", "k": "village", "x": 0, "y": 0}]
    # y grows to the south, x to the east (the simulator's projection)
    xs = [x for x, _ in area["fields"][0]["p"]]
    ys = [y for _, y in area["fields"][0]["p"]]
    assert min(xs) == 0 and max(xs) > 150 and min(ys) < -150 and max(ys) == 0
    assert osm.check(area) == []


def test_console_translations_complete():
    data = json.loads((WWW / "i18n.json").read_text(encoding="utf-8"))
    assert set(data) == {"en", "he"}
    assert set(data["en"]) == set(data["he"])
    keys = set(data["en"])
    text = "".join((WWW / m).read_text(encoding="utf-8") for m in MODULES)
    used = set(re.findall(r"'(console\.[a-z_.]+)'", text))

    # keys built at run time: console.base.<b>, console.filter.<f>, console.col.<c>, console.legend.<k>, console.kpi.<id>
    dynamic = {f"console.{group}.{k}" for group, ks in {
        "base": ("fields", "map", "sat"), "filter": ("all", "fixed", "mobile", "infra", "tags", "attn"),
        "col": ("id", "type", "mobility", "status", "last", "route", "rssi", "battery", "tags", "queue", "delivered"),
        "legend": ("node", "mobile", "gateway", "tag", "link433", "usb", "an", "lte", "relay", "stale", "offline",
                   "hop915", "backbone433", "buffering", "isolated"),
        "sim.st": ("off", "no_uplink_lte", "no_uplink_lte_holding", "no_uplink_usb", "no_uplink_usb_holding", "uplink_ok",
                   "no_backbone", "duty_wait", "forwarding", "backbone_ok", "carrying", "repeating", "isolated", "buffering", "via", "direct"),
        "sim.fact": ("name", "handovers", "note", "site", "field", "next_hop", "stored", "delivered_sent", "received", "held",
                     "uplink_lte", "uplink_usb", "backbone", "forwarding_to", "duty"),
        "sim.kpi": ("online", "online_isolated", "online_ok", "pdr", "pdr_sub", "lat_wait", "sf_sub", "duty", "uplinks", "uplinks_down"),
    }.items() for k in ks}
    missing = (used | dynamic) - keys
    assert not missing, missing
    assert any(k.startswith("kind.") for k in keys)


def test_panels_registered_for_everyone():
    class HALoader(yaml.SafeLoader):
        pass

    HALoader.add_multi_constructor("!", lambda loader, suffix, node: None)   # HA tags (!include_dir_list, ...)
    pkg = yaml.load((PROJECT / "ha" / "packages" / "solaris.yaml").read_text(encoding="utf-8"), Loader=HALoader)
    panels = {p["name"]: p for p in pkg["panel_custom"]}
    fc, nd = panels["solaris-field-console"], panels["solaris-network-design"]
    assert (fc["sidebar_title"], fc["sidebar_icon"], fc["url_path"]) == ("Field Console", "mdi:access-point-network", "field-console")
    assert fc["module_url"].split("?")[0] == "/local/solaris/field-console.js"
    assert nd["module_url"].split("?")[0] == "/local/solaris/network-design.js"
    assert fc["require_admin"] is False and nd["require_admin"] is False
    for p in (fc, nd):
        assert re.search(r"\?v=\d+$", p["module_url"]), "raise ?v= on every module change (31-day browser cache)"


def test_compose_mounts_one_copy_read_only():
    compose = (PROJECT / "docker" / "docker-compose.yml").read_text(encoding="utf-8")
    assert "- ../ha/www/solaris:/config/www/solaris:ro" in compose
    assert "- ../docs/design/mesh-field-console.html:/config/www/solaris_design/mesh-field-console.html:ro" in compose
    assert "/local/solaris_design/mesh-field-console.html" in (WWW / "network-design.js").read_text(encoding="utf-8")


# ---------- generalized console (data sources, catalog, scenarios; specs/005 FR-061, FR-062) ----------

def test_no_site_or_demo_names_in_code():
    """Sites, node ids and carriers live in data files (area, scenarios), never in the modules."""
    text = "".join((WWW / m).read_text(encoding="utf-8") for m in MODULES if m != "network-design.js")
    for word in ("AN-1", "R-1", "TRK-1", "Partner", "Pelephone", "Western Negev", "sm-1", "map-0", "a1b2"):
        assert word not in text, word


def test_catalog_is_generated_and_in_sync_with_the_package():
    build = importlib.util.spec_from_file_location("dash_build", PROJECT / "ha" / "dashboards" / "build.py")
    mod = importlib.util.module_from_spec(build); sys.modules["dash_build"] = mod; build.loader.exec_module(mod)
    texts = mod.load_texts()
    assert (WWW / "console" / "catalog.json").read_text(encoding="utf-8") == mod.build_catalog(texts)
    cat = json.loads((WWW / "console" / "catalog.json").read_text(encoding="utf-8"))
    for row in mod.package_kinds():   # every kind of the package, with its interval (one source)
        assert cat["kinds"][row["key"]]["interval_min"] == row["interval"]


@pytest.mark.parametrize("path", SCENARIOS, ids=lambda p: p.name)
def test_scenarios_are_complete(path):
    sc = json.loads(path.read_text(encoding="utf-8"))
    cat = json.loads((WWW / "console" / "catalog.json").read_text(encoding="utf-8"))
    for key in ("subtitle", "footnote", "radio", "generator", "faults", "roles", "walkthrough"):
        assert key in sc, key
    r = sc["radio"]
    assert str(r["access_band"]) in r["bands"] and str(r["backbone_band"]) in r["bands"]
    if sc["generator"]["type"] == "fixed":
        for d in sc["generator"]["devices"]:
            assert d["kind"] in cat["kinds"], d
    faults = {f["id"] for f in sc["faults"]}
    for f in sc["faults"]:
        assert f["type"] in ("power_off", "uplink_down", "fade")
    texts = []
    for st in sc["walkthrough"]["steps"]:
        assert set(st["setup"].get("faults", [])) <= faults
        assert st["setup"].get("select") in (None, *sc["roles"])
        texts += [st["title"], st["desc"], st["done_text"], *st.get("points", []), *st.get("live", [])]
    for t in texts + [sc["subtitle"], sc["footnote"]]:   # both languages, same placeholders
        assert set(t) == {"en", "he"}, t
        assert sorted(re.findall(r"\{[a-z_.]+\}", t["en"])) == sorted(re.findall(r"\{[a-z_.]+\}", t["he"])), t


def test_crop_cuts_a_smaller_site_offline():
    area = json.loads((AREAS / "western-negev.json").read_text(encoding="utf-8"))
    lat, lon = area["center"]
    small = osm.crop(area, lat, lon, 2000, "Small")
    assert osm.check(small) == []
    assert 0 < len(small["fields"]) < len(area["fields"])
    demo = json.loads((AREAS / "field-test-demo.json").read_text(encoding="utf-8"))
    assert osm.check(demo) == [] and "gateway" in demo


def test_standalone_page_and_panel_config():
    page = (WWW / "console.html").read_text(encoding="utf-8")
    assert "./field-console.js" in page and "source: 'sim'" in page

    class HALoader(yaml.SafeLoader):
        pass

    HALoader.add_multi_constructor("!", lambda loader, suffix, node: None)
    pkg = yaml.load((PROJECT / "ha" / "packages" / "solaris.yaml").read_text(encoding="utf-8"), Loader=HALoader)
    fc = {p["name"]: p for p in pkg["panel_custom"]}["solaris-field-console"]
    assert fc["config"]["source"] == "ha" and (WWW / fc["config"]["areas"]).is_file()
    assert "area" not in fc["config"], "the live console picks the area from the devices (FR-067)"
    assert "profile" in fc["config"] and "!env_var SOLARIS_CONSOLE_PROFILE dev" in (PROJECT / "ha" / "packages" / "solaris.yaml").read_text(encoding="utf-8")
    for key in ("center", "gateway", "areas", "area"):   # the standalone page passes them on
        assert f"'{key}'" in page


def test_every_tile_layer_has_a_referrer_policy_and_an_attribution():
    """FR-075: OSM tiles first, Esri World Street Map as the fallback, Esri imagery; each layer with an
    attribution, every tile request with referrerPolicy, no prefetch (OSM tile policy)."""
    text = (WWW / "field-console.js").read_text(encoding="utf-8")
    block = text[text.index("const SOURCES = {"):text.index("const BASES")]
    urls = re.findall(r"url: [`']([^`']+)[`']", block)
    assert len(urls) == 3 and urls[0] == "https://tile.openstreetmap.org/{z}/{x}/{y}.png"
    assert block.count("attribution: ") == len(urls)
    assert "© <a href=\"https://www.openstreetmap.org/copyright\">OpenStreetMap</a> contributors" in block
    assert "Tiles © Esri — Sources:" in block and "Imagery © Esri" in block
    opts = re.search(r"const TILE_OPTS = \{([^}]*)\}", text).group(1)
    assert "referrerPolicy: 'strict-origin-when-cross-origin'" in opts and "updateWhenIdle: true" in opts
    assert "L.tileLayer(def.url, { ...TILE_OPTS, ...def.opts })" in text and text.count("L.tileLayer(") == 1
    assert "const BASES = { map: ['osm', 'esri_street'], sat: ['esri_imagery'] }" in text


def test_profiles_dev_online_field_test_offline():
    prof = {p.stem: json.loads(p.read_text(encoding="utf-8")) for p in (WWW / "console" / "profiles").glob("*.json")}
    assert prof["dev"]["online_fallback"] is True and prof["field-test"]["online_fallback"] is False
    assert prof["field-test"]["report_interval_s"] == 30 and "report_interval_s" not in prof["dev"]   # FR-073
    src = (WWW / "console" / "ha-source.js").read_text(encoding="utf-8")
    assert "report_interval_s" in src and "this.ivMin" in src
    assert "SOLARIS_CONSOLE_PROFILE=dev" in (PROJECT / "docker" / ".env.example").read_text(encoding="utf-8")
    prof_ft = prof["field-test"]
    assert prof_ft["online_fallback"] is False   # FR-076: no tiles and no live area fetch in the field test


def test_ft01_map_rings_online_probe_prepare_site_and_my_location():
    """Part 3.2: distance rings (50 m..1 km), online/offline badge, Overpass cooldown & bounds,
    Prepare map for site, and My location (click-only)."""
    text = (WWW / "field-console.js").read_text(encoding="utf-8")
    assert "const RING_RADII_M = [50, 100, 150, 200, 300, 500, 750, 1000]" in text
    assert "const LIVE_MIN_M = 2000, LIVE_MAX_M = 15000" in text
    assert "const LIVE_COOLDOWN_MS = 60_000" in text
    assert "const NET_CHECK_MS = 60_000" in text
    assert "id=\"map-badge\"" in text and "id=\"rings\"" in text
    assert "id=\"prep-site\"" in text and "id=\"prep-bar\"" in text
    assert "id=\"set-gw\"" in text and "id=\"my-loc\"" in text
    # My location is invoked ONLY inside _myLocation() wired to #my-loc click, never automatically
    assert text.count("geolocation.getCurrentPosition") == 1
    assert "this.$('my-loc').addEventListener('click', () => this._myLocation())" in text


def _css_rules(text: str) -> dict[str, str]:
    """selector -> declarations, for the one-line rules of the console's <style> block."""
    return {m[1].strip(): m[2] for m in re.finditer(r"^([^\s{}/][^{}\n]*?)\s*\{([^{}\n]*)\}", text, re.M)}


def test_hidden_attribute_hides_every_element_whose_class_sets_display():
    """SCRUM-66: `.prep-bar { display: flex }` beat the `hidden` attribute, so "Prepare map for
    site" never hid. Every element that starts `hidden` and whose class sets `display` needs a
    `.<class>[hidden] { display: none }` rule."""
    text = (WWW / "field-console.js").read_text(encoding="utf-8")
    rules = _css_rules(text)
    assert re.search(r"display:\s*none", rules.get(".prep-bar[hidden]", "")), \
        "missing .prep-bar[hidden] { display: none; }"
    for cls in re.findall(r'<\w+ class="([\w-]+)"[^>]*\shidden[\s>]', text):
        if re.search(r"display:\s*(?!none)", rules.get(f".{cls}", "")):
            assert re.search(r"display:\s*none", rules.get(f".{cls}[hidden]", "")), \
                f".{cls} sets display, so .{cls}[hidden] must set display: none"


def test_console_module_url_is_bumped_past_14():
    """SCRUM-66: the fix ships with a new ?v= (HA serves /local/ with a 31-day cache)."""
    pkg = (PROJECT / "ha" / "packages" / "solaris.yaml").read_text(encoding="utf-8")
    v = re.search(r"field-console\.js\?v=(\d+)", pkg)
    assert v and int(v[1]) >= 15


def test_ft01_offline_seconds_link_metrics_and_four_sensor_states():
    """Part 2.1-2.4: report interval in seconds, 10 s offline sweep, link diagnostic sensors,
    20-channel 4-state sensors, and exact lat/lon with fix_age_s/satellites."""
    pkg_text = (PROJECT / "ha" / "packages" / "solaris.yaml").read_text(encoding="utf-8")
    assert "solaris_report_interval_s:" in pkg_text
    assert 'seconds: "/10"' in pkg_text
    for obj in ("sensor/rssi", "sensor/snr", "sensor/hops", "sensor/seq_num"):
        assert f"- {obj}" in pkg_text
    assert "'in_last_frame'" in pkg_text and '"fix_age_s"' in pkg_text and '"satellites"' in pkg_text

    src = (WWW / "console" / "ha-source.js").read_text(encoding="utf-8")
    assert "input_number.solaris_report_interval_s" in src
    assert "input_number.solaris_offline_missed_reports" in src
    assert "const MAX_TILES = 20" in src
    for st in ("'failed'", "'stale'", "'never'"):
        assert st in src
    assert "console.fact.channels" in src and "console.fact.snr" in src and "console.fact.seq" in src


def test_scrum61_tag_markers_inline_svg_name_line_stale_and_legend():
    view = (WWW / "field-console.js").read_text(encoding="utf-8")
    # a hexagon drawn inline (no image, no icon font): distinct from nodes (circle/triangle) and the Gateway (square)
    assert "TAG_HEX = 'M0 -6.5" in view and "_tagIcon(label, cls, sel, off)" in view
    # a tag at its hearing node's position (contract 3.5) is drawn beside the node, linked in its own icon
    assert "distM(h, [g.lat, g.lon]) < TAG_NEAR_M" in view and '<line class="tlink"' in view
    assert '<span class="tl" dir="auto" style=' in view and '${esc(label)}</span>' in view
    # thin dashed line to the node that heard the tag last, moved on handover
    assert ".tagline {" in view and "stroke-dasharray: 3 4" in view and "ly.ln.setLatLngs(line);" in view
    assert ".tag-mk.stale" in view and ".tag-mk.ign" in view
    for key in ("tag", "tag_stale", "tag_ignored", "tagline"):
        assert f"  {key}: [" in view, key
    assert "'tag', 'tag_stale', 'tagline'" in (WWW / "console" / "ha-source.js").read_text(encoding="utf-8")
    assert "keys.splice(keys.indexOf('tag') + 1" in view   # "ignored tag" in the legend only while shown
    prof = {p.stem: json.loads(p.read_text(encoding="utf-8")) for p in (WWW / "console" / "profiles").glob("*.json")}
    assert prof["dev"]["tag_stale_s"] == prof["field-test"]["tag_stale_s"] == 90


def test_scrum50_rename_ignore_and_reset_through_the_ha_session_only():
    view = (WWW / "field-console.js").read_text(encoding="utf-8")
    src = (WWW / "console" / "ha-source.js").read_text(encoding="utf-8")
    # no endpoint of our own: the HA scripts, with the operator's session (callWS)
    assert "type: 'call_service', domain: 'script', service, service_data: data || {}, return_response: true" in src
    assert "{ set: 'solaris_set_name', ignore: 'solaris_set_ignored', reset: 'solaris_names_reset' }" in src
    assert "fetch(" not in src
    # 1-32 characters checked before sending; the server's message shown otherwise
    assert "[...name].length > 32 ? 'console.names.err_long'" in view and "!name ? 'console.names.err_empty'" in view
    assert "console.names.err_server" in view
    # reset asks first; ignored ids hidden unless "show ignored"
    assert "if (!window.confirm(this.t('console.names.reset_confirm'))) return;" in view
    assert "const show = x => this.S.showIgnored || !x.ignored;" in view
    # names in the map labels, the lists, the details and the routes
    assert "const label = n.name || n.label" in view and "(by[x] && by[x].name) || x" in view
    assert "const title = d.name ||" in view and "d.name ? `<td><span dir=\"auto\">" in view
    url = re.search(r"field-console\.js\?v=(\d+)", (PROJECT / "ha" / "packages" / "solaris.yaml").read_text(encoding="utf-8"))
    assert url and int(url.group(1)) >= 17   # 17 here; #57 (prep bar) moves it to 18
