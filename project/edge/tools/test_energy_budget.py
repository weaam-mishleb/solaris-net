"""Tests for energy_budget.py (stdlib only; pytest optional).

Run from project/:  python edge/tools/test_energy_budget.py
"""

import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import energy_budget as eb  # noqa: E402


def wake(awake_ms, radio_ms, scan_ms=0, gps_on=False, ok=1):
    return {"event": "wake", "awake_ms": awake_ms, "radio_ms": radio_ms, "sent": {"ok": ok},
            "ble": {"scan_ms": scan_ms}, "gps": {"on": gps_on}}


class Model(unittest.TestCase):
    def test_airtime_of_a_sensor_frame(self):
        self.assertEqual(eb.meshcore_phy_bytes(eb.SENSOR_FRAME), 53)
        self.assertAlmostEqual(eb.TX_S, 0.402, places=3)

    def test_tag_frames_split_at_22(self):
        one = eb.tag_frames_airtime_s(22)
        self.assertAlmostEqual(eb.tag_frames_airtime_s(23), one + eb.tag_frames_airtime_s(1), places=6)
        self.assertEqual(eb.tag_frames_airtime_s(0), 0.0)

    def test_phase_a_budget_numbers_unchanged(self):
        self.assertAlmostEqual(eb.wake_mwh(1.5), 0.118, places=3)
        self.assertAlmostEqual(eb.daily_mwh(15, 150, 1.5), 23.2, places=1)
        self.assertAlmostEqual(eb.BATTERY_MWH, 8491.5, places=1)

    def test_gps_modes(self):
        self.assertEqual(eb.gps_average_ma("off"), 0.0)
        self.assertEqual(eb.gps_average_ma("on"), eb.GPS_TRACKING_MA)
        self.assertAlmostEqual(eb.gps_average_ma("1h"), eb.GPS_TRACKING_MA * 30 / 3600)

    def test_gps_always_on_dominates(self):
        on = eb.daily_mwh(1, 150, 1.5, gps_ma_avg=eb.gps_average_ma("on"), ble_scan_s=3.0, tags=17, location=True)
        self.assertGreater(on, 25 * 3.3 * 24)  # at least the GPS alone


class Log(unittest.TestCase):
    def write(self, lines):
        f = tempfile.NamedTemporaryFile("w", suffix=".log", delete=False, encoding="utf-8")
        f.write("\n".join(lines) + "\n")
        f.close()
        self.addCleanup(os.unlink, f.name)
        return f.name

    def test_reads_raw_monitor_and_wrapped_lines(self):
        w = json.dumps(wake(2250, 1900))
        path = self.write([
            "--- Terminal on /dev/ttyACM0 | 115200 8-N-1",
            '{"event":"boot","role":"edge"}',
            w,
            "garbage {not json",
            json.dumps({"t": 12.5, "line": w}),
        ])
        r = eb.log_report(path, 900, 150, eb.MCU_ACTIVE_MA, eb.BLE_SCAN_MA, eb.GPS_TRACKING_MA)
        self.assertEqual(r["wakes"], 2)
        self.assertAlmostEqual(r["mean_awake_s"], 2.25)

    def test_kpi_matches_the_model_for_a_phase_b_wake(self):
        # 0.35 s before the radio, 1.9 s radio part with one frame: the model's wake-up.
        path = self.write([json.dumps(wake(2252, 1902))] * 3)
        r = eb.log_report(path, 900, 150, eb.MCU_ACTIVE_MA, eb.BLE_SCAN_MA, eb.GPS_TRACKING_MA)
        self.assertAlmostEqual(r["mwh_day"], eb.daily_mwh(15, 150, 1.5), delta=0.5)
        self.assertEqual(r["gps_mwh_day"], 0)

    def test_scan_and_gps_are_counted(self):
        path = self.write([json.dumps(wake(6500, 3000, scan_ms=3000, gps_on=True, ok=3))])
        r = eb.log_report(path, 60, 150, eb.MCU_ACTIVE_MA, eb.BLE_SCAN_MA, eb.GPS_TRACKING_MA)
        self.assertAlmostEqual(r["gps_mwh_day"], eb.GPS_TRACKING_MA * 3.3 * 24)
        self.assertGreater(r["wake_mwh_day"], 1440 * eb.mwh(3.0 * eb.BLE_SCAN_MA))

    def test_no_wake_lines_is_an_error(self):
        path = self.write(['{"event":"boot"}'])
        with self.assertRaises(SystemExit):
            eb.log_report(path, 900, 150, 45, 95, 25)


if __name__ == "__main__":
    unittest.main()
