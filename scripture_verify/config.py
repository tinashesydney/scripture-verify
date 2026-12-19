"""Project configuration for scripture-verify.

``[tool.scripture-verify]`` in ``pyproject.toml`` and a root table in
``.scripture-verify.toml`` are read while walking from the working directory
up to the git repository root. The nearer file wins. A dedicated
``.scripture-verify.toml`` wins over ``pyproject.toml`` in the same directory.
Command-line flags replace these defaults.

``write`` cannot be set here. ``osf hash --write`` stays a command-line flag
so a project file cannot rewrite a study by itself. An explicit ``--strict``
also beats a project ``fail-on`` value; that precedence is applied by the CLI.
"""

from __future__ import annotations

from pathlib import Path

try:
    import tomllib
except ModuleNotFoundError:  # Python 3.10
    import tomli as tomllib  # type: ignore[no-redef]

_PATH_KEYS = {"cache", "lexicon", "lock", "output"}
_BOOL_KEYS = {
    "strict",
    "verbose",
    "offline",
    "no_cache",
    "no_scripture",
    "no_sefaria",
    "no_strongs",
    "require_copyright",
    "verify_hash",
}
_INT_KEYS = {"max_verses"}
_FLOAT_KEYS = {"max_percent", "timeout", "min_interval"}
_CHOICES = {
    "fail_on": {"error", "warning", "never"},
    "format": {"text", "json", "markdown", "sarif"},
    "versification": {"english", "mt", "auto"},
}
_FORBIDDEN = {"write"}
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


def parse_toml(text: str) -> dict:
    """Parse a project TOML document. ``#`` inside a quoted string is preserved."""

    try:
        loaded = tomllib.loads(text)
    except tomllib.TOMLDecodeError as exc:
        raise ValueError(f"Could not parse project config: {exc}") from exc
    if not isinstance(loaded, dict):
        raise ValueError("project config must be a TOML table")
    return loaded


def _expect_bool(name: str, value: object) -> bool:
    if not isinstance(value, bool):
        raise ValueError(f"project config {name} must be a boolean")
    return value


def _normalize(table: dict) -> dict[str, object]:
    from scripture_verify.profiles import PROFILES

    allowed = _BOOL_KEYS | _INT_KEYS | _FLOAT_KEYS | set(_CHOICES) | _PATH_KEYS | {"profile"}
    normalized: dict[str, object] = {}
    for key, value in table.items():
        name = _KEY_ALIASES.get(str(key), str(key).replace("-", "_"))
        if name in _FORBIDDEN:
            raise ValueError(
                f"project config cannot set {key!r}; pass --write on the command line to rewrite a file"
            )
        if name not in allowed:
            raise ValueError(f"unknown project config key {key!r}")
        if name in _BOOL_KEYS:
            normalized[name] = _expect_bool(name, value)
            continue
        if name in _INT_KEYS:
            if isinstance(value, bool) or not isinstance(value, int):
                raise ValueError(f"project config {name} must be an integer")
            normalized[name] = value
            continue
        if name in _FLOAT_KEYS:
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise ValueError(f"project config {name} must be a number")
            normalized[name] = float(value)
            continue
        if name in _CHOICES:
            if not isinstance(value, str) or value not in _CHOICES[name]:
                choices = ", ".join(sorted(_CHOICES[name]))
                raise ValueError(f"project config {name} must be one of: {choices}")
            normalized[name] = value
            continue
        if name == "profile":
            if not isinstance(value, str) or value not in PROFILES:
                raise ValueError(
                    "project config profile must be one of: " + ", ".join(sorted(PROFILES))
                )
            normalized[name] = value
            continue
        if name in _PATH_KEYS:
            if not isinstance(value, str):
                raise ValueError(f"project config {name} must be a string path")
            normalized[name] = Path(value).expanduser()
            continue
        raise ValueError(f"unknown project config key {key!r}")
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
