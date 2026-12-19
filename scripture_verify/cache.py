"""JSON cache for live Sefaria lookups."""

from __future__ import annotations

import json
import re
from pathlib import Path


def cache_key(text: str) -> str:
    folded = text.lower().replace("’", "'").replace("`", "'")
    return re.sub(r"\s+", " ", folded).strip()


class ResultCache:
    """Read and write ``.scripture-verify-cache.json`` style caches."""

    def __init__(self, path: Path | None, *, enabled: bool = True) -> None:
        self.path = path
        self.enabled = bool(enabled and path is not None)
        self.entries: dict[str, dict] = {}
        self._dirty = False
        if self.enabled and path is not None and path.exists():
            try:
                payload = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                payload = {}
            entries = payload.get("entries", {}) if isinstance(payload, dict) else {}
            if isinstance(entries, dict):
                self.entries = {str(key): value for key, value in entries.items() if isinstance(value, dict)}

    def get(self, key: str) -> dict | None:
        if not self.enabled:
            return None
        return self.entries.get(key)

    def put(self, key: str, value: dict) -> None:
        if not self.enabled:
            return
        self.entries[key] = value
        self._dirty = True

    def save(self) -> None:
        if not self.enabled or not self._dirty or self.path is None:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = {"version": 1, "entries": self.entries}
        temporary = self.path.with_suffix(self.path.suffix + ".tmp")
        temporary.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        temporary.replace(self.path)
        self._dirty = False
