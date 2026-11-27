"""Phase B live demo: send one node through every case the data service handles, and verify each.

Every case publishes real MQTT messages (as the `publisher` user, like the Gateway) and then
checks PostgreSQL for the expected result, printing PASS/FAIL. It uses a fresh node id per run
(demo-xxxx), so it can be run again and again.

Cases (spec 003 user stories, boot-counter numbering D3/A4):
   1. onboarding + reserved fields          US1  node_onboarded audit, rssi/snr/fw_ver in extra_data (1:0)
   2. unknown sensor fields                 US1  temperature/solar_mv land in extra_data (JSONB) (1:1)
   3. location                              US1  lat/lon columns (1:2)
   4. seq gap 1:2 -> 1:5                    #29  seq gap row (2 skipped, epoch 1) + INFO seq_gap audit
   5. late message (1:4 after 1:5)          US2  stored, marked duplicate, no new gap
   6. retained replay (same message again)  US2  stored once only
   7. number sent as text                   US1  rejected, audit names `voltage`, nothing stored
   8. value out of range (150 %)            US1  rejected, audit names `percentage`
   9. topic/device_id mismatch              US1  rejected, audit names `device_id`
  10. message without seq_num               US2  stored, counted as "uncountable"
  11. node reboot to next boot (1:5 -> 2:0) US2  sequence_reset, reason reboot (info, epochs 1 -> 2)
  12. counter jump > 1000 within boot 2     US2  sequence_reset, reason forward_jump (warning)
  13. sudden voltage drop                   US5  anomaly audit (|z| > 2.5); HA shows a critical alert
  14. delivery report                       KPI  python -m ingestor.report delivery (reporting rate at HQ)
  15. boot wrap, reboot, gap & zero reset   US2  5:65535 -> 6:0 is next; 3:65000 -> 4:0 is reboot;
      5:10 -> 5:14 is a gap of 3; same-epoch 0 is reason zero
  16. mesh latency and clock source         US3  latency = gw_received_at - timestamp; none without
      gw_received_at or with a gateway clock; clock_unsynchronized / resynchronized once each

Run from project/ with the stack up (docker/README.md):
    .venv/Scripts/python simulator/test_phase_b_dummy.py          # Linux/macOS: .venv/bin/python
Credentials: SOLARIS_MQTT_USER / SOLARIS_MQTT_PASSWORD from the environment, else from
docker/.mqtt-credentials. Afterwards the demo's retained topics are cleared (use --keep to
leave them); its rows stay in the database, which is append-only by design.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import paho.mqtt.client as mqtt

PROJECT = Path(__file__).resolve().parent.parent
COMPOSE = ["docker", "compose", "-f", str(PROJECT / "docker" / "docker-compose.yml")]
GREEN, RED, DIM, RESET = "\033[32m", "\033[31m", "\033[2m", "\033[0m"


# --- plumbing -------------------------------------------------------------------------------------

def credentials() -> tuple[str, str]:
    user, password = os.getenv("SOLARIS_MQTT_USER"), os.getenv("SOLARIS_MQTT_PASSWORD")
    creds = PROJECT / "docker" / ".mqtt-credentials"
    if (not user or not password) and creds.exists():
        values = dict(line.split("=", 1) for line in creds.read_text(encoding="utf-8").splitlines()
                      if "=" in line and not line.lstrip().startswith("#"))
        user = user or values.get("SOLARIS_MQTT_USER", "").strip()
        password = password or values.get("SOLARIS_MQTT_PASSWORD", "").strip()
    if not user or not password:
        sys.exit("publisher credentials missing: set SOLARIS_MQTT_USER/SOLARIS_MQTT_PASSWORD "
                 "or create docker/.mqtt-credentials (docker/README.md)")
    return user, password


def iso(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%dT%H:%M:%S.") + f"{dt.microsecond // 1000:03d}Z"


def sql(query: str) -> list[list[str]]:
    out = subprocess.run([*COMPOSE, "exec", "-T", "postgres", "psql", "-U", "solaris", "-d", "solaris",
                          "-At", "-F", "|", "-c", query], capture_output=True, text=True, cwd=PROJECT)
    if out.returncode != 0:
        sys.exit(f"cannot query PostgreSQL (is the stack up?): {out.stderr.strip()}")
    return [line.split("|") for line in out.stdout.splitlines() if line]


def scalar(query: str) -> str | None:
    rows = sql(query)
    return rows[0][0] if rows else None


class Demo:
    def __init__(self, client: mqtt.Client, device: str):
        self.client, self.device = client, device
        self.passed = self.failed = 0
        self.topics: set[str] = set()

    def publish(self, payload: dict, topic: str | None = None) -> dict:
        topic = topic or f"solaris/nodes/{payload['device_id']}/{payload['type']}"
        info = self.client.publish(topic, json.dumps(payload, separators=(",", ":")), qos=1, retain=True)
        info.wait_for_publish(timeout=10)
        self.topics.add(topic)
        time.sleep(0.05)
        return payload

    def message(self, msg_type: str, seq: int | None, age_sec: float = 0.5, **fields) -> dict:
        """A contract message; age_sec = how long ago the node measured it (gateway time = now)."""
        now = datetime.now(timezone.utc)
        p = {"device_id": self.device, "type": msg_type, "timestamp": iso(now - timedelta(seconds=age_sec)),
             "gw_received_at": iso(now), "timestamp_source": "node", **fields}
        if seq is not None:
            p["seq_num"] = seq
        return p

    def check(self, label: str, query: str, expected, timeout: float = 5.0) -> None:
        """Poll until the query returns `expected` (as text), or report what it returned."""
        expected = str(expected)
        deadline, got = time.monotonic() + timeout, None
        while time.monotonic() < deadline:
            got = scalar(query)
            if got == expected:
                break
            time.sleep(0.3)
        if got == expected:
            self.passed += 1
            print(f"   {GREEN}PASS{RESET} {label} {DIM}({got}){RESET}")
        else:
            self.failed += 1
            print(f"   {RED}FAIL{RESET} {label}: expected {expected!r}, got {got!r}")


def audits(device: str, event: str, extra: str = "") -> str:
    return f"select count(*) from audit_logs where device_id='{device}' and event_type='{event}' {extra}"


# --- the cases ------------------------------------------------------------------------------------

def run(demo: Demo) -> None:
    d = demo.device
    rec = f"telemetry_records where device_id='{d}'"

    def sn(epoch: int, seq: int) -> int:
        return epoch * 65536 + seq

    print("\n1. Onboarding heartbeat with reserved fields (rssi, snr, fw_ver) at 1:0")
    demo.publish(demo.message("heartbeat", sn(1, 0), uptime_sec=120, rssi=-74, snr=9.8, fw_ver="0.1.0"))
    demo.check("one node_onboarded audit", audits(d, "node_onboarded"), 1)
    demo.check("rssi/snr/fw_ver kept in extra_data",
               f"select extra_data ?& array['rssi','snr','fw_ver','uptime_sec'] from {rec} and seq_num={sn(1, 0)}", "t")
    demo.check("gateway receive time stored in its column",
               f"select gw_received_at is not null from {rec} and seq_num={sn(1, 0)}", "t")

    print("\n2. Battery with sensor fields the contract does not define (tolerant reader) at 1:1")
    demo.publish(demo.message("battery", sn(1, 1), voltage=3.98, percentage=92, temperature=22.7, solar_mv=4850))
    demo.check("voltage/percentage in typed columns",
               f"select voltage||'/'||percentage from {rec} and seq_num={sn(1, 1)}", "3.98/92")
    demo.check("unknown fields searchable in extra_data (GIN)",
               f"select extra_data->>'solar_mv' from {rec} and extra_data ? 'temperature'", "4850")

    print("\n3. GPS fix (measured 45 s before the gateway got it) at 1:2")
    demo.publish(demo.message("location", sn(1, 2), age_sec=45, lat=32.1054, lon=35.1742))
    demo.check("lat/lon stored", f"select lat||','||lon from {rec} and msg_type='location'", "32.1054,35.1742")

    print("\n4. Seq gap: 1:2 -> 1:5 (values 1:3 and 1:4 skipped: not lost messages, contract section 5.5 after #29)")
    gap_msg = demo.publish(demo.message("heartbeat", sn(1, 5), uptime_sec=420))
    demo.check("seq gap row: expected 1:3, received 1:5, skipped 2",
               f"select expected_seq||'/'||received_seq||'/'||missing_count from missing_data_events "
               f"where device_id='{d}'", f"{sn(1, 3)}/{sn(1, 5)}/2")
    demo.check("INFO seq_gap audit (epoch 1) linked to the seq gap row",
               f"select (a.details->>'seq_gap_id')::bigint = m.id and m.audit_id = a.id and a.severity = 'info' "
               f"and a.details->>'epoch' = '1' from audit_logs a join missing_data_events m on m.device_id = a.device_id "
               f"where a.device_id='{d}' and a.event_type='seq_gap'", "t")

    print("\n5. Late arrival: 1:4 shows up after 1:5")
    demo.publish(demo.message("heartbeat", sn(1, 4), age_sec=30, uptime_sec=360))
    demo.check("stored and marked duplicate",
               f"select extra_data->'_ingest'->>'duplicate' from {rec} and seq_num={sn(1, 4)}", "true")
    demo.check("no second seq gap recorded", f"select count(*) from missing_data_events where device_id='{d}'", 1)

    print("\n6. Retained replay: the exact message from case 4 is delivered again")
    demo.publish(gap_msg)
    time.sleep(1)
    demo.check("still exactly one row for 1:5", f"select count(*) from {rec} and seq_num={sn(1, 5)}", 1)

    print("\n7. Invalid: voltage sent as text (\"3.7\")")
    demo.publish(demo.message("battery", sn(1, 6), voltage="3.7", percentage=50))
    demo.check("message_rejected audit naming voltage",
               audits(d, "message_rejected", "and details->'errors' @> '[{\"field\": \"voltage\"}]'"), 1)
    demo.check("nothing stored for it", f"select count(*) from {rec} and seq_num={sn(1, 6)}", 0)

    print("\n8. Invalid: percentage 150 (contract range 0-100)")
    demo.publish(demo.message("battery", sn(1, 7), voltage=3.9, percentage=150))
    demo.check("message_rejected audit naming percentage",
               audits(d, "message_rejected", "and details->'errors' @> '[{\"field\": \"percentage\"}]'"), 1)

    print("\n9. Invalid: payload says this node, topic says another")
    other = f"{d}-x"
    demo.publish(demo.message("battery", sn(1, 8), voltage=3.9, percentage=80), topic=f"solaris/nodes/{other}/battery")
    demo.check("message_rejected (on the topic's node) naming device_id",
               audits(other, "message_rejected", "and details->'errors' @> '[{\"field\": \"device_id\"}]'"), 1)

    print("\n10. Heartbeat without seq_num (older firmware)")
    demo.publish(demo.message("heartbeat", None, uptime_sec=500))
    demo.check("stored with seq_num NULL", f"select count(*) from {rec} and seq_num is null", 1)

    print("\n11. Node reboots to next boot: 1:5 -> 2:0 (T076)")
    demo.publish(demo.message("heartbeat", sn(2, 0), age_sec=0.2, uptime_sec=3))
    demo.check("sequence_reset, reason reboot (epochs 1 -> 2, info)",
               audits(d, "sequence_reset",
                      "and details->>'reason'='reboot' and severity='info' "
                      "and details->>'previous_epoch'='1' and details->>'new_epoch'='2'"), 1)

    print("\n12. Same-epoch counter jumps by more than 1000 within boot 2 (corruption or firmware bug)")
    demo.publish(demo.message("heartbeat", sn(2, 1), uptime_sec=63))
    demo.publish(demo.message("heartbeat", sn(2, 3000), uptime_sec=123))
    demo.check("sequence_reset, reason forward_jump, severity warning",
               audits(d, "sequence_reset", "and details->>'reason'='forward_jump' and severity='warning'"), 1)
    demo.check("no seq gap row for a jump", f"select count(*) from missing_data_events where device_id='{d}'", 1)

    print("\n13. Sudden voltage drop after a stable period")
    seq = sn(2, 3001)
    for i, v in enumerate([3.90, 3.91, 3.89, 3.90, 3.91, 3.90, 3.89, 3.90, 3.91, 3.90, 3.89, 3.90]):
        demo.publish(demo.message("battery", seq + i, voltage=v, percentage=90))
    demo.check("no anomaly while stable", audits(d, "anomaly"), 0, timeout=2)
    demo.publish(demo.message("battery", seq + 12, voltage=3.30, percentage=6))
    demo.check("exactly one anomaly audit for the drop", audits(d, "anomaly"), 1)
    z = scalar(f"select details->>'z' from audit_logs where device_id='{d}' and event_type='anomaly'")
    print(f"   {DIM}z = {z}; Home Assistant also shows a critical low-battery notification (6 %){RESET}")

    print("\n14. Delivery report for this node (reporting rate at HQ; the radio PDR is tools/kpi/link_report.py)")
    out = subprocess.run([*COMPOSE, "exec", "-T", "data-ingestor", "python", "-m", "ingestor.report", "delivery",
                          "--since", iso(datetime.now(timezone.utc) - timedelta(hours=1)), "--device", d],
                         capture_output=True, text=True, cwd=PROJECT)
    print("   " + out.stdout.strip().replace("\n", "\n   "))
    demo.check("report header: LOCATION cycles, no PDR, no missing",
               "select 1", 1 if ("cycles_expected" in out.stdout and "seq_skipped" in out.stdout
                                 and "link_report.py" in out.stdout and "missing" not in out.stdout.lower()) else 0)
    demo.check("seq values skipped kept for analysis (2)", f"select sum(missing_count) from missing_data_events "
               f"where device_id='{d}'", 2)

    def on(node: str, payload: dict) -> dict:
        """The same message for another (sub-)node of this demo."""
        return {**payload, "device_id": node}

    print("\n15. Boot wrap, reboot, gap and same-epoch zero reset (contract section 5.5, Q2)")
    wrap, boot, gapn, zeron = f"{d}-w", f"{d}-r", f"{d}-g", f"{d}-z"
    demo.publish(on(wrap, demo.message("heartbeat", sn(5, 65535))))
    demo.publish(on(wrap, demo.message("heartbeat", sn(6, 0))))
    demo.check("5:65535 -> 6:0 is the next message (no reset, no gap)",
               f"select count(*) from audit_logs where device_id='{wrap}' "
               f"and event_type in ('sequence_reset','seq_gap')", 0)
    demo.check("... and both are stored", f"select count(*) from telemetry_records where device_id='{wrap}'", 2)
    demo.publish(on(boot, demo.message("heartbeat", sn(3, 65000))))
    demo.publish(on(boot, demo.message("heartbeat", sn(4, 0))))
    demo.check("3:65000 -> 4:0 is a reboot (info, epochs 3 -> 4)",
               audits(boot, "sequence_reset", "and details->>'reason'='reboot' and severity='info' "
                      "and details->>'previous_epoch'='3' and details->>'new_epoch'='4'"), 1)
    demo.check("... and not a gap of 535", f"select count(*) from missing_data_events where device_id='{boot}'", 0)
    demo.publish(on(gapn, demo.message("heartbeat", sn(5, 10))))
    demo.publish(on(gapn, demo.message("heartbeat", sn(5, 14))))
    demo.check("5:10 -> 5:14 is a seq gap of 3 within boot 5 (INFO)",
               f"select missing_count||'/'||(select details->>'epoch' from audit_logs where device_id='{gapn}' "
               f"and event_type='seq_gap' and severity='info') from missing_data_events where device_id='{gapn}'", "3/5")
    demo.publish(on(zeron, demo.message("heartbeat", 5)))
    demo.publish(on(zeron, demo.message("heartbeat", 0)))
    demo.check("epoch-0 reset to 0 gives reason zero",
               audits(zeron, "sequence_reset", "and details->>'reason'='zero'"), 1)

    print("\n16. Mesh latency and clock source (contract section 5.5)")
    lat = f"{d}-l"
    demo.publish(on(lat, demo.message("battery", 1, age_sec=2.4, voltage=3.8, percentage=80)))
    demo.check("battery latency = gw_received_at - timestamp (2.4 s)",
               f"select round(latency_sec::numeric, 1) from telemetry_records where device_id='{lat}' and seq_num=1",
               "2.4")
    no_gw = demo.message("heartbeat", 2)
    no_gw.pop("gw_received_at")
    demo.publish(on(lat, no_gw))
    demo.check("no gw_received_at (unsynced receiving device) -> no latency",
               f"select latency_sec is null from telemetry_records where device_id='{lat}' and seq_num=2", "t")
    gw_clock = demo.message("heartbeat", 3)
    gw_clock.update(timestamp=gw_clock["gw_received_at"], timestamp_source="gateway")
    demo.publish(on(lat, gw_clock))
    demo.check("gateway clock -> no latency, one clock_unsynchronized",
               f"select (select latency_sec is null from telemetry_records where device_id='{lat}' and seq_num=3)"
               f"::text || '/' || ({audits(lat, 'clock_unsynchronized')})", "true/1")
    demo.publish(on(lat, demo.message("heartbeat", 4)))
    demo.check("node clock again -> one clock_resynchronized", audits(lat, "clock_resynchronized"), 1)
    demo.publish(on(lat, demo.message("location", 5, age_sec=40, lat=32.1054, lon=35.1742)))
    demo.check("location: no latency, fix age 40 s",
               f"select (latency_sec is null)::text||'/'||round(location_age_sec::numeric) from telemetry_records "
               f"where device_id='{lat}' and msg_type='location'", "true/40")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--host", default=os.getenv("SOLARIS_MQTT_HOST", "localhost"))
    ap.add_argument("--port", type=int, default=int(os.getenv("SOLARIS_MQTT_PORT", "1883")))
    ap.add_argument("--keep", action="store_true", help="keep the demo's retained MQTT topics")
    args = ap.parse_args()

    if os.name == "nt":
        os.system("")  # enable ANSI colours in the Windows console
    user, password = credentials()
    device = f"demo-{uuid.uuid4().hex[:4]}"
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, protocol=mqtt.MQTTv311)
    client.username_pw_set(user, password)
    try:
        client.connect(args.host, args.port, keepalive=30)
    except OSError as exc:
        sys.exit(f"cannot connect to {args.host}:{args.port}: {exc} (is the stack up?)")
    client.loop_start()
    demo = Demo(client, device)
    print(f"Phase B demo for node {device}")
    try:
        run(demo)
    finally:
        if not args.keep:
            for topic in sorted(demo.topics):  # an empty retained publish clears the topic
                client.publish(topic, b"", qos=1, retain=True).wait_for_publish(timeout=10)
        client.loop_stop()
        client.disconnect()

    colour = GREEN if demo.failed == 0 else RED
    print(f"\n{colour}{demo.passed} passed, {demo.failed} failed{RESET} for node {device}")
    print(f"{DIM}HA: the node appears under Settings -> Devices as 'Solaris {device}'. Remove it with "
          f"script.solaris_remove_node (device_id: {device}).{RESET}")
    return 0 if demo.failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
