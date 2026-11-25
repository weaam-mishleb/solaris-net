"""tools/mesh_sim/sim.py: the radio, the mesh flood, BLE tags and the frames it writes (SCRUM-29).

    cd project/tools && python3 tests/test_mesh_sim.py      # or python3 -m pytest tests
"""

import io
import json
import math
import pathlib
import random
import sys

TOOLS = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TOOLS))

from mesh_sim.sim import (M_PER_DEG_LAT, REQUIRED_SNR_DB, Radio, Site, airtime_ms, flood,  # noqa: E402
                          free_space_loss_1m_db, link, load_scenario, mean_rx_dbm, noise_floor_dbm, run,
                          scenario_from_dict, to_lat_lon)
from mesh_sim.calibrate import fit_path_loss, read_link_csv  # noqa: E402
from solaris_proto.frame import MAX_FRAME_SIZE, decode, encode  # noqa: E402

GW = {"name": "gateway", "x": 0, "y": 0, "kind": "gateway"}
BLE_EDGE_M = 10 ** (36 / 20)  # -59 dBm at 1 m, exponent 2, heard down to -95 dBm: 63.1 m


def scenario(sites, tags=None, **over):
    """A scenario with no randomness in the links (hard threshold, no shadowing) unless overridden."""
    d = {"origin": {"lat": 32.1054, "lon": 35.1742}, "duration_s": 600, "interval_s": 60, "seed": 3,
         "radio": {"shadowing_db": 0, "margin_softness_db": 0}, "ble": {"shadowing_db": 0},
         "sites": [GW] + sites, "tags": tags or {"count": 0}}
    d.update(over)
    return scenario_from_dict(d)


def simulate(sc):
    sink, truth = io.StringIO(), io.StringIO()
    nodes = run(sc, sink, truth)
    return (nodes, [json.loads(x) for x in sink.getvalue().splitlines()],
            [json.loads(x) for x in truth.getvalue().splitlines()])


def node(name, x, y=0):
    return {"name": name, "x": x, "y": y, "kind": "node"}


def relay(name, x, y=0):
    return {"name": name, "x": x, "y": y, "kind": "relay"}


def lora_edge_m(radio):
    """Distance where the mean SNR meets the spreading factor's floor."""
    budget = radio.tx_dbm + 2 * radio.antenna_gain_dbi - free_space_loss_1m_db(radio.freq_mhz)
    return 10 ** ((budget - noise_floor_dbm(radio) - REQUIRED_SNR_DB[radio.sf]) / (10 * radio.path_loss_exponent))


def frames_of(lines, device_id):
    return sorted((x["frame"] for x in lines if x["frame"]["device_id"] == device_id), key=lambda f: f["seq"])


def wake_groups(frames):
    """Tag IDs each wake-up reported, across all of that wake-up's TAG_REPORT frames."""
    groups = []
    for f in frames:
        if f["type"] == "LOCATION":
            groups.append([])
        elif f["type"] == "TAG_REPORT":
            groups[-1] += [t["tag_id"] for t in f["body"]["tags"]]
    return groups


# ---- radio --------------------------------------------------------------------------------

def test_radio_numbers_hand_checked():
    r = Radio()
    # 433.875 MHz: wavelength 0.691 m, free-space loss at 1 m = 20 log10(4 pi / 0.691) = 25.2 dB
    assert abs(free_space_loss_1m_db(r.freq_mhz) - 25.2) < 0.05
    assert abs(mean_rx_dbm(r, 1) - (10 - 25.2)) < 0.05
    assert abs(mean_rx_dbm(r, 1000) - (10 - 25.2 - 36 * 3)) < 0.05  # exponent 3.6: 36 dB per decade
    assert abs(noise_floor_dbm(r) - (-174 + 47.96 + 6)) < 0.01      # kTB at 62.5 kHz + noise figure
    assert 1500 < lora_edge_m(r) < 1600                              # SF8 needs SNR -10 dB: about 1.55 km


def test_airtime_matches_the_data_volume_tool():
    # Same numbers as tools/kpi/frame_budget.py (SCRUM-30).
    assert round(airtime_ms(41, 0, Radio())) == 468                       # LOCATION-sized frame, 433 MHz
    assert round(airtime_ms(22 + 11 + 72, 1, Radio(bw_khz=125))) == 398   # 12 tags, 918 MHz, one hop


def test_hard_threshold_cuts_at_the_edge():
    r = Radio(shadowing_db=0, margin_softness_db=0)
    edge, rnd = lora_edge_m(r), random.Random(1)
    assert link(r, 0.98 * edge, rnd)[0]
    assert not link(r, 1.02 * edge, rnd)[0]
    ok, rssi, snr = link(r, 100, rnd)
    assert abs(rssi - mean_rx_dbm(r, 100)) < 0.06 and snr == 13.0   # close by, SNR reads at the cap


def test_soft_margin_gives_half_the_frames_at_the_edge():
    r = Radio(shadowing_db=0, margin_softness_db=1.0)
    edge, rnd = lora_edge_m(r), random.Random(2)
    got = sum(link(r, edge, rnd)[0] for _ in range(4000))
    assert 1800 < got < 2200
    assert sum(link(r, 0.7 * edge, rnd)[0] for _ in range(1000)) > 990   # 5.6 dB of margin: 99.6 %


# ---- mesh ---------------------------------------------------------------------------------

def test_relay_extends_reach_and_ttl_limits_it():
    r = Radio(shadowing_db=0, margin_softness_db=0)  # reach about 1.55 km
    gw = Site(**GW)
    far = Site("far", 2800, 0)
    rnd = random.Random(1)
    assert flood(far, [gw, far], r, rnd)[0] is None
    got, hops, _, _ = flood(far, [gw, far, Site("relay-1", 1400, 0, "relay")], r, rnd)
    assert got is gw and hops == 1

    farther = Site("farther", 4000, 0)
    chain = [gw, farther, Site("relay-1", 1300, 0, "relay"), Site("relay-2", 2600, 0, "relay")]
    assert flood(farther, chain, r, rnd)[:2] == (gw, 2)
    r.ttl_hops = 1
    assert flood(farther, chain, r, rnd)[0] is None


def test_sink_lines_carry_the_hop_count():
    sc = scenario([node("far", 2800), relay("relay-1", 1400)])
    _, lines, _ = simulate(sc)
    assert lines and all(x["hops"] == 1 for x in lines)


# ---- frames -------------------------------------------------------------------------------

def test_frames_follow_the_contract_and_the_sink_format():
    sc = scenario([node("node-1", 100)], {"count": 5, "near_m": 20, "moves_per_hour": 0})
    nodes, lines, _ = simulate(sc)
    wakes = sc.duration_s // sc.interval_s
    assert nodes[0].sent == nodes[0].delivered == len(lines)
    for x in lines:
        assert set(x) == {"event", "rssi", "snr", "hops", "rx_ms", "rx_unix", "frame"} and x["event"] == "rx"
        wire = encode(x["frame"])
        assert len(wire) <= MAX_FRAME_SIZE and decode(wire) == x["frame"]
        assert x["rx_unix"] >= x["frame"]["timestamp"]

    frames = frames_of(lines, "5e000000")
    assert [f["seq"] for f in frames] == list(range(len(frames)))  # every transmission advances seq
    assert [f["type"] for f in frames[:4]] == ["DEVICE_STATUS", "LOCATION", "TAG_REPORT", "BATTERY_STATUS"]
    count = {k: sum(f["type"] == k for f in frames) for k in ("DEVICE_STATUS", "LOCATION", "BATTERY_STATUS")}
    assert count == {"DEVICE_STATUS": 1, "LOCATION": wakes, "BATTERY_STATUS": math.ceil(wakes / sc.battery_every)}

    rx_ms = [x["rx_ms"] for x in lines]
    assert rx_ms == sorted(rx_ms)


def test_location_is_the_node_position():
    sc = scenario([node("node-1", 100, 50)])
    _, lines, _ = simulate(sc)
    loc = next(x["frame"]["body"] for x in lines if x["frame"]["type"] == "LOCATION")
    assert (loc["lat_e7"], loc["lon_e7"]) == to_lat_lon(sc, 100, 50)
    # By hand: 50 m north = 50 / 111320 deg; 100 m east = 100 / (111320 cos 32.1054 deg) deg.
    assert abs(loc["lat_e7"] - (321054000 + 4492)) <= 1
    assert abs(loc["lon_e7"] - (351742000 + 10605)) <= 1


def test_tag_report_lists_the_tags_in_ble_range():
    # Two nodes 300 m apart, tags up to 80 m from their node: some in range (63 m), some not,
    # and no node can hear the other node's tags.
    sc = scenario([node("node-a", 100), node("node-b", -200)], {"count": 20, "near_m": 80, "moves_per_hour": 0},
                  duration_s=1800)
    _, lines, truth = simulate(sc)
    for dev, home in (("5e000000", 0), ("5e000001", 1)):
        mine = {f"{0x7a900000 + i:08x}" for i in range(20) if i % 2 == home}
        wakes = [t for t in truth if t["node"] == dev]
        for t in wakes:
            for tag in t["tags_true"]:
                dy = (tag["lat_e7"] - t["lat_e7"]) / 1e7 * M_PER_DEG_LAT
                dx = (tag["lon_e7"] - t["lon_e7"]) / 1e7 * M_PER_DEG_LAT * math.cos(math.radians(32.1054))
                d = math.hypot(dx, dy)
                if tag["tag_id"] in t["heard"]:
                    assert d <= BLE_EDGE_M + 0.05 and tag["tag_id"] in mine
                else:
                    assert d >= BLE_EDGE_M - 0.05
        assert wake_groups(frames_of(lines, dev)) == [t["heard"] for t in wakes]
        heard = sum(len(t["heard"]) for t in wakes) / len(wakes)
        assert 2 < heard < 10  # some of the node's 10 tags, not all of them


def test_reports_split_at_the_frame_limit():
    sc = scenario([node("node-1", 100)], {"count": 30, "near_m": 5, "moves_per_hour": 0}, max_tags_per_frame=12)
    _, lines, _ = simulate(sc)
    sizes = [len(x["frame"]["body"]["tags"]) for x in lines if x["frame"]["type"] == "TAG_REPORT"]
    assert sizes == [12, 12, 6] * (sc.duration_s // sc.interval_s)

    sc = scenario([node("node-1", 100)], {"count": 22, "near_m": 5, "moves_per_hour": 0})
    _, lines, _ = simulate(sc)
    full = [x["frame"] for x in lines if x["frame"]["type"] == "TAG_REPORT"]
    assert all(len(f["body"]["tags"]) == 22 and len(encode(f)) == MAX_FRAME_SIZE for f in full)


def test_a_node_that_hears_no_tag_still_reports():
    _, lines, _ = simulate(scenario([node("node-1", 100)]))
    reports = [x["frame"]["body"]["tags"] for x in lines if x["frame"]["type"] == "TAG_REPORT"]
    assert len(reports) == 10 and all(r == [] for r in reports)


# ---- tags ---------------------------------------------------------------------------------

def test_tags_stay_near_their_node():
    sc = scenario([node("a", 0, 200), node("b", 300, 0), node("c", -300, 0)],
                  {"count": 30, "near_m": 40, "moves_per_hour": 0}, duration_s=3600)
    homes = [s for s in sc.sites if s.kind == "node"]
    simulate(sc)
    for i, tag in enumerate(sc.tags):
        assert tag.home == i % 3
        assert math.hypot(tag.x - homes[tag.home].x, tag.y - homes[tag.home].y) <= 40 + 1e-6


def test_tags_sometimes_move_to_another_node():
    # Spec 004 US2: a tag that walks over shows up in the other node's report.
    sc = scenario([node("a", 0, 200), node("b", 150, 0), node("c", -150, 0)],
                  {"count": 30, "near_m": 20, "moves_per_hour": 4, "speed_mps": 1.0}, duration_s=7200)
    _, lines, _ = simulate(sc)
    assert sum(tag.home != i % 3 for i, tag in enumerate(sc.tags)) >= 10
    reported_by = {}
    for x in lines:
        if x["frame"]["type"] == "TAG_REPORT":
            for t in x["frame"]["body"]["tags"]:
                reported_by.setdefault(t["tag_id"], set()).add(x["frame"]["device_id"])
    assert sum(len(v) > 1 for v in reported_by.values()) >= 10


# ---- calibration and overrides -------------------------------------------------------------

def test_calibrate_recovers_the_path_loss():
    r = Radio(path_loss_exponent=3.2)
    exact = [(d, mean_rx_dbm(r, d)) for d in (100, 300, 600, 1000, 1500)]
    n, sigma = fit_path_loss(exact, Radio())          # the fit uses only tx, gain and frequency
    assert abs(n - 3.2) < 1e-9 and sigma < 1e-9
    noisy = [(d, rssi + (4 if i % 2 else -4)) for i, (d, rssi) in enumerate(exact)]
    n, sigma = fit_path_loss(noisy, Radio())
    assert abs(n - 3.2) < 0.15 and 3 < sigma < 5


def test_calibrate_reads_direct_rows_of_the_link_report_csv():
    import tempfile
    rows = ("point,distance_m,device_id,received,missing,delivery_pct,rssi_avg,rssi_min,snr_avg,snr_min,hops,"
            "latency_median_s\n"
            "P1,200,5e000000,30,0,100.00,-96.50,-101.0,9.10,6.00,0,2\n"
            "P2,800,5e000000,28,2,93.33,-118.20,-124.0,0.40,-5.00,0,2\n"
            "P3,1600,5e000000,12,3,80.00,-121.00,-127.0,-3.00,-9.00,0;1,3\n"   # partly via a relay: left out
            "all,,5e000000,70,5,93.33,-108.00,-127.0,4.00,-9.00,0;1,2\n")     # no distance: left out
    with tempfile.NamedTemporaryFile("w", suffix=".csv", delete=False) as f:
        f.write(rows)
    assert read_link_csv(f.name) == [(200.0, -96.5), (800.0, -118.2)]
    pathlib.Path(f.name).unlink()


def test_overrides_change_one_value():
    sc = load_scenario(str(TOOLS / "mesh_sim" / "scenario.example.json"),
                       ["radio.freq_mhz=918.5", "radio.bw_khz=125", "seed=9", "tags.count=4"])
    assert (sc.radio.freq_mhz, sc.radio.bw_khz, sc.radio.sf, sc.seed, len(sc.tags)) == (918.5, 125, 8, 9, 4)


# ---- runs ---------------------------------------------------------------------------------

def test_same_seed_same_run():
    d = {"origin": {"lat": 32.1, "lon": 35.2}, "duration_s": 900, "interval_s": 60, "seed": 11,
         "sites": [GW, node("n", 900), relay("r", 450)], "tags": {"count": 10}}
    outs = []
    for seed in (11, 11, 12):
        sink = io.StringIO()
        run(scenario_from_dict(dict(d, seed=seed)), sink)
        outs.append(sink.getvalue())
    assert outs[0] == outs[1] and outs[0] != outs[2]


def test_example_scenario_runs():
    sc = load_scenario(str(TOOLS / "mesh_sim" / "scenario.example.json"))
    sc.duration_s = 900
    nodes, lines, _ = simulate(sc)
    assert len(nodes) == 3 and all(n.delivered > 0 for n in nodes)
    assert all(decode(encode(x["frame"])) == x["frame"] for x in lines)


if __name__ == "__main__":
    tests = [obj for name, obj in sorted(globals().items()) if name.startswith("test_")]
    for t in tests:
        t()
    print(f"{len(tests)} tests passed")
