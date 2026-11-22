"""Edge Node energy budget model (Solaris Net, Edge layer).

Prints the daily energy (mWh/day) and battery life of one Edge Node for a few
reporting intervals and sleep-current scenarios, as Markdown tables.

All currents below are ESTIMATES from datasheets, marked in PHASES. They are
replaced by measured values in Phase B (task T051). Change a number here, rerun,
and paste the output into ../docs/energy-budget.md.

Run from project/:  python edge/tools/energy_budget.py
Needs only the Python standard library.
"""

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


# --- One wake-up: (name, seconds, mA at the 3.3 V rail, source) ------------------
SENSOR_FRAME = SOLARIS_HEADER + 1 + BME280_RECORDS * SENSOR_RECORD
TX_S = lora_time_on_air_s(meshcore_phy_bytes(SENSOR_FRAME))

MCU_ACTIVE_MA = 45.0   # ESP32-S3 awake, CPU running, Wi-Fi/BLE off (estimate)
RADIO_TX_MA = 45.0     # SX1262 at 14 dBm (datasheet); upper bound for 10 dBm
RADIO_RX_MA = 6.0      # SX1262 RX, boosted gain (datasheet ~5.3 mA)


def phases(rx_window_s: float):
    return [
        ("Boot + init (Arduino, radio, MeshCore)", 0.30, MCU_ACTIVE_MA, "estimate"),
        ("Read BME280 (forced mode)", 0.05, MCU_ACTIVE_MA, "estimate"),
        ("Transmit SENSOR_DATA", TX_S, MCU_ACTIVE_MA + RADIO_TX_MA, "computed airtime"),
        ("RX window (ACK / commands)", rx_window_s, MCU_ACTIVE_MA + RADIO_RX_MA, "data-model default"),
    ]


RAIL_V = 3.3

# --- Battery: one 18650 cell in the T-Beam Supreme holder --------------------------
BATTERY_MAH = 3000
BATTERY_V = 3.7
USABLE = 0.85          # cut-off voltage, self-discharge, cold
CONVERTER_EFF = 0.90   # AXP2101 DC-DC, battery -> 3.3 V rail
BATTERY_MWH = BATTERY_MAH * BATTERY_V * USABLE * CONVERTER_EFF

# --- What we compare ---------------------------------------------------------------
INTERVALS_MIN = [5, 15, 30]
SLEEP_SCENARIOS_UA = [20, 150, 500]   # board-level deep sleep: target / likely / poor
RX_WINDOWS_S = [1.5, 4.0]
TARGET_MONTHS = 12                     # spec SC-006 / OD-3 working target


def wake_mwh(rx_window_s: float) -> float:
    return sum(s * ma for _, s, ma, _ in phases(rx_window_s)) * RAIL_V / 3600


def awake_seconds(rx_window_s: float) -> float:
    return sum(s for _, s, _, _ in phases(rx_window_s))


def daily_mwh(interval_min: float, sleep_ua: float, rx_window_s: float) -> float:
    wakes = 24 * 60 / interval_min
    awake_s = wakes * awake_seconds(rx_window_s)
    sleep_mwh = sleep_ua / 1000 * RAIL_V * (86_400 - awake_s) / 3600
    return wakes * wake_mwh(rx_window_s) + sleep_mwh


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")  # Windows consoles default to a code page
    phy = meshcore_phy_bytes(SENSOR_FRAME)
    print(f"SENSOR_DATA frame {SENSOR_FRAME} B -> LoRa payload {phy} B -> "
          f"airtime {TX_S * 1000:.0f} ms (SF{SF}, BW {BW_HZ / 1000:g} kHz, CR 4/{CR + 4})")
    print(f"Usable battery energy: {BATTERY_MWH / 1000:.2f} Wh")
    budget = BATTERY_MWH / (TARGET_MONTHS * 30.4)
    print(f"Budget for {TARGET_MONTHS} months: {budget:.1f} mWh/day\n")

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
                mwh = daily_mwh(interval, ua, rx)
                months = BATTERY_MWH / mwh / 30.4
                mark = " ✅" if months >= TARGET_MONTHS else ""
                cells.append(f"{mwh:.1f} mWh/day · {months:.1f} mo{mark}")
            print(f"| {interval} min | " + " | ".join(cells) + " |")
        print()


if __name__ == "__main__":
    main()
