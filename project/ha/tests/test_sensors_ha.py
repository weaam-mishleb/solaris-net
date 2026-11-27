"""HA side of node sensor readings (contract v0.1 section 3.6; specs/005 US11, FR-084).

Checks without a running HA (the live run is quickstart V35, docs/validation): the ingest automation
takes the sensors topic and checks it, one script registers every reading from one mapping (no
per-type code), the diagnostic ids are the Edge chip voltages and temperatures, and the remove
script clears what was registered.
"""

from __future__ import annotations

from pathlib import Path

import yaml

PROJECT = Path(__file__).resolve().parents[2]
TEXT = (PROJECT / "ha" / "packages" / "solaris.yaml").read_text(encoding="utf-8")


class HALoader(yaml.SafeLoader):
    pass


HALoader.add_multi_constructor("!", lambda loader, suffix, node: None)   # !include_dir_list, !env_var
PKG = yaml.load(TEXT, Loader=HALoader)


def automation(aid: str) -> dict:
    return next(a for a in PKG["automation"] if a.get("id") == aid)


def block(name: str) -> str:
    """The text of one script (up to the next top-level script)."""
    start = TEXT.index(f"  {name}:\n")
    nxt = TEXT.find("\n  solaris_", start + 10)
    return TEXT[start:nxt if nxt != -1 else None]


def test_ingest_takes_the_sensors_topic_and_checks_it():
    ingest = automation("solaris_ingest")
    topics = [t.get("topic") for t in ingest["triggers"]]
    assert "solaris/nodes/+/sensors" in topics
    valid = ingest["variables"]["valid"]
    for rule in ("mtype == 'sensors'", "1 <= rs | count <= 64", "not in ns.ids", "^[a-z][a-z0-9_]{0,31}$",
                 "| length <= 16", "r.get('value') is none"):
        assert rule in valid, rule


def test_one_script_registers_every_reading_from_one_mapping():
    script = PKG["script"]["solaris_publish_sensor_discovery"]
    classes = script["variables"]["classes"]
    assert classes == {
        "temperature": {"device_class": "temperature", "unit": "°C"},
        "humidity": {"device_class": "humidity", "unit": "%"},
        "pressure": {"device_class": "atmospheric_pressure", "unit": "hPa"},
        "voltage": {"device_class": "voltage", "unit": "V"},
        "illuminance": {"device_class": "illuminance", "unit": "lx"},
        "altitude": {"device_class": "distance", "unit": "m"},
    }
    assert script["variables"]["diagnostic_ids"] == [10, 11, 12, 13, 27]   # edge/docs/field-demo.md: chip V and °C
    text = block("solaris_publish_sensor_discovery")
    assert "'solaris_' ~ device_id ~ '_' ~ r.name ~ '_' ~ r.sensor_id" in text          # unique_id
    assert 'homeassistant/sensor/{{ device_id }}/{{ key }}/config' in text
    assert "classes.get(r.name)" in text and "r.sensor_id in diagnostic_ids" in text
    for per_type in ("r.name == ", "name == 'temperature'", "'tilt'", "'heading'"):   # no per-type code paths
        assert per_type not in text, per_type
    # the value template: reading picked by sensor_id and name; null -> None (unknown); absent -> last value
    for part in ("selectattr('sensor_id', 'eq', ", "selectattr('name', 'eq', '", "'None' if r[0].value is none",
                 "this.state not in ['unknown', 'unavailable']"):
        assert part in text, part


def test_new_readings_are_remembered_and_removed_with_the_node():
    ingest = block("solaris_ingest") if "  solaris_ingest:\n" in TEXT else TEXT[TEXT.index("- id: solaris_ingest"):]
    assert "reading_keys: \"{{ new_keys }}\"" in ingest and "action: script.solaris_publish_sensor_discovery" in ingest
    remove = block("solaris_remove_node")
    assert ".get('readings')" in remove and 'homeassistant/sensor/{{ device_id }}/{{ repeat.item }}/config' in remove
    registry = TEXT[TEXT.index("Solaris node registry"):TEXT.index("Solaris tag registry")]
    assert "d.reading_keys" in registry   # NodeRecord.readings merges the new keys
