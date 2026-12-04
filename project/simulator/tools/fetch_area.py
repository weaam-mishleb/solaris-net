"""Make a Field Console area file from OpenStreetMap, for a position or for where the devices are.

specs/005 FR-067, FR-068, data-model section 11. The console picks the area file whose circle
contains the devices' centre, so run this for the test site before going to the field (it needs
internet; the console does not):

    # around a position
    python simulator/tools/fetch_area.py --lat 32.1054 --lon 35.1742 --radius-km 3 --name "Ariel"

    # around the nodes and tags HA knows now (median of the solaris_ device trackers; a position
    # more than 20 km from the median is ignored); token: HA_TOKEN or docker/.ha-token
    python simulator/tools/fetch_area.py --from-ha --name "Test site" --gateway 31.2751,34.5247

    # offline: cut a smaller area out of an existing area file
    python simulator/tools/fetch_area.py --from-area ha/www/solaris/areas/western-negev.json \\
        --lat 31.20462 --lon 34.48853 --radius-km 2 --name "Field-test demo"

    # rebuild areas/index.json after adding or deleting files by hand
    python simulator/tools/fetch_area.py --reindex

Writes ha/www/solaris/areas/<name>.json (the name made file-safe; --out to choose) and updates
areas/index.json. The Overpass queries, land-use classes and simplification are the design
simulator's (shared with simulator/fetch_osm_area.py). Standard library only.
Data: (c) OpenStreetMap contributors, ODbL; the attribution goes into the file and onto the map.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import re
import statistics
import sys
import unicodedata
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
PROJECT = HERE.parent.parent
sys.path.insert(0, str(HERE.parent))
import fetch_osm_area as osm  # noqa: E402  (same queries, classes, simplification, check)

AREAS = PROJECT / "ha" / "www" / "solaris" / "areas"
INDEX = "index.json"
MAX_DIST_M = 20000          # as the console (console/fit.js FIT.maxDistM)
MARGIN_M = 1000             # --from-ha: radius = devices' extent + 1 km ...
MIN_RADIUS_M = 2000         # ... at least 2 km (osm.check: 2-25 km)
MAX_RADIUS_M = 25000


def distance_m(a: tuple[float, float], b: tuple[float, float]) -> float:
    p1, p2 = math.radians(a[0]), math.radians(b[0])
    dp, dl = p2 - p1, math.radians(b[1] - a[1])
    h = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * 6371000 * math.asin(min(1.0, math.sqrt(h)))


def slug(name: str) -> str:
    s = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().lower()
    s = re.sub(r"[^a-z0-9]+", "-", s).strip("-")
    return s or "area"


# ---------- --from-ha: where the devices are ----------

def ha_token() -> str:
    tok = os.getenv("HA_TOKEN")
    path = PROJECT / "docker" / ".ha-token"
    if not tok and path.is_file():
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.strip() and not line.lstrip().startswith("#"):
                tok = line.split("=", 1)[1].strip() if "=" in line else line.strip()
                break
    if not tok:
        raise SystemExit("HA token missing: set HA_TOKEN or create docker/.ha-token (docker/README.md)")
    return tok


def ha_states(url: str, token: str) -> list[dict]:
    req = urllib.request.Request(url.rstrip("/") + "/api/states", headers={"Authorization": f"Bearer {token}"})
    with urllib.request.urlopen(req, timeout=20) as r:
        return json.load(r)


# Node location trackers found by their device's identifier solaris_<id> (tags: solaris_tag:<id>),
# never by entity id: nodes registered before SCRUM-50 have HA's area prefix in the entity id
# (device_tracker.solaris_kind_unknown_solaris_<id>_location), newer ones do not.
NODE_TRACKERS_TEMPLATE = """{%- set ns = namespace(out=[]) -%}
{%- for e in integration_entities('mqtt') if e.startswith('device_tracker.') -%}
  {%- for pair in device_attr(device_id(e), 'identifiers') or [] if pair[1] is string
        and pair[1].startswith('solaris_') and not pair[1].startswith('solaris_tag:') -%}
    {%- set ns.out = ns.out + [e] -%}
  {%- endfor -%}
{%- endfor -%}{{ ns.out | unique | list | to_json }}"""


def node_trackers(url: str, token: str) -> set[str]:
    """Entity ids of the Solaris node location trackers, from HA's device registry."""
    req = urllib.request.Request(url.rstrip("/") + "/api/template", method="POST",
                                 data=json.dumps({"template": NODE_TRACKERS_TEMPLATE}).encode(),
                                 headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=20) as r:
        return set(json.loads(r.read().decode("utf-8")))


def device_positions(states: list[dict], trackers: set[str]) -> list[tuple[str, float, float]]:
    """(entity_id, lat, lon) of every node tracker (see node_trackers) with a position (0,0 = no fix)."""
    out = []
    for st in states:
        eid = st.get("entity_id", "")
        if eid not in trackers:
            continue
        a = st.get("attributes") or {}
        lat, lon = a.get("latitude"), a.get("longitude")
        if not isinstance(lat, (int, float)) or not isinstance(lon, (int, float)):
            continue
        if lat == 0 and lon == 0:
            continue
        out.append((eid, float(lat), float(lon)))
    return out


def site_from_positions(points: list[tuple[str, float, float]]) -> dict:
    """Centre (median), radius (extent + margin, 2-25 km) and the points left out (> 20 km)."""
    if not points:
        raise ValueError("no solaris_ device tracker with a position in HA")
    mid = (statistics.median(p[1] for p in points), statistics.median(p[2] for p in points))
    kept = [p for p in points if distance_m(mid, (p[1], p[2])) <= MAX_DIST_M]
    left_out = [p for p in points if p not in kept]
    if not kept:   # two groups far apart: the group of the point nearest the median
        near = min(points, key=lambda p: distance_m(mid, (p[1], p[2])))
        kept = [p for p in points if distance_m((near[1], near[2]), (p[1], p[2])) <= MAX_DIST_M]
        left_out = [p for p in points if p not in kept]
        mid = (statistics.median(p[1] for p in kept), statistics.median(p[2] for p in kept))
    far = max(distance_m(mid, (p[1], p[2])) for p in kept)
    radius = min(MAX_RADIUS_M, max(MIN_RADIUS_M, int(math.ceil((far + MARGIN_M) / 100.0)) * 100))
    return {"lat": round(mid[0], 6), "lon": round(mid[1], 6), "radius_m": radius, "kept": kept, "left_out": left_out}


# ---------- the index the console reads ----------

def index_entry(file: str, area: dict) -> dict:
    e = {"file": file, "name": area.get("name", file), "center": area["center"], "radius_m": area["radius_m"]}
    if area.get("gateway"):
        e["gateway"] = area["gateway"]
    return e


def write_index(folder: Path, default: str | None = None) -> dict:
    """areas/index.json from the area files in the folder; keeps the current default if it still exists."""
    path = folder / INDEX
    old = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
    entries = []
    for f in sorted(folder.glob("*.json")):
        if f.name == INDEX:
            continue
        area = json.loads(f.read_text(encoding="utf-8"))
        if osm.check(area):
            print(f"skipped {f.name}: {'; '.join(osm.check(area))}", file=sys.stderr)
            continue
        entries.append(index_entry(f.name, area))
    files = [e["file"] for e in entries]
    dflt = default if default in files else old.get("default") if old.get("default") in files else (files[0] if files else None)
    idx = {"default": dflt, "areas": entries}
    rows = ",\n".join("  " + json.dumps(e, ensure_ascii=False) for e in entries)   # one area per line
    path.write_text(f'{{\n "default": {json.dumps(dflt)},\n "areas": [\n{rows}\n ]\n}}\n', encoding="utf-8")
    return idx


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    src = ap.add_mutually_exclusive_group()
    src.add_argument("--from-ha", action="store_true", help="centre and radius from the solaris_ device trackers in HA")
    src.add_argument("--from-area", type=Path, help="cut out of this area file (offline; with --lat --lon --radius-km)")
    src.add_argument("--reindex", action="store_true", help="only rebuild areas/index.json")
    ap.add_argument("--lat", type=float, help="centre latitude (decimal degrees)")
    ap.add_argument("--lon", type=float, help="centre longitude")
    ap.add_argument("--radius-km", type=float, help="2-25 km (default 3; --from-ha: devices' extent + 1 km)")
    ap.add_argument("--name", help="area name shown on the map (default: the centre)")
    ap.add_argument("--gateway", type=osm.parse_latlon, help="Gateway / HQ laptop position LAT,LON")
    ap.add_argument("--ha", default=os.getenv("HA_URL", "http://localhost:8123"), help="HA URL for --from-ha")
    ap.add_argument("--dir", type=Path, default=AREAS, help="area folder (default ha/www/solaris/areas)")
    ap.add_argument("--out", type=Path, help="output file (default <dir>/<name>.json)")
    ap.add_argument("--default", action="store_true", help="make this the index's default area")
    a = ap.parse_args(argv)

    if a.reindex:
        idx = write_index(a.dir)
        print(f"wrote {a.dir / INDEX}: {len(idx['areas'])} areas, default {idx['default']}")
        return 0
    if a.from_ha:
        if a.lat is not None or a.lon is not None:
            ap.error("--from-ha takes the centre from the devices; drop --lat/--lon")
        token = ha_token()
        pts = device_positions(ha_states(a.ha, token), node_trackers(a.ha, token))
        try:
            site = site_from_positions(pts)
        except ValueError as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 1
        for eid, lat, lon in site["left_out"]:
            print(f"left out (more than {MAX_DIST_M // 1000} km from the others): {eid} at {lat}, {lon}", file=sys.stderr)
        lat, lon = site["lat"], site["lon"]
        radius = round(a.radius_km * 1000) if a.radius_km else site["radius_m"]
        print(f"{len(site['kept'])} device positions, centre {lat}, {lon}, radius {radius} m", file=sys.stderr)
    else:
        if a.lat is None or a.lon is None or not (-90 <= a.lat <= 90 and -180 <= a.lon <= 180):
            ap.error("--lat and --lon are required, in decimal degrees (or use --from-ha)")
        lat, lon, radius = a.lat, a.lon, round((a.radius_km or 3.0) * 1000)
    if not MIN_RADIUS_M <= radius <= MAX_RADIUS_M:
        ap.error("the radius must be between 2 and 25 km")
    name = a.name or f"{lat:.5f}, {lon:.5f}"

    if a.from_area:
        area = osm.crop(json.loads(a.from_area.read_text(encoding="utf-8")), lat, lon, radius, name)
    else:
        q1, q2 = osm.queries(lat, lon, radius)
        print("Downloading fields from OpenStreetMap (Overpass); this can take a minute...", file=sys.stderr)
        area = osm.convert(osm.overpass(q1)["elements"] + osm.overpass(q2)["elements"], lat, lon, radius, name)
    if a.gateway:
        area["gateway"] = a.gateway
    problems = osm.check(area)
    if problems:
        print("error: " + "; ".join(problems), file=sys.stderr)
        return 1
    out = a.out or a.dir / f"{slug(name)}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(area, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")
    print(f"wrote {out}: {len(area['fields'])} fields, {len(area['roads'])} roads, {len(area['water'])} water, "
          f"{len(area['places'])} places" + (f", gateway {area['gateway']['lat']}, {area['gateway']['lon']}" if "gateway" in area else ""))
    if out.parent.resolve() == a.dir.resolve():
        idx = write_index(a.dir, out.name if a.default else None)
        print(f"updated {a.dir / INDEX}: {len(idx['areas'])} areas, default {idx['default']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
