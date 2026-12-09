"""
fake_nodes.py - pretend to be a few field nodes, sending real binary frames.

Until the boards are in the field, this stands in for the radio: every few seconds each
fake node "sends" a HEARTBEAT, and every few rounds a BATTERY_STATUS, encoded with the
same codec as the firmware (tools/solaris_proto). Batteries drain slowly. The last node
has no synced clock, like a node that has not heard the Gateway yet.

Usage (from project/):
    python gateway/tools/fake_nodes.py --publish            # straight into the Gateway -> broker
    python gateway/tools/fake_nodes.py --publish --dry-run  # same, but print instead of publish
    python gateway/tools/fake_nodes.py --count 2            # just print the frame lines
    python gateway/tools/fake_nodes.py --publish --tags 12  # + node positions and 12 tags (map)
    python gateway/tools/fake_nodes.py --publish --gateway-sync-after 12
                                     # Gateway clock unsynced for 12 s: frames wait, then go out
    python gateway/tools/fake_nodes.py --poll-demo --distance 80
                                     # polling demo: answers after 2/10/15 s, RSSI for 80 m

Without --publish it prints one line per frame, `<hex> <rssi> <snr>`, the input format of
gateway/publish.py. Ctrl+C stops it.
"""

from __future__ import annotations

import argparse
import math
import os
import random
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterator

GATEWAY = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(GATEWAY))
import publish  # noqa: E402  (also puts tools/ on the path)
from clock import SyncAfterClock, SystemClock  # noqa: E402
from polling import POLL_INTERVAL_S, PollError, Poller  # noqa: E402
from solaris_proto import encode  # noqa: E402

STATUS_CLOCK_UNSYNCED = 0x10
FW_VER = "0.1.0"


@dataclass
class FakeNode:
    device_id: str            # 8 hex digits, like the real Device ID
    clock_synced: bool = True
    battery_mv: int = 4100
    lat_e7: int = 320853000   # position, degrees x 10^7 (default near Tel Aviv; --lat/--lon)
    lon_e7: int = 347818000
    epoch: int = 1            # a real node bumps this on every reboot, and when seq wraps
    seq: int = 0              # the next seq to send; +1 for every frame the node sends
    msg_id: int = 0

    def _take_seq(self) -> tuple[int, int]:
        """Same rule as the firmware (MeshCommBase::takeSeq): after seq 0xFFFF the epoch
        goes up and seq starts again at 0, so epoch*65536+seq never goes backwards."""
        epoch, seq = self.epoch, self.seq
        self.seq = (self.seq + 1) & 0xFFFF
        if self.seq == 0:
            self.epoch += 1
        return epoch, seq

    def _header(self, kind: str, now: int) -> dict:
        epoch, seq = self._take_seq()
        self.msg_id = (self.msg_id + 1) & 0xFFFF
        return {
            "type": kind, "device_id": self.device_id, "msg_id": self.msg_id,
            "epoch": epoch, "seq": seq,
            "timestamp": now if self.clock_synced else 0,
            "status": 0 if self.clock_synced else STATUS_CLOCK_UNSYNCED,
            "battery_mv": self.battery_mv, "fw_ver": FW_VER, "ack_req": False, "auth": False,
        }

    def heartbeat(self, now: int) -> dict:
        return {**self._header("HEARTBEAT", now), "priority": 3, "body": {}}

    def battery(self, now: int, rng: random.Random) -> dict:
        self.battery_mv = max(3300, self.battery_mv - rng.randint(0, 3))
        pct = round((self.battery_mv - 3300) / (4200 - 3300) * 100)
        solar = rng.choice([0, 0, 4800, 5100])
        frame = {**self._header("BATTERY_STATUS", now), "priority": 2,
                 "body": {"pct": max(0, min(100, pct)), "charging": int(solar > 0),
                          "solar_mv": solar}}
        return frame


    def location(self, now: int) -> dict:
        return {**self._header("LOCATION", now), "priority": 3,
                "body": {"lat_e7": self.lat_e7, "lon_e7": self.lon_e7, "alt_m": 40,
                         "satellites": 8, "fix_age_s": 2}}

    def tag_report(self, now: int, heard: list[tuple[str, int, int]]) -> dict:
        """heard: (tag_id hex, rssi, age_s) for each tag this node heard in its BLE scan."""
        return {**self._header("TAG_REPORT", now), "priority": 2,
                "body": {"lat_e7": self.lat_e7, "lon_e7": self.lon_e7, "fix_age_s": 2,
                         "tags": [{"tag_id": t, "rssi": r, "age_s": a} for t, r, a in heard]}}


WALKER_TAG = "7e57ff00"   # a tag carried by a person: heard by the next node every 3 rounds


def make_nodes(count: int, lat: float = 32.0853, lon: float = 34.7818) -> list[FakeNode]:
    # Nodes about 200 m apart, east of the base position.
    nodes = [FakeNode(f"f00000{i:02x}", battery_mv=4150 - 60 * i,
                      lat_e7=round(lat * 1e7), lon_e7=round((lon + 0.002 * (i - 1)) * 1e7))
             for i in range(1, count + 1)]
    if count > 1:
        nodes[-1].clock_synced = False
    return nodes


def frame_lines(nodes: list[FakeNode], rounds: int, interval: float, battery_every: int,
                loss: float, rng: random.Random,
                clock: Callable[[], float] = time.time,
                sleep: Callable[[float], None] = time.sleep, tags: int = 0) -> Iterator[str]:
    """Yield `<hex> <rssi> <snr>` lines, one round of frames every `interval` seconds.
    rounds=0 means forever. A lost frame still uses up a seq number, as on the air.
    tags > 0: every node also sends LOCATION and a TAG_REPORT each round; tag k is next to
    node k mod N, and one more tag (WALKER_TAG) walks from node to node."""
    round_no = 0
    while rounds == 0 or round_no < rounds:
        if round_no:
            sleep(interval)
        now = int(clock())
        for node in nodes:
            frames = [node.heartbeat(now)]
            if round_no % battery_every == 0:
                frames.append(node.battery(now, rng))
            if tags:
                i = nodes.index(node)
                heard = [(f"7e57{k:04x}", rng.randint(-75, -50), rng.randint(0, 20))
                         for k in range(tags) if k % len(nodes) == i]
                if (round_no // 3) % len(nodes) == i:
                    heard.append((WALKER_TAG, rng.randint(-70, -55), 0))
                frames += [node.location(now), node.tag_report(now, heard[:22])]
            for frame in frames:
                if rng.random() < loss:
                    continue
                rssi = rng.randint(-120, -95)
                snr = round(rng.uniform(-8, 9), 1)
                yield f"{encode(frame).hex()} {rssi} {snr}"
        round_no += 1


# ---- polling demo (SCRUM-65, contract v0.2 DRAFT) -------------------------------------
# The Gateway polls, and each node answers after its own delay. Until the POLL_RESPONSE
# frame exists (SCRUM-62) these nodes give the answer as a plain dict, which is what
# polling.Poller.response_message() takes.

# Link model for fake RSSI: log-distance path loss, anchored on the field test of 30.11
# (about -103 dBm at about 140 m, SCRUM-44). Exponent 2.7: open ground, antennas low.
RSSI_AT_140_M = -103.0
PATH_LOSS_EXPONENT = 2.7
NOISE_FLOOR_DBM = -96.0      # effective, not thermal (-120): on 30.11 delivery already fell at
                             # -103 dBm, so SNR there was a few dB below zero
SNR_MAX_DB = 13.0            # the SX1262 reports at most about this, close or far
SNR_MIN_DB = -10.0           # SF8 cannot decode below about this: the frame is lost


def fake_rssi(distance_m: float, rng: random.Random) -> float:
    d = max(distance_m, 1.0)
    return RSSI_AT_140_M - 10 * PATH_LOSS_EXPONENT * math.log10(d / 140.0) + rng.gauss(0, 2.0)


def fake_snr(rssi: float, rng: random.Random) -> float:
    return min(SNR_MAX_DB, rssi - NOISE_FLOOR_DBM + rng.gauss(0, 1.0))


@dataclass
class FakePollNode:
    device_id: str
    name: str
    delay_s: float             # how long after a poll this node answers
    distance_m: float = 20.0   # from the Gateway
    battery_pct: int = 95

    def answer(self, poll_id: int, rng: random.Random):
        """(delay s, answer dict, rssi at the Gateway, snr at the Gateway), or None when the
        poll or the answer is too weak to decode."""
        node_rssi = fake_rssi(self.distance_m, rng)          # the node hearing the poll
        node_snr = fake_snr(node_rssi, rng)
        if node_snr < SNR_MIN_DB:
            return None                                       # the node never heard the poll
        gw_rssi = fake_rssi(self.distance_m, rng)             # the Gateway hearing the answer
        gw_snr = fake_snr(gw_rssi, rng)
        if gw_snr < SNR_MIN_DB:
            return None
        airtime_s = rng.uniform(0.08, 0.2)
        answer = {"device_id": self.device_id, "poll_id": poll_id,
                  "node_rssi": round(max(-200.0, min(0.0, node_rssi))),
                  "node_snr": round(node_snr * 4) / 4,          # SNR comes in 0.25 dB steps
                  "battery_pct": self.battery_pct}
        return (self.delay_s + airtime_s, answer,
                round(max(-200.0, min(0.0, gw_rssi))), round(gw_snr * 4) / 4)


def make_poll_nodes(distance_m: float = 20.0) -> list[FakePollNode]:
    """The demo's three nodes: answers after 2, 10 and 15 s (PR #53 OQ2)."""
    return [FakePollNode("f0000001", "Node 1", 2.0, distance_m, 97),
            FakePollNode("f0000002", "Node 2", 10.0, distance_m, 88),
            FakePollNode("f0000003", "Node 3", 15.0, distance_m, 76)]


def poll_demo(nodes: list[FakePollNode], poller, rounds: int, wait: Callable[[float], None],
              send: Callable, rng: random.Random, board: Callable[[str], None] = lambda _c: None,
              log: Callable[[str], None] = print) -> dict:
    """Run `rounds` polls (0 = forever): each one sent to `board` and published, then every
    node's answer published at its delay. `wait(s)` lets s seconds pass (time.sleep, or a
    test clock's advance). Returns counts."""
    counts = {"polls": 0, "answers": 0, "lost": 0, "rejected": 0}
    round_no = 0
    while rounds == 0 or round_no < rounds:
        while not poller.due():
            wait(0.5)
        issued = poller.issue(board)
        counts["polls"] += 1
        send(poller.poll_message(issued))
        replies = []
        for node in nodes:
            reply = node.answer(issued.poll_id, rng)
            if reply is None:
                counts["lost"] += 1
                log(f"poll {issued.poll_id}: no answer from {node.name} ({node.distance_m:g} m)")
            else:
                replies.append(reply)
        elapsed = 0.0
        for delay_s, answer, rssi, snr in sorted(replies, key=lambda r: r[0]):
            wait(delay_s - elapsed)
            elapsed = delay_s
            try:
                send(poller.response_message(answer, poller.clock.monotonic(), rssi, snr))
                counts["answers"] += 1
            except PollError as exc:
                counts["rejected"] += 1
                log(f"poll {issued.poll_id}: answer not published ({exc})")
        round_no += 1
    return counts


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Fake field nodes sending binary frames")
    ap.add_argument("--nodes", type=int, default=3, help="how many nodes (default 3)")
    ap.add_argument("--interval", type=float, default=5, help="seconds between rounds (5)")
    ap.add_argument("--count", type=int, default=0, help="rounds to send, 0 = until Ctrl+C")
    ap.add_argument("--battery-every", type=int, default=3,
                    help="send BATTERY_STATUS every N rounds (3)")
    ap.add_argument("--loss", type=float, default=0.0,
                    help="share of frames lost on the air, 0..1 (0)")
    ap.add_argument("--seed", type=int, help="fixed random seed, for repeatable runs")
    ap.add_argument("--tags", type=int, default=0, metavar="N",
                    help="also send LOCATION and TAG_REPORT with N tags spread over the nodes, "
                         "plus one walking tag (map demo)")
    ap.add_argument("--lat", type=float, default=32.0853, help="base latitude for --tags")
    ap.add_argument("--lon", type=float, default=34.7818, help="base longitude for --tags")
    ap.add_argument("--publish", action="store_true",
                    help="feed the frames into the Gateway (publish.py) instead of printing")
    ap.add_argument("--dry-run", action="store_true", help="with --publish: print, don't connect")
    ap.add_argument("--gateway-sync-after", type=float, default=0, metavar="S",
                    help="with --publish: the Gateway's clock is unsynced for the first S "
                         "seconds (like an Advanced Node waiting for its first GPS fix)")
    ap.add_argument("--host", default=os.getenv("SOLARIS_MQTT_HOST", "localhost"))
    ap.add_argument("--port", type=int, default=int(os.getenv("SOLARIS_MQTT_PORT", "1883")))
    ap.add_argument("--user", default=os.getenv("SOLARIS_MQTT_USER"))
    ap.add_argument("--password", default=os.getenv("SOLARIS_MQTT_PASSWORD"))
    ap.add_argument("--poll-demo", action="store_true",
                    help="polling demo instead: 3 nodes answer each poll after 2/10/15 s; "
                         "prints the v0.2 DRAFT messages (never published, PR #53)")
    ap.add_argument("--poll-interval", type=float, default=POLL_INTERVAL_S, metavar="S",
                    help="with --poll-demo: seconds between polls (20)")
    ap.add_argument("--distance", type=float, default=20.0, metavar="M",
                    help="with --poll-demo: the nodes' distance from the Gateway, for RSSI (20)")
    args = ap.parse_args(argv)

    rng = random.Random(args.seed)
    if args.poll_demo:
        nodes = make_poll_nodes(args.distance)
        poller = Poller("gw-01", SystemClock(), interval_s=args.poll_interval,
                        names={n.device_id: n.name for n in nodes})
        print(f"polling demo: 3 nodes at {args.distance:g} m, a poll every "
              f"{args.poll_interval:g} s (v0.2 draft, print only). Ctrl+C to stop.")
        try:
            counts = poll_demo(nodes, poller, args.count, time.sleep, publish.print_sender, rng)
        except KeyboardInterrupt:
            print("\nstopped")
            return 0
        print(" ".join(f"{k}={v}" for k, v in counts.items()))
        return 0
    lines = frame_lines(make_nodes(args.nodes, args.lat, args.lon), args.count, args.interval,
                        args.battery_every, args.loss, rng, tags=args.tags)
    if not args.publish:
        try:
            for line in lines:
                print(line, flush=True)
        except KeyboardInterrupt:
            pass
        return 0

    if args.dry_run:
        send, close = publish.print_sender, (lambda: None)
    else:
        send, close = publish.mqtt_sender(args)
    print(f"{args.nodes} fake nodes, a round every {args.interval:g} s. Ctrl+C to stop.")
    stats = publish.Stats()
    try:
        clock = (SyncAfterClock(args.gateway_sync_after) if args.gateway_sync_after
                 else SystemClock())
        publish.run(lines, send, clock=clock, stats=stats)
    except KeyboardInterrupt:
        print("\nstopped")
    finally:
        close()
    print(stats.summary())
    return 0


if __name__ == "__main__":
    sys.exit(main())
