"""Display names of tags and nodes for the evidence export (SCRUM-50), read-only.

The one writer of the file is ha/scripts/solaris_names.py (Home Assistant); this module only reads it.
A row gets the name that was valid at its received_at: the file keeps one history line per name
change ({"ts", "kind", "id", "name"}, "name": null = cleared by a "reset numbering"). Names stay on the
HQ side: they never change the MQTT contract or the stored rows.
"""

from __future__ import annotations

import json
import sys
from bisect import bisect_right
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path


def _parse_ts(text: str) -> datetime:
    return datetime.fromisoformat(text.replace("Z", "+00:00")).astimezone(timezone.utc)


@dataclass(frozen=True)
class Names:
    """kind:id -> current entry, and kind:id -> [(time, name or None)] in time order."""

    entries: dict[str, dict] = field(default_factory=dict)
    history: dict[str, list[tuple[datetime, str | None]]] = field(default_factory=dict)

    @classmethod
    def load(cls, path: Path | None) -> Names:
        """The names file, or no names when there is none. A damaged file is reported, not fatal:
        the export is evidence and must not fail because of display names."""
        if path is None or not path.is_file():
            return cls()
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            return cls.from_data(data)
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
            print(f"warning: names file {path} not used: {exc.__class__.__name__}: {exc}", file=sys.stderr)
            return cls()

    @classmethod
    def from_data(cls, data: dict) -> Names:
        hist: dict[str, list[tuple[datetime, str | None]]] = {}
        for h in data.get("history") or []:
            hist.setdefault(f"{h['kind']}:{h['id']}", []).append((_parse_ts(h["ts"]), h["name"]))
        for lines in hist.values():
            lines.sort(key=lambda x: x[0])
        return cls(entries=dict(data.get("entries") or {}), history=hist)

    def current(self, kind: str, ident: str | None) -> str | None:
        e = self.entries.get(f"{kind}:{ident}")
        return e.get("name") if e else None

    def ignored(self, kind: str) -> list[str]:
        return sorted(e["id"] for e in self.entries.values() if e.get("kind") == kind and e.get("ignored"))

    def at(self, kind: str, ident: str | None, when: datetime | None) -> str | None:
        """The name valid at `when`. A row a moment before the id was first named (the name is given
        when its first message arrives), or between a reset and the next automatic name, gets the
        next name; without any history, the current name."""
        if ident is None:
            return None
        lines = self.history.get(f"{kind}:{ident}")
        if not lines or when is None:
            return self.current(kind, ident)
        i = bisect_right([t for t, _ in lines], when)
        if i and lines[i - 1][1] is not None:
            return lines[i - 1][1]
        return next((n for _, n in lines[i:] if n is not None), None)
