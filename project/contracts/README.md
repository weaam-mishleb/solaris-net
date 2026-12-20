# contracts/

The interface contracts between Solaris Net layers. This folder is **jointly owned** by the
reviewers named in each contract (constitution I).

## Files

| Path | What it is |
|---|---|
| [`mqtt-v0.1.md`](mqtt-v0.1.md) | **The v0.1 MQTT contract.** Topics, the 4 node payloads (incl. sensor readings `solaris/nodes/<device_id>/sensors`, §3.6), tag locations (`solaris/tags/<tag_id>/location`, §3.5), Home Assistant discovery, extensibility rules, broker users and sign-off. Start here |
| [`mqtt-v0.2.md`](mqtt-v0.2.md) | **DRAFT, not agreed** (SCRUM-55): additive poll topics for the polling demo, `solaris/gateway/<gateway_id>/poll` and `solaris/nodes/<device_id>/poll_response`; open questions closed 05.12 (Yair's review). Schema `schemas/mqtt-v0.2.schema.json`, examples in `examples/v0.2/` (checked by the validator, separate summary line). Only a local dev broker on `acl.proposed` carries these topics until it is approved |
| [`mqtt-v0.3.md`](mqtt-v0.3.md) | **DRAFT, not approved yet** (continues SCRUM-48): text messages over the mesh with their route (MeshCore channel texts, PR #66), `solaris/gateway/<gateway_id>/text` (not retained), and each device's MeshCore public key from its advert, `solaris/nodes/<device_id>/node_info`, so HQ can map path hashes to devices (§4: an unmatched or ambiguous hash is an unknown hop, never guessed). Every question was answered on 2026-12-20 (answers at the top). Schema `schemas/mqtt-v0.3.schema.json`, examples in `examples/v0.3/` (own summary line). Only a local dev broker on `acl.proposed` carries these topics until it is approved |
| `schemas/mqtt-v0.1.schema.json` | Machine-readable payload rules (JSON Schema 2020-12). It follows the document, and any difference is a bug |
| `examples/v0.1/valid/*.json` | Example messages that MUST pass. These also serve as the Gateway mock (published by `simulator/publish_fixture.py`) |
| `examples/v0.1/invalid/*.json` | Messages that MUST fail. Each breaks exactly one rule, named in `expect_error` |
| `validate_examples.py` | Checks all examples and the JSON examples inside `mqtt-v0.1.md` (and, for the v0.2 draft, `examples/v0.2/` and `mqtt-v0.2.md` §4). `validate_message()` is v0.1 only; v0.2 topics use `validate_v02_message()`, v0.3 topics `validate_v03_message()` |
| `requirements.txt` | Pinned Python dependency (`jsonschema`) |

## Validate

From `project/`:

```bash
python -m venv .venv
.venv/Scripts/pip install -r contracts/requirements.txt     # Linux/macOS: .venv/bin/pip
.venv/Scripts/python contracts/validate_examples.py          # exit 0 = contract consistent
.venv/Scripts/python contracts/validate_examples.py --strict # also warn about undefined fields
```

Each file prints `PASS`, `FAIL (expected)` or `UNEXPECTED`. Any `UNEXPECTED` line means the
contract, schema and examples disagree.

## Check your own messages (Gateway / firmware developers)

```python
import sys; sys.path.insert(0, "contracts")
from validate_examples import validate_message
errors = validate_message("solaris/nodes/node-01/battery", payload_dict, retain=True)
# [] means valid; otherwise a list of (field, message)
errors = validate_message("solaris/tags/0000a1b2/location", tag_payload, retain=True)
# the topic family (solaris/nodes/... or solaris/tags/...) decides which schema applies
```

## Adding an example

1. Name it `<type>__<case>.json` with `{"description", "topic", "retain", "payload"}`.
   Invalid examples also need `"expect_error": "<field>"`.
2. Run the validator. It must exit 0.

## Changing the contract

Any change in this folder needs approval from **every reviewer listed in §8 of
`mqtt-v0.1.md`**, recorded in the pull request. Additive changes follow the minor-version
rules in §5. Breaking changes need a new major version. If you think the contract is wrong,
add an entry to "Open questions" (§7) and keep coding to the current version until it is
agreed.
