"""The live area fetch in the browser (console/osm-area.js) builds the same area as
simulator/fetch_osm_area.py from the same Overpass answer (specs/005 FR-076). Runs under Node;
skipped without it. Run from project/:  python -m pytest -q ha/tests/test_console_osm_area.py
"""

from __future__ import annotations

import importlib.util
import json
import math
import random
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

PROJECT = Path(__file__).resolve().parents[2]
JS = PROJECT / "ha" / "www" / "solaris" / "console" / "osm-area.js"
NODE = shutil.which("node")
pytestmark = pytest.mark.skipif(NODE is None, reason="Node.js not installed")

spec = importlib.util.spec_from_file_location("fetch_osm_area_js_check", PROJECT / "simulator" / "fetch_osm_area.py")
osm = importlib.util.module_from_spec(spec)
sys.modules["fetch_osm_area_js_check"] = osm
spec.loader.exec_module(osm)

LAT, LON = 32.1054, 35.1742


def ring(rng, lat, lon, n, r_deg):
    pts = []
    for i in range(n):
        a = 2 * math.pi * i / n
        rr = r_deg * (0.7 + 0.3 * rng.random())
        pts.append({"lat": lat + rr * math.sin(a), "lon": lon + rr * math.cos(a)})
    return pts + [pts[0]]


def elements():
    """An Overpass-like answer with every case convert() handles (irregular shapes exercise simplify)."""
    rng = random.Random(26)
    els = []
    for i, lu in enumerate(["farmland", "orchard", "vineyard", "meadow", "grass", "greenhouse_horticulture", "farmyard"]):
        tags = {"landuse": lu}
        if i % 2:
            tags["name"] = f"Block {i}"
        if i == 0:
            tags["crop"] = "wheat"
        els.append({"type": "way", "tags": tags, "geometry": ring(rng, LAT + 0.004 * i, LON, 40, 0.002)})
    els.append({"type": "way", "tags": {"landuse": "farmland"}, "geometry": ring(rng, LAT, LON, 6, 0.0002)})   # < 1 ha
    els.append({"type": "relation", "tags": {"landuse": "meadow"},
                "members": [{"role": "outer", "geometry": ring(rng, LAT - 0.01, LON, 25, 0.003)},
                            {"role": "inner", "geometry": ring(rng, LAT - 0.01, LON, 8, 0.001)}]})
    els.append({"type": "way", "tags": {"natural": "water"}, "geometry": ring(rng, LAT, LON + 0.01, 30, 0.001)})
    els.append({"type": "way", "tags": {"landuse": "reservoir"}, "geometry": ring(rng, LAT, LON - 0.01, 12, 0.0002)})
    for hw in ["primary", "tertiary", "unclassified", "footway"]:
        els.append({"type": "way", "tags": {"highway": hw},
                    "geometry": [{"lat": LAT + rng.uniform(-0.01, 0.01), "lon": LON + 0.0005 * k + rng.uniform(-1e-4, 1e-4)}
                                 for k in range(30)]})
    els.append({"type": "node", "tags": {"place": "town", "name:en": "Ariel", "name": "אריאל"}, "lat": LAT, "lon": LON})
    els.append({"type": "node", "tags": {"place": "hamlet"}, "lat": LAT, "lon": LON})              # no name: skipped
    els.append({"type": "node", "tags": {"name": "No place kind"}, "lat": LAT + 0.001, "lon": LON})  # k = null
    return els


@pytest.fixture(scope="module")
def module(tmp_path_factory):
    # Node reads a .js file as CommonJS outside a "type": "module" package: copy it as .mjs
    target = tmp_path_factory.mktemp("osm") / "osm-area.mjs"
    target.write_bytes(JS.read_bytes())
    return target


def node(module: Path, body: str, stdin: str = "") -> object:
    script = f"import * as m from {json.dumps(module.as_uri())}; import {{ readFileSync }} from 'node:fs'; {body}"
    out = subprocess.run([NODE, "--input-type=module", "-e", script], input=stdin, capture_output=True, text=True,
                         encoding="utf-8", timeout=60, check=True)
    return json.loads(out.stdout)


def test_same_area_as_the_python_tool(module):
    els = elements()
    py = json.loads(json.dumps(osm.convert(els, LAT, LON, 3000, "Ariel live")))   # tuples -> lists
    js = node(module, "const a = JSON.parse(readFileSync(0, 'utf-8')); process.stdout.write(JSON.stringify(m.convert(...a)));",
              json.dumps([els, LAT, LON, 3000, "Ariel live"]))
    assert js == py
    assert len(py["fields"]) >= 7 and py["roads"] and py["water"] and py["places"]
    assert osm.check(js) == []


def test_queries_attribution_and_rounding_match(module):
    vals = [0.5, 1.5, 2.5, -0.5, -1.5, 2.4, 2.6]
    out = node(module, f"process.stdout.write(JSON.stringify([m.queries({LAT}, {LON}, 2000), m.ATTRIBUTION, "
                       f"{json.dumps(vals)}.map(m.pyRound)]));")
    assert out[0] == list(osm.queries(LAT, LON, 2000))
    assert out[1] == osm.ATTRIBUTION
    assert out[2] == [round(v) for v in vals]   # Python's half-to-even rounding


def test_one_combined_query_and_backoff_on_busy(module):
    """One Overpass request for fields, water, places and roads; a busy server (502) is retried with
    backoff, a real error (400) is not."""
    body = (f"const q = m.combinedQuery({LAT}, {LON}, 2000); const calls = []; let n = 0;"
            "const fake = async (url, o) => { calls.push(url); n += 1;"
            "  if (n <= 2) return { ok: false, status: 502 };"
            "  return { ok: true, status: 200, json: async () => ({ elements: [] }) }; };"
            "const area = await m.fetchArea(32.1, 35.1, 2000, 'x', { fetchFn: fake, delays: [1, 1] });"
            "let bad = 0; const fake400 = async () => { bad += 1; return { ok: false, status: 400 }; };"
            "let err = ''; try { await m.fetchArea(32.1, 35.1, 2000, 'x', { fetchFn: fake400, delays: [1, 1] }); } catch (e) { err = e.message; }"
            "process.stdout.write(JSON.stringify([q, calls.length, area.fields.length, bad, err]));")
    q, calls, fields, bad, err = node(module, body)
    q1, q2 = osm.queries(LAT, LON, 2000)
    assert q.startswith(q1[:q1.index(");out geom;")]) and 'way["highway"' in q and q.count("out geom;") == 1
    assert calls == 3 and fields == 0          # 2 busy answers (both mirrors), then success after one backoff
    assert bad == 1 and err == "Overpass 400"  # not retried


def test_a_hanging_mirror_times_out(module):
    body = ("const fake = (url, o) => url.includes('kumi') || !globalThis.first"
            "  ? (globalThis.first = true, new Promise((_, rej) => o.signal.addEventListener('abort', () => rej(new Error('timeout')))))"
            "  : Promise.resolve({ ok: true, status: 200, json: async () => ({ elements: [] }) });"
            "const t0 = Date.now(); const area = await m.fetchArea(32.1, 35.1, 2000, 'x', { fetchFn: fake, delays: [1], timeoutMs: 50 });"
            "process.stdout.write(JSON.stringify([area.fields.length, Date.now() - t0 < 2000]));")
    assert node(module, body) == [0, True]   # both mirrors hang once, the retry answers; no endless wait

