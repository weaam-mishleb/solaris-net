"""Dashboard generator (contracts/dashboard-build.md, specs/005 task T030). Run from project/:

    python -m pytest -q ha/tests
"""

from __future__ import annotations

import importlib.util
import shutil
import sys
from pathlib import Path

import pytest
import yaml

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("build", HERE.parent / "dashboards" / "build.py")
build = importlib.util.module_from_spec(spec)
sys.modules["build"] = build  # needed by @dataclass in build.py
spec.loader.exec_module(build)


def strings_removed(node):
    """Structure only: every string replaced by a marker, except YAML keys and ids/paths/icons."""
    if isinstance(node, dict):
        return {k: (v if k in ("type", "path", "icon", "entity", "entity_id", "area_id", "label_id")
                    else strings_removed(v)) for k, v in node.items()}
    if isinstance(node, list):
        return [strings_removed(v) for v in node]
    return "<s>" if isinstance(node, str) else node


@pytest.fixture
def i18n_copy(tmp_path):
    shutil.copytree(build.I18N, tmp_path / "i18n")
    return tmp_path / "i18n"


def test_committed_outputs_are_up_to_date():
    assert build.main(["--check"]) == 0


def test_both_dashboards_have_the_same_structure():
    out = build.outputs()
    en = yaml.safe_load(out[build.DASHBOARDS["en"]])
    he = yaml.safe_load(out[build.DASHBOARDS["he"]])
    assert strings_removed(en) == strings_removed(he)
    assert [v["path"] for v in en["views"]] == ["overview", "fields", "livestock", "devices"]


def test_no_untranslated_tag_left():
    for text in build.outputs().values():
        assert "!t" not in text


@pytest.mark.parametrize("lang", build.LANGS)
def test_missing_key_is_exit_2(i18n_copy, lang, monkeypatch):
    path = i18n_copy / f"{lang}.yaml"
    lines = [line for line in path.read_text(encoding="utf-8").splitlines() if not line.startswith("view.fields:")]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    monkeypatch.setattr(build, "I18N", i18n_copy)
    with pytest.raises(build.BuildError, match="view.fields"):
        build.outputs(i18n=i18n_copy)
    assert build.main(["--check"]) == 2


def test_placeholder_mismatch_is_exit_2(i18n_copy, monkeypatch):
    path = i18n_copy / "he.yaml"
    text = path.read_text(encoding="utf-8").replace("(זמן המתנה {timeout})", "(זמן המתנה {timeout_min})")
    path.write_text(text, encoding="utf-8")
    monkeypatch.setattr(build, "I18N", i18n_copy)
    with pytest.raises(build.BuildError, match="placeholders differ"):
        build.outputs(i18n=i18n_copy)
    assert build.main(["--check"]) == 2


def test_markdown_is_rtl_only_in_hebrew(tmp_path):
    src = tmp_path / "source.yaml"
    src.write_text("views:\n  - cards:\n      - type: markdown\n        content: !t view.overview\n", encoding="utf-8")
    out = build.outputs(source_path=src)
    he = yaml.safe_load(out[build.DASHBOARDS["he"]])
    en = yaml.safe_load(out[build.DASHBOARDS["en"]])
    assert he["views"][0]["cards"][0]["content"].startswith('<div dir="rtl">')
    assert en["views"][0]["cards"][0]["content"] == "Overview"


def test_ids_are_never_translated(tmp_path):
    src = tmp_path / "source.yaml"
    src.write_text("views:\n  - path: devices\n    cards:\n      - type: tile\n        entity: sensor.solaris_nodes_reporting\n"
                   "        name: !t view.devices\n", encoding="utf-8")
    out = build.outputs(source_path=src)
    for lang in build.LANGS:
        card = yaml.safe_load(out[build.DASHBOARDS[lang]])["views"][0]["cards"][0]
        assert card["entity"] == "sensor.solaris_nodes_reporting"
    assert yaml.safe_load(out[build.DASHBOARDS["he"]])["views"][0]["path"] == "devices"


def test_notify_script_has_every_alert_in_both_languages():
    script = yaml.safe_load(build.outputs()[build.NOTIFY])["script"]["solaris_notify"]
    messages = script["variables"]["messages"]
    assert {"offline", "offline_cleared", "low_battery", "low_battery_cleared"} <= set(messages)
    for parts in messages.values():
        assert set(parts) == {"title", "message"}
        for texts in parts.values():
            assert set(texts) == {"en", "he"} and all(texts.values())
