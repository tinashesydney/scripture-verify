"""Open Study Format (OSF v1) JSON Schema 2020-12 loader, hasher, and validator."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from scripture_verify.models import ERROR, INFO, AuditReport, Finding, default_dimensions

_DATA_SCHEMA = Path(__file__).resolve().parent / "data" / "osf_v1_schema.json"
_REPO_SCHEMA = Path(__file__).resolve().parents[1] / "osf" / "v1" / "schema.json"

REQUIRED_TOP_LEVEL = (
    "osf_version",
    "id",
    "title",
    "sources",
    "evidence",
    "rights",
    "passages",
    "word_studies",
    "rabbinic_notes",
    "content_hash",
)


def load_osf_schema() -> dict:
    """Load the bundled OSF v1 JSON Schema 2020-12 document."""
    schema_path = _DATA_SCHEMA if _DATA_SCHEMA.exists() else _REPO_SCHEMA
    return json.loads(schema_path.read_text(encoding="utf-8"))


def compute_content_hash(study: dict) -> str:
    """Compute canonical SHA-256 hash over study content (excluding content_hash and evidence)."""
    canonical_payload = {
        key: value
        for key, value in study.items()
        if key not in {"content_hash", "evidence"}
    }
    encoded = json.dumps(
        canonical_payload,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    ).encode("utf-8")
    return "sha256:" + hashlib.sha256(encoded).hexdigest()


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

    schema = load_osf_schema()
    try:
        from jsonschema import Draft202012Validator  # type: ignore[import-untyped]

        validator = Draft202012Validator(schema)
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
    except ImportError:
        for key in REQUIRED_TOP_LEVEL:
            if key not in data:
                findings.append(
                    Finding(
                        verifier="osf",
                        severity=ERROR,
                        code="SV601",
                        message=f"Missing required OSF field: {key}",
                        path=path,
                        details={"schema_path": key},
                    )
                )
        if data.get("osf_version") != "1.0":
            findings.append(
                Finding(
                    verifier="osf",
                    severity=ERROR,
                    code="SV601",
                    message=f"Unsupported osf_version {data.get('osf_version')!r}; expected '1.0'.",
                    path=path,
                    details={"schema_path": "osf_version"},
                )
            )

    if verify_hash and isinstance(data.get("content_hash"), str):
        expected = compute_content_hash(data)
        actual = data["content_hash"]
        if actual != expected:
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

    if not findings:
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
