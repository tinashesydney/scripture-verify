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
_SEFARIA_URL = "https://www.sefaria.org/"
_CONTROLS = re.compile(r"[\x00-\x1f\x7f-\x9f]")


def cache_key(text: str) -> str:
    folded = text.lower().replace("’", "'").replace("`", "'")
    return re.sub(r"\s+", " ", folded).strip()


def _strip_controls(text: str) -> str:
    return _CONTROLS.sub("", text)


def sanitize_lookup_record(value: object) -> dict | None:
    """Keep a definitive lookup record, or ``None`` when it is not safe to trust.

    A ``url``, when present, must point at ``https://www.sefaria.org/``. C0 and
    C1 controls are removed from ``snippet`` and ``message`` so a cache or
    lockfile cannot inject terminal escapes.
    """

    if not isinstance(value, dict):
        return None
    if set(value) - _FIELDS:
        return None
    status = value.get("status")
    if status not in _STATUSES:
        return None
    query = value.get("query")
    if not isinstance(query, str) or not query.strip() or len(query) > 500:
        return None
    message = value.get("message", "")
    if not isinstance(message, str) or len(message) > _MAX_FIELD:
        return None
    for key in _OPTIONAL_STRINGS:
        item = value.get(key)
        if item is None:
            continue
        if not isinstance(item, str) or len(item) > _MAX_FIELD:
            return None
    url = value.get("url")
    if url is not None and not (isinstance(url, str) and url.startswith(_SEFARIA_URL)):
        return None
    if status == "verified":
        canonical = value.get("canonical")
        if not isinstance(canonical, str) or not canonical.strip():
            return None
    cleaned = dict(value)
    for key in ("snippet", "message"):
        item = cleaned.get(key)
        if isinstance(item, str):
            cleaned[key] = _strip_controls(item)
    return cleaned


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
                    cleaned = sanitize_lookup_record(value)
                    if cleaned is not None:
                        kept[key] = cleaned
                self.entries = kept

    def get(self, key: str) -> dict | None:
        if not self.enabled:
            return None
        value = self.entries.get(key)
        cleaned = sanitize_lookup_record(value) if value is not None else None
        if cleaned is None:
            return None
        return cleaned

    def put(self, key: str, value: dict) -> None:
        if not self.enabled:
            return
        cleaned = sanitize_lookup_record(value)
        if cleaned is None:
            return
        self.entries[key] = cleaned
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
