# Contracts for feature 005

| File | Interface | Between | Approval |
|---|---|---|---|
| [kpi-topic.md](kpi-topic.md) | `solaris/data/network/stats` payload and the `datapublisher` broker user | data service → HA (and any subscriber) | MQTT contract reviewers (constitution I), via `project/contracts/` |
| `project/contracts/mqtt-v0.1.md` §3.5 (tags PR) | `solaris/tags/<tag_id>/location`, User Story 0 | Gateway → Data & HA | all MQTT contract reviewers, PR from branch `contract/mqtt-v0.1-tags`; fields: [data-model.md §10](../data-model.md) |
| [contract-proposals.md](contract-proposals.md) | Drafts for spec FR-030 to FR-037 (new node message types, `gw_id`, id prefixes) | Gateway/Edge/Mesh ↔ Data & HA | MQTT contract reviewers; nothing here is in force |
| [ha-entities.md](ha-entities.md) | What the HA package registers, the settings, alert events and the notify group | inside the Data & HA layer (package ↔ dashboards ↔ operators) | Ron |
| [dashboard-build.md](dashboard-build.md) | `python ha/dashboards/build.py [--check]` | developers ↔ generator | Ron |

The normative MQTT contract stays `project/contracts/mqtt-v0.1.md`. Nothing in this folder changes
it. The two MQTT files are **proposals** to be moved into `project/contracts/` by a separate
contracts PR that lists all reviewers in its body (who exactly: feature 003 task T067). Until that
PR is merged:
- the HA package subscribes only to v0.1 topics;
- `data-kpi` may run on a dev stack, but HA's KPI sensors are part of the agreed-topic step;
- `publish_extended.py` runs only against a dev broker with `acl.proposed`.
