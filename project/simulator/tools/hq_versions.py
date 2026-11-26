"""Print HQ station software versions for the FT-01 §8 field-test report.

Usage (from project/):
    python simulator/tools/hq_versions.py
    python simulator/tools/hq_versions.py --json
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[2]
COMPOSE = PROJECT / "docker" / "docker-compose.yml"


def _cmd(args: list[str], cwd: Path = PROJECT) -> str:
    try:
        return subprocess.check_output(args, cwd=cwd, text=True, stderr=subprocess.DEVNULL, timeout=10).strip()
    except Exception:
        return "unknown"


def collect() -> dict:
    branch = _cmd(["git", "rev-parse", "--abbrev-ref", "HEAD"])
    head = _cmd(["git", "rev-parse", "--short", "HEAD"])
    main_ref = _cmd(["git", "rev-parse", "--short", "origin/main"])
    if main_ref == "unknown":
        main_ref = _cmd(["git", "rev-parse", "--short", "main"])
    dirty = bool(_cmd(["git", "status", "--porcelain"]))

    compose_text = COMPOSE.read_text(encoding="utf-8") if COMPOSE.is_file() else ""
    pinned = {}
    for svc in ("mosquitto", "homeassistant", "postgres", "data-ingestor"):
        m = re.search(rf"^\s+{re.escape(svc)}:\s*\n(?:\s+#.*\n|\s+\w+:.*\n)*?\s+image:\s*(\S+)", compose_text, re.M)
        pinned[svc] = m.group(1) if m else "unknown"

    running = {}
    ps_out = _cmd(["docker", "compose", "-f", str(COMPOSE), "--profile", "kpi", "ps", "--format", "json"])
    if ps_out and ps_out != "unknown":
        for line in ps_out.splitlines():
            try:
                row = json.loads(line)
                svc = row.get("Service") or row.get("Name")
                running[svc] = {"image": row.get("Image"), "status": row.get("Status")}
            except json.JSONDecodeError:
                pass

    ingestor_img = _cmd(["docker", "image", "inspect", "solaris-data-ingestor:local",
                         "--format", "{{.Id}} built {{.Created}}"])

    return {
        "captured_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "git": {"branch": branch, "commit": head, "origin_main": main_ref, "dirty": dirty},
        "pinned_images": pinned,
        "running_containers": running,
        "ingestor_image": ingestor_img,
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Print Solaris HQ software versions (FT-01 §8).")
    ap.add_argument("--json", action="store_true", help="output JSON instead of a table")
    args = ap.parse_args(argv)
    info = collect()
    if args.json:
        print(json.dumps(info, indent=2))
        return 0

    g = info["git"]
    print(f"HQ Software Versions (captured {info['captured_at']})")
    print(f"  Git branch     : {g['branch']} @ {g['commit']}" + (" (dirty)" if g["dirty"] else ""))
    print(f"  origin/main    : {g['origin_main']}")
    print(f"  Home Assistant : {info['pinned_images'].get('homeassistant')}")
    print(f"  Mosquitto      : {info['pinned_images'].get('mosquitto')}")
    print(f"  PostgreSQL     : {info['pinned_images'].get('postgres')}")
    print(f"  data-ingestor  : {info['pinned_images'].get('data-ingestor')} ({info['ingestor_image']})")
    if info["running_containers"]:
        print("  Running stack  :")
        for svc, st in sorted(info["running_containers"].items()):
            print(f"    - {svc}: {st.get('status')}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
