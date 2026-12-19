"""Read-only stdio Model Context Protocol (MCP) server for scripture-verify.

Exposes four deterministic, read-only tools:
- verify_references
- check_publisher_compliance
- validate_osf_study
- lookup_sefaria_cached

Runs over JSON-RPC 2.0 stdio with zero external runtime dependencies beyond
scripture-verify itself.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

from scripture_verify.compliance import check_compliance
from scripture_verify.diagnostics import (
    LEXICAL_ERROR_CODES,
    PERMISSION_ERROR_CODES,
    PERMISSION_WARNING_CODES,
    REFERENCE_ERROR_CODES,
)
from scripture_verify.models import ERROR, WARNING
from scripture_verify.osf import (
    OSF_MAX_BYTES,
    OSF_MAX_DEPTH,
    dimensions_from_study,
    exceeds_depth,
    max_container_depth,
    validate_osf_data,
    validate_osf_file,
)
from scripture_verify.profiles import PROFILES, get_profile
from scripture_verify.sefaria import SefariaClient, check_sefaria
from scripture_verify.strongs import check_strongs, load_lexicon
from scripture_verify.textutil import configure_utf8_stdio, read_utf8_bounded, write_stdout
from scripture_verify.version import __version__

MAX_OSF_BYTES = OSF_MAX_BYTES
MAX_TEXT_CHARS = 2_000_000
MAX_RPC_CHARS = 12_000_000
_ALLOW_DIRS: list[Path] | None = None


class InputError(ValueError):
    """Tool arguments failed the published MCP input contract."""

SERVER_INFO = {
    "name": "scripture-verify",
    "version": __version__,
}

PROTOCOL_VERSION = "2025-06-18"

def set_allow_dirs(paths: list[Path]) -> None:
    """Restrict ``validate_osf_study`` file reads to these directories."""

    global _ALLOW_DIRS
    _ALLOW_DIRS = list(paths) if paths else [Path.cwd()]


def allow_dirs() -> list[Path]:
    return list(_ALLOW_DIRS) if _ALLOW_DIRS is not None else [Path.cwd()]


def resolve_osf_path(raw: str, roots: list[Path] | None = None) -> Path:
    """Resolve an OSF path inside ``roots``, accepting only ``.json`` files up to 5 MB."""

    path = Path(raw)
    if path.suffix.lower() != ".json":
        raise InputError("OSF path must be a .json file.")
    resolved = path.resolve()
    permitted = roots if roots is not None else allow_dirs()
    allowed = False
    for root in permitted:
        try:
            resolved.relative_to(root.resolve())
        except ValueError:
            continue
        allowed = True
        break
    if not allowed:
        raise InputError(f"OSF path is outside the allowed directories: {resolved}")
    if not resolved.is_file():
        raise InputError(f"OSF path not found: {resolved}")
    if resolved.stat().st_size > MAX_OSF_BYTES:
        raise InputError("OSF file exceeds the 5 MB limit.")
    return resolved

TOOLS: list[dict[str, Any]] = [
    {
        "name": "verify_references",
        "description": (
            "Verify Scripture citations, Hebrew/English versification offsets, Strong's numbers, "
            "and rabbinic citations in a text passage. Returns separate verification dimensions "
            "and stable diagnostic codes (SV101-SV701)."
        ),
        "inputSchema": {
            "type": "object",
            "required": ["text"],
            "properties": {
                "text": {"type": "string", "description": "Markdown or plain text to verify."},
                "offline": {"type": "boolean", "default": True, "description": "Use bundled offline Sefaria snapshot only (default: true)."},
                "profile": {
                    "type": "string",
                    "enum": sorted(PROFILES),
                    "description": "Optional dated publisher profile for quotation compliance.",
                },
            },
        },
        "annotations": {"readOnlyHint": True, "destructiveHint": False, "idempotentHint": True},
        "outputSchema": {
            "type": "object",
            "required": ["dimensions", "compliance", "findings"],
            "properties": {
                "dimensions": {"type": "object"},
                "compliance": {"type": "object"},
                "findings": {"type": "array"},
            },
        },
    },
    {
        "name": "check_publisher_compliance",
        "description": (
            "Evaluate scripture quotation counts, word percentage, copyright notice, and AI-use "
            "restrictions against a dated publisher profile (lockman-nasb, crossway-esv-2025, "
            "biblica-niv, tyndale-nlt, thomas-nelson-nkjv), including each profile's single-book rule."
        ),
        "inputSchema": {
            "type": "object",
            "required": ["text", "profile"],
            "properties": {
                "text": {"type": "string", "description": "Manuscript text to evaluate."},
                "profile": {
                    "type": "string",
                    "enum": sorted(PROFILES),
                    "description": "Dated publisher quotation profile ID.",
                },
            },
        },
        "annotations": {"readOnlyHint": True, "destructiveHint": False, "idempotentHint": True},
        "outputSchema": {
            "type": "object",
            "required": ["profile", "compliant", "report", "findings"],
            "properties": {
                "profile": {"type": "object"},
                "compliant": {"type": "boolean"},
                "report": {"type": "object"},
                "findings": {"type": "array"},
            },
        },
    },
    {
        "name": "validate_osf_study",
        "description": (
            "Validate an Open Study Format (OSF v1) JSON study object or file path against "
            "the JSON Schema 2020-12 specification and optionally verify its SHA-256 content_hash."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "study": {"type": "object", "description": "Inline OSF v1 JSON study object."},
                "path": {
                    "type": "string",
                    "description": "Local .json path inside an allowed directory (default: the working directory), at most 5 MB.",
                },
                "verify_hash": {"type": "boolean", "default": False, "description": "Verify content_hash matches canonical JSON."},
            },
        },
        "outputSchema": {
            "type": "object",
            "required": ["valid", "error_count", "dimensions", "findings"],
            "properties": {
                "valid": {"type": "boolean"},
                "error_count": {"type": "integer"},
                "findings": {"type": "array"},
                "dimensions": {"type": "object"},
            },
        },
        "annotations": {"readOnlyHint": True, "destructiveHint": False, "idempotentHint": True},
    },
    {
        "name": "lookup_sefaria_cached",
        "description": (
            "Look up a rabbinic citation (Talmud, Midrash, Rashi, Mishneh Torah) against the "
            "bundled offline Sefaria snapshot and optional local cache without making network calls."
        ),
        "inputSchema": {
            "type": "object",
            "required": ["ref"],
            "properties": {
                "ref": {"type": "string", "description": "Rabbinic citation, e.g. 'Chullin 91a' or 'Pirkei Avot 1:1'."},
            },
        },
        "outputSchema": {
            "type": "object",
            "required": ["query", "status"],
            "properties": {
                "query": {"type": "string"},
                "status": {"type": "string"},
                "canonical": {"type": ["string", "null"]},
                "url": {"type": ["string", "null"]},
                "snippet": {"type": ["string", "null"]},
                "message": {"type": "string"},
            },
        },
        "annotations": {"readOnlyHint": True, "destructiveHint": False, "idempotentHint": True},
    },
]


def _compile_input_validators() -> dict[str, Any]:
    """Compile each declared input schema once. Validation fails closed without jsonschema."""

    from jsonschema.validators import Draft202012Validator

    compiled: dict[str, Any] = {}
    for tool in TOOLS:
        schema = tool["inputSchema"]
        Draft202012Validator.check_schema(schema)
        compiled[tool["name"]] = Draft202012Validator(schema)
    return compiled


_INPUT_VALIDATORS = _compile_input_validators()


def _validate_arguments(name: str, arguments: object) -> dict[str, Any]:
    if not isinstance(arguments, dict):
        raise InputError("Tool arguments must be a JSON object.")
    validator = _INPUT_VALIDATORS.get(name)
    if validator is None:
        raise InputError(f"Unknown tool: {name}")
    errors = sorted(validator.iter_errors(arguments), key=lambda err: list(err.absolute_path))
    if errors:
        err = errors[0]
        location = "/" + "/".join(str(part) for part in err.absolute_path) if err.absolute_path else "/"
        raise InputError(f"Invalid arguments for {name} at {location}: {err.message}")
    for key, value in arguments.items():
        if isinstance(value, str) and len(value) > MAX_TEXT_CHARS:
            raise InputError(f"{name}.{key} exceeds the {MAX_TEXT_CHARS} character limit.")
    return arguments


def _study_within_budget(study: object) -> None:
    if exceeds_depth(study, OSF_MAX_DEPTH):
        raise InputError(f"OSF study exceeds the nesting limit of {OSF_MAX_DEPTH}.")
    try:
        size = len(json.dumps(study, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
    except (TypeError, ValueError, UnicodeEncodeError):
        return
    if size > MAX_OSF_BYTES:
        raise InputError(f"OSF study exceeds the {MAX_OSF_BYTES} byte limit.")


def _osf_report(findings, dimensions: dict[str, str]) -> dict[str, Any]:
    errors = [finding for finding in findings if finding.severity == ERROR]
    return {
        "valid": len(errors) == 0,
        "error_count": len(errors),
        "dimensions": dimensions,
        "findings": [finding.to_dict() for finding in findings],
    }


def handle_tool_call(name: str, arguments: dict[str, Any]) -> dict[str, Any]:
    """Execute a read-only MCP tool call and return structured JSON output."""
    arguments = _validate_arguments(name, arguments)
    if name == "verify_references":
        text = str(arguments.get("text", ""))
        offline = bool(arguments.get("offline", True))
        profile = arguments.get("profile")
        comp = check_compliance(text, "<mcp>", profile=profile)
        client = SefariaClient(offline=offline)
        sef_findings = check_sefaria(text, "<mcp>", client)
        lex_findings = check_strongs(text, "<mcp>", load_lexicon())
        all_findings = [*comp.findings, *sef_findings, *lex_findings]
        ref_errors = any(f.severity == ERROR and f.code in REFERENCE_ERROR_CODES for f in all_findings)
        lex_errors = any(f.severity == ERROR and f.code in LEXICAL_ERROR_CODES for f in all_findings)
        perm_errors = any(f.severity == ERROR and f.code in PERMISSION_ERROR_CODES for f in all_findings)
        perm_warns = any(f.severity == WARNING and f.code in PERMISSION_WARNING_CODES for f in all_findings)
        unavail = any(f.code == "SV403" for f in all_findings)
        return {
            "dimensions": {
                "reference_exists": "fail" if ref_errors else "pass",
                "quotation_match": "not_checked",
                "lexical_occurrence": "fail" if lex_errors else "pass",
                "permissions_status": "fail" if perm_errors else ("warn" if perm_warns else "pass"),
                "source_availability": "unavailable" if unavail else ("offline_snapshot" if offline else "available"),
            },
            "compliance": comp.to_dict(),
            "findings": [f.to_dict() for f in all_findings],
        }

    if name == "check_publisher_compliance":
        text = str(arguments.get("text", ""))
        profile_id = str(arguments.get("profile", "lockman-nasb"))
        prof = get_profile(profile_id)
        comp = check_compliance(text, "<mcp>", profile=prof)
        return {
            "profile": prof.to_dict(),
            "compliant": not (
                comp.over_verse_limit
                or comp.over_percent_limit
                or comp.over_book_limit
                or comp.missing_copyright
            ),
            "report": comp.to_dict(),
            "findings": [f.to_dict() for f in comp.findings],
        }

    if name == "validate_osf_study":
        verify_hash = bool(arguments.get("verify_hash", False))
        has_study = "study" in arguments and arguments.get("study") is not None
        has_path = bool(arguments.get("path"))
        if has_study == has_path:
            raise InputError("Provide exactly one of 'study' or 'path'.")
        if has_study:
            study = arguments["study"]
            _study_within_budget(study)
            findings = validate_osf_data(study, path="<mcp>", verify_hash=verify_hash)
            return _osf_report(findings, dimensions_from_study(study))
        osf_path = resolve_osf_path(str(arguments["path"]))
        try:
            text = read_utf8_bounded(osf_path, MAX_OSF_BYTES)
        except (OSError, UnicodeError, ValueError) as exc:
            raise InputError(str(exc)) from exc
        if max_container_depth(text) > OSF_MAX_DEPTH:
            raise InputError(f"OSF study exceeds the nesting limit of {OSF_MAX_DEPTH}.")
        report = validate_osf_file(osf_path, verify_hash=verify_hash)
        return _osf_report(report.findings, report.dimensions)

    if name == "lookup_sefaria_cached":
        ref = str(arguments.get("ref", "")).strip()
        if not ref:
            raise InputError("'ref' is required.")
        client = SefariaClient(offline=True)
        result = client.lookup(ref)
        return result.to_dict()

    raise InputError(f"Unknown tool: {name}")


def handle_jsonrpc_message(message: dict[str, Any]) -> dict[str, Any] | None:
    """Process one JSON-RPC 2.0 MCP message and return the response (or None for notifications)."""
    method = message.get("method")
    msg_id = message.get("id")
    params = message.get("params") or {}

    if method == "notifications/initialized" or msg_id is None:
        return None

    if method == "initialize":
        return {
            "jsonrpc": "2.0",
            "id": msg_id,
            "result": {
                "protocolVersion": PROTOCOL_VERSION,
                "capabilities": {"tools": {}},
                "serverInfo": SERVER_INFO,
            },
        }

    if method == "tools/list":
        return {
            "jsonrpc": "2.0",
            "id": msg_id,
            "result": {"tools": TOOLS},
        }

    if method == "tools/call":
        tool_name = params.get("name", "")
        arguments = params.get("arguments") or {}
        known = {tool["name"] for tool in TOOLS}
        if tool_name not in known:
            return {
                "jsonrpc": "2.0",
                "id": msg_id,
                "error": {"code": -32602, "message": f"Unknown tool: {tool_name}"},
            }
        try:
            data = handle_tool_call(tool_name, arguments)
            return {
                "jsonrpc": "2.0",
                "id": msg_id,
                "result": {
                    "content": [{"type": "text", "text": json.dumps(data, indent=2, ensure_ascii=False)}],
                    "structuredContent": data,
                    "isError": False,
                },
            }
        except InputError as exc:
            return {
                "jsonrpc": "2.0",
                "id": msg_id,
                "error": {"code": -32602, "message": str(exc)},
            }
        except Exception as exc:
            return {
                "jsonrpc": "2.0",
                "id": msg_id,
                "result": {
                    "content": [{"type": "text", "text": str(exc)}],
                    "isError": True,
                },
            }

    return {
        "jsonrpc": "2.0",
        "id": msg_id,
        "error": {"code": -32601, "message": f"Method not found: {method}"},
    }


def main() -> int:
    """Run the stdio MCP JSON-RPC loop."""
    configure_utf8_stdio()
    for raw_line in sys.stdin:
        line = raw_line.strip()
        if not line:
            continue
        if len(line) > MAX_RPC_CHARS:
            write_stdout(
                json.dumps(
                    {
                        "jsonrpc": "2.0",
                        "id": None,
                        "error": {
                            "code": -32600,
                            "message": f"Request exceeds the {MAX_RPC_CHARS} character limit.",
                        },
                    },
                    ensure_ascii=False,
                )
                + "\n"
            )
            continue
        try:
            msg = json.loads(line)
        except json.JSONDecodeError as exc:
            resp = {
                "jsonrpc": "2.0",
                "id": None,
                "error": {"code": -32700, "message": f"Parse error: {exc}"},
            }
            write_stdout(json.dumps(resp, ensure_ascii=False) + "\n")
            continue
        response = handle_jsonrpc_message(msg)
        if response is not None:
            write_stdout(json.dumps(response, ensure_ascii=False) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
