"""calibrate.py - fit the simulator's path loss to field-test results (SCRUM-29, after SCRUM-26).

    python tools/kpi/link_report.py usb.jsonl --points points.csv --csv link.csv
    python tools/mesh_sim/calibrate.py link.csv
    python tools/mesh_sim/sim.py scenario.json --set radio.path_loss_exponent=3.4 --set radio.shadowing_db=6

Reads link_report's CSV and uses the rows with a distance that were heard directly (hops 0).
The model is the simulator's: RSSI = tx + 2 x antenna gain - free-space loss at 1 m - 10 n log10(d).
Tx power and the 1 m loss are fixed by the radio settings, so only the exponent n is fitted
(least squares on the points' average RSSI). The spread of the points around the fitted line
is the shadowing to use: it is location-to-location variation, which the simulator draws per
transmission instead, so the simulated delivery near the edge is a little smoother than in the field.
"""

from __future__ import annotations

import argparse
import csv
import math
import pathlib
import statistics
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from mesh_sim.sim import Radio, free_space_loss_1m_db  # noqa: E402


def fit_path_loss(points: list[tuple[float, float]], radio: Radio) -> tuple[float, float]:
    """points: (distance m, average RSSI dBm). Returns (path_loss_exponent, shadowing_db)."""
    pts = [(d, r) for d, r in points if d > 1]
    if len(pts) < 2:
        raise ValueError("need at least 2 points farther than 1 m")
    at_1m = radio.tx_dbm + 2 * radio.antenna_gain_dbi - free_space_loss_1m_db(radio.freq_mhz)
    xs = [10 * math.log10(d) for d, _ in pts]
    losses = [at_1m - r for _, r in pts]
    n = sum(x * y for x, y in zip(xs, losses)) / sum(x * x for x in xs)
    residuals = [y - n * x for x, y in zip(xs, losses)]
    return n, statistics.pstdev(residuals) if len(residuals) > 2 else 0.0


def read_link_csv(path: str) -> list[tuple[float, float]]:
    points = []
    with open(path, newline="", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            if row.get("distance_m") and row.get("rssi_avg") and row.get("hops", "") == "0":
                points.append((float(row["distance_m"]), float(row["rssi_avg"])))
    return points


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description="Fit path_loss_exponent and shadowing_db to link_report's CSV.")
    ap.add_argument("csv", help="link_report.py --csv output, from a run with --points")
    ap.add_argument("--freq-mhz", type=float, default=Radio.freq_mhz)
    ap.add_argument("--tx-dbm", type=float, default=Radio.tx_dbm)
    ap.add_argument("--antenna-gain-dbi", type=float, default=Radio.antenna_gain_dbi)
    args = ap.parse_args(argv)
    radio = Radio(freq_mhz=args.freq_mhz, tx_dbm=args.tx_dbm, antenna_gain_dbi=args.antenna_gain_dbi)
    points = read_link_csv(args.csv)
    try:
        n, sigma = fit_path_loss(points, radio)
    except ValueError as exc:
        print(f"calibrate: {exc} (rows with distance_m, rssi_avg and hops 0)", file=sys.stderr)
        return 1
    ds = sorted(d for d, _ in points)
    print(f"{len(points)} points, {ds[0]:.0f}-{ds[-1]:.0f} m, {radio.freq_mhz} MHz at {radio.tx_dbm} dBm")
    print(f"  path_loss_exponent = {n:.2f}")
    print(f"  shadowing_db       = {sigma:.1f}")
    print(f"  --set radio.path_loss_exponent={n:.2f} --set radio.shadowing_db={sigma:.1f}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
