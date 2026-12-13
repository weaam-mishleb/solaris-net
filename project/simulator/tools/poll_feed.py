"""
poll_feed.py - live polling-demo data for HQ, from Yair's fake nodes (contract v0.2, #53).

This is an adapter, not a simulator: every poll and every node answer comes from
gateway/tools/fake_nodes.py `poll_demo()` and gateway/polling.py `Poller` (PR #54, branch
feature/gateway-polling), imported from a read-only checkout you name with --gateway-dir.
Nothing of his is copied into this tree. This file only gives his loop an MQTT sender and,
optionally, silences some nodes so the demo can show a node going Offline.

    LOCAL DEV BROKER ONLY. This is a dev tool: its nodes are fake, so it publishes only to a
    broker on this machine, never to a shared or server broker where its polls would mix with
    a real Gateway's. Any other host is refused; there is no option to override that.

Usage (from project/; the checkout is e.g. `git worktree add --detach ../solaris-gw-polling
origin/feature/gateway-polling`):

    $env:SOLARIS_MQTT_USER = "publisher"; $env:SOLARIS_MQTT_PASSWORD = "<from docker/.mqtt-credentials>"
    python simulator/tools/poll_feed.py --gateway-dir ../../solaris-gw-polling/project/gateway
    python simulator/tools/poll_feed.py --gateway-dir ... --distance 120 --silence f0000003 --silence-after 5
    python simulator/tools/poll_feed.py --gateway-dir ... --dry-run          # print, no broker

The three nodes answer each poll after 2, 10 and 15 s (f0000001..3, "Node 1..3"); a poll every
--interval seconds (20). Ctrl+C stops it.
"""

from __future__ import annotations

import argparse
import ipaddress
import os
import random
import sys
import time
from pathlib import Path


def is_local_broker(host: str) -> bool:
    """True only for this machine: localhost or a loopback address (v0.2 is a draft)."""
    if host.lower() == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def load_yair(gateway_dir: Path):
    """Import fake_nodes (and with it polling, publish, clock) from the read-only checkout."""
    gateway_dir = gateway_dir.resolve()
    if not (gateway_dir / "tools" / "fake_nodes.py").is_file() or not (gateway_dir / "polling.py").is_file():
        raise SystemExit(f"{gateway_dir} is not a gateway/ folder with polling.py and tools/fake_nodes.py "
                         "(a checkout of feature/gateway-polling, PR #54)")
    sys.path.insert(0, str(gateway_dir / "tools"))
    import fake_nodes          # puts gateway/ and the checkout's tools/ on the path itself
    import polling
    import publish
    from clock import SystemClock
    return fake_nodes, polling, publish, SystemClock


def silence(nodes, ids: set[str], after: int, polls_seen: list[int]) -> None:
    """From poll `after` on, the nodes in `ids` stop answering (wraps their answer(), on our side)."""
    for node in nodes:
        if node.device_id in ids:
            original = node.answer

            def answer(poll_id, rng, _original=original):
                return None if polls_seen[0] >= after else _original(poll_id, rng)
            node.answer = answer


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Polling-demo feed for HQ (fake nodes, local dev broker only)")
    ap.add_argument("--gateway-dir", required=True, type=Path,
                    help="gateway/ folder of a read-only checkout of feature/gateway-polling (PR #54)")
    ap.add_argument("--interval", type=float, default=20.0, help="seconds between polls (20, PR #53 OQ2)")
    ap.add_argument("--distance", type=float, default=20.0, help="the nodes' distance from the Gateway, m (20)")
    ap.add_argument("--rounds", type=int, default=0, help="polls to send, 0 = until Ctrl+C")
    ap.add_argument("--gateway-id", default="gw-01")
    ap.add_argument("--seed", type=int, help="fixed random seed, for repeatable runs")
    ap.add_argument("--silence", action="append", default=[], metavar="DEVICE_ID",
                    help="this node stops answering (repeatable), to show Offline")
    ap.add_argument("--silence-after", type=int, default=3, metavar="N", help="from poll N on (3)")
    ap.add_argument("--dry-run", action="store_true", help="print the messages, do not connect")
    ap.add_argument("--host", default=os.getenv("SOLARIS_MQTT_HOST", "localhost"))
    ap.add_argument("--port", type=int, default=int(os.getenv("SOLARIS_MQTT_PORT", "1883")))
    ap.add_argument("--user", default=os.getenv("SOLARIS_MQTT_USER"))
    ap.add_argument("--password", default=os.getenv("SOLARIS_MQTT_PASSWORD"))
    args = ap.parse_args(argv)

    if not args.dry_run and not is_local_broker(args.host):
        ap.error(f"--host {args.host!r}: contract v0.2 is a draft (PR #53), so its topics go to a broker on "
                 "this machine only (localhost / loopback). Not to a shared or server broker.")

    fake_nodes, polling, publish, SystemClock = load_yair(args.gateway_dir)
    nodes = fake_nodes.make_poll_nodes(args.distance)
    poller = polling.Poller(args.gateway_id, SystemClock(), interval_s=args.interval,
                            names={n.device_id: n.name for n in nodes})
    polls_seen = [0]
    silence(nodes, set(args.silence), args.silence_after, polls_seen)

    if args.dry_run:
        send, close = publish.print_sender, (lambda: None)
    else:
        send, close = publish.mqtt_sender(args)

    def counting_send(message):
        if message.payload.get("type") == "poll":
            polls_seen[0] += 1
        print(f"{time.strftime('%H:%M:%S')} {message.topic} poll {message.payload.get('poll_id')}", flush=True)
        send(message)

    where = "dry run" if args.dry_run else f"{args.host}:{args.port}"
    print(f"polling demo -> {where}: 3 nodes at {args.distance:g} m, a poll every {args.interval:g} s. "
          "Ctrl+C to stop.")
    try:
        counts = fake_nodes.poll_demo(nodes, poller, args.rounds, time.sleep, counting_send,
                                      random.Random(args.seed))
        print(" ".join(f"{k}={v}" for k, v in counts.items()))
    except KeyboardInterrupt:
        print("\nstopped")
    finally:
        close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
