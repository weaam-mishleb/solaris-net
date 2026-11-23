# Contracts for feature 003

| File | Interface | Between | Approval |
|---|---|---|---|
| [mqtt-v0.2-amendment.md](mqtt-v0.2-amendment.md) | MQTT payload contract v0.2, an additive delta over `../../../contracts/mqtt-v0.1.md` | Gateway → Data & HA (and every publisher) | **Team sign-off** (Yair, Oshri, Weaam, Ron) before US3 work. When signed, it is copied to `contracts/mqtt-v0.2.md` with its schema and fixtures (research R3) |
| [repository.md](repository.md) | `TelemetryRepository` storage interface | inside the Data & HA layer (worker/report ↔ storage) | Ron |
| [cli.md](cli.md) | `python -m ingestor.report` and `publish_fixture.py --loop` | Operator / KPI owner / developers ↔ tools | Ron |

The jointly owned MQTT contract lives in `project/contracts/`. This folder holds the
**proposal** only, so the feature can be reviewed in one place.
