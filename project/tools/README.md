# tools/

Python helpers that run on a PC.

| Path | What |
|---|---|
| `solaris_proto/` | Python mirror of the Solaris Protocol v1 codec (`firmware/lib/solaris_protocol`), for the Gateway bridge, the simulator and test scripts |
| `tests/test_proto_vectors.py` | Checks the Python codec against `firmware/test/vectors/frames.json` |

## Run

Decode one frame (hex):

```bash
cd project/tools && python3 -m solaris_proto 13044433221102010100020000f15365100410000100
```

Run the tests. They use the standard library only, and pytest is optional:

```bash
cd project/tools && python3 tests/test_proto_vectors.py
```
