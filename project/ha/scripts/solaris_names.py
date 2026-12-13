"""Display names for tags and nodes (SCRUM-50): the one writer of names.json.

HQ-side only (no MQTT contract change). Home Assistant runs this file through shell_command
(ha/packages/solaris.yaml, "Names"); the console never touches the file, it calls the HA scripts
with the operator's HA session. The ingestor export reads the same file read-only.

    python3 solaris_names.py get
    python3 solaris_names.py ensure <base64 {"kind", "id"}>          # automatic "Tag N" / "Node N"
    python3 solaris_names.py set    <base64 {"kind", "id", "name", "owner"?}>
    python3 solaris_names.py ignore <base64 {"kind", "id", "ignored"}>
    python3 solaris_names.py reset                                    # new test day

The file is SOLARIS_NAMES_FILE (default /config/solaris/names.json); there is deliberately no
command-line option for it. Every call prints one JSON object: {"ok", "changed", "names", ...};
bad input is {"ok": false, "error": ...} with exit code 0, a bad command line exit code 2.

File format (version 1): entries keyed "<kind>:<id>" (a node id can look like a tag id), the next
automatic number per kind, and a history with one line per name change only (for the export's
"name at the time of the row"); "name": null = the automatic name was cleared by a reset.
Stdlib only: it runs on the python3 that ships in the Home Assistant image.
"""

from __future__ import annotations

import base64
import binascii
import contextlib
import json
import os
import re
import sys
import tempfile
import threading
import unicodedata
from collections.abc import Iterator
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

DEFAULT_FILE = "/config/solaris/names.json"
KINDS = {"tag": "Tag", "node": "Node"}
ID_RE = {
    "tag": re.compile(r"^[0-9a-f]{8}$"),                     # contract v0.1 section 3.5
    "node": re.compile(r"^[a-z0-9][a-z0-9_-]{0,31}$"),       # contract v0.1 section 2
}
MAX_NAME = 32
_THREAD_LOCK = threading.Lock()   # same-process writers (tests); other processes use the file lock


def _now() -> str:
    t = datetime.now(timezone.utc)
    return t.strftime("%Y-%m-%dT%H:%M:%S.") + f"{t.microsecond // 1000:03d}Z"


def _empty() -> dict[str, Any]:
    return {"version": 1, "next": {"tag": 1, "node": 1}, "entries": {}, "history": []}


@contextlib.contextmanager
def _locked(path: Path) -> Iterator[None]:
    """Exclusive lock on <file>.lock for one read-modify-write (HA can run several at once)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with _THREAD_LOCK, open(path.with_name(path.name + ".lock"), "a+b") as fh:
        if os.name == "nt":   # tests on Windows hosts; HA itself runs on Linux
            import msvcrt
            fh.seek(0)
            msvcrt.locking(fh.fileno(), msvcrt.LK_LOCK, 1)   # retries for ~10 s, then OSError
            try:
                yield
            finally:
                fh.seek(0)
                msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl
            fcntl.flock(fh.fileno(), fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(fh.fileno(), fcntl.LOCK_UN)


def _read(path: Path) -> dict[str, Any]:
    if not path.exists():
        return _empty()
    data = json.loads(path.read_text(encoding="utf-8"))
    base = _empty()
    base.update({k: data[k] for k in base if k in data})
    return base


def _write(path: Path, data: dict[str, Any]) -> None:
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=path.name + ".", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(data, fh, ensure_ascii=False, indent=1, sort_keys=True)
            fh.write("\n")
        os.chmod(tmp, 0o644)   # mkstemp makes 0600; the ingestor export reads it read-only
        os.replace(tmp, path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp)
        raise


def _view(data: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """What HA and the console get: every entry without its timestamp."""
    return {k: {f: e[f] for f in ("id", "kind", "name", "owner", "ignored", "source", "number")}
            for k, e in sorted(data["entries"].items())}


def _check_id(kind: Any, ident: Any) -> str | None:
    if kind not in KINDS:
        return f"kind must be one of {sorted(KINDS)}"
    if not isinstance(ident, str) or not ID_RE[kind].match(ident):
        return f"bad {kind} id"
    return None


def _check_text(value: Any, what: str, required: bool) -> tuple[str | None, str | None]:
    """Trimmed text of 1-32 characters without control or format characters."""
    if value is None and not required:
        return None, None
    if not isinstance(value, str):
        return None, f"{what} must be text"
    text = value.strip()
    if not text:
        return (None, f"{what} is empty") if required else (None, None)
    if len(text) > MAX_NAME:
        return None, f"{what} is longer than {MAX_NAME} characters"
    if any(unicodedata.category(ch).startswith("C") for ch in text):
        return None, f"{what} contains a control character"
    return text, None


def _rename(data: dict[str, Any], key: str, name: str | None, ts: str) -> None:
    """Set an entry's name; one history line only when the name really changes."""
    entry = data["entries"].get(key)
    if (entry["name"] if entry else None) != name:
        kind, ident = key.split(":", 1)
        data["history"].append({"ts": ts, "kind": kind, "id": ident, "name": name})
    if entry is not None and name is not None:
        entry["name"] = name


def _ensure(data: dict[str, Any], kind: str, ident: str, ts: str) -> bool:
    key = f"{kind}:{ident}"
    if key in data["entries"]:
        return False
    number = int(data["next"].get(kind, 1))
    data["next"][kind] = number + 1
    name = f"{KINDS[kind]} {number}"
    _rename(data, key, name, ts)
    data["entries"][key] = {"id": ident, "kind": kind, "name": name, "owner": None, "number": number,
                            "source": "auto", "ignored": False, "since": ts}
    return True


def _result(data: dict[str, Any], changed: bool, key: str | None = None, **extra: Any) -> dict[str, Any]:
    view = _view(data)
    out: dict[str, Any] = {"ok": True, "changed": changed, "names": view}
    if key is not None:
        out["entry"] = view[key]
    out.update(extra)
    return out


def _error(message: str) -> dict[str, Any]:
    return {"ok": False, "changed": False, "error": message}


# --- operations ---------------------------------------------------------------------------------

def ensure(path: Path, kind: Any, ident: Any) -> dict[str, Any]:
    """Give a tag or node seen for the first time the next automatic name."""
    if err := _check_id(kind, ident):
        return _error(err)
    with _locked(path):
        data = _read(path)
        changed = _ensure(data, kind, ident, _now())
        if changed:
            _write(path, data)
        return _result(data, changed, f"{kind}:{ident}")


def set_name(path: Path, kind: Any, ident: Any, name: Any, owner: Any = None) -> dict[str, Any]:
    """Operator rename: the entry becomes "manual" (kept by a reset) and keeps its automatic number."""
    if err := _check_id(kind, ident):
        return _error(err)
    text, err = _check_text(name, "name", required=True)
    if err:
        return _error(err)
    own, err = _check_text(owner, "owner", required=False)
    if err:
        return _error(err)
    key, ts = f"{kind}:{ident}", _now()
    with _locked(path):
        data = _read(path)
        _rename(data, key, text, ts)
        entry = data["entries"].get(key)
        if entry is None:
            data["entries"][key] = {"id": ident, "kind": kind, "name": text, "owner": own, "number": None,
                                    "source": "manual", "ignored": False, "since": ts}
        else:
            entry.update(owner=own, source="manual")
        _write(path, data)
        return _result(data, True, key)


def set_ignored(path: Path, kind: Any, ident: Any, ignored: Any) -> dict[str, Any]:
    """Mark an id (e.g. a foreign BLE device) as ignored: the console hides it; HA and the export keep it."""
    if err := _check_id(kind, ident):
        return _error(err)
    if not isinstance(ignored, bool):
        return _error("ignored must be true or false")
    key, ts = f"{kind}:{ident}", _now()
    with _locked(path):
        data = _read(path)
        _ensure(data, kind, ident, ts)
        data["entries"][key]["ignored"] = ignored
        _write(path, data)
        return _result(data, True, key)


def reset(path: Path) -> dict[str, Any]:
    """New test day: clear the automatic names; keep names set by hand and ignored ids."""
    ts = _now()
    with _locked(path):
        data = _read(path)
        removed = sorted(k for k, e in data["entries"].items() if e["source"] == "auto" and not e["ignored"])
        for key in removed:
            _rename(data, key, None, ts)
            del data["entries"][key]
        for kind in KINDS:   # restart at 1, above any automatic number still in use
            kept = [e["number"] for e in data["entries"].values()
                    if e["kind"] == kind and e["source"] == "auto" and e["number"]]
            data["next"][kind] = max(kept, default=0) + 1
        _write(path, data)
        return _result(data, bool(removed), removed=removed)


def run(path: Path, op: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
    p = payload or {}
    if op == "get":
        return _result(_read(path), False)
    if op == "ensure":
        return ensure(path, p.get("kind"), p.get("id"))
    if op == "set":
        return set_name(path, p.get("kind"), p.get("id"), p.get("name"), p.get("owner"))
    if op == "ignore":
        return set_ignored(path, p.get("kind"), p.get("id"), p.get("ignored"))
    if op == "reset":
        return reset(path)
    return _error(f"unknown operation {op!r}")


# --- command line -------------------------------------------------------------------------------

USAGE = "usage: solaris_names.py get | reset | ensure|set|ignore <base64 JSON>"
WITH_PAYLOAD = {"ensure", "set", "ignore"}
WITHOUT_PAYLOAD = {"get", "reset"}


def main(argv: list[str]) -> int:
    def out(obj: dict[str, Any], code: int) -> int:
        sys.stdout.write(json.dumps(obj, ensure_ascii=False, separators=(",", ":")) + "\n")
        return code

    ok_shape = (len(argv) == 1 and argv[0] in WITHOUT_PAYLOAD) or (len(argv) == 2 and argv[0] in WITH_PAYLOAD)
    if not ok_shape:
        return out(_error(USAGE), 2)
    payload = None
    if len(argv) == 2:
        try:
            payload = json.loads(base64.b64decode(argv[1], validate=True).decode("utf-8"))
        except (binascii.Error, UnicodeDecodeError, json.JSONDecodeError):
            return out(_error("argument is not base64 JSON"), 2)
        if not isinstance(payload, dict):
            return out(_error("argument is not a JSON object"), 2)
    path = Path(os.environ.get("SOLARIS_NAMES_FILE") or DEFAULT_FILE)
    try:
        return out(run(path, argv[0], payload), 0)
    except (OSError, ValueError, KeyError, TypeError) as exc:   # unreadable or damaged file
        return out(_error(f"names file error: {exc.__class__.__name__}: {exc}"), 1)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
