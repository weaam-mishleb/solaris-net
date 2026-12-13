"""Names store (SCRUM-50): ha/scripts/solaris_names.py, the one writer of names.json.

Run from project/:  python -m pytest -q ha/tests/test_names.py
"""

from __future__ import annotations

import base64
import importlib.util
import json
import subprocess
import sys
import threading
from pathlib import Path

import pytest

PROJECT = Path(__file__).resolve().parents[2]
SCRIPT = PROJECT / "ha" / "scripts" / "solaris_names.py"

_spec = importlib.util.spec_from_file_location("solaris_names", SCRIPT)
names = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(names)


@pytest.fixture()
def store(tmp_path: Path) -> Path:
    return tmp_path / "solaris" / "names.json"


def b64(obj: dict) -> str:
    return base64.b64encode(json.dumps(obj).encode()).decode()


def run(store: Path, *args: str) -> tuple[int, dict]:
    proc = subprocess.run([sys.executable, str(SCRIPT), *args], capture_output=True, text=True,
                          env={"SOLARIS_NAMES_FILE": str(store), "PYTHONIOENCODING": "utf-8"}, check=False)
    return proc.returncode, json.loads(proc.stdout)


# --- automatic numbering ------------------------------------------------------------------------

def test_starts_empty_and_get_does_not_create_entries(store):
    out = names.run(store, "get")
    assert out == {"ok": True, "changed": False, "names": {}}


def test_first_seen_order_per_kind(store):
    for kind, ident in [("tag", "0000000a"), ("node", "631fb25d"), ("tag", "0000000b"), ("node", "c8f12a14")]:
        names.ensure(store, kind, ident)
    view = names.run(store, "get")["names"]
    assert view["tag:0000000a"]["name"] == "Tag 1"
    assert view["tag:0000000b"]["name"] == "Tag 2"
    assert view["node:631fb25d"]["name"] == "Node 1"
    assert view["node:c8f12a14"]["name"] == "Node 2"


def test_same_hex_id_as_tag_and_node_are_two_entries(store):
    names.ensure(store, "node", "631fb25d")
    names.ensure(store, "tag", "631fb25d")
    view = names.run(store, "get")["names"]
    assert view["node:631fb25d"]["name"] == "Node 1" and view["tag:631fb25d"]["name"] == "Tag 1"


def test_ensure_is_idempotent_and_numbers_survive_a_restart(store):
    names.ensure(store, "tag", "0000000a")
    names.ensure(store, "tag", "0000000b")
    again = names.ensure(store, "tag", "0000000a")          # a later message for the same tag
    assert again["changed"] is False
    # "restart": a fresh process reads the same file
    code, out = run(store, "get")
    assert code == 0 and out["names"]["tag:0000000a"]["name"] == "Tag 1"
    names.ensure(store, "tag", "0000000c")
    assert names.run(store, "get")["names"]["tag:0000000c"]["name"] == "Tag 3"


def test_numbers_do_not_shift_when_other_tags_disappear(store):
    for ident in ("0000000a", "0000000b", "0000000c"):
        names.ensure(store, "tag", ident)
    names.set_ignored(store, "tag", "0000000a", True)           # hidden in the console, still stored
    view = names.run(store, "get")["names"]
    assert [view[f"tag:{i}"]["name"] for i in ("0000000a", "0000000b", "0000000c")] == ["Tag 1", "Tag 2", "Tag 3"]


def test_parallel_writers_get_unique_numbers(store):
    ids = [f"{n:08x}" for n in range(1, 21)]
    threads = [threading.Thread(target=names.ensure, args=(store, "tag", i)) for i in ids]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    view = names.run(store, "get")["names"]
    assert sorted(int(v["name"].split()[1]) for v in view.values()) == list(range(1, 21))


# --- rename, ignore, reset ----------------------------------------------------------------------

def test_rename_marks_manual_and_keeps_number(store):
    names.ensure(store, "tag", "0000000a")
    out = names.set_name(store, "tag", "0000000a", "  Weaam phone ", owner="Weaam")
    assert out["ok"] and out["entry"]["name"] == "Weaam phone" and out["entry"]["owner"] == "Weaam"
    assert out["entry"]["source"] == "manual" and out["entry"]["number"] == 1


def test_rename_of_an_unseen_id_creates_a_manual_entry(store):
    out = names.set_name(store, "node", "631fb25d", "Node A")
    assert out["ok"] and out["entry"]["source"] == "manual" and out["entry"]["number"] is None
    names.ensure(store, "node", "c8f12a14")
    assert names.run(store, "get")["names"]["node:c8f12a14"]["name"] == "Node 1"


@pytest.mark.parametrize("bad, why", [("", "empty"), ("   ", "empty"), ("x" * 33, "32"), ("a\nb", "control"),
                                      ("a‏b", "control")])
def test_bad_names_are_rejected_with_a_message(store, bad, why):
    names.ensure(store, "tag", "0000000a")
    out = names.set_name(store, "tag", "0000000a", bad)
    assert out["ok"] is False and why in out["error"]
    assert names.run(store, "get")["names"]["tag:0000000a"]["name"] == "Tag 1"


def test_32_chars_and_hebrew_are_accepted(store):
    assert names.set_name(store, "tag", "0000000a", "x" * 32)["ok"]
    assert names.set_name(store, "tag", "0000000b", "הטלפון של יאיר")["ok"]


@pytest.mark.parametrize("kind, ident", [("tag", "0000000A"), ("tag", "123"), ("node", "-bad"), ("gateway", "gw-01"),
                                         ("node", "a" * 33)])
def test_bad_ids_and_kinds_are_rejected(store, kind, ident):
    assert names.ensure(store, kind, ident)["ok"] is False


def test_ignore_and_unignore(store):
    names.ensure(store, "tag", "8b8cc623")
    assert names.set_ignored(store, "tag", "8b8cc623", True)["entry"]["ignored"] is True
    assert names.set_ignored(store, "tag", "8b8cc623", False)["entry"]["ignored"] is False


def test_ignore_of_an_unseen_id_numbers_it_first(store):
    out = names.set_ignored(store, "tag", "8b8cc623", True)
    assert out["ok"] and out["entry"]["name"] == "Tag 1" and out["entry"]["ignored"] is True


def test_reset_clears_auto_names_and_keeps_manual_and_ignored(store):
    for ident in ("0000000a", "0000000b", "0000000c", "8b8cc623"):
        names.ensure(store, "tag", ident)
    names.ensure(store, "node", "631fb25d")
    names.set_name(store, "tag", "0000000b", "Weaam phone")
    names.set_ignored(store, "tag", "8b8cc623", True)              # Tag 4, foreign
    out = names.reset(store)
    assert sorted(out["removed"]) == ["node:631fb25d", "tag:0000000a", "tag:0000000c"]
    view = out["names"]
    assert view["tag:0000000b"]["name"] == "Weaam phone" and view["tag:8b8cc623"]["name"] == "Tag 4"
    # the new day numbers from the start again, without reusing a kept automatic number
    names.ensure(store, "tag", "0000000c")
    names.ensure(store, "node", "c8f12a14")
    view = names.run(store, "get")["names"]
    assert view["tag:0000000c"]["name"] == "Tag 5" and view["node:c8f12a14"]["name"] == "Node 1"


def test_reset_without_kept_automatic_entries_starts_at_1(store):
    names.ensure(store, "tag", "0000000a")
    names.ensure(store, "tag", "0000000b")
    names.reset(store)
    names.ensure(store, "tag", "0000000b")
    assert names.run(store, "get")["names"]["tag:0000000b"]["name"] == "Tag 1"


# --- history: name changes only -----------------------------------------------------------------

def test_history_records_name_changes_only(store):
    names.ensure(store, "tag", "0000000a")
    for _ in range(5):
        names.ensure(store, "tag", "0000000a")                    # every message: no history line
    names.set_ignored(store, "tag", "0000000a", True)              # not a name change
    names.set_name(store, "tag", "0000000a", "Gate")
    names.set_name(store, "tag", "0000000a", "Gate")               # same name again: nothing new
    names.reset(store)                                             # manual: kept, no line
    hist = json.loads(store.read_text(encoding="utf-8"))["history"]
    assert [(h["id"], h["name"]) for h in hist] == [("0000000a", "Tag 1"), ("0000000a", "Gate")]
    assert all(h["ts"].endswith("Z") for h in hist)


def test_reset_writes_one_history_line_per_cleared_name(store):
    names.ensure(store, "tag", "0000000a")
    names.reset(store)
    hist = json.loads(store.read_text(encoding="utf-8"))["history"]
    assert [(h["id"], h["name"]) for h in hist] == [("0000000a", "Tag 1"), ("0000000a", None)]


# --- command line (what HA's shell_command runs) ------------------------------------------------

def test_cli_round_trip(store):
    code, out = run(store, "ensure", b64({"kind": "tag", "id": "0000000a"}))
    assert code == 0 and out["entry"]["name"] == "Tag 1"
    code, out = run(store, "set", b64({"kind": "tag", "id": "0000000a", "name": "Weaam phone"}))
    assert code == 0 and out["ok"] and out["names"]["tag:0000000a"]["name"] == "Weaam phone"
    code, out = run(store, "ignore", b64({"kind": "tag", "id": "0000000a", "ignored": True}))
    assert code == 0 and out["names"]["tag:0000000a"]["ignored"] is True
    code, out = run(store, "reset")
    assert code == 0 and out["removed"] == []


def test_cli_reports_bad_input_as_ok_false(store):
    code, out = run(store, "set", b64({"kind": "tag", "id": "0000000a", "name": ""}))
    assert code == 0 and out["ok"] is False and "empty" in out["error"]


@pytest.mark.parametrize("argv", [["--file", "/etc/passwd", "get"], ["delete"], ["set", "not-base64!"],
                                  ["get", "x", "y"], []])
def test_cli_rejects_anything_else(store, argv):
    code, out = run(store, *argv)
    assert code == 2 and out["ok"] is False
    assert not store.exists()


def test_file_is_written_atomically_and_readable_json(store):
    names.ensure(store, "tag", "0000000a")
    data = json.loads(store.read_text(encoding="utf-8"))
    assert data["version"] == 1 and set(data) == {"version", "next", "entries", "history"}
    assert data["entries"]["tag:0000000a"] == {
        "id": "0000000a", "kind": "tag", "name": "Tag 1", "owner": None, "number": 1,
        "source": "auto", "ignored": False, "since": data["entries"]["tag:0000000a"]["since"]}
    assert not list(store.parent.glob("*.tmp"))
