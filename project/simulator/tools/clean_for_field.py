"""Clean the HQ station for a field test (FT-01 §6: no simulation or old retained MQTT data).

Dry run by default; pass --apply to make changes.
Steps performed with --apply:
  1. Verify no local simulator process is currently publishing (aborts unless --force).
  2. Discover and clear retained MQTT topics under solaris/# (nodes, tags, ha, data)
     and Solaris MQTT Discovery configs under homeassistant/#.
  3. Remove all Solaris devices and orphaned entities from Home Assistant via ha_tidy.py.
  4. Write a session-start marker JSON file (default docs/field-test/.session-start.json)
     and print the exact --since timestamp for `ingestor.report export`.

Usage (from project/):
    python simulator/tools/clean_for_field.py               # dry run: inspect only
    python simulator/tools/clean_for_field.py --apply       # clean broker + HA + mark session start
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import paho.mqtt.client as mqtt

PROJECT = Path(__file__).resolve().parents[2]
SIM_DIR = PROJECT / "simulator"
if str(SIM_DIR) not in sys.path:
    sys.path.insert(0, str(SIM_DIR))
import ha_tidy  # noqa: E402

SIMULATOR_SCRIPTS = ("publish_fixture.py", "map_demo.py", "fake_nodes.py", "test_phase_b_dummy.py")
DEFAULT_SESSION_FILE = PROJECT / "docs" / "field-test" / ".session-start.json"


def load_env_file(path: Path) -> dict[str, str]:
    out: dict[str, str] = {}
    if not path.is_file():
        return out
    for line in path.read_text(encoding="utf-8").splitlines():
        if "=" in line and not line.lstrip().startswith("#"):
            k, v = line.split("=", 1)
            out[k.strip()] = v.strip()
    return out


def find_running_simulators() -> list[str]:
    """Return command lines of any running simulator scripts (excluding this script)."""
    hits: list[str] = []
    try:
        if os.name == "nt":
            out = subprocess.check_output(
                ["powershell", "-NoProfile", "-Command",
                 "Get-CimInstance Win32_Process -Filter \"Name LIKE 'python%'\" | Select-Object -ExpandProperty CommandLine"],
                text=True, stderr=subprocess.DEVNULL, timeout=10,
            )
            lines = out.splitlines()
        else:
            out = subprocess.check_output(["ps", "-eo", "args"], text=True, stderr=subprocess.DEVNULL, timeout=10)
            lines = out.splitlines()
    except Exception:
        return []
    for line in lines:
        if "clean_for_field.py" in line:
            continue
        if any(s in line for s in SIMULATOR_SCRIPTS):
            hits.append(line.strip())
    return hits


def list_retained_topics(host: str, port: int, user: str, password: str, wait_s: float = 1.5) -> list[str]:
    """Subscribe as observer briefly to collect all retained solaris/# and Solaris discovery topics."""
    found: set[str] = set()
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=f"clean-scan-{os.getpid()}")
    client.username_pw_set(user, password)

    def on_connect(c, _u, _f, rc, _p):
        if not rc.is_failure:
            c.subscribe("solaris/#", qos=0)
            c.subscribe("homeassistant/+/+/+/config", qos=0)

    def on_message(_c, _u, msg):
        if not msg.retain or not msg.payload:
            return
        t = msg.topic
        if t.startswith("solaris/"):
            found.add(t)
        elif t.startswith("homeassistant/"):
            try:
                body = json.loads(msg.payload.decode("utf-8"))
                uid = str(body.get("unique_id", ""))
                if uid.startswith("solaris_") or "/solaris_" in t:
                    found.add(t)
            except Exception:
                pass

    client.on_connect = on_connect
    client.on_message = on_message
    client.connect(host, port, keepalive=30)
    client.loop_start()
    time.sleep(wait_s)
    client.loop_stop()
    client.disconnect()
    return sorted(found)


def clear_topics_as(host: str, port: int, user: str, password: str, topics: list[str]) -> int:
    if not topics or not user or not password:
        return 0
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=f"clean-clr-{user}-{os.getpid()}")
    client.username_pw_set(user, password)
    client.connect(host, port, keepalive=30)
    client.loop_start()
    cleared = 0
    for t in topics:
        info = client.publish(t, payload=b"", qos=1, retain=True)
        info.wait_for_publish(timeout=5)
        cleared += 1
    client.loop_stop()
    client.disconnect()
    return cleared


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Clean HQ station (broker + HA) and mark field-test session start.")
    ap.add_argument("--apply", action="store_true", help="actually clear retained topics, tidy HA, and write session marker")
    ap.add_argument("--force", action="store_true", help="proceed even if a simulator process appears to be running")
    ap.add_argument("--host", default=os.getenv("SOLARIS_MQTT_HOST", "localhost"))
    ap.add_argument("--port", type=int, default=int(os.getenv("SOLARIS_MQTT_PORT", "1883")))
    ap.add_argument("--ha", default=os.getenv("SOLARIS_HA_URL", "http://localhost:8123"))
    ap.add_argument("--session-file", type=Path, default=DEFAULT_SESSION_FILE)
    ap.add_argument("--note", default="field-test session start")
    args = ap.parse_args(argv)

    sims = find_running_simulators()
    if sims:
        print("WARNING: running simulator process(es) detected:")
        for s in sims:
            print(f"  - {s}")
        if args.apply and not args.force:
            print("Aborting: stop simulator processes first (or pass --force).", file=sys.stderr)
            return 2
    else:
        print("Simulator check: OK (no simulator process running).")

    creds = load_env_file(PROJECT / "docker" / ".mqtt-credentials")
    dotenv = load_env_file(PROJECT / "docker" / ".env")
    obs_user = creds.get("MQTT_OBSERVER_USER", "observer")
    obs_pass = creds.get("MQTT_OBSERVER_PASSWORD") or dotenv.get("MQTT_OBSERVER_PASSWORD", "")
    pub_user = creds.get("SOLARIS_MQTT_USER", "publisher")
    pub_pass = creds.get("SOLARIS_MQTT_PASSWORD", "")
    ha_user = creds.get("MQTT_HA_USER", "homeassistant")
    ha_pass = creds.get("MQTT_HA_PASSWORD", "")
    kpi_pass = dotenv.get("MQTT_DATAPUBLISHER_PASSWORD", "")

    retained = list_retained_topics(args.host, args.port, obs_user, obs_pass) if obs_pass else []
    pub_topics = [t for t in retained if t.startswith(("solaris/nodes/", "solaris/tags/"))]
    ha_topics = [t for t in retained if t.startswith(("solaris/ha/", "homeassistant/"))]
    kpi_topics = [t for t in retained if t.startswith("solaris/data/")]
    print(f"Retained topics found: {len(retained)} (nodes/tags={len(pub_topics)}, ha/discovery={len(ha_topics)}, data={len(kpi_topics)})")

    if not args.apply:
        print("Dry run: running ha_tidy.py preview...")
        ha_tidy.main(["--ha", args.ha, "--mqtt-host", args.host, "--mqtt-port", str(args.port), "--nodes", "*", "--tags", "*"])
        print("\nRe-run with --apply to clear retained topics, remove HA devices, and write session marker.")
        return 0

    # 1. Remove all Solaris devices/tags from HA first (clears HA registry + discovery)
    ha_tidy.main(["--apply", "--ha", args.ha, "--mqtt-host", args.host, "--mqtt-port", str(args.port), "--nodes", "*", "--tags", "*"])
    # 2. Clear any remaining retained topics across all topic prefixes
    c_pub = clear_topics_as(args.host, args.port, pub_user, pub_pass, pub_topics)
    c_ha = clear_topics_as(args.host, args.port, ha_user, ha_pass, ha_topics)
    c_kpi = clear_topics_as(args.host, args.port, "datapublisher", kpi_pass, kpi_topics)
    print(f"Cleared retained topics: nodes/tags={c_pub}, ha/discovery={c_ha}, data={c_kpi}")

    # 3. Verify broker is clean
    time.sleep(0.5)
    leftover = list_retained_topics(args.host, args.port, obs_user, obs_pass, wait_s=1.0) if obs_pass else []
    leftover_data = [t for t in leftover if not t.startswith("solaris/data/")]
    print(f"Post-clean retained check: {len(leftover_data)} node/tag/ha retained topic(s) remaining.")

    # 4. Write session-start marker
    started_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    args.session_file.parent.mkdir(parents=True, exist_ok=True)
    marker = {"started_at": started_at, "note": args.note}
    args.session_file.write_text(json.dumps(marker, indent=2) + "\n", encoding="utf-8")
    print(f"Session start marked: {started_at} -> {args.session_file}")
    print(f"Use for export: --since {started_at}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
