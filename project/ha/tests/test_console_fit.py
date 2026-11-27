"""Framing of the Field Console map and the choice of area file (specs/005 FR-066, FR-067, SC-018).

Runs ha/www/solaris/console/fit.js under Node (the same file the browser loads); skipped when
Node is not installed. Run from project/:  python -m pytest -q ha/tests/test_console_fit.py
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

PROJECT = Path(__file__).resolve().parents[2]
FIT_JS = PROJECT / "ha" / "www" / "solaris" / "console" / "fit.js"
AREAS = PROJECT / "ha" / "www" / "solaris" / "areas"
NODE = shutil.which("node")
pytestmark = pytest.mark.skipif(NODE is None, reason="Node.js not installed")

ARIEL = (32.1054, 35.1742)


@pytest.fixture(scope="module")
def fit_module(tmp_path_factory) -> Path:
    # Node reads a .js file as CommonJS outside a "type": "module" package: copy it as .mjs
    d = tmp_path_factory.mktemp("fit")
    target = d / "fit.mjs"
    target.write_bytes(FIT_JS.read_bytes())
    return target


def call(module: Path, fn: str, *args):
    script = (f"import * as m from {json.dumps(module.as_uri())};"
              f"const a = JSON.parse(process.argv[1]);"
              f"process.stdout.write(JSON.stringify(m[{json.dumps(fn)}](...a)));")
    out = subprocess.run([NODE, "--input-type=module", "-e", script, json.dumps(list(args))],
                         capture_output=True, text=True, timeout=30, check=True)
    return json.loads(out.stdout)


def around(lat, lon, n, step=0.002, prefix="map-"):
    return [{"id": f"{prefix}{i:02d}", "lat": lat + step * (i % 3), "lon": lon + step * (i // 3)} for i in range(n)]


def test_empty_uses_the_gateway_then_home(fit_module):
    r = call(fit_module, "fitPoints", [], {"fallback": [[31.2, 34.4], [32.0, 34.8]]})
    assert r["source"] == "fallback" and r["center"] == [31.2, 34.4] and r["bounds"] is None
    r = call(fit_module, "fitPoints", [], {"fallback": [None, [32.0, 34.8]]})
    assert r["center"] == [32.0, 34.8]
    r = call(fit_module, "fitPoints", [{"id": "x", "lat": None, "lon": None}], {"fallback": [None, None]})
    assert r["source"] == "none" and r["center"] is None


def test_one_device_is_centred(fit_module):
    r = call(fit_module, "fitPoints", [{"id": "sm-1", "lat": ARIEL[0], "lon": ARIEL[1]}])
    assert r["source"] == "devices" and r["single"] is True and r["center"] == list(ARIEL)
    assert r["ringM"] == 300   # the smallest ring


def test_all_devices_are_framed_with_a_margin(fit_module):
    items = around(*ARIEL, 6) + [{"id": "tag:a1b20001", "lat": ARIEL[0] + 0.001, "lon": ARIEL[1] + 0.001}]
    r = call(fit_module, "fitPoints", items)
    assert sorted(r["ids"]) == sorted(i["id"] for i in items) and not r["single"]
    (s, w), (n, e) = r["bounds"]
    assert s == ARIEL[0] and w == ARIEL[1] and n == pytest.approx(ARIEL[0] + 0.004) and e == pytest.approx(ARIEL[1] + 0.002)
    # the ring: the farthest device from the median plus 15 % (at least 150 m)
    far = max(call(fit_module, "distM", r["center"], [i["lat"], i["lon"]]) for i in items)
    assert r["ringM"] == round(far + max(150, far * 0.15))


def test_an_outlier_does_not_move_the_centre(fit_module):
    items = around(*ARIEL, 5) + [{"id": "map-bad", "lat": 31.27, "lon": 34.52}]   # a fix ~100 km away
    r = call(fit_module, "fitPoints", items)
    assert [o["id"] for o in r["outliers"]] == ["map-bad"] and r["outliers"][0]["distM"] > 20000
    assert "map-bad" not in r["ids"]
    assert call(fit_module, "distM", r["center"], list(ARIEL)) < 500       # median, not the mean


def test_two_far_groups_keep_the_one_nearest_the_median(fit_module):
    items = [{"id": "a", "lat": 32.0, "lon": 35.0}, {"id": "b", "lat": 31.0, "lon": 34.0}]
    r = call(fit_module, "fitPoints", items)
    assert len(r["ids"]) == 1 and len(r["outliers"]) == 1


def test_stale_and_no_fix_are_left_out(fit_module):
    items = around(*ARIEL, 3) + [
        {"id": "old", "lat": ARIEL[0] + 0.05, "lon": ARIEL[1], "stale": True},
        {"id": "zero", "lat": 0, "lon": 0},
    ]
    r = call(fit_module, "fitPoints", items)
    assert sorted(r["ids"]) == ["map-00", "map-01", "map-02"]
    assert {(x["id"], x["why"]) for x in r["skipped"]} == {("old", "stale"), ("zero", "nofix")}


def test_only_stale_positions_are_still_framed(fit_module):
    items = [dict(d, stale=True) for d in around(*ARIEL, 3)]
    r = call(fit_module, "fitPoints", items, {"fallback": [[31.0, 34.0]]})
    assert r["source"] == "devices" and len(r["ids"]) == 3


def test_area_choice(fit_module):
    index = [
        {"file": "big.json", "center": [31.275, 34.525], "radius_m": 10000},
        {"file": "small.json", "center": [31.2046, 34.4885], "radius_m": 2000},
        {"file": "broken.json", "center": [0, 0], "radius_m": 5000},
    ]
    assert call(fit_module, "pickArea", index, [31.205, 34.489])["file"] == "small.json"   # both contain it: the smaller
    assert call(fit_module, "pickArea", index, [31.30, 34.55])["file"] == "big.json"
    assert call(fit_module, "pickArea", index, list(ARIEL)) is None                       # no file around Ariel
    assert call(fit_module, "pickArea", [], list(ARIEL)) is None
    assert call(fit_module, "pickArea", index, None) is None


def test_the_shipped_index_matches_the_area_files(fit_module):
    idx = json.loads((AREAS / "index.json").read_text(encoding="utf-8"))
    assert idx["default"] in {a["file"] for a in idx["areas"]}
    for a in idx["areas"]:
        area = json.loads((AREAS / a["file"]).read_text(encoding="utf-8"))
        assert (a["center"], a["radius_m"], a.get("gateway")) == (area["center"], area["radius_m"], area.get("gateway")), a["file"]
    assert {a["file"] for a in idx["areas"]} == {p.name for p in AREAS.glob("*.json")} - {"index.json"}
    # the field-test demo lies inside the 10 km design site: the demo (smaller) is chosen there
    demo = next(a for a in idx["areas"] if a["file"] == "field-test-demo.json")
    assert call(fit_module, "pickArea", idx["areas"], demo["center"])["file"] == "field-test-demo.json"
