"""Tidy the team's Home Assistant: remove test nodes and tags, scratch dashboards, and set the sidebar.

specs/005 (operator view). Everything Solaris-specific in HA comes from ha/ and ha/packages/; this
script only removes what tests left behind and sets the sidebar of the user whose token it uses,
so a fresh clone and a used dev stack look the same. It never deletes HA's own panels.

    python simulator/ha_tidy.py                 # dry run: show what would change
    python simulator/ha_tidy.py --apply         # do it
    python simulator/ha_tidy.py --apply --nodes 'demo-*' 'map-0[1-6]' --dashboards dashboard-test

What --apply does, in this order:
  1. For every node matching --nodes (fnmatch on the device id): clear its retained data topics
     solaris/nodes/<id>/{battery,heartbeat,location} (as the publisher user; an empty retained
     message is ignored by HA and the ingestor), then run script.solaris_remove_node (clears the
     discovery configs, the online topic and the registry record; HA drops the device).
  2. Every tag last heard by a removed node, and every tag matching --tags: clear
     solaris/tags/<id>/location, then run script.solaris_remove_tag.
  3. Delete the storage dashboards whose url_path is in --dashboards (YAML dashboards and HA's own
     panels are never touched).
  4. Remove registry entries of solaris_* helpers/scripts that no longer exist (no state, no device).
  5. Default panel for every user (system-wide, admin token): --default-panel (Field Console). HA
     will not hide the default panel, so this is what lets Overview go.
  6. Sidebar of the token's user (HA keeps it per user): show --keep in that order, hide every other
     panel. Other users set theirs in Profile > Edit sidebar, or run this with their own token.
Data already stored by the ingestor (Postgres) is not touched.

Needs: HA long-lived token (HA_TOKEN or docker/.ha-token, "name = token"), the publisher's MQTT
credentials (SOLARIS_MQTT_USER/PASSWORD or docker/.mqtt-credentials). Python stdlib + paho-mqtt.
"""

from __future__ import annotations

import argparse
import base64
import fnmatch
import json
import os
import socket
import struct
import sys
import time
from pathlib import Path
from urllib.parse import urlparse

PROJECT = Path(__file__).resolve().parent.parent
DEFAULT_NODES = ["demo-*", "map-0[1-6]"]
DEFAULT_DASHBOARDS = ["dashboard-test"]
# operator sidebar: Field Console, the 005 dashboards, Map, Activity (logbook), Settings
DEFAULT_KEEP = ["field-console", "solaris-en", "solaris-he", "map", "logbook", "config"]
DATA_TOPICS = ("battery", "heartbeat", "location")


# ---------- a minimal WebSocket client (RFC 6455, text frames, client masking) ----------
class WS:
    def __init__(self, url: str, timeout: float = 30):
        u = urlparse(url)
        self.sock = socket.create_connection((u.hostname, u.port or 80), timeout=timeout)
        key = base64.b64encode(os.urandom(16)).decode()
        req = (f"GET {u.path} HTTP/1.1\r\nHost: {u.hostname}:{u.port or 80}\r\nUpgrade: websocket\r\n"
               f"Connection: Upgrade\r\nSec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n")
        self.sock.sendall(req.encode())
        head = b""
        while b"\r\n\r\n" not in head:
            chunk = self.sock.recv(1)
            if not chunk:
                raise ConnectionError("websocket handshake failed")
            head += chunk
        if b" 101 " not in head.split(b"\r\n", 1)[0]:
            raise ConnectionError(head.split(b"\r\n", 1)[0].decode(errors="replace"))

    def _exact(self, n: int) -> bytes:
        buf = b""
        while len(buf) < n:
            chunk = self.sock.recv(n - len(buf))
            if not chunk:
                raise ConnectionError("websocket closed")
            buf += chunk
        return buf

    def send(self, obj) -> None:
        data = json.dumps(obj).encode()
        head = bytes([0x81])
        n = len(data)
        head += bytes([0x80 | n]) if n < 126 else bytes([0x80 | 126]) + struct.pack(">H", n) if n < 65536 else bytes([0x80 | 127]) + struct.pack(">Q", n)
        mask = os.urandom(4)
        self.sock.sendall(head + mask + bytes(b ^ mask[i % 4] for i, b in enumerate(data)))

    def recv(self):
        parts = []
        while True:
            b0, b1 = self._exact(2)
            n = b1 & 0x7F
            if n == 126:
                n = struct.unpack(">H", self._exact(2))[0]
            elif n == 127:
                n = struct.unpack(">Q", self._exact(8))[0]
            payload = self._exact(n)
            op = b0 & 0x0F
            if op == 0x9:      # ping -> ignore (HA does not require pong from clients)
                continue
            if op == 0x8:
                raise ConnectionError("websocket closed by server")
            parts.append(payload)
            if b0 & 0x80:
                return json.loads(b"".join(parts))


class HA:
    def __init__(self, base: str, token: str):
        self.ws = WS(base.replace("http", "ws", 1).rstrip("/") + "/api/websocket")
        self.ws.recv()   # auth_required
        self.ws.send({"type": "auth", "access_token": token})
        msg = self.ws.recv()
        if msg.get("type") != "auth_ok":
            raise SystemExit(f"HA authentication failed: {msg.get('message', msg)}")
        self.n = 0

    def call(self, msg: dict):
        self.n += 1
        self.ws.send({**msg, "id": self.n})
        while True:
            r = self.ws.recv()
            if r.get("id") == self.n and r.get("type") == "result":
                if not r.get("success"):
                    raise RuntimeError(f"{msg['type']}: {r.get('error')}")
                return r.get("result")


def read_kv(path: Path) -> dict:
    out = {}
    if path.is_file():
        for line in path.read_text(encoding="utf-8").splitlines():
            if "=" in line and not line.lstrip().startswith("#"):
                k, v = line.split("=", 1)
                out[k.strip()] = v.strip()
    return out


def ha_token() -> str:
    tok = os.getenv("HA_TOKEN")
    if not tok:
        vals = read_kv(PROJECT / "docker" / ".ha-token")
        tok = next(iter(vals.values()), None)
    if not tok:
        raise SystemExit("HA token missing: set HA_TOKEN or create docker/.ha-token (docker/README.md)")
    return tok


def solaris_ids(devices) -> tuple[dict, dict]:
    nodes, tags = {}, {}
    for d in devices:
        for pair in d.get("identifiers") or []:
            ident = str(pair[1])
            if ident.startswith("solaris_tag:"):
                tags[ident[12:]] = d
            elif ident.startswith("solaris_"):
                nodes[ident[8:]] = d
    return nodes, tags


def tag_heard_by(tags: dict, entities: list[dict], states: dict) -> dict:
    """tag id -> node that heard it last, from the tag device's own tracker (entity registry
    device_id), never from entity ids or friendly names: a renamed tag (SCRUM-50) keeps working."""
    out = {}
    for tid, dev in tags.items():
        for e in entities:
            if e.get("device_id") == dev.get("id") and e.get("entity_id", "").startswith("device_tracker."):
                heard = ((states.get(e["entity_id"]) or {}).get("attributes") or {}).get("heard_by")
                if heard:
                    out[tid] = heard
    return out


def clear_retained(topics: list[str], host: str, port: int) -> None:
    import paho.mqtt.client as mqtt

    creds = read_kv(PROJECT / "docker" / ".mqtt-credentials")
    user = os.getenv("SOLARIS_MQTT_USER") or creds.get("SOLARIS_MQTT_USER")
    pw = os.getenv("SOLARIS_MQTT_PASSWORD") or creds.get("SOLARIS_MQTT_PASSWORD")
    if not user or not pw:
        raise SystemExit("publisher credentials missing (docker/.mqtt-credentials or SOLARIS_MQTT_USER/PASSWORD)")
    c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, protocol=mqtt.MQTTv311)
    c.username_pw_set(user, pw)
    c.connect(host, port)
    c.loop_start()
    for t in topics:
        c.publish(t, b"", qos=1, retain=True).wait_for_publish(10)
    c.loop_stop()
    c.disconnect()


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0], formatter_class=argparse.RawDescriptionHelpFormatter, epilog=__doc__.split("\n", 2)[2])
    ap.add_argument("--apply", action="store_true", help="make the changes (default: dry run)")
    ap.add_argument("--ha", default=os.getenv("HA_URL", "http://localhost:8123"))
    ap.add_argument("--mqtt-host", default=os.getenv("SOLARIS_MQTT_HOST", "localhost"))
    ap.add_argument("--mqtt-port", type=int, default=int(os.getenv("SOLARIS_MQTT_PORT", "1883")))
    ap.add_argument("--nodes", nargs="*", default=DEFAULT_NODES, help="device id patterns to remove (fnmatch)")
    ap.add_argument("--tags", nargs="*", default=[], help="tag id patterns to remove, besides tags heard by removed nodes")
    ap.add_argument("--dashboards", nargs="*", default=DEFAULT_DASHBOARDS, help="url_path of storage dashboards to delete")
    ap.add_argument("--keep", nargs="*", default=DEFAULT_KEEP, help="sidebar panels to show, in order (url paths)")
    ap.add_argument("--no-sidebar", action="store_true", help="leave the sidebar alone")
    ap.add_argument("--default-panel", default="field-console", help="system-wide default panel ('' = leave it)")
    args = ap.parse_args(argv)
    act = "" if args.apply else "[dry run] "

    ha = HA(args.ha, ha_token())
    devices = ha.call({"type": "config/device_registry/list"})
    nodes, tags = solaris_ids(devices)
    states = {s["entity_id"]: s for s in ha.call({"type": "get_states"})}

    gone_nodes = sorted(i for i in nodes if any(fnmatch.fnmatchcase(i, p) for p in args.nodes))
    heard = tag_heard_by(tags, ha.call({"type": "config/entity_registry/list"}), states)
    gone_tags = sorted(t for t in tags if heard.get(t) in gone_nodes or any(fnmatch.fnmatchcase(t, p) for p in args.tags))
    print(f"{act}nodes to remove ({len(gone_nodes)}): {' '.join(gone_nodes) or '-'}")
    print(f"{act}tags to remove ({len(gone_tags)}): {' '.join(gone_tags) or '-'}")
    left = sorted(set(nodes) - set(gone_nodes))
    print(f"   nodes kept ({len(left)}): {' '.join(left) or '-'}")
    print(f"   tags kept ({len(set(tags) - set(gone_tags))}): {' '.join(sorted(set(tags) - set(gone_tags))) or '-'}")

    if args.apply and (gone_nodes or gone_tags):
        topics = [f"solaris/nodes/{i}/{t}" for i in gone_nodes for t in DATA_TOPICS] + [f"solaris/tags/{t}/location" for t in gone_tags]
        clear_retained(topics, args.mqtt_host, args.mqtt_port)
        print(f"cleared {len(topics)} retained data topics")
        for i in gone_nodes:
            ha.call({"type": "call_service", "domain": "script", "service": "solaris_remove_node", "service_data": {"device_id": i}, "return_response": False})
        for t in gone_tags:
            ha.call({"type": "call_service", "domain": "script", "service": "solaris_remove_tag", "service_data": {"tag_id": t}, "return_response": False})
        time.sleep(5)   # HA removes a device once its discovery configs are cleared
        nodes2, tags2 = solaris_ids(ha.call({"type": "config/device_registry/list"}))
        still = [i for i in gone_nodes if i in nodes2] + [f"tag:{t}" for t in gone_tags if t in tags2]
        print(f"removed {len(gone_nodes)} nodes and {len(gone_tags)} tags" + (f"; STILL PRESENT: {' '.join(still)}" if still else ""))

    dashes = ha.call({"type": "lovelace/dashboards/list"})
    for d in dashes:
        if d.get("url_path") in args.dashboards and d.get("mode") == "storage":
            print(f"{act}delete dashboard {d['url_path']} ({d.get('title')})")
            if args.apply:
                ha.call({"type": "lovelace/dashboards/delete", "dashboard_id": d["id"]})

    # Solaris entities left in the registry by helpers or scripts that no longer exist (no state, no
    # device): e.g. the retired input_number.solaris_report_interval_min (research R3).
    # after a restart HA shows such entries as "unavailable" with attribute restored: true
    live = {s["entity_id"] for s in ha.call({"type": "get_states"}) if not (s.get("attributes") or {}).get("restored")}
    for e in ha.call({"type": "config/entity_registry/list"}):
        eid = e["entity_id"]
        if eid.split(".", 1)[1].startswith("solaris_") and eid not in live and not e.get("device_id") and not e.get("disabled_by"):
            print(f"{act}remove orphaned registry entry {eid} (platform {e.get('platform')})")
            if args.apply:
                ha.call({"type": "config/entity_registry/remove", "entity_id": eid})

    if args.default_panel:
        core = ha.call({"type": "frontend/get_system_data", "key": "core"}) or {}
        core = core.get("value") or {}
        if core.get("default_panel") != args.default_panel:
            print(f"{act}default panel for every user: {core.get('default_panel') or 'home (Overview)'} -> {args.default_panel}")
            if args.apply:
                ha.call({"type": "frontend/set_system_data", "key": "core", "value": {**core, "default_panel": args.default_panel}})

    if not args.no_sidebar:
        panels = ha.call({"type": "get_panels"})
        # every panel not kept is hidden, also those get_panels marks as not in the sidebar: the
        # frontend shows some anyway (Overview is the "home" panel in HA 2026.11). Settings stays.
        visible = [p for p in panels if p not in ("profile", "notfound", "_my_redirect", "config")]
        keep = [p for p in args.keep if p in panels]
        hidden = sorted(p for p in visible if p not in keep)
        missing = [p for p in args.keep if p not in panels]
        me = ha.call({"type": "auth/current_user"})
        print(f"{act}sidebar of user '{me.get('name')}': show {' '.join(keep)}; hide {' '.join(hidden)}"
              + (f"; not found: {' '.join(missing)}" if missing else ""))
        if args.apply:
            ha.call({"type": "frontend/set_user_data", "key": "sidebar", "value": {"panelOrder": keep, "hiddenPanels": hidden}})
    return 0


if __name__ == "__main__":
    sys.exit(main())
