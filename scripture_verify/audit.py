"""Run the scripture, Sefaria, and Strong's verifiers over files."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from scripture_verify.cache import ResultCache
from scripture_verify.compliance import check_compliance
from scripture_verify.diagnostics import (
    LEXICAL_ERROR_CODES,
    PERMISSION_ERROR_CODES,
    PERMISSION_WARNING_CODES,
    REFERENCE_ERROR_CODES,
)
from scripture_verify.models import WARNING, AuditReport, Finding, default_dimensions
from scripture_verify.textutil import read_utf8_bounded
from scripture_verify.sefaria import SefariaClient, check_sefaria, load_sefaria_lock
from scripture_verify.strongs import check_strongs, load_lexicon
from scripture_verify.suppress import apply_suppressions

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
MAX_TOTAL_BYTES = 32_000_000
MAX_FILES = 10_000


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
    versification: str = "auto"
    lock: Path | None = None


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
    return read_utf8_bounded(path, MAX_BYTES)


def _compute_dimensions(report: AuditReport, options: AuditOptions) -> dict[str, str]:
    dims = default_dimensions()

    if options.scripture or options.sefaria:
        ref_errors = [
            f for f in report.findings
            if f.severity == "error" and f.code in REFERENCE_ERROR_CODES
        ]
        dims["reference_exists"] = "fail" if ref_errors else "pass"

    if options.scripture:
        perm_errors = [
            f for f in report.findings
            if f.severity == "error" and f.code in PERMISSION_ERROR_CODES
        ]
        perm_warns = [
            f for f in report.findings
            if f.severity == "warning" and f.code in PERMISSION_WARNING_CODES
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
            if f.severity == "error" and f.code in LEXICAL_ERROR_CODES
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


def audit_paths(paths: list[Path], options: AuditOptions | None = None) -> AuditReport:
    """Audit one or more files or directories and return the combined report."""

    options = options or AuditOptions()
    files: list[Path] = []
    seen: set[Path] = set()
    empty_dirs: list[Path] = []
    truncated = False
    for path in paths:
        found = iter_inputs(path)
        if path.is_dir() and not found:
            empty_dirs.append(path)
        for item in found:
            if len(files) >= MAX_FILES:
                truncated = True
                break
            try:
                key = item.resolve()
            except OSError:
                key = item
            if key in seen:
                continue
            seen.add(key)
            files.append(item)
        if truncated:
            break
    report = AuditReport(files=[str(item) for item in files])
    if truncated:
        report.findings.append(
            Finding(
                verifier="audit",
                severity=WARNING,
                code="SV701",
                message=(
                    f"Stopped after {MAX_FILES} files because the audit file-count budget was reached."
                ),
                path=str(paths[0]) if paths else None,
            )
        )
    for directory in empty_dirs:
        report.findings.append(
            Finding(
                verifier="audit",
                severity=WARNING,
                code="SV701",
                message=f"No Markdown, text, or JSON files were found in {directory}.",
                path=str(directory),
            )
        )
    if empty_dirs and not files:
        report.dimensions = _compute_dimensions(report, options)
        return report

    lexicon = load_lexicon(options.lexicon) if options.strongs else None
    client = None
    lock_entries = None
    if options.lock is not None:
        if not options.lock.is_file():
            raise ValueError(f"lockfile not found: {options.lock}")
        lock_entries = load_sefaria_lock(options.lock)
    if options.sefaria:
        client = SefariaClient(
            cache=options.cache,
            offline=options.offline,
            timeout=options.timeout,
            min_interval=options.min_interval,
            lock=lock_entries,
        )
    total_bytes = 0
    for item in files:
        label = str(item)
        try:
            size = item.stat().st_size
            if size > MAX_BYTES:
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
            if total_bytes + size > MAX_TOTAL_BYTES:
                report.findings.append(
                    Finding(
                        verifier="audit",
                        severity=WARNING,
                        code="SV701",
                        message=(
                            f"Stopped before {label} because the audit reached the "
                            f"{MAX_TOTAL_BYTES} byte budget."
                        ),
                        path=label,
                    )
                )
                break
            text = _read(item)
            total_bytes += size
        except (OSError, UnicodeError, ValueError) as exc:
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
        file_findings: list[Finding] = []
        if options.scripture:
            compliance = check_compliance(
                text,
                label,
                max_verses=options.max_verses,
                max_percent=options.max_percent,
                require_copyright=options.require_copyright,
                profile=options.profile,
                versification=options.versification,
            )
            compliance.findings = apply_suppressions(compliance.findings, text)
            report.compliance.append(compliance)
            file_findings.extend(compliance.findings)
        if options.sefaria and client is not None:
            file_findings.extend(apply_suppressions(check_sefaria(text, label, client), text))
        if options.strongs and lexicon is not None:
            file_findings.extend(apply_suppressions(check_strongs(text, label, lexicon), text))
        report.findings.extend(file_findings)
    if options.cache is not None:
        options.cache.save()
    report.dimensions = _compute_dimensions(report, options)
    return report


def audit_path(path: Path, options: AuditOptions | None = None) -> AuditReport:
    """Audit a file or directory and return the combined report."""

    return audit_paths([path], options)
