"""HA tidy-up (operator view, 2026-11-25). Run from project/:  python -m pytest -q ha/tests

Checks without a running HA: diagnostics stay diagnostic in the discovery script, and the tidy
script's selection rules (simulator/ha_tidy.py). The run itself is in
docs/validation/2026-11-25-ha-tidy.md.
"""

from __future__ import annotations

import fnmatch
import importlib.util
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
PROJECT = HERE.parent.parent
PACKAGE = (PROJECT / "ha" / "packages" / "solaris.yaml").read_text(encoding="utf-8")

spec = importlib.util.spec_from_file_location("ha_tidy", PROJECT / "simulator" / "ha_tidy.py")
tidy = importlib.util.module_from_spec(spec)
sys.modules["ha_tidy"] = tidy
spec.loader.exec_module(tidy)


def discovery_entries() -> dict[str, str]:
    """component/object -> its config dict text, from script.solaris_publish_discovery."""
    start = PACKAGE.index("  solaris_publish_discovery:")
    block = PACKAGE[start:PACKAGE.index("\n  solaris_", start + 10)]   # up to the next script
    parts = re.split(r"\n\s*'((?:sensor|binary_sensor|device_tracker)/[a-z_]+)': \{", block)
    return {parts[i]: parts[i + 1] for i in range(1, len(parts), 2)}


def test_node_sensors_are_diagnostic():
    """Battery, last seen (and, with T042, RSSI/SNR/firmware/seq) are diagnostics (FR-023, data-model
    §4); only the position and the online state are primary, so dashboards are not cluttered."""
    entries = discovery_entries()
    assert {"sensor/battery_voltage", "sensor/battery_percentage", "sensor/last_seen", "device_tracker/location", "binary_sensor/online"} <= set(entries)
    for obj, text in entries.items():
        if obj in ("device_tracker/location", "binary_sensor/online"):
            assert "entity_category" not in text, obj
        else:
            assert "'entity_category': 'diagnostic'" in text, f"{obj} must be diagnostic"


def test_remove_node_clears_what_discovery_publishes():
    assert "objects: *solaris_discovery_objects" in PACKAGE[PACKAGE.index("  solaris_remove_node:"):]


def test_tidy_defaults_select_only_test_devices():
    pick = lambda ids: [i for i in ids if any(fnmatch.fnmatchcase(i, p) for p in tidy.DEFAULT_NODES)]
    assert pick(["demo-25df", "demo-b12b-g", "map-01", "map-06", "map-07", "sm-1", "an-1", "gateway"]) == ["demo-25df", "demo-b12b-g", "map-01", "map-06"]


def test_tidy_sidebar_is_the_operator_set():
    assert tidy.DEFAULT_KEEP == ["field-console", "solaris-en", "solaris-he", "map", "logbook", "config"]


def test_solaris_ids_reads_device_identifiers():
    devices = [{"identifiers": [["mqtt", "solaris_sm-1"]]}, {"identifiers": [["mqtt", "solaris_tag:0000a1b2"]]}, {"identifiers": [["met", "home"]]}]
    nodes, tags = tidy.solaris_ids(devices)
    assert set(nodes) == {"sm-1"} and set(tags) == {"0000a1b2"}


def test_tag_heard_by_follows_the_device_not_the_entity_id_or_name():
    # SCRUM-50: a renamed tag ("Weaam phone") and one with a customised entity id are still found
    tags = {"0000a1b2": {"id": "dev-1"}, "0000a1b3": {"id": "dev-2"}}
    entities = [{"entity_id": "device_tracker.tag_0000a1b2", "device_id": "dev-1"},
                {"entity_id": "device_tracker.weaam", "device_id": "dev-2"},
                {"entity_id": "device_tracker.tag_0000a1b9", "device_id": "dev-9"}]
    states = {"device_tracker.tag_0000a1b2": {"attributes": {"friendly_name": "Weaam phone", "heard_by": "sm-1"}},
              "device_tracker.weaam": {"attributes": {"friendly_name": "Tag 2", "heard_by": "sm-2"}},
              "device_tracker.tag_0000a1b9": {"attributes": {"heard_by": "sm-9"}}}
    assert tidy.tag_heard_by(tags, entities, states) == {"0000a1b2": "sm-1", "0000a1b3": "sm-2"}
