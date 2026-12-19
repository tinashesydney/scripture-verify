"""Run the scripture, Sefaria, and Strong's verifiers over files."""

from __future__ import annotations

import os
import stat
from dataclasses import dataclass
from pathlib import Path

from scripture_verify.cache import ResultCache
from scripture_verify.compliance import check_compliance
from scripture_verify.diagnostics import (
    DIAGNOSTICS,
    LEXICAL_ERROR_CODES,
    LEXICAL_WARNING_CODES,
    PERMISSION_ERROR_CODES,
    PERMISSION_WARNING_CODES,
    REFERENCE_ERROR_CODES,
)
from scripture_verify.models import WARNING, AuditReport, Finding, default_dimensions
from scripture_verify.sefaria import SefariaClient, check_sefaria, load_sefaria_lock
from scripture_verify.strongs import check_strongs, load_lexicon
from scripture_verify.suppress import partition_suppressions, suppression_diagnostics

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


def _mode(path: Path) -> int | None:
    try:
        return os.lstat(path).st_mode
    except OSError:
        return None


def iter_inputs(path: Path) -> list[Path]:
    """Return regular files an audit should read.

    Symlinks and special files are not followed. An explicit path that is not
    a real directory or a regular file raises ``ValueError`` (CLI exit 3).
    """

    mode = _mode(path)
    if mode is None:
        return []
    if stat.S_ISLNK(mode) or not (stat.S_ISREG(mode) or stat.S_ISDIR(mode)):
        raise ValueError(f"{path} is not a regular file or directory.")
    if stat.S_ISREG(mode):
        return [path]
    found: list[Path] = []
    for directory, dirnames, filenames in os.walk(path, followlinks=False):
        kept: list[str] = []
        for name in sorted(dirnames):
            if name in SKIP_DIRS or name.startswith("."):
                continue
            child_mode = _mode(Path(directory) / name)
            if child_mode is not None and stat.S_ISDIR(child_mode) and not stat.S_ISLNK(child_mode):
                kept.append(name)
        dirnames[:] = kept
        for name in sorted(filenames):
            if name.startswith("."):
                continue
            candidate = Path(directory) / name
            if candidate.suffix.lower() not in TEXT_SUFFIXES:
                continue
            child_mode = _mode(candidate)
            if child_mode is not None and stat.S_ISREG(child_mode):
                found.append(candidate)
    return found


def _read(path: Path) -> str:
    """Read a regular file without following a symlink swapped in after the walk."""

    flags = os.O_RDONLY
    flags |= getattr(os, "O_NOFOLLOW", 0)
    descriptor = os.open(path, flags)
    try:
        info = os.fstat(descriptor)
        if not stat.S_ISREG(info.st_mode):
            raise ValueError(f"{path} is not a regular file.")
        with os.fdopen(descriptor, "rb") as handle:
            descriptor = -1
            blob = handle.read(MAX_BYTES + 1)
    finally:
        if descriptor >= 0:
            os.close(descriptor)
    if len(blob) > MAX_BYTES:
        raise ValueError(f"{path} exceeds the {MAX_BYTES} byte limit.")
    return blob.decode("utf-8")


def _empty_dimension_counts() -> dict[str, dict[str, int]]:
    return {
        key: {
            "raw_findings_count": 0,
            "suppressed_findings_count": 0,
            "active_findings_count": 0,
        }
        for key in default_dimensions()
    }


def _count_dimensions(findings: list[Finding], field: str, counts: dict[str, dict[str, int]]) -> None:
    for finding in findings:
        rule = DIAGNOSTICS.get(finding.code)
        if rule is None or rule.category not in counts:
            continue
        counts[rule.category][field] += 1


def derive_dimensions(
    findings: list[Finding],
    *,
    scripture: bool = True,
    sefaria: bool = True,
    strongs: bool = True,
    offline: bool = False,
    permissions: bool | None = None,
) -> dict[str, str]:
    """Score each verification dimension from ``findings`` alone.

    A dimension that was not asked to run, or that had nothing to look up,
    stays ``not_checked``. ``permissions`` defaults to ``scripture`` because a
    manuscript compliance check is what can establish publisher permissions.
    Pass ``permissions=False`` when scripture references were parsed but no
    publisher assessment ran, including ``osf verify``. Offline mode does not
    by itself mean ``offline_snapshot``: that value requires a snapshot hit
    (``SV402``). A lock miss (``SV404``) with no snapshot hit stays
    ``not_checked``. ``quotation_match`` stays ``not_checked`` because bounds
    mode does not compare quotation text with an edition corpus.
    """

    dims = default_dimensions()
    assess_permissions = scripture if permissions is None else permissions

    if scripture or sefaria:
        ref_errors = [
            finding
            for finding in findings
            if finding.severity == "error" and finding.code in REFERENCE_ERROR_CODES
        ]
        dims["reference_exists"] = "fail" if ref_errors else "pass"

    if assess_permissions:
        perm_errors = [
            finding
            for finding in findings
            if finding.severity == "error" and finding.code in PERMISSION_ERROR_CODES
        ]
        perm_warns = [
            finding
            for finding in findings
            if finding.severity == "warning" and finding.code in PERMISSION_WARNING_CODES
        ]
        if perm_errors:
            dims["permissions_status"] = "fail"
        elif perm_warns:
            dims["permissions_status"] = "warn"
        else:
            dims["permissions_status"] = "pass"
        dims["quotation_match"] = "not_checked"
    elif scripture:
        dims["quotation_match"] = "not_checked"

    if strongs:
        lex_errors = [
            finding
            for finding in findings
            if finding.severity == "error" and finding.code in LEXICAL_ERROR_CODES
        ]
        lex_warns = [
            finding
            for finding in findings
            if finding.severity == "warning" and finding.code in LEXICAL_WARNING_CODES
        ]
        if lex_errors:
            dims["lexical_occurrence"] = "fail"
        elif lex_warns:
            dims["lexical_occurrence"] = "warn"
        else:
            dims["lexical_occurrence"] = "pass"

    if sefaria:
        verified = any(finding.code == "SV402" for finding in findings)
        unavailable = any(finding.code == "SV403" for finding in findings)
        if unavailable:
            dims["source_availability"] = "unavailable"
        elif verified:
            dims["source_availability"] = "offline_snapshot" if offline else "available"
        else:
            dims["source_availability"] = "not_checked"

    return dims


verification_dimensions = derive_dimensions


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
        # Nothing was read, so no dimension can pass.
        untouched = default_dimensions()
        report.observed_dimensions = untouched
        report.effective_dimensions = dict(untouched)
        report.dimensions = dict(untouched)
        report.dimension_counts = _empty_dimension_counts()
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
    raw_findings: list[Finding] = []
    suppressed_findings: list[Finding] = []
    assessed_scripture = False
    assessed_sefaria = False
    assessed_strongs = False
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
        produced: list[Finding] = []
        compliance = None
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
            assessed_scripture = True
            produced.extend(compliance.findings)
            report.compliance.append(compliance)
        if options.sefaria and client is not None:
            produced.extend(check_sefaria(text, label, client))
            assessed_sefaria = True
        if options.strongs and lexicon is not None:
            produced.extend(check_strongs(text, label, lexicon))
            assessed_strongs = True
        file_active, file_suppressed = partition_suppressions(produced, text)
        file_active.extend(suppression_diagnostics(text, produced, label))
        if compliance is not None:
            active_ids = {id(item) for item in file_active}
            compliance.findings = [item for item in compliance.findings if id(item) in active_ids]
        raw_findings.extend(produced)
        suppressed_findings.extend(file_suppressed)
        report.findings.extend(file_active)
    if options.cache is not None:
        options.cache.save()
    counts = _empty_dimension_counts()
    _count_dimensions(raw_findings, "raw_findings_count", counts)
    _count_dimensions(suppressed_findings, "suppressed_findings_count", counts)
    _count_dimensions(report.findings, "active_findings_count", counts)
    def scored(findings: list[Finding]) -> dict[str, str]:
        return derive_dimensions(
            findings,
            scripture=assessed_scripture,
            sefaria=assessed_sefaria,
            strongs=assessed_strongs,
            offline=options.offline,
        )

    report.observed_dimensions = scored(raw_findings)
    report.effective_dimensions = scored(report.findings)
    report.dimensions = dict(report.effective_dimensions)
    report.dimension_counts = counts
    report.suppressed_findings = suppressed_findings
    return report


def audit_path(path: Path, options: AuditOptions | None = None) -> AuditReport:
    """Audit a file or directory and return the combined report."""

    return audit_paths([path], options)
