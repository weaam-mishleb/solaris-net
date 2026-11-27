# CLI: dashboard generator (internal, approval: Ron)

```text
python ha/dashboards/build.py            # regenerate the three outputs
python ha/dashboards/build.py --check    # verify only; writes nothing
```

Run from `project/`. Needs Python 3.12 and `pip install -r ha/requirements.txt` (`PyYAML==6.0.4`).

| Input | Output |
|---|---|
| `ha/dashboards/source.yaml` (strings as `!t key`) | `ha/dashboards/generated/solaris_en.yaml` |
| `ha/dashboards/i18n/en.yaml`, `he.yaml` | `ha/dashboards/generated/solaris_he.yaml` |
| `alert.*` keys of the i18n files | `ha/packages/solaris_notify.yaml` |

Rules:
- Outputs start with a "generated, do not edit" header naming the source.
- Output is deterministic (stable key order), so `--check` is a byte comparison.
- In the Hebrew output, markdown-card text is wrapped in `<div dir="rtl">…</div>`.
- Entity ids, units and YAML keys are never translated.

Exit codes:

| Code | Meaning |
|---|---|
| 0 | written (or, with `--check`, up to date) |
| 1 | `--check`: an output differs from what the source produces (prints the file names) |
| 2 | a `!t` key or an `alert.*` key is missing in a language, or placeholders differ between languages (prints key and language) |
