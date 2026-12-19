"""Project configuration for scripture-verify.

``[tool.scripture-verify]`` in ``pyproject.toml`` and a root table in
``.scripture-verify.toml`` are read while walking from the working directory
up to the git repository root. The nearer file wins. A dedicated
``.scripture-verify.toml`` wins over ``pyproject.toml`` in the same directory.
Command-line flags replace these defaults.
"""

from __future__ import annotations

from pathlib import Path

_PATH_KEYS = {"cache", "lexicon", "lock", "output"}
_KEY_ALIASES = {
    "max-verses": "max_verses",
    "max-percent": "max_percent",
    "require-copyright": "require_copyright",
    "no-cache": "no_cache",
    "fail-on": "fail_on",
    "min-interval": "min_interval",
    "no-scripture": "no_scripture",
    "no-sefaria": "no_sefaria",
    "no-strongs": "no_strongs",
    "verify-hash": "verify_hash",
}


def _toml_value(token: str) -> object:
    if token in {"true", "false"}:
        return token == "true"
    if len(token) >= 2 and token[0] == token[-1] and token[0] in {'"', "'"}:
        body = token[1:-1]
        return (
            body.replace("\\n", "\n")
            .replace("\\t", "\t")
            .replace('\\"', '"')
            .replace("\\'", "'")
            .replace("\\\\", "\\")
        )
    if token.startswith("0") and len(token) > 1 and token[1] != ".":
        return token
    try:
        if any(mark in token for mark in (".", "e", "E")):
            return float(token)
        return int(token)
    except ValueError:
        return token


def parse_toml(text: str) -> dict:
    """Parse the TOML subset used by scripture-verify project files."""

    root: dict = {}
    current = root
    for raw in text.splitlines():
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue
        if line.startswith("[") and line.endswith("]"):
            current = root
            for part in line[1:-1].strip().split("."):
                name = part.strip().strip('"').strip("'")
                nested = current.get(name)
                if not isinstance(nested, dict):
                    nested = {}
                    current[name] = nested
                current = nested
            continue
        if "=" not in line:
            continue
        key, raw_value = line.split("=", 1)
        current[key.strip()] = _toml_value(raw_value.strip())
    return root


def _normalize(table: dict) -> dict[str, object]:
    normalized: dict[str, object] = {}
    for key, value in table.items():
        if isinstance(value, dict):
            continue
        name = _KEY_ALIASES.get(str(key), str(key).replace("-", "_"))
        if name in _PATH_KEYS and isinstance(value, str):
            normalized[name] = Path(value).expanduser()
        else:
            normalized[name] = value
    return normalized


def _git_root(start: Path) -> Path | None:
    current = start
    while True:
        if (current / ".git").exists():
            return current
        if current.parent == current:
            return None
        current = current.parent


def _config_at(directory: Path) -> dict[str, object] | None:
    dedicated = directory / ".scripture-verify.toml"
    if dedicated.is_file():
        return _normalize(parse_toml(dedicated.read_text(encoding="utf-8")))
    pyproject = directory / "pyproject.toml"
    if not pyproject.is_file():
        return None
    parsed = parse_toml(pyproject.read_text(encoding="utf-8"))
    tool = parsed.get("tool")
    if not isinstance(tool, dict):
        return None
    section = tool.get("scripture-verify")
    if isinstance(section, dict) and section:
        return _normalize(section)
    return None


def load_project_config(start: Path | None = None) -> dict[str, object]:
    """Return the nearest project config, not searching above the git root."""

    current = (start or Path.cwd()).resolve()
    boundary = _git_root(current)
    while True:
        found = _config_at(current)
        if found is not None:
            return found
        if boundary is not None and current == boundary:
            break
        if current.parent == current:
            break
        current = current.parent
    return {}
