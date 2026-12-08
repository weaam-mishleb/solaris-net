"""Regression on the running stack (SCRUM-50 units bug): a rename republishes the node's discovery,
and every reading config must keep its unit, also right after an HA restart (when the entities are
still unavailable and their states carry no unit).

Needs the dev stack (docker/), docker/.ha-token and the observer account in docker/.mqtt-credentials; restarts HA and renames
one node back and forth. Skipped unless SOLARIS_STACK_TESTS=1. Run from project/:
    SOLARIS_STACK_TESTS=1 python -m pytest -q ha/tests/test_names_stack.py
Optional: SOLARIS_STACK_NODE=<node id> (default: the first registry node with recorded units).
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

PROJECT = Path(__file__).resolve().parents[2]
pytestmark = pytest.mark.skipif(os.getenv("SOLARIS_STACK_TESTS") != "1", reason="needs the running stack")
HA_URL = os.getenv("HA_URL", "http://localhost:8123")
MQTT_HOST, MQTT_PORT = os.getenv("SOLARIS_MQTT_HOST", "localhost"), int(os.getenv("SOLARIS_MQTT_PORT", "1883"))
HA_CONTAINER = os.getenv("SOLARIS_HA_CONTAINER", "solaris-homeassistant")


@pytest.fixture(scope="module")
def tidy():
    sys.path.insert(0, str(PROJECT / "simulator"))
    import ha_tidy
    return ha_tidy


def ha(tidy):
    return tidy.HA(HA_URL, tidy.ha_token())


def wait_for(fn, timeout: float, what: str):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        try:
            v = fn()
            if v:
                return v
        except Exception:   # HA restarting: connection refused, websocket closed
            pass
        time.sleep(2)
    raise AssertionError(f"timed out waiting for {what}")


def registry(conn) -> dict:
    st = next(s for s in conn.call({"type": "get_states"}) if s["entity_id"] == "sensor.solaris_node_registry")
    return st["attributes"].get("nodes") or {}


def retained_configs(tidy, node: str) -> dict[str, dict]:
    """Retained sensor discovery configs of one node: key -> config."""
    import paho.mqtt.client as mqtt
    creds = tidy.read_kv(PROJECT / "docker" / ".mqtt-credentials")
    # the read-only observer account: the publisher may not read homeassistant/# (mosquitto acl)
    user = os.getenv("MQTT_OBSERVER_USER") or creds.get("MQTT_OBSERVER_USER")
    pw = os.getenv("MQTT_OBSERVER_PASSWORD") or creds.get("MQTT_OBSERVER_PASSWORD")
    got: dict[str, dict] = {}
    c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, protocol=mqtt.MQTTv311)
    c.username_pw_set(user, pw)
    c.on_message = lambda cl, ud, m: m.payload and got.__setitem__(m.topic.split("/")[3], json.loads(m.payload))
    c.connect(MQTT_HOST, MQTT_PORT)
    c.subscribe(f"homeassistant/sensor/{node}/+/config", qos=1)
    c.loop_start()
    time.sleep(2)   # retained messages arrive right after the subscription
    c.loop_stop()
    c.disconnect()
    return got


def rename(conn, node: str, name: str) -> None:
    r = conn.call({"type": "call_service", "domain": "script", "service": "solaris_set_name",
                   "service_data": {"kind": "node", "item_id": node, "name": name}, "return_response": True})
    assert r["response"]["ok"], r["response"]


def check_units(tidy, node: str, units: dict, name: str) -> None:
    def ready():
        cfgs = retained_configs(tidy, node)
        return cfgs if all(cfgs.get(k, {}).get("device", {}).get("name") == name for k in units) else None
    cfgs = wait_for(ready, 60, f"{node}'s configs republished as {name!r}")
    missing = {k: units[k] for k in units if not cfgs[k].get("unit_of_measurement")}
    assert not missing, f"readings republished without a unit: {missing}"
    wrong = {k: (units[k], cfgs[k]["unit_of_measurement"]) for k in units
             if units[k] and "device_class" not in cfgs[k] and cfgs[k]["unit_of_measurement"] != units[k]}
    assert not wrong, f"readings republished with another unit: {wrong}"


def test_every_reading_keeps_its_unit_after_a_rename_and_after_an_ha_restart(tidy):
    conn = ha(tidy)
    nodes = registry(conn)
    node = os.getenv("SOLARIS_STACK_NODE") or next((n for n, r in sorted(nodes.items()) if r.get("reading_units")), None)
    if not node:
        pytest.skip("no node with recorded reading units on the stack (run the simulator first)")
    units = {k: u for k, u in nodes[node]["reading_units"].items() if u}
    names = conn.call({"type": "call_service", "domain": "script", "service": "solaris_names_call",
                       "service_data": {"op": "get", "payload": {}}, "return_response": True})["response"]
    original = names["names"].get(f"node:{node}", {}).get("name")
    if not original:   # the store cannot remove a name again: never leave a test name behind
        pytest.skip(f"node {node} has no name yet to restore afterwards (let it report once first)")
    try:
        rename(conn, node, "Units check 1")
        check_units(tidy, node, units, "Units check 1")
        # restart: the entities come back unavailable, without a unit in their state
        subprocess.run(["docker", "restart", HA_CONTAINER], check=True, capture_output=True, timeout=180)
        # fully started (MQTT connected): the console is not usable earlier either
        conn = wait_for(lambda: (lambda c: c if c.call({"type": "get_config"})["state"] == "RUNNING"
                                 and registry(c).get(node) else None)(ha(tidy)), 240, "HA after the restart")
        wait_for(lambda: conn.call({"type": "get_states"}) and any(
            s["entity_id"] == "sensor.solaris_names" and s["attributes"].get("names") for s in conn.call({"type": "get_states"})),
            120, "names loaded")
        rename(conn, node, "Units check 2")
        check_units(tidy, node, units, "Units check 2")
    finally:
        rename(ha(tidy), node, original)
