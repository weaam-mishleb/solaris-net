"""Make a Field Console area file from OpenStreetMap (the queries and conversion of the simulator).

specs/005 US9, research R16, data-model section 11. A standard-library port of the "Load area"
tool of the design simulator (docs/design/mesh-field-console.html): the same Overpass queries,
land-use classes and simplification, and the same output format (the simulator's MESH_AREA), plus
the Gateway / HQ position recorded on the test day. For everyday use run
simulator/tools/fetch_area.py, which uses these functions, can start from HA's device positions
and keeps ha/www/solaris/areas/index.json up to date. This script writes one file:

    python simulator/fetch_osm_area.py --lat 31.27524 --lon 34.52484 --radius-km 3 \\
        --gateway 31.27510,34.52470 --name "Test site" --out ha/www/solaris/areas/test-site.json

    # no internet: take the area embedded in the simulator itself
    python simulator/fetch_osm_area.py --from-html docs/design/mesh-field-console.html \\
        --out ha/www/solaris/areas/western-negev.json

Data: (c) OpenStreetMap contributors, ODbL; the attribution goes into the file and onto the map.
"""

from __future__ import annotations

import argparse
import json
import math
import re
import sys
import urllib.parse
import urllib.request
from pathlib import Path

OVERPASS = ("https://overpass-api.de/api/interpreter", "https://overpass.kumi.systems/api/interpreter")
FIELD_CLASS = {"farmland": "crop", "orchard": "orchard", "vineyard": "vineyard", "meadow": "pasture",
               "grass": "pasture", "greenhouse_horticulture": "greenhouse", "plant_nursery": "greenhouse",
               "farmyard": "yard"}
ROAD_CLASS = {"motorway": "major", "trunk": "major", "primary": "major", "secondary": "major",
              "tertiary": "major", "unclassified": "minor"}
ATTRIBUTION = "Fields, roads, villages © OpenStreetMap contributors (ODbL)"
M_PER_DEG = 111320.0
USER_AGENT = "solaris-net-field-console/1.0 (site file tool)"


class Projection:
    """Metres from the centre: x east, y south (the simulator's toXY / ll)."""

    def __init__(self, lat0: float, lon0: float):
        self.lat0, self.lon0 = lat0, lon0
        self.cosl = math.cos(math.radians(lat0))

    def to_xy(self, lat: float, lon: float) -> tuple[float, float]:
        return (lon - self.lon0) * M_PER_DEG * self.cosl, (self.lat0 - lat) * M_PER_DEG

    def to_latlon(self, x: float, y: float) -> tuple[float, float]:
        return self.lat0 - y / M_PER_DEG, self.lon0 + x / (M_PER_DEG * self.cosl)


def poly_area(p) -> float:
    s = 0.0
    for i in range(len(p)):
        x1, y1 = p[i]
        x2, y2 = p[(i + 1) % len(p)]
        s += x1 * y2 - x2 * y1
    return s / 2


def simplify(pts, tol: float):
    """Douglas-Peucker, as in the simulator (keeps the first and last point)."""
    if len(pts) < 3:
        return list(pts)
    (x1, y1), (x2, y2) = pts[0], pts[-1]
    dx, dy = x2 - x1, y2 - y1
    length = math.hypot(dx, dy) or 1e-9
    best, idx = -1.0, 0
    for i in range(1, len(pts) - 1):
        x, y = pts[i]
        d = abs(dy * x - dx * y + x2 * y1 - y2 * x1) / length
        if d > best:
            best, idx = d, i
    if best <= tol:
        return [pts[0], pts[-1]]
    return simplify(pts[: idx + 1], tol)[:-1] + simplify(pts[idx:], tol)


def ring_of(geom, proj: Projection, tol: float):
    """A closed OSM way -> simplified polygon of integer metres (the simulator's ringOf)."""
    pts = [proj.to_xy(p["lat"], p["lon"]) for p in geom]
    if len(pts) > 2 and pts[0] == pts[-1]:
        pts.pop()
    if len(pts) > 3:
        x0, y0 = pts[0]
        k = max(range(len(pts)), key=lambda i: (pts[i][0] - x0) ** 2 + (pts[i][1] - y0) ** 2)
        pts = simplify(pts[: k + 1], tol)[:-1] + simplify(pts[k:] + [pts[0]], tol)[:-1]
    return [[round(x), round(y)] for x, y in pts]


def queries(lat: float, lon: float, radius_m: int) -> tuple[str, str]:
    a = f"(around:{radius_m},{lat},{lon})"
    lu = "|".join(FIELD_CLASS)
    q1 = (f'[out:json][timeout:170];(way["landuse"~"^({lu})$"]{a};relation["landuse"~"^({lu})$"]{a};'
          f'way["natural"="water"]{a};way["landuse"="reservoir"]{a};'
          f'node["place"~"^(city|town|village|hamlet|isolated_dwelling)$"]{a};);out geom;')
    q2 = f'[out:json][timeout:170];way["highway"~"^({"|".join(ROAD_CLASS)})$"]{a};out geom;'
    return q1, q2


def overpass(q: str, timeout: float = 180) -> dict:
    last: Exception | None = None
    for url in OVERPASS:
        try:
            req = urllib.request.Request(url, data=urllib.parse.urlencode({"data": q}).encode(),
                                         headers={"User-Agent": USER_AGENT})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return json.load(r)
        except Exception as exc:  # try the next mirror
            last = exc
    raise RuntimeError(f"Overpass failed: {last}")


def convert(elements, lat: float, lon: float, radius_m: int, name: str) -> dict:
    proj = Projection(lat, lon)
    out = {"name": name, "center": [lat, lon], "radius_m": radius_m, "fields": [], "roads": [],
           "water": [], "places": [], "attribution": ATTRIBUTION}
    for el in elements:
        t = el.get("tags") or {}
        if el.get("type") == "node":
            n = t.get("name:en") or t.get("name")
            if n:
                x, y = proj.to_xy(el["lat"], el["lon"])
                out["places"].append({"n": n, "k": t.get("place"), "x": round(x), "y": round(y)})
            continue
        if el.get("type") == "way" and el.get("geometry"):
            geoms = [el["geometry"]]
        elif el.get("type") == "relation":
            geoms = [m["geometry"] for m in el.get("members") or [] if m.get("role") == "outer" and m.get("geometry")]
        else:
            geoms = []
        if t.get("landuse") in FIELD_CLASS:
            for g in geoms:
                p = ring_of(g, proj, 6)
                if len(p) >= 3 and abs(poly_area(p)) >= 10000:
                    f = {"c": FIELD_CLASS[t["landuse"]], "p": p}
                    n = t.get("crop") or t.get("name:en") or t.get("name")
                    if n:
                        f["n"] = n
                    out["fields"].append(f)
        elif t.get("natural") == "water" or t.get("landuse") == "reservoir":
            for g in geoms:
                p = ring_of(g, proj, 6)
                if len(p) >= 3 and abs(poly_area(p)) >= 2000:
                    out["water"].append(p)
        elif t.get("highway") in ROAD_CLASS:
            for g in geoms:
                p = simplify([proj.to_xy(q["lat"], q["lon"]) for q in g], 10)
                if len(p) >= 2:
                    out["roads"].append({"c": ROAD_CLASS[t["highway"]], "p": [[round(x), round(y)] for x, y in p]})
    return out


def from_html(path: Path) -> dict:
    """The area embedded in the simulator (`window.MESH_AREA = {...};`)."""
    m = re.search(r"window\.MESH_AREA\s*=\s*(\{.*?\});?\s*$", path.read_text(encoding="utf-8"), re.M)
    if not m:
        raise ValueError(f"no window.MESH_AREA in {path}")
    return json.loads(m.group(1))


def crop(area: dict, lat: float, lon: float, radius_m: int, name: str) -> dict:
    """A smaller site cut out of an existing site file: features with a point inside the new circle,
    re-projected around the new centre (offline; the attribution is kept)."""
    old, new = Projection(*area["center"]), Projection(lat, lon)

    def move(pts):
        return [[round(v) for v in new.to_xy(*old.to_latlon(x, y))] for x, y in pts]

    def inside(pts):
        return any(math.hypot(x, y) <= radius_m for x, y in pts)

    out = {"name": name, "center": [lat, lon], "radius_m": radius_m, "fields": [], "roads": [], "water": [],
           "places": [], "attribution": area.get("attribution", ATTRIBUTION)}
    for f in area.get("fields", []):
        p = move(f["p"])
        if inside(p):
            out["fields"].append({**f, "p": p})
    for r in area.get("roads", []):
        p = move(r["p"])
        if inside(p):
            out["roads"].append({**r, "p": p})
    for w in area.get("water", []):
        p = move(w)
        if inside(p):
            out["water"].append(p)
    for pl in area.get("places", []):
        x, y = move([[pl["x"], pl["y"]]])[0]
        if math.hypot(x, y) <= radius_m:
            out["places"].append({**pl, "x": x, "y": y})
    return out


def parse_latlon(text: str) -> dict:
    lat, lon = (float(v) for v in text.split(","))
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        raise argparse.ArgumentTypeError("gateway must be LAT,LON in decimal degrees")
    return {"lat": lat, "lon": lon}


def check(area: dict) -> list[str]:
    """Problems with a site file (data-model section 11); empty when valid."""
    problems = []
    for key in ("name", "center", "radius_m", "fields", "roads", "water", "places", "attribution"):
        if key not in area:
            problems.append(f"missing {key}")
    c = area.get("center")
    if not (isinstance(c, list) and len(c) == 2 and -90 <= c[0] <= 90 and -180 <= c[1] <= 180):
        problems.append("center must be [lat, lon]")
    if not (isinstance(area.get("radius_m"), int) and 2000 <= area["radius_m"] <= 25000):
        problems.append("radius_m must be an integer 2000-25000")
    classes = {"crop", "orchard", "vineyard", "pasture", "greenhouse", "yard"}
    for i, f in enumerate(area.get("fields") or []):
        if f.get("c") not in classes or len(f.get("p") or []) < 3:
            problems.append(f"fields[{i}] needs c in {sorted(classes)} and a polygon p")
    for i, r in enumerate(area.get("roads") or []):
        if r.get("c") not in ("major", "minor", "track") or len(r.get("p") or []) < 2:
            problems.append(f"roads[{i}] needs c major/minor/track and a polyline p")
    g = area.get("gateway")
    if g is not None and not (isinstance(g, dict) and -90 <= g.get("lat", 999) <= 90 and -180 <= g.get("lon", 999) <= 180):
        problems.append("gateway must be {lat, lon}")
    return problems


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    src = ap.add_mutually_exclusive_group()
    src.add_argument("--from-html", type=Path, help="take the area embedded in the design simulator")
    src.add_argument("--from-area", type=Path, help="cut a smaller site out of this site file (offline; with --lat --lon --radius-km)")
    ap.add_argument("--lat", type=float, help="site centre latitude (decimal degrees)")
    ap.add_argument("--lon", type=float, help="site centre longitude")
    ap.add_argument("--radius-km", type=float, default=3.0, help="2-25 km (default 3)")
    ap.add_argument("--name", help="site name shown on the map")
    ap.add_argument("--gateway", type=parse_latlon, help="Gateway / HQ laptop position LAT,LON")
    ap.add_argument("--out", type=Path, required=True, help="output file, e.g. ha/www/solaris/area.json")
    args = ap.parse_args(argv)

    if args.from_html:
        if args.lat is not None:
            ap.error("--from-html takes the simulator's own centre; drop --lat/--lon")
        area = from_html(args.from_html)
        if args.name:
            area["name"] = args.name
    elif args.lat is None or args.lon is None or not (-90 <= args.lat <= 90 and -180 <= args.lon <= 180):
        ap.error("--lat and --lon are required, in decimal degrees (or use --from-html)")
    elif not 2 <= args.radius_km <= 25:
        ap.error("--radius-km must be between 2 and 25")
    elif args.from_area:
        base = json.loads(args.from_area.read_text(encoding="utf-8"))
        area = crop(base, args.lat, args.lon, round(args.radius_km * 1000), args.name or f"{args.lat:.5f}, {args.lon:.5f}")
    else:
        r = round(args.radius_km * 1000)
        q1, q2 = queries(args.lat, args.lon, r)
        print("Downloading fields from OpenStreetMap (Overpass); this can take a minute...", file=sys.stderr)
        elements = overpass(q1)["elements"] + overpass(q2)["elements"]
        area = convert(elements, args.lat, args.lon, r, args.name or f"{args.lat:.5f}, {args.lon:.5f}")
    if args.gateway:
        area["gateway"] = args.gateway
    problems = check(area)
    if problems:
        print("error: " + "; ".join(problems), file=sys.stderr)
        return 1
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(area, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")
    print(f"wrote {args.out}: {len(area['fields'])} fields, {len(area['roads'])} roads, "
          f"{len(area['water'])} water, {len(area['places'])} places"
          + (f", gateway {area['gateway']['lat']}, {area['gateway']['lon']}" if "gateway" in area else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
