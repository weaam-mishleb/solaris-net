"""The Field Console's live source (ha/www/solaris/console/ha-source.js) on a fake `hass` object.

Runs the file the browser loads under Node; skipped when Node is not installed. Run from project/:
    python -m pytest -q ha/tests/test_console_ha_source.py

SCRUM-50: nodes registered before the names change have area-prefixed entity ids
(sensor.solaris_kind_unknown_solaris_<id>_*), new ones sensor.solaris_<id>_*. The console must find
both by device identifier and unique_id, never by entity id pattern.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

PROJECT = Path(__file__).resolve().parents[2]
CONSOLE = PROJECT / "ha" / "www" / "solaris" / "console"
NODE = shutil.which("node")
pytestmark = pytest.mark.skipif(NODE is None, reason="Node.js not installed")

NOW = "2026-12-04T10:00:00+00:00"


@pytest.fixture(scope="module")
def source_dir(tmp_path_factory) -> Path:
    # ha-source.js imports ./util.js: an ES-module package with both files, as the browser has them
    d = tmp_path_factory.mktemp("console")
    (d / "package.json").write_text('{"type": "module"}', encoding="utf-8")
    for name in ("ha-source.js", "util.js"):
        shutil.copyfile(CONSOLE / name, d / name)
    return d


def build(source_dir: Path, hass: dict, config: dict | None = None) -> dict:
    """devices() and tags() of a HaSource given `hass` (Date.now() is the real clock)."""
    script = (
        f"const {{ HaSource }} = await import({json.dumps((source_dir / 'ha-source.js').as_uri())});"
        "const [hass, config] = JSON.parse(process.argv[1]);"
        "const s = new HaSource();"
        "await s.start({ t: (k, v) => k, lang: 'en', config, catalog: { kinds: { unknown: {}, sm: {} } } });"
        "s.setHass(hass);"
        "process.stdout.write(JSON.stringify({ devices: s.devices(), tags: s.tags() }));"
    )
    out = subprocess.run([NODE, "--input-type=module", "-e", script, json.dumps([hass, config or {}])],
                         capture_output=True, text=True, timeout=30, check=True, cwd=source_dir)
    return json.loads(out.stdout)


def node_entities(dev: str, ident: str, prefix: str) -> tuple[dict, dict]:
    """Registry entries and states of one node whose entity ids start with `prefix`."""
    ents, states = {}, {}

    def add(domain: str, suffix: str, state: str, **attrs) -> None:
        eid = f"{domain}.{prefix}_{suffix}"
        ents[eid] = {"entity_id": eid, "device_id": dev, "unique_id": f"solaris_{ident}_{suffix}"}
        states[eid] = {"entity_id": eid, "state": state, "attributes": attrs, "last_updated": NOW, "last_changed": NOW}

    add("device_tracker", "location", "home", latitude=32.1, longitude=35.1)
    add("sensor", "battery_percentage", "87", device_class="battery", unit_of_measurement="%")
    add("sensor", "rssi", "-71", device_class="signal_strength", unit_of_measurement="dBm")
    add("sensor", "temperature_1", "21.5", unit_of_measurement="°C", sensor_id=1, friendly_name="Node A Temperature 1")
    return ents, states


def two_pattern_hass() -> dict:
    old_e, old_s = node_entities("dev-old", "631fb25d", "solaris_kind_unknown_solaris_631fb25d")
    new_e, new_s = node_entities("dev-new", "map-01", "solaris_map_01")
    devices = {
        "dev-old": {"id": "dev-old", "name": "Node A", "identifiers": [["mqtt", "solaris_631fb25d"]]},
        "dev-new": {"id": "dev-new", "name": "North post", "identifiers": [["mqtt", "solaris_map-01"]]},
        "dev-tag": {"id": "dev-tag", "name": "Weaam phone", "identifiers": [["mqtt", "solaris_tag:a1b20001"]]},
    }
    tag_eid = "device_tracker.tag_a1b20001"
    entities = {**old_e, **new_e, tag_eid: {"entity_id": tag_eid, "device_id": "dev-tag", "unique_id": "solaris_tag_a1b20001"}}
    states = {**old_s, **new_s, tag_eid: {"entity_id": tag_eid, "state": "home", "last_updated": NOW,
                                          "attributes": {"latitude": 32.1, "longitude": 35.1, "heard_by": "631fb25d",
                                                         "friendly_name": "Weaam phone"}}}
    registry = {"631fb25d": {"kind": "unknown", "last_rx": NOW}, "map-01": {"kind": "unknown", "last_rx": NOW}}
    states["sensor.solaris_node_registry"] = {"entity_id": "sensor.solaris_node_registry", "state": "2",
                                              "attributes": {"nodes": registry}}
    return {"devices": devices, "entities": entities, "states": states, "config": {}}


def test_a_node_of_each_entity_id_pattern_is_found_with_its_readings(source_dir):
    m = build(source_dir, two_pattern_hass())
    nodes = {d["id"]: d for d in m["devices"] if d["id"] != "gateway"}
    assert set(nodes) == {"631fb25d", "map-01"}
    for n in nodes.values():
        assert (n["lat"], n["lon"]) == (32.1, 35.1)
        assert n["battery"] == 87 and n["rssi"] == -71
        assert [r["sid"] for r in n["readings"] if r["value"] is not None] == [1]
    assert nodes["631fb25d"]["tagsHeard"] == ["a1b20001"]
    # a renamed tag (device name "Weaam phone") is found by its identifier too
    assert [g["id"] for g in m["tags"]] == ["a1b20001"] and m["tags"][0]["heardBy"] == "631fb25d"


# --- SCRUM-50 / SCRUM-61: names, ignored ids, tag staleness --------------------------------------

def with_names(hass: dict, names: dict) -> dict:
    hass["states"]["sensor.solaris_names"] = {"entity_id": "sensor.solaris_names", "state": str(len(names)),
                                              "attributes": {"names": names, "rev": "1"}}
    return hass


def entry(kind: str, ident: str, name: str, ignored: bool = False) -> dict:
    return {f"{kind}:{ident}": {"id": ident, "kind": kind, "name": name, "ignored": ignored, "owner": None,
                                "source": "manual", "number": None}}


def test_names_and_ignored_ids_come_from_the_names_sensor(source_dir):
    hass = with_names(two_pattern_hass(), {**entry("node", "631fb25d", "Node A"), **entry("node", "map-01", "North post"),
                                           **entry("tag", "a1b20001", "Weaam phone", ignored=True)})
    m = build(source_dir, hass)
    nodes = {d["id"]: d for d in m["devices"]}
    assert nodes["631fb25d"]["name"] == "Node A" and nodes["map-01"]["name"] == "North post"
    tag = m["tags"][0]
    assert (tag["name"], tag["ignored"], tag["heardByName"]) == ("Weaam phone", True, "Node A")
    assert nodes["631fb25d"]["tagsHeardNames"] == ["Weaam phone"]
    # the reading label drops the device's display name, not only the "Solaris <id> " prefix
    assert [r["label"] for r in nodes["631fb25d"]["readings"] if r["value"] is not None] == ["Temperature 1"]


def test_without_names_nothing_changes(source_dir):
    m = build(source_dir, two_pattern_hass())
    assert all(d.get("name") is None and not d.get("ignored") for d in m["devices"])
    assert m["tags"][0]["name"] is None and m["tags"][0]["ignored"] is False


def test_tag_stale_after_tag_stale_s(source_dir):
    hass = two_pattern_hass()
    old = "2000-01-01T00:00:00+00:00"   # long ago
    hass["states"]["device_tracker.tag_a1b20001"]["last_updated"] = old
    assert build(source_dir, hass, {"tag_stale_s": 90})["tags"][0]["stale"] is True
    fresh = two_pattern_hass()
    fresh["states"]["device_tracker.tag_a1b20001"]["last_updated"] = None
    fresh["states"]["device_tracker.tag_a1b20001"]["attributes"]["timestamp"] = "2999-01-01T00:00:00+00:00"
    assert build(source_dir, fresh, {"tag_stale_s": 90})["tags"][0]["stale"] is False


def test_names_calls_the_ha_script_with_the_operators_session(source_dir):
    script = (
        f"const {{ HaSource }} = await import({json.dumps((source_dir / 'ha-source.js').as_uri())});"
        "const s = new HaSource(); const calls = [];"
        "await s.start({ t: k => k, lang: 'en', config: {}, catalog: { kinds: { unknown: {} } } });"
        "s.setHass({ states: {}, devices: {}, entities: {}, callWS: async m => { calls.push(m);"
        "  return { response: m.service_data.name === 'x'.repeat(33) ? { ok: false, error: 'name is longer than 32 characters' } : { ok: true } }; } });"
        "const a = await s.names('set', { kind: 'tag', item_id: 'a1b20001', name: 'Weaam phone' });"
        "const b = await s.names('set', { kind: 'tag', item_id: 'a1b20001', name: 'x'.repeat(33) });"
        "const c = await s.names('nope', {});"
        "process.stdout.write(JSON.stringify({ calls, a, b, c }));"
    )
    out = json.loads(subprocess.run([NODE, "--input-type=module", "-e", script], capture_output=True, text=True,
                                    timeout=30, check=True, cwd=source_dir).stdout)
    assert out["calls"][0] == {"type": "call_service", "domain": "script", "service": "solaris_set_name",
                               "service_data": {"kind": "tag", "item_id": "a1b20001", "name": "Weaam phone"},
                               "return_response": True}
    assert out["a"] == {"ok": True}
    assert out["b"] == {"ok": False, "error": "name is longer than 32 characters"}
    assert out["c"]["ok"] is False and len(out["calls"]) == 2
