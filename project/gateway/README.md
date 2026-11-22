# gateway/

The **Gateway & Security** layer: the bridge from the MeshCore radio network to MQTT, plus
buffering during outages, command authentication and key management.

Owner: Yair Cohen. Proposed as this layer's folder under constitution principle IV, where
the gateway folders are still `TODO(LAYER_FOLDERS)`.

## Status

The bridge itself is not written yet. This folder has one development tool so far:

| Path | What |
|---|---|
| `tools/watch.py` | Prints every message on the broker as it arrives, marked `[RETAINED]` or `[LIVE]`, with the local receive time. Useful to every layer for checking whether a message was published at all. |

The bridge will decode radio frames with `../tools/solaris_proto` (Mesh layer) and publish
to the topics in `../contracts/mqtt-v0.1.md` (Data & HA layer). It will not redefine either
format.

## Setup (from `project/`)

```bash
python -m venv .venv
.venv/Scripts/pip install -r gateway/requirements.txt      # Linux/macOS: .venv/bin/pip
```

`paho-mqtt` is pinned to the same version as `simulator/requirements.txt`.

## Usage

Against a local Mosquitto that allows anonymous access:

```bash
python gateway/tools/watch.py
```

Against the team Docker stack (`../docker/README.md`), which requires a username and password:

```bash
python gateway/tools/watch.py --user homeassistant --password '<ha-password>'
```

Or set `SOLARIS_WATCH_USER` and `SOLARIS_WATCH_PASSWORD` in the environment.

| Option | Meaning |
|---|---|
| `--topic X` | Topic filter to watch (default `solaris/#`; try `homeassistant/#` to see discovery) |
| `--host`, `--port` | Broker address (default `localhost:1883`, or `SOLARIS_MQTT_HOST/PORT`) |
| `--user`, `--password` | Broker credentials (or `SOLARIS_WATCH_USER/PASSWORD`) |

## Test

Manual, against any running broker:

1. In one terminal: `python gateway/tools/watch.py`
2. In another: `python simulator/publish_fixture.py --now battery__nominal`
3. The watcher prints the message as `[LIVE]`. Stop and restart the watcher: the same
   message now arrives at once as `[RETAINED]`, because v0.1 publishes with retain.

## Open questions

| # | Owner | Date | Question | Proposal |
|---|---|---|---|---|
| G1 | Yair | 2026-11-22 | The v0.1 ACL has no read-only user. `publisher` may not subscribe, so watching traffic needs the Home Assistant password. | Add an `observer` user with `topic read solaris/#` and `topic read homeassistant/#` to `docker/mosquitto/config/acl`. Owned by Ron (Data & HA); raised in the v0.1 contract review. |
