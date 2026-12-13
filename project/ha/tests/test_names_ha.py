"""HA side of the names store (SCRUM-50): checks ha/packages/solaris.yaml without a running HA.

The behaviour itself (rename live, entity ids unchanged) is checked on the stack; see the PR.
"""

from __future__ import annotations

from pathlib import Path

import yaml

PROJECT = Path(__file__).resolve().parents[2]
TEXT = (PROJECT / "ha" / "packages" / "solaris.yaml").read_text(encoding="utf-8")
COMPOSE = (PROJECT / "docker" / "docker-compose.yml").read_text(encoding="utf-8")


class HALoader(yaml.SafeLoader):
    pass


HALoader.add_multi_constructor("!", lambda loader, suffix, node: None)
PKG = yaml.load(TEXT, Loader=HALoader)


def automation(aid: str) -> dict:
    return next(a for a in PKG["automation"] if a.get("id") == aid)


def section(start: str, end: str) -> str:
    i = TEXT.index(start)
    return TEXT[i:TEXT.index(end, i)]


def test_one_shell_command_runs_the_mounted_script_with_base64_only():
    cmd = PKG["shell_command"]["solaris_names"]
    assert cmd.startswith("python3 /config/solaris_scripts/solaris_names.py {{ op }} ")
    assert "../ha/scripts:/config/solaris_scripts:ro" in COMPOSE
    call = PKG["script"]["solaris_names_call"]["sequence"][0]
    assert call["action"] == "shell_command.solaris_names"
    assert "payload | to_json | base64_encode" in call["data"]["arg"]
    # the only caller of the shell command
    assert TEXT.count("action: shell_command.solaris_names") == 1


def test_names_sensor_mirrors_the_file_and_stays_out_of_the_recorder():
    block = next(b for b in PKG["template"] if any(s.get("unique_id") == "solaris_names" for s in b.get("sensor", [])))
    assert [t["event_type"] for t in block["triggers"]] == ["solaris_names_changed"]
    attrs = block["sensor"][0]["attributes"]
    assert set(attrs) == {"names", "rev"}
    assert "sensor.solaris_names" in PKG["recorder"]["exclude"]["entities"]
    assert "solaris_names_changed" in PKG["recorder"]["exclude"]["event_types"]


def test_names_load_on_start():
    load = automation("solaris_names_load")
    assert {"trigger": "homeassistant", "event": "start"} in load["triggers"]
    assert load["actions"][0]["data"]["op"] == "get"


def test_tags_and_nodes_get_a_name_before_discovery():
    tag = automation("solaris_tag_ingest")
    steps = [s.get("action") or ("if" if "if" in s else "") for s in tag["actions"]]
    first_if = tag["actions"][1]
    assert first_if["then"][0]["action"] == "script.solaris_names_call"
    assert "'kind': 'tag'" in first_if["then"][0]["data"]["payload"]
    assert tag["actions"][2]["then"][0]["action"] == "script.solaris_publish_tag_discovery"
    assert steps.count("if") == 3
    node = automation("solaris_ingest")
    ensure = node["actions"][1]
    assert ensure["then"][0]["action"] == "script.solaris_names_call"
    assert "'kind': 'node'" in ensure["then"][0]["data"]["payload"]


def test_entity_ids_come_from_the_ids_never_from_the_names():
    tag = section("  solaris_publish_tag_discovery:", "  solaris_publish_discovery:")
    assert "'default_entity_id': 'device_tracker.tag_' ~ tid" in tag
    assert "'name': dev_name" in tag
    node = section("  solaris_publish_discovery:", "  solaris_publish_sensor_discovery:")
    assert "default_entity_id=(repeat.item.split('/')[0] ~ '.'" in node
    assert "('solaris ' ~ device_id ~ ' ' ~ configs[repeat.item].name) | slugify" in node
    sensors = section("  solaris_publish_sensor_discovery:", "  solaris_evaluate_battery:")
    assert "'default_entity_id': 'sensor.' ~ ('solaris ' ~ device_id ~ ' ' ~ label) | slugify" in sensors
    assert "'name': dev_name" in sensors
    # the display name never goes into an entity id
    for block in (tag, node, sensors):
        assert "default_entity_id" in block and "dev_name ~" not in block and "dev_name |" not in block


def test_console_scripts_return_the_result_and_reapply_names():
    for sid in ("solaris_set_name", "solaris_set_ignored", "solaris_names_reset"):
        seq = PKG["script"][sid]["sequence"]
        assert seq[0]["action"] == "script.solaris_names_call" and seq[0]["response_variable"] == "result"
        assert seq[-1]["response_variable"] == "result"
    assert set(PKG["script"]["solaris_set_name"]["fields"]) == {"kind", "item_id", "name", "owner"}
    assert "script.solaris_names_republish" in str(PKG["script"]["solaris_set_name"]["sequence"])
    assert "script.solaris_names_republish" in str(PKG["script"]["solaris_names_reset"]["sequence"])
    # ignoring changes only the console, not HA
    assert "republish" not in str(PKG["script"]["solaris_set_ignored"]["sequence"])


def test_ids_are_kept_as_text_in_payloads():
    # HA renders "12345678" as a number; every id that goes into a names payload or key is | string
    for sid in ("solaris_set_name", "solaris_set_ignored"):
        assert "item_id | string" in str(PKG["script"][sid]["sequence"][0]["data"]["payload"])
    assert "device_id | string" in automation("solaris_ingest")["actions"][1]["then"][0]["data"]["payload"]
    assert "tag_id | string" in automation("solaris_tag_ingest")["actions"][1]["then"][0]["data"]["payload"]


def test_node_republish_sends_every_config_with_the_new_name_and_unit():
    rep = PKG["script"]["solaris_republish_node"]
    actions = [s.get("action") for s in rep["sequence"]] + [s["then"][0]["action"] for s in rep["sequence"] if "if" in s]
    assert "script.solaris_publish_discovery" in actions and "script.solaris_publish_sensor_discovery" in actions
    readings = rep["sequence"][0]["variables"]["readings"]
    # units from the registry (as the node sent them), never from entity state (empty once expired)
    assert "rec.get('reading_units')" in readings and "state_attr(" not in readings
    # a reading with an unknown unit is skipped, not republished without its unit
    assert "{%- if k in units or rname in classes -%}" in readings
    assert rep["variables"]["classes"] == PKG["script"]["solaris_publish_sensor_discovery"]["variables"]["classes"]


def test_registry_records_reading_units_and_ingest_republishes_on_backfill():
    reg = next(b for b in PKG["template"] if any(s.get("unique_id") == "solaris_node_registry" for s in b.get("sensor", [])))
    assert "reading_units=dict(rec.get('reading_units') or {}, **d.reading_units)" in reg["sensor"][0]["attributes"]["nodes"]
    ingest = automation("solaris_ingest")
    variables = next(s["variables"] for s in ingest["actions"] if "variables" in s and "unit_updates" in s["variables"])
    assert "r.unit" in variables["unit_updates"]
    seen = [s for s in str(ingest["actions"]).split("'event': 'solaris_node_seen'")[1:]]
    assert any("'reading_units': '{{ unit_updates }}'" in s for s in seen)
    last = ingest["actions"][-1]
    assert last["then"][0]["action"] == "script.solaris_republish_node"
    assert "unit_updates" in last["if"][0]["value_template"]
