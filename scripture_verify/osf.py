"""Open Study Format (OSF v1) JSON Schema 2020-12 loader, hasher, and validator."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from scripture_verify.jcs import JcsError, canonical_dumps
from scripture_verify.models import ERROR, INFO, WARNING, AuditReport, Finding, default_dimensions

_DATA_SCHEMA = Path(__file__).resolve().parent / "data" / "osf_v1_schema.json"
_REPO_SCHEMA = Path(__file__).resolve().parents[1] / "osf" / "v1" / "schema.json"

_REF_LISTS = frozenset(
    {
        "topic_ids",
        "passage_ids",
        "location_ids",
        "word_bridge_ids",
        "rabbinic_ids",
        "parallel_ids",
    }
)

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


def _lint_references(data: dict, path: str) -> list[Finding]:
    """SV603 dangling id references and SV604 duplicate ids."""

    found: list[tuple[str, str]] = []

    def walk_ids(node: object, loc: str) -> None:
        if isinstance(node, dict):
            ident = node.get("id")
            if isinstance(ident, str):
                found.append((ident, loc))
            for key, value in node.items():
                walk_ids(value, f"{loc}.{key}")
        elif isinstance(node, list):
            for index, value in enumerate(node):
                walk_ids(value, f"{loc}[{index}]")

    walk_ids(data, "<root>")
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
                    details={"id": ident, "location": loc, "first": previous},
                )
            )
            continue
        seen[ident] = loc

    def walk_refs(node: object, loc: str) -> None:
        if isinstance(node, dict):
            for key, value in node.items():
                child = f"{loc}.{key}"
                if key == "topic_id" and isinstance(value, str) and value not in seen:
                    findings.append(
                        Finding(
                            verifier="osf",
                            severity=ERROR,
                            code="SV603",
                            message=f"Dangling topic_id {value!r} at {child}.",
                            path=path,
                            details={"id": value, "location": child},
                        )
                    )
                elif key in _REF_LISTS and isinstance(value, list):
                    for index, item in enumerate(value):
                        if isinstance(item, str) and item not in seen:
                            findings.append(
                                Finding(
                                    verifier="osf",
                                    severity=ERROR,
                                    code="SV603",
                                    message=f"Dangling {key} reference {item!r} at {child}[{index}].",
                                    path=path,
                                    details={"id": item, "location": f"{child}[{index}]"},
                                )
                            )
                else:
                    walk_refs(value, child)
        elif isinstance(node, list):
            for index, value in enumerate(node):
                walk_refs(value, f"{loc}[{index}]")

    walk_refs(data, "<root>")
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


def validate_osf_file(path: Path, *, verify_hash: bool = False) -> AuditReport:
    """Read and validate an OSF v1 JSON file, returning an AuditReport."""
    dims = default_dimensions()
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except UnicodeError as exc:
        return AuditReport(
            files=[str(path)],
            findings=[
                Finding(
                    verifier="osf",
                    severity=ERROR,
                    code="SV605",
                    message=f"Could not decode OSF JSON file {path}: {exc}",
                    path=str(path),
                )
            ],
            dimensions=dims,
        )
    except (OSError, json.JSONDecodeError) as exc:
        return AuditReport(
            files=[str(path)],
            findings=[
                Finding(
                    verifier="osf",
                    severity=ERROR,
                    code="SV601",
                    message=f"Could not parse OSF JSON file {path}: {exc}",
                    path=str(path),
                )
            ],
            dimensions=dims,
        )

    findings = validate_osf_data(raw, path=str(path), verify_hash=verify_hash)
    if isinstance(raw, dict) and isinstance(raw.get("evidence"), dict):
        ev_dims = raw["evidence"].get("dimensions")
        if isinstance(ev_dims, dict):
            for key in dims:
                if key in ev_dims and isinstance(ev_dims[key], str):
                    dims[key] = ev_dims[key]
    return AuditReport(files=[str(path)], findings=findings, dimensions=dims)
