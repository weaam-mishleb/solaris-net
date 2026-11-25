"""Tag KPIs of the field test (spec 004, owner Yair; data from Data & HA): detection rate and placement.

    docker compose -f docker/docker-compose.yml exec -T data-ingestor \\
        python -m ingestor.report tags --since <start> --until <end> --latest --format csv > latest.csv
    python simulator/tag_kpis.py --truth truth.csv --latest latest.csv [--csv per_tag.csv]

truth.csv, written on the day (one row per placed tag; `placed_next_to` empty for tags placed
between nodes or carried):

    tag_id,placed_next_to,lat,lon,note
    0000a1b2,sm-1,31.27531,34.52477,next to sm-1
    0000a1b3,,31.27560,34.52510,between sm-1 and sm-2

Definitions (spec 004 "KPIs for the field test"):
  - Tag detection rate = tags placed that appear in latest.csv / tags placed
  - Tag placement      = tags placed next to a node whose newest sighting is heard by that node /
                         tags placed next to a node
Also printed: the distance between each tag's true position and where it is shown (the hearing
node's position), for the record. Standard library only.
"""

from __future__ import annotations

import argparse
import csv
import math
import sys
from pathlib import Path


def haversine_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371000.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def read_csv(path: Path) -> list[dict]:
    with path.open(newline="", encoding="utf-8") as f:
        return [{k.strip(): (v or "").strip() for k, v in row.items()} for row in csv.DictReader(f)]


def compute(truth: list[dict], latest: list[dict]) -> dict:
    seen = {r["tag_id"].lower(): r for r in latest}
    rows, detected, near_total, near_ok = [], 0, 0, 0
    for t in truth:
        tid = t["tag_id"].lower()
        s = seen.get(tid)
        next_to = t.get("placed_next_to", "")
        row = {"tag_id": tid, "placed_next_to": next_to, "detected": bool(s), "heard_by": s["heard_by"] if s else "",
               "placement_ok": "", "distance_m": ""}
        if s:
            detected += 1
            if t.get("lat") and t.get("lon") and s.get("lat") and s.get("lon"):
                row["distance_m"] = round(haversine_m(float(t["lat"]), float(t["lon"]), float(s["lat"]), float(s["lon"])), 1)
        if next_to:
            near_total += 1
            ok = bool(s) and s["heard_by"] == next_to
            near_ok += ok
            row["placement_ok"] = ok
        rows.append(row)
    placed = len(truth)
    extra = sorted(set(seen) - {t["tag_id"].lower() for t in truth})
    return {"placed": placed, "detected": detected, "detection_rate": detected / placed if placed else None,
            "near_total": near_total, "near_ok": near_ok, "placement": near_ok / near_total if near_total else None,
            "rows": rows, "not_placed_but_seen": extra}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--truth", type=Path, required=True, help="true positions written on the day")
    ap.add_argument("--latest", type=Path, required=True, help="`report tags --latest --format csv` output")
    ap.add_argument("--csv", type=Path, help="also write the per-tag table here")
    a = ap.parse_args(argv)
    res = compute(read_csv(a.truth), read_csv(a.latest))
    pct = lambda v: "–" if v is None else f"{v * 100:.1f} %"
    print(f"Tag detection rate: {res['detected']} / {res['placed']} = {pct(res['detection_rate'])}")
    print(f"Tag placement:      {res['near_ok']} / {res['near_total']} = {pct(res['placement'])}")
    if res["not_placed_but_seen"]:
        print(f"Seen but not in the truth table (other beacons?): {', '.join(res['not_placed_but_seen'])}")
    print("\ntag_id    placed_next_to  detected  heard_by    placement_ok  distance_m")
    for r in res["rows"]:
        print(f"{r['tag_id']:<9} {r['placed_next_to'] or '-':<15} {str(r['detected']):<9} {r['heard_by'] or '-':<11} {str(r['placement_ok']) if r['placement_ok'] != '' else '-':<13} {r['distance_m']}")
    if a.csv:
        with a.csv.open("w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=list(res["rows"][0]) if res["rows"] else ["tag_id"])
            w.writeheader(); w.writerows(res["rows"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
