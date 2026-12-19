"""Run the scripture, Sefaria, and Strong's verifiers over files."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from scripture_verify.cache import ResultCache
from scripture_verify.compliance import check_compliance
from scripture_verify.models import ERROR, WARNING, AuditReport, Finding, default_dimensions
from scripture_verify.sefaria import SefariaClient, check_sefaria
from scripture_verify.strongs import check_strongs, load_lexicon

TEXT_SUFFIXES = {".md", ".markdown", ".txt", ".text", ".json"}
SKIP_DIRS = {
    ".git",
    ".hg",
    ".svn",
    "__pycache__",
    "node_modules",
    ".venv",
    "venv",
    "dist",
    ".mypy_cache",
    ".pytest_cache",
}
MAX_BYTES = 8_000_000


@dataclass
class AuditOptions:
    """Switches for ``audit_path``."""

    scripture: bool = True
    sefaria: bool = True
    strongs: bool = True
    offline: bool = False
    strict: bool = False
    max_verses: int | None = None
    max_percent: float | None = None
    require_copyright: bool | None = None
    profile: str | None = None
    lexicon: Path | None = None
    cache: ResultCache | None = None
    timeout: float = 12.0
    min_interval: float = 0.4


def iter_inputs(path: Path) -> list[Path]:
    """Return the files an audit should read."""

    if path.is_file():
        return [path]
    found: list[Path] = []
    for directory, dirnames, filenames in os.walk(path):
        dirnames[:] = sorted(name for name in dirnames if name not in SKIP_DIRS and not name.startswith("."))
        for name in sorted(filenames):
            if name.startswith("."):
                continue
            candidate = Path(directory) / name
            if candidate.suffix.lower() in TEXT_SUFFIXES:
                found.append(candidate)
    return found


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _compute_dimensions(report: AuditReport, options: AuditOptions) -> dict[str, str]:
    dims = default_dimensions()

    if options.scripture or options.sefaria:
        ref_errors = [
            f for f in report.findings
            if f.severity == ERROR and f.code in {"SV101", "SV102", "SV401"}
        ]
        dims["reference_exists"] = "fail" if ref_errors else "pass"

    if options.scripture:
        perm_errors = [
            f for f in report.findings
            if f.severity == ERROR and f.code in {"SV501", "SV502", "SV503", "SV505"}
        ]
        perm_warns = [
            f for f in report.findings
            if f.severity == WARNING and f.code == "SV504"
        ]
        if perm_errors:
            dims["permissions_status"] = "fail"
        elif perm_warns:
            dims["permissions_status"] = "warn"
        else:
            dims["permissions_status"] = "pass"
        # Quotation text-match against an edition corpus is not performed in bounds/quota mode
        dims["quotation_match"] = "not_checked"

    if options.strongs:
        lex_errors = [
            f for f in report.findings
            if f.severity == ERROR and f.code in {"SV301", "SV302", "SV304"}
        ]
        dims["lexical_occurrence"] = "fail" if lex_errors else "pass"

    if options.sefaria:
        unavail = [f for f in report.findings if f.code == "SV403"]
        if unavail:
            dims["source_availability"] = "unavailable"
        elif options.offline:
            dims["source_availability"] = "offline_snapshot"
        else:
            dims["source_availability"] = "available"

    return dims


def audit_path(path: Path, options: AuditOptions | None = None) -> AuditReport:
    """Audit a file or directory and return the combined report."""

    options = options or AuditOptions()
    files = iter_inputs(path)
    report = AuditReport(files=[str(item) for item in files])
    if path.is_dir() and not files:
        report.findings.append(
            Finding(
                verifier="audit",
                severity=WARNING,
                code="SV701",
                message=f"No Markdown, text, or JSON files were found in {path}.",
                path=str(path),
            )
        )
        report.dimensions = _compute_dimensions(report, options)
        return report

    lexicon = load_lexicon(options.lexicon) if options.strongs else None
    client = None
    if options.sefaria:
        client = SefariaClient(
            cache=options.cache,
            offline=options.offline,
            timeout=options.timeout,
            min_interval=options.min_interval,
        )
    for item in files:
        label = str(item)
        try:
            if item.stat().st_size > MAX_BYTES:
                report.findings.append(
                    Finding(
                        verifier="audit",
                        severity=WARNING,
                        code="SV701",
                        message=f"Skipped {label} because it is larger than {MAX_BYTES} bytes.",
                        path=label,
                    )
                )
                continue
            text = _read(item)
        except (OSError, UnicodeError) as exc:
            report.findings.append(
                Finding(
                    verifier="audit",
                    severity=WARNING,
                    code="SV701",
                    message=f"Could not read {label}: {exc}",
                    path=label,
                )
            )
            continue
        if options.scripture:
            compliance = check_compliance(
                text,
                label,
                max_verses=options.max_verses,
                max_percent=options.max_percent,
                require_copyright=options.require_copyright,
                profile=options.profile,
            )
            report.compliance.append(compliance)
            report.findings.extend(compliance.findings)
        if options.sefaria and client is not None:
            report.findings.extend(check_sefaria(text, label, client))
        if options.strongs and lexicon is not None:
            report.findings.extend(check_strongs(text, label, lexicon))
    if options.cache is not None:
        options.cache.save()
    report.dimensions = _compute_dimensions(report, options)
    return report
