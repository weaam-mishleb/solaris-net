# simulator/

Phase A contains only the **fixture publisher**, `publish_fixture.py`. It publishes the
contract's valid example messages (`../contracts/examples/v0.1/valid/`) to the broker, so it
acts as a Gateway mock (constitution II). The real node simulator is Phase B work.

Owner: Ron (Data & HA).

## Setup (from `project/`)

```bash
python -m venv .venv
.venv/Scripts/pip install -r contracts/requirements.txt -r simulator/requirements.txt   # Linux/macOS: .venv/bin/pip
```

Credentials are for the `publisher` broker user (see `../docker/README.md`). Pass them with
`--user`/`--password`, or set them in the environment:

```bash
set -a; . docker/.mqtt-credentials; set +a      # bash: exports SOLARIS_MQTT_USER / _PASSWORD
```

## Usage

```bash
python simulator/publish_fixture.py --list                         # what can be sent
python simulator/publish_fixture.py --now battery__nominal heartbeat__with_uptime location__nominal
python simulator/publish_fixture.py --now --device-id node-02 battery__nominal
python simulator/publish_fixture.py --now --all
```

| Option | Meaning |
|---|---|
| `--now` | Replace `timestamp` with the current UTC time |
| `--device-id X` | Publish as node `X` (rewrites the topic and `device_id`) |
| `--host`, `--port` | Broker address (default `localhost:1883`, or `SOLARIS_MQTT_HOST/PORT`) |

Every message is validated against the contract before it is sent. The tool refuses to
publish anything the contract forbids.

## Alert walk-through (quickstart Q6/Q7)

```bash
python simulator/publish_fixture.py --now battery__warning     # warning notification
python simulator/publish_fixture.py --now battery__critical    # same notification, now critical
python simulator/publish_fixture.py --now battery__recovered   # notification cleared
```

For the offline alert, set *Solaris expected reporting interval* to 1 min and *offline after
missed reports* to 2 in HA. Then stop publishing for that node. The alert appears 2–3 minutes
after the last message.

## Test

`python contracts/validate_examples.py` checks the fixtures this tool sends. An end-to-end
check is a run of quickstart Q4 against the running stack.
