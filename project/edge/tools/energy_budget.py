"""Edge Node energy budget model (Solaris Net, Edge layer).

Two jobs:

1. With no arguments: prints the daily energy (mWh/day) and battery life of one
   Edge Node as Markdown tables, for ../docs/energy-budget.md:
   - Phase A: a few reporting intervals and sleep-current scenarios;
   - Phase F: the field-test node (spec 004: GPS + BLE scan) and deployment
     scenarios with tags.

2. With --log: the Phase F KPI from a real node. Reads the Edge firmware's USB
   log (one JSON "wake" line per wake-up), takes each wake-up's measured times
   (awake_ms, radio_ms, ble.scan_ms, gps.on) and the interval, and computes
   mWh/day and battery life with the currents below, or with measured currents
   given on the command line (docs/measurement-plan.md).

All currents are ESTIMATES from datasheets until measured (task T051); each
one is marked. Change a number here, rerun, and paste the output into
../docs/energy-budget.md.

Run from project/:
    python edge/tools/energy_budget.py
    python edge/tools/energy_budget.py --log edge-usb.log --interval-s 60 --sleep-ua 150
Needs only the Python standard library.
"""

import argparse
import json
import math
import sys

# --- Radio: the settings in firmware/platformio.ini (contract OQ-9) ---------
SF = 8                 # spreading factor
BW_HZ = 62_500         # bandwidth
CR = 1                 # coding rate 4/5 -> 1 (4/(4+CR))
PREAMBLE_SYMBOLS = 16  # MeshCore CustomSX1262 begin(..., 16, ...)
CRC_ON = True          # MeshCore setCRC(1)
EXPLICIT_HEADER = True

# --- Frame sizes ---------------------------------------------------------------
SOLARIS_HEADER = 22    # contracts/binary-protocol.md
SENSOR_RECORD = 6
BME280_RECORDS = 3     # temperature, humidity, pressure
LOCATION_BODY = 13     # OQ-3
TAG_REPORT_FIXED = 11  # OQ-12: lat, lon, fix_age_s, count
TAG_RECORD = 6
MAX_TAGS_PER_FRAME = 22


def meshcore_phy_bytes(solaris_frame: int, path_bytes: int = 0) -> int:
    """LoRa payload bytes for one Solaris frame sent as MeshCore GRP_DATA.

    header(1) + path_len(1) + path + channel_hash(1) + MAC(2)
    + AES block padding of [data_type(2) + data_len(1) + frame].
    Source: MeshCore src/Packet.h at the pinned commit, and contract OQ-1.
    """
    encrypted = 3 + solaris_frame
    padded = math.ceil(encrypted / 16) * 16
    return 1 + 1 + path_bytes + 1 + 2 + padded


def lora_time_on_air_s(payload_bytes: int) -> float:
    """Semtech SX126x time-on-air formula (datasheet section 6.1.4)."""
    t_sym = (2 ** SF) / BW_HZ
    low_dr_opt = 1 if t_sym > 0.016 else 0
    ih = 0 if EXPLICIT_HEADER else 1
    crc = 1 if CRC_ON else 0
    num = 8 * payload_bytes - 4 * SF + 28 + 16 * crc - 20 * ih
    n_payload = 8 + max(math.ceil(num / (4 * (SF - 2 * low_dr_opt))) * (CR + 4), 0)
    return (PREAMBLE_SYMBOLS + 4.25 + n_payload) * t_sym


def frame_airtime_s(solaris_frame: int) -> float:
    return lora_time_on_air_s(meshcore_phy_bytes(solaris_frame))


SENSOR_FRAME = SOLARIS_HEADER + 1 + BME280_RECORDS * SENSOR_RECORD
LOCATION_FRAME = SOLARIS_HEADER + LOCATION_BODY
TX_S = frame_airtime_s(SENSOR_FRAME)
LOCATION_TX_S = frame_airtime_s(LOCATION_FRAME)


def tag_frames_airtime_s(tags: int) -> float:
    """Airtime of the TAG_REPORTs for `tags` tags (22 per frame, FR-006)."""
    total = 0.0
    while tags > 0:
        n = min(tags, MAX_TAGS_PER_FRAME)
        total += frame_airtime_s(SOLARIS_HEADER + TAG_REPORT_FIXED + TAG_RECORD * n)
        tags -= n
    return total


# --- Currents (mA at the 3.3 V rail) -----------------------------------------------
MCU_ACTIVE_MA = 45.0   # ESP32-S3 awake, CPU running, Wi-Fi/BLE off (estimate)
RADIO_TX_MA = 45.0     # SX1262 at 14 dBm (datasheet); upper bound for 10 dBm
RADIO_RX_MA = 6.0      # SX1262 RX, boosted gain (datasheet ~5.3 mA)
BLE_SCAN_MA = 95.0     # ESP32-S3 with the BLE receiver on, CPU running (estimate, datasheet RX ~80-100 mA)
GPS_TRACKING_MA = 25.0  # L76K / MAX-M10S tracking (estimate, datasheets 20-30 mA)
GPS_WARM_FIX_S = 30.0   # time to a fix when switched on with recent orbit data (estimate)


def phases(rx_window_s: float, ble_scan_s: float = 0.0, tags: int = 0, location: bool = False):
    """One wake-up: (name, seconds, mA at the 3.3 V rail, source)."""
    p = [
        ("Boot + init (Arduino, radio, MeshCore)", 0.30, MCU_ACTIVE_MA, "estimate"),
        ("Read BME280 (forced mode)", 0.05, MCU_ACTIVE_MA, "estimate"),
    ]
    if ble_scan_s > 0:
        p.append(("BLE scan (GPS read at the same time)", ble_scan_s, BLE_SCAN_MA, "estimate"))
    p.append(("Transmit SENSOR_DATA", TX_S, MCU_ACTIVE_MA + RADIO_TX_MA, "computed airtime"))
    if location:
        p.append(("Transmit LOCATION", LOCATION_TX_S, MCU_ACTIVE_MA + RADIO_TX_MA, "computed airtime"))
    if tags > 0:
        p.append((f"Transmit TAG_REPORT ({tags} tags)", tag_frames_airtime_s(tags),
                  MCU_ACTIVE_MA + RADIO_TX_MA, "computed airtime"))
    p.append(("RX window (ACK / commands)", rx_window_s, MCU_ACTIVE_MA + RADIO_RX_MA, "data-model default"))
    return p


RAIL_V = 3.3

# --- Battery: one 18650 cell in the T-Beam Supreme holder --------------------------
BATTERY_MAH = 3000
BATTERY_V = 3.7
USABLE = 0.85          # cut-off voltage, self-discharge, cold
CONVERTER_EFF = 0.90   # AXP2101 DC-DC, battery -> 3.3 V rail
BATTERY_MWH = BATTERY_MAH * BATTERY_V * USABLE * CONVERTER_EFF

# --- Phase A comparison ------------------------------------------------------------
INTERVALS_MIN = [5, 15, 30]
SLEEP_SCENARIOS_UA = [20, 150, 500]   # board-level deep sleep: target / likely / poor
RX_WINDOWS_S = [1.5, 4.0]
TARGET_MONTHS = 12                     # spec SC-006 / OD-3 working target
SLEEP_UA = 150                         # Phase B acceptance value, used in Phase F tables


def mwh(charge_mas: float) -> float:
    return charge_mas * RAIL_V / 3600


def wake_mwh(rx_window_s: float, **kw) -> float:
    return mwh(sum(s * ma for _, s, ma, _ in phases(rx_window_s, **kw)))


def awake_seconds(rx_window_s: float, **kw) -> float:
    return sum(s for _, s, _, _ in phases(rx_window_s, **kw))


def daily_mwh(interval_min: float, sleep_ua: float, rx_window_s: float, gps_ma_avg: float = 0.0, **kw) -> float:
    """mWh/day: wake-ups + deep sleep for the rest of the day + an average GPS current."""
    wakes = 24 * 60 / interval_min
    awake_s = wakes * awake_seconds(rx_window_s, **kw)
    sleep_mwh = sleep_ua / 1000 * RAIL_V * (86_400 - awake_s) / 3600
    gps_mwh = gps_ma_avg * RAIL_V * 24
    return wakes * wake_mwh(rx_window_s, **kw) + sleep_mwh + gps_mwh


def gps_average_ma(mode: str) -> float:
    """Average GPS current over a day. "on": always on. "1h"/"24h": on until a
    warm fix (GPS_WARM_FIX_S) once per refresh period, off otherwise."""
    if mode == "off":
        return 0.0
    if mode == "on":
        return GPS_TRACKING_MA
    period_s = {"1h": 3600, "24h": 86_400}[mode]
    return GPS_TRACKING_MA * GPS_WARM_FIX_S / period_s


def life(mwh_day: float) -> str:
    days = BATTERY_MWH / mwh_day
    if days < 60:
        return f"{days:.1f} days"
    return f"{days / 30.4:.1f} months"


# --- Phase F scenarios: (name, interval min, BLE scan s, tags heard, GPS mode) -----
PHASE_F = [
    ("Phase B node (no GPS, no BLE)", 15, 0.0, 0, "off"),
    ("**Field test** (spec 004): every 60 s, scan 3 s, GPS always on", 1, 3.0, 17, "on"),
    ("Field test, GPS refreshed hourly (nodes that do not move)", 1, 3.0, 17, "1h"),
    ("Deployment with tags: every 15 min, scan 3 s, GPS daily", 15, 3.0, 17, "24h"),
    ("Deployment with tags: every 5 min, scan 3 s, GPS daily", 5, 3.0, 17, "24h"),
    ("Deployment with tags: every 15 min, scan 1 s, GPS daily", 15, 1.0, 17, "24h"),
]


def print_phase_a() -> None:
    for rx in RX_WINDOWS_S:
        print(f"### One wake-up, RX window {rx:g} s\n")
        print("| Phase | Time (s) | Current (mA) | Charge (mAs) | Source |")
        print("|---|---:|---:|---:|---|")
        for name, s, ma, src in phases(rx):
            print(f"| {name} | {s:.2f} | {ma:.0f} | {s * ma:.1f} | {src} |")
        print(f"| **Total** | **{awake_seconds(rx):.2f}** | | "
              f"**{sum(s * ma for _, s, ma, _ in phases(rx)):.1f}** | "
              f"= {wake_mwh(rx):.3f} mWh |\n")

    for rx in RX_WINDOWS_S:
        print(f"### mWh/day and battery life, RX window {rx:g} s\n")
        header = " | ".join(f"sleep {ua} µA" for ua in SLEEP_SCENARIOS_UA)
        print(f"| Interval | {header} |")
        print("|---|" + "---:|" * len(SLEEP_SCENARIOS_UA))
        for interval in INTERVALS_MIN:
            cells = []
            for ua in SLEEP_SCENARIOS_UA:
                m = daily_mwh(interval, ua, rx)
                months = BATTERY_MWH / m / 30.4
                mark = " ✅" if months >= TARGET_MONTHS else ""
                cells.append(f"{m:.1f} mWh/day · {months:.1f} mo{mark}")
            print(f"| {interval} min | " + " | ".join(cells) + " |")
        print()


def print_phase_f() -> None:
    rx = 1.5
    print("### Phase F: one field-test wake-up (scan 3 s, 17 tags, LOCATION), RX window 1.5 s\n")
    kw = dict(ble_scan_s=3.0, tags=17, location=True)
    print("| Phase | Time (s) | Current (mA) | Charge (mAs) | Source |")
    print("|---|---:|---:|---:|---|")
    for name, s, ma, src in phases(rx, **kw):
        print(f"| {name} | {s:.2f} | {ma:.0f} | {s * ma:.1f} | {src} |")
    total = sum(s * ma for _, s, ma, _ in phases(rx, **kw))
    print(f"| **Total** | **{awake_seconds(rx, **kw):.2f}** | | **{total:.1f}** | = {wake_mwh(rx, **kw):.3f} mWh |\n")

    print(f"### Phase F: mWh/day and battery life (sleep {SLEEP_UA} µA, RX window 1.5 s)\n")
    print("| Scenario | Wake-ups | GPS (avg mA) | mWh/day | Battery life | Budget (23 mWh/day) |")
    print("|---|---:|---:|---:|---:|---|")
    budget = BATTERY_MWH / (TARGET_MONTHS * 30.4)
    for name, interval, scan, tags, gps in PHASE_F:
        kw = dict(ble_scan_s=scan, tags=tags if scan > 0 else 0, location=gps != "off")
        g = gps_average_ma(gps)
        m = daily_mwh(interval, SLEEP_UA, rx, gps_ma_avg=g, **kw)
        ok = "✅" if m <= budget else f"× {m / budget:.1f}"
        print(f"| {name} | {int(24 * 60 / interval)}/day | {g:.2f} | {m:.1f} | {life(m)} | {ok} |")
    print()


# --- --log: the KPI from a real node's log ----------------------------------------

def wake_lines(lines):
    """Yields the firmware's "wake" objects from a USB log. Accepts raw monitor
    output, and capture files that wrap each line as {"line": "..."}."""
    for raw in lines:
        start = raw.find("{")
        if start < 0:
            continue
        try:
            obj = json.loads(raw[start:])
        except ValueError:
            continue
        if isinstance(obj, dict) and isinstance(obj.get("line"), str):
            inner = obj["line"]
            i = inner.find("{")
            if i < 0:
                continue
            try:
                obj = json.loads(inner[i:])
            except ValueError:
                continue
        if isinstance(obj, dict) and obj.get("event") == "wake":
            yield obj


def wake_charge_mas(w: dict, active_ma: float, scan_ma: float, radio_ma: float, tx_extra_ma: float) -> float:
    """Charge of one logged wake-up: scan at scan_ma, radio part at radio_ma plus
    the TX share of each frame sent, the rest at active_ma."""
    awake = w.get("awake_ms", 0) / 1000
    radio = w.get("radio_ms", 0) / 1000
    scan = (w.get("ble") or {}).get("scan_ms", 0) / 1000
    rest = max(awake - radio - scan, 0.0)
    frames = (w.get("sent") or {}).get("ok", 0)
    tx = min(frames * TX_S, radio)
    return rest * active_ma + scan * scan_ma + radio * radio_ma + tx * tx_extra_ma


def log_report(path: str, interval_s: float, sleep_ua: float, active_ma: float, scan_ma: float,
               gps_ma: float) -> dict:
    with open(path, encoding="utf-8", errors="replace") as f:
        wakes = list(wake_lines(f))
    if not wakes:
        raise SystemExit(f"{path}: no \"wake\" lines found")
    radio_ma = MCU_ACTIVE_MA + RADIO_RX_MA
    tx_extra = RADIO_TX_MA - RADIO_RX_MA
    charges = [wake_charge_mas(w, active_ma, scan_ma, radio_ma, tx_extra) for w in wakes]
    awake_s = [w.get("awake_ms", 0) / 1000 for w in wakes]
    gps_on = sum(1 for w in wakes if (w.get("gps") or {}).get("on")) / len(wakes)

    per_day = 86_400 / interval_s
    mean_charge = sum(charges) / len(charges)
    mean_awake = sum(awake_s) / len(awake_s)
    wake_mwh_day = per_day * mwh(mean_charge)
    sleep_mwh_day = sleep_ua / 1000 * RAIL_V * max(86_400 - per_day * mean_awake, 0) / 3600
    gps_mwh_day = gps_on * gps_ma * RAIL_V * 24
    total = wake_mwh_day + sleep_mwh_day + gps_mwh_day
    return {
        "wakes": len(wakes),
        "mean_awake_s": mean_awake,
        "max_awake_s": max(awake_s),
        "mean_wake_mwh": mwh(mean_charge),
        "gps_on_share": gps_on,
        "wake_mwh_day": wake_mwh_day,
        "sleep_mwh_day": sleep_mwh_day,
        "gps_mwh_day": gps_mwh_day,
        "mwh_day": total,
        "battery_days": BATTERY_MWH / total,
    }


def print_log_report(r: dict, args) -> None:
    print(f"Wake-ups in the log: {r['wakes']}; awake {r['mean_awake_s']:.2f} s on average "
          f"(max {r['max_awake_s']:.2f} s), {r['mean_wake_mwh']:.3f} mWh each")
    print(f"Interval {args.interval_s:g} s, sleep {args.sleep_ua:g} µA, active {args.active_ma:g} mA, "
          f"scan {args.scan_ma:g} mA, GPS {args.gps_ma:g} mA (on in {r['gps_on_share'] * 100:.0f} % of wake-ups)\n")
    print("| Part | mWh/day |")
    print("|---|---:|")
    print(f"| Wake-ups | {r['wake_mwh_day']:.1f} |")
    print(f"| Deep sleep | {r['sleep_mwh_day']:.1f} |")
    print(f"| GPS | {r['gps_mwh_day']:.1f} |")
    print(f"| **Total** | **{r['mwh_day']:.1f}** |")
    print(f"\nBattery life ({BATTERY_MWH / 1000:.2f} Wh usable): {life(r['mwh_day'])}")


def main(argv=None) -> None:
    sys.stdout.reconfigure(encoding="utf-8")  # Windows consoles default to a code page
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--log", help="Edge USB log with \"wake\" lines: compute the KPI from it")
    ap.add_argument("--interval-s", type=float, default=900, help="seconds between wake-ups (report_interval_s)")
    ap.add_argument("--sleep-ua", type=float, default=SLEEP_UA, help="measured deep-sleep current, µA")
    ap.add_argument("--active-ma", type=float, default=MCU_ACTIVE_MA, help="measured awake current, mA")
    ap.add_argument("--scan-ma", type=float, default=BLE_SCAN_MA, help="measured current during the BLE scan, mA")
    ap.add_argument("--gps-ma", type=float, default=GPS_TRACKING_MA, help="measured GPS current, mA")
    args = ap.parse_args(argv)

    if args.log:
        print_log_report(log_report(args.log, args.interval_s, args.sleep_ua, args.active_ma, args.scan_ma,
                                    args.gps_ma), args)
        return

    phy = meshcore_phy_bytes(SENSOR_FRAME)
    print(f"SENSOR_DATA frame {SENSOR_FRAME} B -> LoRa payload {phy} B -> "
          f"airtime {TX_S * 1000:.0f} ms (SF{SF}, BW {BW_HZ / 1000:g} kHz, CR 4/{CR + 4})")
    print(f"LOCATION {LOCATION_TX_S * 1000:.0f} ms, TAG_REPORT with 17 tags "
          f"{tag_frames_airtime_s(17) * 1000:.0f} ms, with 22 tags {tag_frames_airtime_s(22) * 1000:.0f} ms")
    print(f"Usable battery energy: {BATTERY_MWH / 1000:.2f} Wh")
    budget = BATTERY_MWH / (TARGET_MONTHS * 30.4)
    print(f"Budget for {TARGET_MONTHS} months: {budget:.1f} mWh/day\n")
    print_phase_a()
    print_phase_f()


if __name__ == "__main__":
    main()
