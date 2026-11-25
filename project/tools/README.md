# tools/

Python helpers that run on a PC.

| Path | What |
|---|---|
| `solaris_proto/` | Python mirror of the Solaris Protocol v1 codec (`firmware/lib/solaris_protocol`), for the Gateway bridge, the simulator and test scripts |
| `tests/test_proto_vectors.py` | Checks the Python codec against `firmware/test/vectors/frames.json` |
| `kpi/link_report.py` | Delivery, RSSI/SNR, hops and latency per node, and the range KPI, from the Gateway board's USB log (spec 004) |
| `tests/test_link_report.py` | Tests for `link_report.py` (stdlib only) |
| `kpi/frame_budget.py` | Bytes, airtime and duty cycle per node per day, and the Gateway → HQ cost as JSON, binary and compressed batches (SCRUM-30, [analysis](../docs/analysis/2026-11-25-data-volume.md)) |
| `tests/test_frame_budget.py` | Tests for `frame_budget.py`: layout, codec, airtime, the Edge schedule |

## Run

Decode one frame (hex):

```bash
cd project/tools && python3 -m solaris_proto 13044433221102010100020000f15365100410000100
```

Run the tests. They use the standard library only, and pytest is optional:

```bash
cd project/tools && python3 tests/test_proto_vectors.py
```

## Range and delivery from a field test

The Gateway board prints every frame it accepts, of every type, so its USB log is where delivery is
counted. (MQTT `seq_num` gaps are not lost messages: a node's seq also advances on frames that have no
MQTT topic, on retries and on ACKs.)

1. Record the log while the Gateway runs:

```bash
python gateway/publish.py --serial /dev/cu.usbmodem1101 --log usb-2026-11-29.jsonl
```

2. For each measuring point, write its distance and the local start and end times in a CSV like
   `kpi/points.example.csv`. Stay at least 10 minutes per point. The board's clock must be set
   (publish.py does it, or type `time <unix>` on the board), because frames are placed by `rx_unix`.

3. Report:

```bash
python tools/kpi/link_report.py usb-2026-11-29.jsonl --points points.csv --csv range.csv
```

The table has, per point and node: frames received and missing (seq gaps inside the point; frames lost
while walking between points count for neither), delivery, RSSI and SNR (average and minimum), hops and
the median latency. The last line is the range KPI: the farthest point with at least 90 % delivery
(`--min-delivery` to change it).

