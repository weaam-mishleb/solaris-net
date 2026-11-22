# docs/: Solaris Net project documentation (Data & HA layer)

Project-level documents that belong to the implementation. Team-wide documents (the SRS and
the team README) live in `../../docs/` at the repository root. Owner: Ron (Data & HA).

| Document | What it is |
|---|---|
| [`alert-policy.md`](alert-policy.md) | v0.1 alert rules: low battery, node offline, defaults, notifications, alert events |
| [`validation/`](validation/) | Recorded results of quickstart runs: commands, outputs, timings (constitution VIII) |

There is nothing to run or test here. The validation reports describe how each result was
obtained and link to the guide they follow: `../specs/002-phase-a-mqtt-mvp/quickstart.md` for
Phase A, `../firmware/README.md` for the Mesh bench tests (owner Weaam).
