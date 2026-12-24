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

from scripture_verify.audit import derive_dimensions
from scripture_verify.compliance import check_compliance
from scripture_verify.models import ERROR
from scripture_verify.osf import (
    OSF_MAX_BYTES,
    OSF_MAX_DEPTH,
    describe_evidence,
    exceeds_depth,
    max_container_depth,
    validate_osf_data,
    validate_osf_file,
)
from scripture_verify.suppress import partition_suppressions, suppression_diagnostics
from scripture_verify.profiles import PROFILES, get_profile
from scripture_verify.sefaria import SefariaClient, check_sefaria
from scripture_verify.strongs import check_strongs, load_lexicon
from scripture_verify.textutil import configure_utf8_stdio, read_utf8_bounded, write_stdout
from scripture_verify.version import __version__

MAX_OSF_BYTES = OSF_MAX_BYTES
MAX_TEXT_CHARS = 2_000_000
MAX_LINE_BYTES = 8_000_000
_ALLOW_DIRS: list[Path] | None = None
_ALLOW_NETWORK = False


class InputError(ValueError):
    """Tool arguments failed the published MCP input contract."""

SERVER_INFO = {
    "name": "scripture-verify",
    "version": __version__,
}

PROTOCOL_VERSION = "2025-06-18"

_ANNOTATION_KEYS = ("readOnlyHint", "destructiveHint", "idempotentHint", "openWorldHint")


def _dump_tool_annotations(model: object) -> dict[str, Any]:
    """Serialize MCP SDK ToolAnnotations with protocol camelCase keys."""

    dump = getattr(model, "model_dump", None)
    if callable(dump):
        payload = dump(by_alias=True, exclude_none=True)
    else:
        payload = model.dict(by_alias=True, exclude_none=True)  # type: ignore[attr-defined]
    return dict(payload)


def tool_annotations(*, open_world: bool) -> dict[str, bool]:
    """Return explicit read-only MCP hints for one registered tool.

    Uses ``mcp.types.ToolAnnotations`` when the optional ``mcp`` package is
    installed (2.x ``model_dump`` or 1.x ``dict``). The stdio server itself
    does not require that package.
    """

    hints = {
        "readOnlyHint": True,
        "destructiveHint": False,
        "idempotentHint": True,
        "openWorldHint": bool(open_world),
    }
    try:
        from mcp.types import ToolAnnotations
    except ImportError:
        return hints
    dumped = _dump_tool_annotations(
        ToolAnnotations(
            readOnlyHint=True,
            destructiveHint=False,
            idempotentHint=True,
            openWorldHint=bool(open_world),
        )
    )
    return {key: bool(dumped[key]) for key in _ANNOTATION_KEYS}


def set_allow_network(enabled: bool) -> None:
    """Permit ``verify_references`` to leave the offline snapshot."""

    global _ALLOW_NETWORK
    _ALLOW_NETWORK = bool(enabled)


def set_allow_dirs(paths: list[Path]) -> None:
    """Restrict ``validate_osf_study`` file reads to these directories."""

    global _ALLOW_DIRS
    _ALLOW_DIRS = list(paths) if paths else [Path.cwd()]


def allow_dirs() -> list[Path]:
    return list(_ALLOW_DIRS) if _ALLOW_DIRS is not None else [Path.cwd()]


def resolve_osf_path(raw: str, roots: list[Path] | None = None) -> Path:
    """Resolve an OSF path inside ``roots``, accepting only ``.json`` files up to 5 MB."""

    if raw.startswith("\\") or raw.startswith("//"):
        raise InputError("OSF path is not allowed.")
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
        "annotations": tool_annotations(open_world=True),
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
        "annotations": tool_annotations(open_world=False),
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
        "annotations": tool_annotations(open_world=False),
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
        "annotations": tool_annotations(open_world=False),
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


def _osf_report(findings, attested: dict[str, str] | None) -> dict[str, Any]:
    from scripture_verify.models import default_dimensions

    errors = [finding for finding in findings if finding.severity == ERROR]
    payload: dict[str, Any] = {
        "valid": len(errors) == 0,
        "error_count": len(errors),
        "dimensions": default_dimensions(),
        "findings": [finding.to_dict() for finding in findings],
    }
    if attested is not None:
        payload["attested_dimensions"] = attested
    return payload


def handle_tool_call(name: str, arguments: dict[str, Any]) -> dict[str, Any]:
    """Execute a read-only MCP tool call and return structured JSON output."""
    arguments = _validate_arguments(name, arguments)
    if name == "verify_references":
        text = str(arguments.get("text", ""))
        offline = True if not _ALLOW_NETWORK else bool(arguments.get("offline", True))
        profile = arguments.get("profile")
        comp = check_compliance(text, "<mcp>", profile=profile)
        client = SefariaClient(offline=offline)
        sef_findings = check_sefaria(text, "<mcp>", client)
        lex_findings = check_strongs(text, "<mcp>", load_lexicon())
        raw_findings = [*comp.findings, *sef_findings, *lex_findings]
        active, suppressed = partition_suppressions(raw_findings, text)
        active.extend(suppression_diagnostics(text, raw_findings, "<mcp>"))
        active_ids = {id(finding) for finding in active}
        comp.findings = [finding for finding in comp.findings if id(finding) in active_ids]
        observed = derive_dimensions(raw_findings, scripture=True, sefaria=True, strongs=True, offline=offline)
        effective = derive_dimensions(active, scripture=True, sefaria=True, strongs=True, offline=offline)
        return {
            "dimensions": effective,
            "observed_dimensions": observed,
            "effective_dimensions": effective,
            "compliance": comp.to_dict(),
            "findings": [finding.to_dict() for finding in active],
            "suppressed_findings": [finding.to_dict() for finding in suppressed],
        }

    if name == "check_publisher_compliance":
        text = str(arguments.get("text", ""))
        profile_id = str(arguments.get("profile", "lockman-nasb"))
        prof = get_profile(profile_id)
        comp = check_compliance(text, "<mcp>", profile=prof)
        raw_findings = list(comp.findings)
        active, suppressed = partition_suppressions(raw_findings, text)
        active.extend(suppression_diagnostics(text, raw_findings, "<mcp>"))
        kept = {id(finding) for finding in active}
        comp.findings = [finding for finding in raw_findings if id(finding) in kept]
        return {
            "profile": prof.to_dict(),
            "compliant": not (
                comp.over_verse_limit
                or comp.over_percent_limit
                or comp.over_book_limit
                or comp.missing_copyright
            ),
            "report": comp.to_dict(),
            "findings": [finding.to_dict() for finding in active],
            "suppressed_findings": [finding.to_dict() for finding in suppressed],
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
            attested, _evidence_findings = describe_evidence(study, "<mcp>")
            return _osf_report(findings, attested)
        osf_path = resolve_osf_path(str(arguments["path"]))
        try:
            text = read_utf8_bounded(osf_path, MAX_OSF_BYTES)
        except (OSError, UnicodeError, ValueError) as exc:
            raise InputError(str(exc)) from exc
        if max_container_depth(text) > OSF_MAX_DEPTH:
            raise InputError(f"OSF study exceeds the nesting limit of {OSF_MAX_DEPTH}.")
        report = validate_osf_file(osf_path, verify_hash=verify_hash)
        return _osf_report(report.findings, report.attested_dimensions)

    if name == "lookup_sefaria_cached":
        ref = str(arguments.get("ref", "")).strip()
        if not ref:
            raise InputError("'ref' is required.")
        client = SefariaClient(offline=True)
        result = client.lookup(ref)
        return result.to_dict()

    raise InputError(f"Unknown tool: {name}")


def _rpc(payload: dict[str, Any]) -> dict[str, Any]:
    return payload


def _invalid_request(msg_id: Any, message: str) -> dict[str, Any]:
    return _rpc({"jsonrpc": "2.0", "id": msg_id, "error": {"code": -32600, "message": message}})


def handle_jsonrpc_message(message: Any) -> dict[str, Any] | None:
    """Process one JSON-RPC 2.0 MCP message and return the response (or None for notifications)."""
    if not isinstance(message, dict):
        return _invalid_request(None, "Invalid Request: message must be a JSON object.")
    method = message.get("method")
    msg_id = message.get("id")
    if "params" in message and message["params"] is not None and not isinstance(message["params"], dict):
        return _invalid_request(msg_id, "Invalid Request: params must be an object.")
    params = message.get("params")
    if not isinstance(params, dict):
        params = {}

    if method == "notifications/initialized" or msg_id is None:
        return None

    if method == "ping":
        return _rpc({"jsonrpc": "2.0", "id": msg_id, "result": {}})

    if method == "initialize":
        return _rpc(
            {
                "jsonrpc": "2.0",
                "id": msg_id,
                "result": {
                    "protocolVersion": PROTOCOL_VERSION,
                    "capabilities": {"tools": {}},
                    "serverInfo": SERVER_INFO,
                },
            }
        )

    if method == "tools/list":
        return _rpc({"jsonrpc": "2.0", "id": msg_id, "result": {"tools": TOOLS}})

    if method == "tools/call":
        tool_name = params.get("name", "")
        if not isinstance(tool_name, str):
            return _invalid_request(msg_id, "Invalid Request: tool name must be a string.")
        if "arguments" in params and not isinstance(params.get("arguments"), dict):
            return _invalid_request(msg_id, "Invalid Request: arguments must be an object.")
        arguments = params.get("arguments")
        if not isinstance(arguments, dict):
            arguments = {}
        known = {tool["name"] for tool in TOOLS}
        if tool_name not in known:
            return _rpc(
                {
                    "jsonrpc": "2.0",
                    "id": msg_id,
                    "error": {"code": -32602, "message": f"Unknown tool: {tool_name}"},
                }
            )
        try:
            data = handle_tool_call(tool_name, arguments)
            return _rpc(
                {
                    "jsonrpc": "2.0",
                    "id": msg_id,
                    "result": {
                        "content": [{"type": "text", "text": json.dumps(data, indent=2, ensure_ascii=True)}],
                        "structuredContent": data,
                        "isError": False,
                    },
                }
            )
        except InputError as exc:
            return _rpc({"jsonrpc": "2.0", "id": msg_id, "error": {"code": -32602, "message": str(exc)}})
        except Exception as exc:
            return _rpc(
                {
                    "jsonrpc": "2.0",
                    "id": msg_id,
                    "result": {"content": [{"type": "text", "text": str(exc)}], "isError": True},
                }
            )

    return _rpc(
        {"jsonrpc": "2.0", "id": msg_id, "error": {"code": -32601, "message": f"Method not found: {method}"}}
    )


def _dump_message(payload: dict[str, Any]) -> str:
    try:
        return json.dumps(payload, ensure_ascii=True)
    except (ValueError, UnicodeError, RecursionError):
        return json.dumps(
            {
                "jsonrpc": "2.0",
                "id": None,
                "error": {"code": -32603, "message": "Response could not be serialized."},
            },
            ensure_ascii=True,
        )


def _bounded_int(text: str) -> int:
    digits = text[1:] if text.startswith("-") else text
    if len(digits) > 20:
        raise ValueError("integer is too large")
    return int(text)


def _no_duplicate_keys(pairs: list[tuple[str, object]]) -> dict:
    obj: dict = {}
    for key, value in pairs:
        if key in obj:
            raise ValueError(f"Duplicate JSON object key {key!r}.")
        obj[key] = value
    return obj


def parse_mcp_message(line: str) -> object:
    """Parse one JSON-RPC line, rejecting duplicate keys at every object."""

    return json.loads(line, parse_int=_bounded_int, object_pairs_hook=_no_duplicate_keys)


def main() -> int:
    """Run the stdio MCP JSON-RPC loop."""
    configure_utf8_stdio()
    stream = sys.stdin.buffer
    while True:
        try:
            blob = stream.readline(MAX_LINE_BYTES + 1)
        except (OSError, ValueError):
            break
        if not blob:
            break
        if len(blob) > MAX_LINE_BYTES:
            if not blob.endswith(b"\n"):
                while True:
                    extra = stream.readline(65536)
                    if not extra or extra.endswith(b"\n"):
                        break
            write_stdout(
                _dump_message(
                    _invalid_request(None, f"Request exceeds the {MAX_LINE_BYTES} byte limit.")
                )
                + "\n"
            )
            continue
        try:
            line = blob.decode("utf-8").strip()
        except UnicodeError as exc:
            write_stdout(
                _dump_message({"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": f"Parse error: {exc}"}})
                + "\n"
            )
            continue
        if not line:
            continue
        if max_container_depth(line) > 64:
            write_stdout(
                _dump_message(
                    {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Parse error: JSON is too deep."}}
                )
                + "\n"
            )
            continue
        try:
            msg = parse_mcp_message(line)
        except (json.JSONDecodeError, ValueError, RecursionError, UnicodeError) as exc:
            write_stdout(
                _dump_message({"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": f"Parse error: {exc}"}})
                + "\n"
            )
            continue
        try:
            response = handle_jsonrpc_message(msg)
        except Exception:
            response = {
                "jsonrpc": "2.0",
                "id": msg.get("id") if isinstance(msg, dict) else None,
                "error": {"code": -32603, "message": "Internal error"},
            }
        if response is not None:
            write_stdout(_dump_message(response) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
