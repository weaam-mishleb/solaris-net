"""Unit tests for simulator/tag_kpis.py. Run from project/:  python -m pytest -q simulator/test_tag_kpis.py"""

import importlib.util
import sys
from pathlib import Path

spec = importlib.util.spec_from_file_location("tag_kpis", Path(__file__).with_name("tag_kpis.py"))
k = importlib.util.module_from_spec(spec)
sys.modules["tag_kpis"] = k
spec.loader.exec_module(k)

TRUTH = [
    {"tag_id": "0000A1B2", "placed_next_to": "sm-1", "lat": "31.27531", "lon": "34.52477"},
    {"tag_id": "0000a1b3", "placed_next_to": "sm-2", "lat": "31.27600", "lon": "34.52600"},
    {"tag_id": "0000a1b4", "placed_next_to": "", "lat": "31.27560", "lon": "34.52510"},
    {"tag_id": "0000a1b5", "placed_next_to": "sm-3", "lat": "", "lon": ""},
]
LATEST = [
    {"tag_id": "0000a1b2", "heard_by": "sm-1", "lat": "31.27531", "lon": "34.52477"},
    {"tag_id": "0000a1b3", "heard_by": "sm-1", "lat": "31.27531", "lon": "34.52477"},   # heard by the wrong node
    {"tag_id": "0000a1b4", "heard_by": "sm-2", "lat": "31.27600", "lon": "34.52600"},
    {"tag_id": "0000ffff", "heard_by": "sm-2", "lat": "31.27600", "lon": "34.52600"},   # not placed
]


def test_detection_and_placement():
    r = k.compute(TRUTH, LATEST)
    assert (r["placed"], r["detected"]) == (4, 3)          # 0000a1b5 never seen
    assert (r["near_total"], r["near_ok"]) == (3, 1)       # a1b2 ok, a1b3 wrong node, a1b5 missing
    assert abs(r["detection_rate"] - 0.75) < 1e-9 and abs(r["placement"] - 1 / 3) < 1e-9
    assert r["not_placed_but_seen"] == ["0000ffff"]


def test_ids_are_case_insensitive_and_distance_is_metres():
    r = k.compute(TRUTH, LATEST)
    rows = {x["tag_id"]: x for x in r["rows"]}
    assert rows["0000a1b2"]["detected"] and rows["0000a1b2"]["distance_m"] == 0.0
    assert 100 < rows["0000a1b3"]["distance_m"] < 200       # ~ 140 m between the two points
    assert rows["0000a1b4"]["placement_ok"] == ""           # not placed next to a node: not counted


def test_empty_truth():
    r = k.compute([], LATEST)
    assert r["detection_rate"] is None and r["placement"] is None


def test_haversine_one_degree_latitude():
    assert abs(k.haversine_m(31.0, 34.0, 32.0, 34.0) - 111195) < 50
