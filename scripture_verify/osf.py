"""Open Study Format (OSF v1) JSON Schema 2020-12 loader, hasher, and validator."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from scripture_verify.jcs import JcsError, canonical_dumps
from scripture_verify.models import ERROR, INFO, WARNING, AuditReport, Finding, default_dimensions
from scripture_verify.textutil import read_utf8_bounded

_DATA_SCHEMA = Path(__file__).resolve().parent / "data" / "osf_v1_schema.json"
_REPO_SCHEMA = Path(__file__).resolve().parents[1] / "osf" / "v1" / "schema.json"

# Portable OSF documents stay within 5,000,000 UTF-8 bytes and this nesting depth.
OSF_MAX_BYTES = 5_000_000
OSF_MAX_DEPTH = 32

# Reference field -> the top-level collection whose ``id`` values may satisfy it.
_REF_FIELDS = {
    "topic_id": "topics",
    "topic_ids": "topics",
    "passage_ids": "passages",
    "word_bridge_ids": "word_studies",
    "rabbinic_ids": "rabbinic_notes",
    "parallel_ids": "ancient_parallels",
    "location_ids": "locations",
}

HASH_FIX = "scripture-verify osf hash --write"


def load_osf_schema() -> dict:
    """Load the bundled OSF v1 JSON Schema 2020-12 document."""
    schema_path = _DATA_SCHEMA if _DATA_SCHEMA.exists() else _REPO_SCHEMA
    return json.loads(schema_path.read_text(encoding="utf-8"))


def _hash_payload(study: dict) -> dict:
    return {
        key: value
        for key, value in study.items()
        if key not in {"content_hash", "evidence"}
    }


def compute_content_hash(study: dict) -> str:
    """SHA-256 over the RFC 8785 canonical form, excluding ``content_hash`` and ``evidence``."""

    encoded = canonical_dumps(_hash_payload(study)).encode("utf-8")
    return "sha256:" + hashlib.sha256(encoded).hexdigest()


def compute_legacy_content_hash(study: dict) -> str | None:
    """Pre-2.3.0 hash (``json.dumps`` with sorted keys). ``None`` when it cannot be encoded."""

    try:
        encoded = json.dumps(
            _hash_payload(study),
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
        ).encode("utf-8")
    except (UnicodeEncodeError, TypeError, ValueError):
        return None
    return "sha256:" + hashlib.sha256(encoded).hexdigest()


def _schema_findings(data: dict, path: str) -> list[Finding]:
    """Validate with JSON Schema 2020-12. Missing ``jsonschema`` is a hard error."""

    schema = load_osf_schema()
    try:
        from jsonschema import Draft202012Validator  # type: ignore[import-untyped]
    except ImportError:
        return [
            Finding(
                verifier="osf",
                severity=ERROR,
                code="SV601",
                message=(
                    "jsonschema is required to validate OSF documents and is not installed. "
                    "Validation fails closed and does not fall back to a weaker field check."
                ),
                path=path,
                details={"schema_path": "<root>"},
            )
        ]
    validator = Draft202012Validator(schema)
    findings: list[Finding] = []
    errors = sorted(validator.iter_errors(data), key=lambda err: list(err.path))
    for err in errors:
        loc = ".".join(str(part) for part in err.path) or "<root>"
        findings.append(
            Finding(
                verifier="osf",
                severity=ERROR,
                code="SV601",
                message=f"OSF schema error at {loc}: {err.message}",
                path=path,
                details={"schema_path": loc},
            )
        )
    return findings


def _pointer_token(token: str) -> str:
    return token.replace("~", "~0").replace("/", "~1")


def _pointer(base: str, token: str) -> str:
    return f"{base}/{_pointer_token(token)}"


def max_container_depth(text: str) -> int:
    """Maximum ``{`` / ``[`` nesting in JSON text, ignoring braces inside strings."""

    depth = 0
    maximum = 0
    in_string = False
    escaped = False
    for char in text:
        if in_string:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                in_string = False
            continue
        if char == '"':
            in_string = True
        elif char in "{[":
            depth += 1
            if depth > maximum:
                maximum = depth
        elif char in "}]" and depth:
            depth -= 1
    return maximum


def exceeds_depth(node: object, limit: int = OSF_MAX_DEPTH, depth: int = 1) -> bool:
    """Return whether ``node`` nests containers deeper than ``limit``."""

    if depth > limit:
        return True
    if isinstance(node, dict):
        return any(exceeds_depth(value, limit, depth + 1) for value in node.values())
    if isinstance(node, list):
        return any(exceeds_depth(item, limit, depth + 1) for item in node)
    return False


def _bounded_json_int(text: str) -> int:
    digits = text[1:] if text.startswith("-") else text
    if len(digits) > 20:
        raise ValueError("integer exceeds the portable JSON range")
    return int(text)


def dimensions_from_study(data: object) -> dict[str, str]:
    """Copy declared evidence dimensions, leaving missing keys at ``not_checked``.

    These values are file claims. They are not the verifier's own dimensions.
    """

    dims = default_dimensions()
    if isinstance(data, dict) and isinstance(data.get("evidence"), dict):
        ev_dims = data["evidence"].get("dimensions")
        if isinstance(ev_dims, dict):
            for key in dims:
                value = ev_dims.get(key)
                if isinstance(value, str):
                    dims[key] = value
    return dims


def _collection_ids(data: dict, key: str) -> set[str]:
    items = data.get(key)
    found: set[str] = set()
    if not isinstance(items, list):
        return found
    for item in items:
        if isinstance(item, dict) and isinstance(item.get("id"), str):
            found.add(item["id"])
    return found


def _lint_references(data: dict, path: str) -> list[Finding]:
    """SV604 duplicate ids anywhere, then SV603 typed collection references.

    ``topic_id`` / ``topic_ids`` must name a ``topics`` id, ``passage_ids`` a
    ``passages`` id, and the other reference lists their own collections. A hit
    in a different collection is still SV603. The location is a JSON Pointer.
    """

    found: list[tuple[str, str]] = []

    def walk_ids(node: object, pointer: str) -> None:
        if isinstance(node, dict):
            ident = node.get("id")
            if isinstance(ident, str):
                found.append((ident, pointer or "/"))
            for key, value in node.items():
                walk_ids(value, _pointer(pointer, key))
        elif isinstance(node, list):
            for index, value in enumerate(node):
                walk_ids(value, f"{pointer}/{index}")

    walk_ids(data, "")
    findings: list[Finding] = []
    seen: dict[str, str] = {}
    for ident, loc in found:
        previous = seen.get(ident)
        if previous is not None:
            findings.append(
                Finding(
                    verifier="osf",
                    severity=ERROR,
                    code="SV604",
                    message=f"Duplicate OSF id {ident!r} at {loc} (first seen at {previous}).",
                    path=path,
                    details={"id": ident, "location": loc, "pointer": loc, "first": previous},
                )
            )
            continue
        seen[ident] = loc

    collections = {name: _collection_ids(data, name) for name in set(_REF_FIELDS.values())}

    def dangling(field: str, ident: str, pointer: str) -> None:
        collection = _REF_FIELDS[field]
        if ident in collections[collection]:
            return
        findings.append(
            Finding(
                verifier="osf",
                severity=ERROR,
                code="SV603",
                message=(
                    f"Dangling {field} {ident!r} at {pointer}; "
                    f"expected an id in the {collection} collection."
                ),
                path=path,
                details={
                    "id": ident,
                    "location": pointer,
                    "pointer": pointer,
                    "field": field,
                    "collection": collection,
                },
            )
        )

    def walk_refs(node: object, pointer: str) -> None:
        if isinstance(node, dict):
            for key, value in node.items():
                child = _pointer(pointer, key)
                if key in _REF_FIELDS:
                    if key == "topic_id" and isinstance(value, str):
                        dangling(key, value, child)
                    elif isinstance(value, list):
                        for index, item in enumerate(value):
                            if isinstance(item, str):
                                dangling(key, item, f"{child}/{index}")
                    else:
                        walk_refs(value, child)
                else:
                    walk_refs(value, child)
        elif isinstance(node, list):
            for index, value in enumerate(node):
                walk_refs(value, f"{pointer}/{index}")

    walk_refs(data, "")
    return findings


def _portability_finding(data: object, path: str) -> Finding | None:
    try:
        canonical_dumps(data)
    except JcsError as exc:
        return Finding(
            verifier="osf",
            severity=ERROR,
            code="SV605",
            message=f"Non-portable JSON value: {exc}",
            path=path,
            details={"reason": str(exc)},
        )
    return None


def validate_osf_data(
    data: object,
    *,
    path: str = "<memory>",
    verify_hash: bool = False,
) -> list[Finding]:
    """Validate an OSF v1 study object against JSON Schema 2020-12 and optional content_hash."""
    findings: list[Finding] = []
    if not isinstance(data, dict):
        return [
            Finding(
                verifier="osf",
                severity=ERROR,
                code="SV601",
                message="OSF document root must be a JSON object.",
                path=path,
            )
        ]
    if exceeds_depth(data, OSF_MAX_DEPTH):
        return [
            Finding(
                verifier="osf",
                severity=ERROR,
                code="SV601",
                message=f"OSF document exceeds the nesting limit of {OSF_MAX_DEPTH}.",
                path=path,
            )
        ]
    try:
        encoded_size = len(json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
    except UnicodeEncodeError:
        encoded_size = 0
    if encoded_size > OSF_MAX_BYTES:
        return [
            Finding(
                verifier="osf",
                severity=ERROR,
                code="SV601",
                message=f"OSF document exceeds the {OSF_MAX_BYTES} byte limit.",
                path=path,
            )
        ]

    findings.extend(_schema_findings(data, path))
    portable = _portability_finding(data, path)
    if portable is not None:
        findings.append(portable)
    findings.extend(_lint_references(data, path))

    if verify_hash and isinstance(data.get("content_hash"), str) and portable is None:
        try:
            expected = compute_content_hash(data)
        except JcsError as exc:
            findings.append(
                Finding(
                    verifier="osf",
                    severity=ERROR,
                    code="SV605",
                    message=f"Non-portable JSON value: {exc}",
                    path=path,
                    details={"reason": str(exc)},
                )
            )
        else:
            actual = data["content_hash"]
            if actual != expected:
                legacy = compute_legacy_content_hash(data)
                if legacy is not None and actual == legacy:
                    findings.append(
                        Finding(
                            verifier="osf",
                            severity=WARNING,
                            code="SV606",
                            message=(
                                "OSF content_hash matches the legacy canonical JSON hash, not RFC 8785. "
                                f"Fix: {HASH_FIX} {path}"
                            ),
                            path=path,
                            details={"expected": expected, "actual": actual, "legacy": legacy},
                        )
                    )
                else:
                    findings.append(
                        Finding(
                            verifier="osf",
                            severity=ERROR,
                            code="SV602",
                            message=f"OSF content_hash mismatch: expected {expected}, found {actual}.",
                            path=path,
                            details={"expected": expected, "actual": actual},
                        )
                    )

    if not any(finding.severity == ERROR for finding in findings) and not findings:
        findings.append(
            Finding(
                verifier="osf",
                severity=INFO,
                code="SV601",
                message=f"Valid OSF v1 study: {data.get('id', '<unknown>')} ({len(data.get('passages', []))} passages).",
                path=path,
            )
        )
    return findings


def _osf_read_error(path: Path, *, code: str, message: str) -> AuditReport:
    return AuditReport(
        files=[str(path)],
        findings=[
            Finding(
                verifier="osf",
                severity=ERROR,
                code=code,
                message=message,
                path=str(path),
            )
        ],
        dimensions=default_dimensions(),
    )


def _attested_dimensions(data: object) -> dict[str, str] | None:
    if not isinstance(data, dict) or not isinstance(data.get("evidence"), dict):
        return None
    claimed = data["evidence"].get("dimensions")
    if not isinstance(claimed, dict):
        return None
    return dimensions_from_study(data)


def validate_osf_file(path: Path, *, verify_hash: bool = False) -> AuditReport:
    """Read and validate an OSF v1 JSON file, returning an AuditReport.

    ``dimensions`` records only what this verifier checked. File-supplied
    ``evidence.dimensions`` are returned separately as ``attested_dimensions``.
    """
    try:
        text = read_utf8_bounded(path, OSF_MAX_BYTES)
    except UnicodeError as exc:
        return _osf_read_error(path, code="SV605", message=f"Could not decode OSF JSON file {path}: {exc}")
    except ValueError as exc:
        return _osf_read_error(path, code="SV601", message=f"Could not parse OSF JSON file {path}: {exc}")
    except OSError as exc:
        return _osf_read_error(path, code="SV601", message=f"Could not parse OSF JSON file {path}: {exc}")
    if max_container_depth(text) > OSF_MAX_DEPTH:
        return _osf_read_error(
            path,
            code="SV605",
            message=f"OSF document exceeds the nesting limit of {OSF_MAX_DEPTH}.",
        )
    try:
        raw = json.loads(text, parse_int=_bounded_json_int)
    except RecursionError as exc:
        return _osf_read_error(path, code="SV605", message=f"OSF JSON is too deep to validate: {exc}")
    except json.JSONDecodeError as exc:
        return _osf_read_error(path, code="SV601", message=f"Could not parse OSF JSON file {path}: {exc}")
    except ValueError as exc:
        return _osf_read_error(path, code="SV605", message=f"Non-portable JSON value: {exc}")

    try:
        findings = validate_osf_data(raw, path=str(path), verify_hash=verify_hash)
    except RecursionError as exc:
        return _osf_read_error(path, code="SV605", message=f"OSF JSON is too deep to validate: {exc}")
    except ValueError as exc:
        return _osf_read_error(path, code="SV605", message=f"Non-portable JSON value: {exc}")
    return AuditReport(
        files=[str(path)],
        findings=findings,
        dimensions=default_dimensions(),
        attested_dimensions=_attested_dimensions(raw),
    )
