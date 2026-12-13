"""simulator/tools/fetch_area.py: area files for where the devices are (specs/005 FR-067, FR-068).

No network: HA's states and Overpass are replaced by fixtures. Run from project/:
    python -m pytest -q ha/tests/test_fetch_area.py
"""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[2]
AREAS = PROJECT / "ha" / "www" / "solaris" / "areas"

spec = importlib.util.spec_from_file_location("fetch_area", PROJECT / "simulator" / "tools" / "fetch_area.py")
fa = importlib.util.module_from_spec(spec)
sys.modules["fetch_area"] = fa
spec.loader.exec_module(fa)

ARIEL = (32.1054, 35.1742)


def tracker(eid, lat, lon, **attrs):
    return {"entity_id": eid, "state": "home", "attributes": {"latitude": lat, "longitude": lon, **attrs}}


STATES = [
    tracker("device_tracker.solaris_map_01_location", ARIEL[0], ARIEL[1]),
    # a node registered before SCRUM-50: HA put the area into its entity id
    tracker("device_tracker.solaris_kind_unknown_solaris_map_02_location", ARIEL[0] + 0.004, ARIEL[1]),
    tracker("device_tracker.solaris_map_03_location", ARIEL[0], ARIEL[1] + 0.004),
    tracker("device_tracker.solaris_far_location", 31.27, 34.52),                   # ~100 km away
    tracker("device_tracker.solaris_nofix_location", 0, 0),
    tracker("device_tracker.tag_a1b20001", ARIEL[0], ARIEL[1]),                     # a tag, not a node
    tracker("device_tracker.phone", 40.0, -74.0),
    tracker("device_tracker.solaris_lookalike", ARIEL[0], ARIEL[1]),               # not a Solaris device
    {"entity_id": "device_tracker.solaris_nopos_location", "state": "unknown", "attributes": {}},
]
# what node_trackers() returns: the trackers of devices with identifier solaris_<id> (both patterns)
TRACKERS = {"device_tracker.solaris_map_01_location", "device_tracker.solaris_kind_unknown_solaris_map_02_location",
            "device_tracker.solaris_map_03_location", "device_tracker.solaris_far_location",
            "device_tracker.solaris_nofix_location", "device_tracker.solaris_nopos_location"}


def test_positions_are_the_node_trackers_with_a_fix_whatever_their_entity_id():
    ids = [p[0] for p in fa.device_positions(STATES, TRACKERS)]
    assert ids == ["device_tracker.solaris_map_01_location", "device_tracker.solaris_kind_unknown_solaris_map_02_location",
                   "device_tracker.solaris_map_03_location", "device_tracker.solaris_far_location"]


def test_node_trackers_come_from_device_identifiers_not_entity_ids():
    t = fa.NODE_TRACKERS_TEMPLATE
    assert "device_attr(device_id(e), 'identifiers')" in t
    assert "startswith('solaris_')" in t and "not pair[1].startswith('solaris_tag:')" in t
    assert "e.startswith('device_tracker.solaris" not in t


def test_site_is_the_median_and_the_extent_plus_a_margin():
    site = fa.site_from_positions(fa.device_positions(STATES, TRACKERS))
    assert [p[0] for p in site["left_out"]] == ["device_tracker.solaris_far_location"]
    assert abs(site["lat"] - ARIEL[0]) < 0.003 and abs(site["lon"] - ARIEL[1]) < 0.003
    assert site["radius_m"] == 2000          # extent ~450 m + 1 km, at least 2 km
    spread = [(f"e{i}", ARIEL[0] + 0.05 * i, ARIEL[1]) for i in range(3)]    # ~11 km north-south
    assert fa.site_from_positions(spread)["radius_m"] == 6600   # 5.57 km + 1 km, rounded up to 100 m


def test_no_device_is_an_error():
    try:
        fa.site_from_positions([])
    except ValueError as exc:
        assert "no solaris_" in str(exc)
    else:
        raise AssertionError("expected ValueError")


def test_slug():
    assert fa.slug("Ariel test site") == "ariel-test-site"
    assert fa.slug("Kibbutz Be'eri, 3 km") == "kibbutz-be-eri-3-km"
    assert fa.slug("אתר") == "area"


def test_from_ha_writes_the_area_and_the_index(tmp_path, monkeypatch, capsys):
    # an existing area in the folder keeps its place in the index; the new one is added
    (tmp_path / "western-negev.json").write_bytes((AREAS / "western-negev.json").read_bytes())
    monkeypatch.setattr(fa, "ha_token", lambda: "token")
    monkeypatch.setattr(fa, "ha_states", lambda url, tok: STATES)
    monkeypatch.setattr(fa, "node_trackers", lambda url, tok: TRACKERS)
    lat, lon = ARIEL
    els = [
        {"type": "way", "tags": {"landuse": "farmland"}, "geometry": [
            {"lat": lat, "lon": lon}, {"lat": lat + 0.002, "lon": lon}, {"lat": lat + 0.002, "lon": lon + 0.002},
            {"lat": lat, "lon": lon + 0.002}, {"lat": lat, "lon": lon}]},
        {"type": "node", "tags": {"place": "town", "name:en": "Ariel"}, "lat": lat, "lon": lon},
    ]
    queries = []
    monkeypatch.setattr(fa.osm, "overpass", lambda q: queries.append(q) or {"elements": els if len(queries) == 1 else []})
    assert fa.main(["--from-ha", "--name", "Ariel test", "--gateway", "32.1050,35.1740", "--dir", str(tmp_path)]) == 0
    area = json.loads((tmp_path / "ariel-test.json").read_text(encoding="utf-8"))
    assert fa.osm.check(area) == [] and area["radius_m"] == 2000
    assert area["gateway"] == {"lat": 32.105, "lon": 35.174} and len(area["fields"]) == 1
    assert len(queries) == 2 and "around:2000," in queries[0]
    idx = json.loads((tmp_path / "index.json").read_text(encoding="utf-8"))
    assert [a["file"] for a in idx["areas"]] == ["ariel-test.json", "western-negev.json"]
    assert idx["default"] == "ariel-test.json"     # no default before: the first
    assert "left out" in capsys.readouterr().err   # the far tracker is named


def test_from_area_crops_offline_and_keeps_the_default(tmp_path):
    (tmp_path / "western-negev.json").write_bytes((AREAS / "western-negev.json").read_bytes())
    fa.write_index(tmp_path, "western-negev.json")
    assert fa.main(["--from-area", str(tmp_path / "western-negev.json"), "--lat", "31.2046", "--lon", "34.4885",
                    "--radius-km", "2", "--name", "Demo", "--dir", str(tmp_path)]) == 0
    idx = json.loads((tmp_path / "index.json").read_text(encoding="utf-8"))
    assert idx["default"] == "western-negev.json" and {a["file"] for a in idx["areas"]} == {"demo.json", "western-negev.json"}
