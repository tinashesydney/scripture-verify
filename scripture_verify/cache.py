"""JSON cache for live Sefaria lookups."""

from __future__ import annotations

import json
import os
import re
import tempfile
from pathlib import Path

_STATUSES = frozenset({"verified", "not_found"})
_OPTIONAL_STRINGS = ("canonical", "url", "snippet", "language")
_FIELDS = frozenset({"query", "status", "canonical", "url", "snippet", "message", "language", "cached"})
_MAX_FIELD = 2_000


def cache_key(text: str) -> str:
    folded = text.lower().replace("’", "'").replace("`", "'")
    return re.sub(r"\s+", " ", folded).strip()


def _valid_cache_entry(value: object) -> bool:
    """Accept only definitive verified or not_found records with short strings."""

    if not isinstance(value, dict):
        return False
    if set(value) - _FIELDS:
        return False
    status = value.get("status")
    if status not in _STATUSES:
        return False
    query = value.get("query")
    if not isinstance(query, str) or not query.strip() or len(query) > 500:
        return False
    message = value.get("message", "")
    if not isinstance(message, str) or len(message) > _MAX_FIELD:
        return False
    for key in _OPTIONAL_STRINGS:
        item = value.get(key)
        if item is None:
            continue
        if not isinstance(item, str) or len(item) > _MAX_FIELD:
            return False
    if status == "verified":
        canonical = value.get("canonical")
        if not isinstance(canonical, str) or not canonical.strip():
            return False
    return True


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
            except (OSError, json.JSONDecodeError, UnicodeError):
                payload = {}
            entries = payload.get("entries", {}) if isinstance(payload, dict) else {}
            if isinstance(entries, dict):
                kept: dict[str, dict] = {}
                for key, value in entries.items():
                    if not isinstance(key, str) or not key or len(key) > 500:
                        continue
                    if _valid_cache_entry(value):
                        kept[key] = value
                self.entries = kept

    def get(self, key: str) -> dict | None:
        if not self.enabled:
            return None
        value = self.entries.get(key)
        if value is None or not _valid_cache_entry(value):
            return None
        return value

    def put(self, key: str, value: dict) -> None:
        if not self.enabled:
            return
        if not _valid_cache_entry(value):
            return
        self.entries[key] = value
        self._dirty = True

    def save(self) -> None:
        if not self.enabled or not self._dirty or self.path is None:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = json.dumps({"version": 1, "entries": self.entries}, indent=2, ensure_ascii=False) + "\n"
        descriptor, temporary_name = tempfile.mkstemp(
            prefix=f".{self.path.name}.",
            suffix=".tmp",
            dir=self.path.parent,
        )
        try:
            with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
                handle.write(payload)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary_name, self.path)
        except BaseException:
            try:
                os.unlink(temporary_name)
            except OSError:
                pass
            raise
        self._dirty = False
