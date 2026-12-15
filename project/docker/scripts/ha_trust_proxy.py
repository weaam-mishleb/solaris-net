"""Let Home Assistant trust exactly one reverse proxy: `tailscale serve` on the server (SCRUM-68).

Since HA 2026.11 the HTTP settings live in HA's storage, not in configuration.yaml: an `http:`
block is migrated once at the first start and ignored afterwards (and is deprecated, 2027.2). They
are changed with the admin WebSocket call `http/config/configure`; HA restarts with them as a trial
and goes back to the previous settings after 5 minutes unless they are promoted. This script
promotes only after a probe proved them right.

`tailscale serve` forwards to 127.0.0.1:8123; Docker passes that on from the solaris-net gateway
address (HQ_DOCKER_GATEWAY, 172.31.0.1 with docker-compose.server.yml), which is the one address
HA must trust. Check it first, then set it (from project/, on the server):

    python docker/scripts/ha_trust_proxy.py --show                  # current settings, source IP
    python docker/scripts/ha_trust_proxy.py --trust 172.31.0.1      # set, probe, promote
    python docker/scripts/ha_trust_proxy.py --off                   # back to no proxy

Needs an HA admin token: HA_TOKEN or docker/.ha-token (never printed). Python stdlib only.
"""

from __future__ import annotations

import argparse
import ipaddress
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PROJECT / "simulator"))
import ha_tidy  # noqa: E402  (HA WebSocket client and token lookup)

META = ("created_at", "error", "error_message")
PROBE_CLIENT = "203.0.113.7"   # TEST-NET-3 (RFC 5737): never a real client


def proxy_config(stable: dict, trust: str | None) -> dict:
    """The stable settings with the proxy keys set (trust = one address) or removed (None)."""
    conf = {k: v for k, v in stable.items() if k not in META}
    conf.pop("use_x_forwarded_for", None)
    conf.pop("trusted_proxies", None)
    if trust is not None:
        ip = ipaddress.ip_address(trust)          # one address, never a range
        conf["use_x_forwarded_for"] = True
        conf["trusted_proxies"] = [f"{ip}/{ip.max_prefixlen}"]
    return conf


def probe(url: str) -> int:
    """HTTP status of a forwarded request with a wrong token: 401 = the proxy is trusted (the
    header was used), 400 = HA refused the header (proxy not trusted or not set up)."""
    req = urllib.request.Request(url.rstrip("/") + "/api/", headers={
        "X-Forwarded-For": PROBE_CLIENT, "Authorization": "Bearer probe-not-a-token"})
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status
    except urllib.error.HTTPError as exc:
        return exc.code


def wait_running(url: str, timeout: float = 300) -> ha_tidy.HA:
    end = time.time() + timeout
    while time.time() < end:
        try:
            ha = ha_tidy.HA(url, ha_tidy.ha_token())
            if ha.call({"type": "get_config"})["state"] == "RUNNING":
                return ha
        except (OSError, RuntimeError, ValueError):
            pass
        time.sleep(3)
    raise SystemExit(f"HA at {url} did not come back within {timeout:.0f} s")


def show(ha: ha_tidy.HA, url: str) -> None:
    cfg = ha.call({"type": "http/config"})
    for slot in ("stable", "pending"):
        c = cfg.get(slot) or {}
        print(f"{slot:8} use_x_forwarded_for={c.get('use_x_forwarded_for', False)} "
              f"trusted_proxies={c.get('trusted_proxies', [])}" if cfg.get(slot) else f"{slot:8} -")
    print(f"running with: {cfg['active_config_type']}, revert at: {cfg.get('revert_at') or '-'}")
    print(f"probe: {probe(url)} (401 = proxy trusted; 400 = not trusted: HA's log line "
          "'reverse proxy was received from <IP>' names the address to trust)")


def apply(url: str, trust: str | None) -> int:
    ha = wait_running(url)
    cfg = ha.call({"type": "http/config"})
    if cfg.get("pending"):
        raise SystemExit("HA has an unconfirmed HTTP change pending: wait for it to revert (5 min) or run --show")
    new = proxy_config(cfg["stable"], trust)
    if new == {k: v for k, v in cfg["stable"].items() if k not in META}:
        print("HA already has these settings; nothing to do")
        return 0
    print(f"setting use_x_forwarded_for={bool(trust)} trusted_proxies={new.get('trusted_proxies', [])}; HA restarts")
    ha.call({"type": "http/config/configure", "config": new})
    time.sleep(10)                                   # let the restart begin before polling
    ha = wait_running(url)
    status = probe(url)
    expected = 401 if trust else 400
    if status != expected:
        print(f"probe returned {status}, expected {expected}: NOT promoting. HA goes back to the "
              "previous settings within 5 minutes. Check the proxy address with --show.", file=sys.stderr)
        return 1
    ha.call({"type": "http/config/promote"})
    print(f"probe {status} as expected: settings promoted (kept across restarts)")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    mode = ap.add_mutually_exclusive_group(required=True)
    mode.add_argument("--show", action="store_true", help="print the HTTP settings and probe once")
    mode.add_argument("--trust", metavar="IP", help="trust X-Forwarded-For from this one address")
    mode.add_argument("--off", action="store_true", help="trust no proxy (the laptop default)")
    ap.add_argument("--ha", default="http://127.0.0.1:8123", help="HA as reached on the server itself")
    args = ap.parse_args(argv)
    if args.show:
        show(wait_running(args.ha), args.ha)
        return 0
    return apply(args.ha, None if args.off else args.trust)


if __name__ == "__main__":
    sys.exit(main())
