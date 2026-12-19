"""Validate the Solaris Net MQTT v0.1 contract fixtures.

Usage (from project/):
    python contracts/validate_examples.py            # check all fixtures + contract doc examples
    python contracts/validate_examples.py --strict   # also WARN on fields the schema does not define

Rules (contracts/mqtt-v0.1.md):
  * two topic families: solaris/nodes/<device_id>/<type> (sections 2-3.3, 3.6) and
    solaris/tags/<tag_id>/location (section 3.5); the topic decides which schema applies;
  * every file in examples/v0.1/valid/ MUST pass;
  * every file in examples/v0.1/invalid/ MUST fail, and an error MUST name its "expect_error";
  * every ```json payload in section 3 of mqtt-v0.1.md MUST pass.
v0.2 DRAFT (contracts/mqtt-v0.2.md, PR #53): the same three checks for examples/v0.2/ and
section 4 of mqtt-v0.2.md, with validate_v02_message(), and a separate summary line.
v0.3 DRAFT (contracts/mqtt-v0.3.md): the same for examples/v0.3/ and section 5 of mqtt-v0.3.md,
with validate_v03_message(), and its own summary line.
Exit code 0 only if everything behaved as expected.

This module is also imported by simulator/publish_fixture.py, so the topic rules below are
the single source of truth for Python tooling (constitution III). Importing has no side effects.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

from jsonschema import Draft202012Validator

# --- Contract constants (single source for Python tooling) ---------------------------------
CONTRACT_DIR = Path(__file__).resolve().parent
SCHEMA_PATH = CONTRACT_DIR / "schemas" / "mqtt-v0.1.schema.json"
EXAMPLES_DIR = CONTRACT_DIR / "examples" / "v0.1"
CONTRACT_DOC = CONTRACT_DIR / "mqtt-v0.1.md"

TOPIC_RE = re.compile(r"^solaris/nodes/(?P<device_id>[^/]+)/(?P<type>[^/]+)$")
TOPIC_TEMPLATE = "solaris/nodes/{device_id}/{type}"
V01_TYPES = ("battery", "heartbeat", "location", "sensors")
# Sensor readings (section 3.6): registry name -> unit (binary-protocol.md, sensor type registry).
# A type the Gateway does not know is published as type_<hex code> with an empty unit.
SENSOR_UNITS = {
    "temperature": "°C", "humidity": "%RH", "pressure": "hPa", "illuminance": "lx", "soil_moisture": "%",
    "voltage": "V", "altitude": "m", "acceleration": "g", "angular_rate": "deg/s", "magnetic_field": "µT",
    "heading": "deg", "tilt": "deg",
}
UNKNOWN_SENSOR_RE = re.compile(r"^type_[0-9a-f]{2}$")
# Tag locations (section 3.5): a second topic family; payloads use $defs/tag_location.
TAG_TOPIC_RE = re.compile(r"^solaris/tags/(?P<tag_id>[^/]+)/(?P<type>[^/]+)$")
TAG_TOPIC_TEMPLATE = "solaris/tags/{tag_id}/{type}"
TAG_TYPES = ("location",)
TAG_SCHEMA_DEF = "tag_location"
RESERVED_TOPIC_RES = (
    re.compile(r"^solaris/nodes/[^/]+/cmd$"),           # downlink commands (v0.2+)
    re.compile(r"^solaris/gateway/[^/]+/status$"),      # gateway status (v0.2+)
    re.compile(r"^solaris/v\d+(/.*)?$"),                # future major versions
)
# --- v0.2 DRAFT (contracts/mqtt-v0.2.md, PR #53): the poll topics --------------------------
# Kept apart from the v0.1 rules: validate_message() stays v0.1-only, because the Gateway
# translator and the simulators rely on it. Use validate_v02_message() for these topics.
SCHEMA_V02_PATH = CONTRACT_DIR / "schemas" / "mqtt-v0.2.schema.json"
EXAMPLES_V02_DIR = CONTRACT_DIR / "examples" / "v0.2"
CONTRACT_DOC_V02 = CONTRACT_DIR / "mqtt-v0.2.md"
GATEWAY_TOPIC_RE = re.compile(r"^solaris/gateway/(?P<gateway_id>[^/]+)/(?P<type>[^/]+)$")
GATEWAY_TOPIC_TEMPLATE = "solaris/gateway/{gateway_id}/{type}"
V02_GATEWAY_TYPES = ("poll",)            # on solaris/gateway/<gateway_id>/<type>
V02_NODE_TYPES = ("poll_response",)      # on solaris/nodes/<device_id>/<type>
V02_TYPES = V02_GATEWAY_TYPES + V02_NODE_TYPES
# --- v0.3 DRAFT (contracts/mqtt-v0.3.md): text messages and node_info --------------------------
SCHEMA_V03_PATH = CONTRACT_DIR / "schemas" / "mqtt-v0.3.schema.json"
EXAMPLES_V03_DIR = CONTRACT_DIR / "examples" / "v0.3"
CONTRACT_DOC_V03 = CONTRACT_DIR / "mqtt-v0.3.md"
V03_GATEWAY_TYPES = ("text",)            # on solaris/gateway/<gateway_id>/<type>
V03_NODE_TYPES = ("node_info",)          # on solaris/nodes/<device_id>/<type>
V03_TYPES = V03_GATEWAY_TYPES + V03_NODE_TYPES
V03_RETAIN = {"text": False, "node_info": True}
MAX_TEXT_BYTES = 160                      # W3
MAX_FROM_BYTES = 32                       # ChannelText::kMaxSender
MAX_PATH_BYTES = 64                       # MeshCore MAX_PATH_SIZE
# --------------------------------------------------------------------------------------------

_REQUIRED_RE = re.compile(r"'([^']+)' is a required property")


def load_schema() -> dict:
    with SCHEMA_PATH.open(encoding="utf-8") as fh:
        return json.load(fh)


def _type_schema(root: dict, msg_type: str) -> dict:
    """Root schema narrowed to one $defs entry, so errors point at the exact field."""
    sub = {k: v for k, v in root.items() if k not in ("oneOf", "properties", "required")}
    sub["$ref"] = f"#/$defs/{msg_type}"
    return sub


def _schema_errors(root: dict, def_name: str, payload: dict) -> list[tuple[str, str]]:
    validator = Draft202012Validator(_type_schema(root, def_name))
    return [(_error_field(err), err.message)
            for err in sorted(validator.iter_errors(payload), key=lambda e: list(e.absolute_path))]


def is_tag_topic(topic: str | None) -> bool:
    return bool(TAG_TOPIC_RE.match(topic or ""))


def _validate_tag(topic: str, payload, retain, root: dict) -> list[tuple[str, str]]:
    """Section 3.5: solaris/tags/<tag_id>/location."""
    errors: list[tuple[str, str]] = []
    m = TAG_TOPIC_RE.match(topic)
    if m.group("type") not in TAG_TYPES:
        errors.append(("topic", f"tag topic type '{m.group('type')}' is not one of {TAG_TYPES}"))
    if retain is not True:
        errors.append(("retain", "tag messages must be published with retain=true"))
    if not isinstance(payload, dict):
        errors.append(("(root)", "payload must be a JSON object"))
        return errors
    errors += _schema_errors(root, TAG_SCHEMA_DEF, payload)
    if payload.get("tag_id") != m.group("tag_id"):
        errors.append(("tag_id", f"payload tag_id {payload.get('tag_id')!r} != topic tag_id {m.group('tag_id')!r}"))
    if payload.get("type") in TAG_TYPES and payload.get("type") != m.group("type"):
        errors.append(("type", f"payload type {payload.get('type')!r} != topic type {m.group('type')!r}"))
    return errors


def _error_field(err) -> str:
    if err.validator == "required":
        m = _REQUIRED_RE.search(err.message)
        if m:
            return m.group(1)
    return ".".join(str(p) for p in err.absolute_path) or "(root)"


def validate_message(topic: str, payload, retain: bool = True, root: dict | None = None):
    """Return a list of (field, message) errors; empty list means valid."""
    root = root or load_schema()
    if is_tag_topic(topic):
        return _validate_tag(topic, payload, retain, root)
    errors: list[tuple[str, str]] = []

    m = TOPIC_RE.match(topic or "")
    if any(r.match(topic or "") for r in RESERVED_TOPIC_RES):
        errors.append(("topic", f"'{topic}' is reserved for v0.2+ and must not be published"))
    elif not m:
        errors.append(("topic", f"'{topic}' does not match {TOPIC_TEMPLATE}"))
    elif m.group("type") not in V01_TYPES:
        errors.append(("topic", f"topic type '{m.group('type')}' is not a v0.1 type {V01_TYPES}"))

    if retain is not True:
        errors.append(("retain", "v0.1 messages must be published with retain=true"))

    if not isinstance(payload, dict):
        errors.append(("(root)", "payload must be a JSON object"))
        return errors

    msg_type = payload.get("type")
    if msg_type not in V01_TYPES:
        errors.append(("type", f"type {msg_type!r} must be one of {V01_TYPES}"))
    else:
        errors += _schema_errors(root, msg_type, payload)

    if msg_type == "sensors":
        errors += _sensor_rules(payload)
    if m:
        if payload.get("device_id") != m.group("device_id"):
            errors.append(("device_id", f"payload device_id {payload.get('device_id')!r} != topic "
                                        f"device_id {m.group('device_id')!r}"))
        if msg_type in V01_TYPES and msg_type != m.group("type"):
            errors.append(("type", f"payload type {msg_type!r} != topic type {m.group('type')!r}"))
    return errors


def _sensor_rules(payload: dict) -> list[tuple[str, str]]:
    """Section 3.6 rules JSON Schema cannot express: unique sensor_id, registry names and units."""
    errors: list[tuple[str, str]] = []
    readings = payload.get("readings")
    if not isinstance(readings, list):
        return errors
    seen: set = set()
    for i, r in enumerate(readings):
        if not isinstance(r, dict):
            continue
        sid, name, unit = r.get("sensor_id"), r.get("name"), r.get("unit")
        if isinstance(sid, int):
            if sid in seen:
                errors.append(("readings", f"sensor_id {sid} appears twice in one message"))
            seen.add(sid)
        if isinstance(name, str) and isinstance(unit, str):
            if name in SENSOR_UNITS and unit != SENSOR_UNITS[name]:
                errors.append((f"readings.{i}.unit", f"unit {unit!r} is not the registry unit of {name!r} ({SENSOR_UNITS[name]!r})"))
            elif name not in SENSOR_UNITS and not UNKNOWN_SENSOR_RE.match(name):
                errors.append((f"readings.{i}.name", f"name {name!r} is not in the sensor registry and not type_<hex>"))
            elif UNKNOWN_SENSOR_RE.match(name) and unit != "":
                errors.append((f"readings.{i}.unit", f"a {name} reading has no registry unit: unit must be empty"))
    return errors


# --- v0.2 DRAFT ----------------------------------------------------------------------------

def is_v02_topic(topic: str | None) -> bool:
    """A v0.2 topic: solaris/gateway/<gateway_id>/<type> (not the reserved status or
    a v0.3 type), or a node topic whose type is a v0.2 node type. Consumers route these to validate_v02_message()."""
    t = topic or ""
    if any(r.match(t) for r in RESERVED_TOPIC_RES):
        return False
    if m := GATEWAY_TOPIC_RE.match(t):
        return m.group("type") not in V03_GATEWAY_TYPES
    m = TOPIC_RE.match(t)
    return bool(m and m.group("type") in V02_NODE_TYPES)


def v02_topic(payload: dict) -> str:
    """The topic a v0.2 payload is published on (decided by its type)."""
    if payload.get("type") in V02_GATEWAY_TYPES:
        return GATEWAY_TOPIC_TEMPLATE.format(gateway_id=payload.get("device_id"), type=payload.get("type"))
    return TOPIC_TEMPLATE.format(device_id=payload.get("device_id"), type=payload.get("type"))


_V02_VALIDATORS: dict | None = None


def load_schema_v02() -> dict:
    with SCHEMA_V02_PATH.open(encoding="utf-8") as fh:
        return json.load(fh)


def _v02_validators() -> dict:
    """One validator per v0.2 type. The v0.2 schema refers to the v0.1 base by URI, so the
    common fields have one definition (mqtt-v0.1.schema.json)."""
    global _V02_VALIDATORS
    if _V02_VALIDATORS is None:
        from referencing import Registry, Resource   # ships with jsonschema
        v01, v02 = load_schema(), load_schema_v02()
        registry = Registry().with_resource(v01["$id"], Resource.from_contents(v01))
        _V02_VALIDATORS = {t: Draft202012Validator(_type_schema(v02, t), registry=registry) for t in V02_TYPES}
    return _V02_VALIDATORS


def validate_v02_message(topic: str, payload, retain: bool = True) -> list[tuple[str, str]]:
    """v0.2 DRAFT: return a list of (field, message) errors; empty list means valid."""
    errors: list[tuple[str, str]] = []
    t = topic or ""
    gm = GATEWAY_TOPIC_RE.match(t)
    m, allowed = (gm, V02_GATEWAY_TYPES) if gm else (TOPIC_RE.match(t), V02_NODE_TYPES)
    if any(r.match(t) for r in RESERVED_TOPIC_RES):
        errors.append(("topic", f"'{topic}' is reserved and must not be published"))
        m = None
    elif not m:
        errors.append(("topic", f"'{topic}' matches neither {GATEWAY_TOPIC_TEMPLATE} nor {TOPIC_TEMPLATE}"))
    elif m.group("type") not in allowed:
        errors.append(("topic", f"topic type '{m.group('type')}' is not a v0.2 type of this topic family {allowed}"))

    if retain is not True:
        errors.append(("retain", "v0.2 messages must be published with retain=true"))
    if not isinstance(payload, dict):
        errors.append(("(root)", "payload must be a JSON object"))
        return errors

    msg_type = payload.get("type")
    if msg_type not in V02_TYPES:
        errors.append(("type", f"type {msg_type!r} must be one of {V02_TYPES}"))
    else:
        validator = _v02_validators()[msg_type]
        errors += [(_error_field(e), e.message)
                   for e in sorted(validator.iter_errors(payload), key=lambda e: list(e.absolute_path))]
    if msg_type == "poll" and payload.get("timestamp") != payload.get("sent_ts"):
        errors.append(("timestamp", "a poll's timestamp must equal its sent_ts (v0.2 section 2)"))
    if m:
        topic_id = m.group(1)
        if payload.get("device_id") != topic_id:
            errors.append(("device_id", f"payload device_id {payload.get('device_id')!r} != topic id {topic_id!r}"))
        if msg_type in V02_TYPES and msg_type != m.group("type"):
            errors.append(("type", f"payload type {msg_type!r} != topic type {m.group('type')!r}"))
    return errors


# --- v0.3 DRAFT ----------------------------------------------------------------------------

def _v03_topic_match(topic: str | None) -> re.Match | None:
    """The topic split as (id, type) when its type belongs to that topic family in v0.3."""
    m = GATEWAY_TOPIC_RE.match(topic or "")
    if m:
        return m if m.group("type") in V03_GATEWAY_TYPES else None
    m = TOPIC_RE.match(topic or "")
    return m if m and m.group("type") in V03_NODE_TYPES else None


def is_v03_topic(topic: str | None) -> bool:
    """A v0.3 topic: solaris/gateway/<gateway_id>/text or solaris/nodes/<device_id>/node_info.
    Consumers route these to validate_v03_message()."""
    return _v03_topic_match(topic) is not None


def v03_topic(payload: dict) -> str:
    """The topic a v0.3 payload is published on (decided by its type)."""
    if payload.get("type") in V03_GATEWAY_TYPES:
        return GATEWAY_TOPIC_TEMPLATE.format(gateway_id=payload.get("device_id"), type=payload.get("type"))
    return TOPIC_TEMPLATE.format(device_id=payload.get("device_id"), type=payload.get("type"))


_V03_VALIDATORS: dict | None = None


def load_schema_v03() -> dict:
    with SCHEMA_V03_PATH.open(encoding="utf-8") as fh:
        return json.load(fh)


def _v03_validators() -> dict:
    global _V03_VALIDATORS
    if _V03_VALIDATORS is None:
        from referencing import Registry, Resource   # ships with jsonschema
        v01, v03 = load_schema(), load_schema_v03()
        registry = Registry().with_resource(v01["$id"], Resource.from_contents(v01))
        _V03_VALIDATORS = {t: Draft202012Validator(_type_schema(v03, t), registry=registry) for t in V03_TYPES}
    return _V03_VALIDATORS


def _text_rules(payload: dict) -> list[tuple[str, str]]:
    """What JSON Schema cannot say about a text (contracts/mqtt-v0.3.md section 2)."""
    errors = []
    text = payload.get("text")
    if isinstance(text, str) and len(text.encode("utf-8")) > MAX_TEXT_BYTES:
        errors.append(("text", f"{len(text.encode('utf-8'))} UTF-8 bytes, at most {MAX_TEXT_BYTES} (W3)"))
    sender, device = payload.get("from"), payload.get("from_device")
    if isinstance(sender, str):
        if len(sender.encode("utf-8")) > MAX_FROM_BYTES:
            errors.append(("from", f"{len(sender.encode('utf-8'))} UTF-8 bytes, at most {MAX_FROM_BYTES}"))
        if isinstance(device, str) and sender != f"SOL-{device}" and not sender.startswith(f"SOL-{device} "):
            errors.append(("from_device", f"from {sender!r} does not name device {device!r}"))
    path = payload.get("path")
    if isinstance(path, list) and all(isinstance(h, str) for h in path):
        if len({len(h) for h in path}) > 1:
            errors.append(("path", "every hop hash in one path has the same size"))
        if sum(len(h) for h in path) // 2 > MAX_PATH_BYTES:
            errors.append(("path", f"more than {MAX_PATH_BYTES} path bytes (MeshCore MAX_PATH_SIZE)"))
        hops = payload.get("hops")
        if isinstance(hops, int) and not isinstance(hops, bool) and hops != len(path):
            errors.append(("hops", f"hops {hops} != {len(path)} entries in path"))
    return errors


def validate_v03_message(topic: str, payload, retain: bool | None = None) -> list[tuple[str, str]]:
    """v0.3 DRAFT: return a list of (field, message) errors; empty list means valid. retain None =
    not known (e.g. the receiver cannot tell); otherwise text must be retain=false, node_info true."""
    errors: list[tuple[str, str]] = []
    m = _v03_topic_match(topic)
    if not m:
        errors.append(("topic", f"'{topic}' is not a v0.3 topic (gateway: {V03_GATEWAY_TYPES}, node: {V03_NODE_TYPES})"))
    if not isinstance(payload, dict):
        errors.append(("(root)", "payload must be a JSON object"))
        return errors
    msg_type = payload.get("type")
    if msg_type not in V03_TYPES:
        errors.append(("type", f"type {msg_type!r} must be one of {V03_TYPES}"))
    else:
        if retain is not None and retain is not V03_RETAIN[msg_type]:
            errors.append(("retain", f"{msg_type} must be published with retain={str(V03_RETAIN[msg_type]).lower()}"))
        validator = _v03_validators()[msg_type]
        errors += [(_error_field(e), e.message)
                   for e in sorted(validator.iter_errors(payload), key=lambda e: list(e.absolute_path))]
        if msg_type == "text":
            errors += _text_rules(payload)
    if m:
        if payload.get("device_id") != m.group(1):
            errors.append(("device_id", f"payload device_id {payload.get('device_id')!r} != topic id {m.group(1)!r}"))
        if msg_type in V03_TYPES and msg_type != m.group("type"):
            errors.append(("type", f"payload type {msg_type!r} != topic type {m.group('type')!r}"))
    return errors


def unknown_fields_v03(payload: dict) -> list[str]:
    known = set(load_schema()["$defs"]["base"]["properties"])
    t = payload.get("type")
    if t in V03_TYPES:
        known |= set(load_schema_v03()["$defs"][t].get("properties", {}))
    return sorted(k for k in payload if k not in known)


def unknown_fields_v02(payload: dict) -> list[str]:
    known = set(load_schema()["$defs"]["base"]["properties"])
    t = payload.get("type")
    if t in V02_TYPES:
        known |= set(load_schema_v02()["$defs"][t].get("properties", {}))
    return sorted(k for k in payload if k not in known)


def unknown_fields(payload: dict, root: dict) -> list[str]:
    """Fields not defined by the schema (allowed by the tolerant-reader rule; --strict warns)."""
    if "tag_id" in payload:
        return sorted(k for k in payload if k not in root["$defs"][TAG_SCHEMA_DEF]["properties"])
    known = set(root["$defs"]["base"]["properties"])
    t = payload.get("type")
    if t in V01_TYPES:
        known |= set(root["$defs"][t].get("properties", {}))
    return sorted(k for k in payload if k not in known)


def _doc_payloads(doc: Path = CONTRACT_DOC, section_no: int = 3) -> list[tuple[str, dict]]:
    """Every ```json block in one section of a contract document."""
    text = doc.read_text(encoding="utf-8")
    start = text.find(f"## {section_no}.")
    end = text.find(f"## {section_no + 1}.", start)
    section = text[start:end] if start != -1 else ""
    blocks = re.findall(r"```json\s*\n(.*?)```", section, flags=re.S)
    return [(f"{doc.name} section {section_no} example {i + 1}", json.loads(b)) for i, b in enumerate(blocks)]


def _run_examples(examples_dir: Path, validate, prefix: str, version: str, strict: bool,
                  unknown) -> tuple[bool, dict]:
    """Check examples_dir/valid (MUST pass) and examples_dir/invalid (MUST fail on expect_error)."""
    ok = True
    counts = {"valid": 0, "invalid": 0}
    for kind in ("valid", "invalid"):
        for path in sorted((examples_dir / kind).glob("*.json")):
            counts[kind] += 1
            name = f"{prefix}{kind}/{path.name}"
            try:
                fx = json.loads(path.read_text(encoding="utf-8"))
            except json.JSONDecodeError as exc:
                print(f"UNEXPECTED {name}: not valid JSON ({exc})")
                ok = False
                continue
            errs = validate(fx.get("topic"), fx.get("payload"), fx.get("retain"))
            if kind == "valid":
                if errs:
                    ok = False
                    print(f"UNEXPECTED {name}: " + "; ".join(f"{f}: {m}" for f, m in errs))
                else:
                    print(f"PASS {name}")
                if strict and isinstance(fx.get("payload"), dict):
                    for f in unknown(fx["payload"]):
                        print(f"  WARN {name}: field '{f}' is not defined in {version} (ignored by consumers)")
            else:
                expect = fx.get("expect_error")
                fields = [f for f, _ in errs]
                if not expect:
                    ok = False
                    print(f"UNEXPECTED {name}: missing 'expect_error'")
                elif not errs:
                    ok = False
                    print(f"UNEXPECTED {name}: passed, but must fail on '{expect}'")
                elif expect not in fields:
                    ok = False
                    print(f"UNEXPECTED {name}: failed on {fields}, expected '{expect}'")
                else:
                    msg = next(m for f, m in errs if f == expect)
                    print(f"FAIL (expected) {name}: {expect}: {msg}")
    return ok, counts


def _run_doc(payloads, topic_of, validate) -> tuple[bool, int]:
    ok = True
    for label, payload in payloads:
        errs = validate(topic_of(payload), payload, True)
        if errs:
            ok = False
            print(f"UNEXPECTED {label}: " + "; ".join(f"{f}: {m}" for f, m in errs))
        else:
            print(f"PASS {label}")
    return ok, len(payloads)


def _v01_doc_topic(payload: dict) -> str:
    if "tag_id" in payload:
        return TAG_TOPIC_TEMPLATE.format(tag_id=payload.get("tag_id"), type=payload.get("type"))
    return TOPIC_TEMPLATE.format(device_id=payload.get("device_id"), type=payload.get("type"))


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--strict", action="store_true",
                    help="warn about payload fields the schema does not define")
    args = ap.parse_args(argv)

    root = load_schema()
    v01 = lambda t, p, r: validate_message(t, p, r, root)  # noqa: E731
    ok, counts = _run_examples(EXAMPLES_DIR, v01, "", "v0.1", args.strict, lambda p: unknown_fields(p, root))
    doc_ok, counts["doc"] = _run_doc(_doc_payloads(), _v01_doc_topic, v01)
    ok = ok and doc_ok
    print(f"\n{counts['valid']} valid, {counts['invalid']} invalid, {counts['doc']} doc examples -> "
          + ("OK" if ok else "FAILED"))

    # v0.2 DRAFT (PR #53): its own examples and its own summary line, so the v0.1 line above
    # keeps its meaning.
    print()
    ok2, c2 = _run_examples(EXAMPLES_V02_DIR, validate_v02_message, "v0.2/", "v0.2", args.strict,
                            unknown_fields_v02)
    doc2_ok, c2["doc"] = _run_doc(_doc_payloads(CONTRACT_DOC_V02, 4), v02_topic, validate_v02_message)
    ok2 = ok2 and doc2_ok
    print(f"\nv0.2 DRAFT: {c2['valid']} valid, {c2['invalid']} invalid, {c2['doc']} doc examples -> "
          + ("OK" if ok2 else "FAILED"))

    # v0.3 DRAFT: its own examples and summary line.
    print()
    ok3, c3 = _run_examples(EXAMPLES_V03_DIR, validate_v03_message, "v0.3/", "v0.3", args.strict,
                            unknown_fields_v03)
    doc3 = _doc_payloads(CONTRACT_DOC_V03, 5)
    doc3_ok, c3["doc"] = _run_doc(doc3, v03_topic,
                                  lambda t, pl, r: validate_v03_message(t, pl, retain=None))
    ok3 = ok3 and doc3_ok
    print(f"\nv0.3 DRAFT: {c3['valid']} valid, {c3['invalid']} invalid, {c3['doc']} doc examples -> "
          + ("OK" if ok3 else "FAILED"))
    return 0 if ok and ok2 and ok3 else 1


if __name__ == "__main__":
    sys.exit(main())
