"""Shared result types for the verifiers and the CLI."""

from __future__ import annotations

from dataclasses import dataclass, field

from scripture_verify.version import __version__

ERROR = "error"
WARNING = "warning"
INFO = "info"


@dataclass
class Finding:
    """One issue or note produced by a verifier."""

    verifier: str
    severity: str
    message: str
    path: str | None = None
    line: int | None = None
    column: int | None = None
    ref: str | None = None
    url: str | None = None
    details: dict = field(default_factory=dict)
    code: str = ""

    def to_dict(self) -> dict:
        payload = {
            "code": self.code,
            "verifier": self.verifier,
            "severity": self.severity,
            "message": self.message,
            "path": self.path,
            "line": self.line,
            "column": self.column,
            "ref": self.ref,
            "url": self.url,
            "details": self.details,
        }
        from scripture_verify.diagnostics import get_rule

        rule = get_rule(self.code)
        if rule is not None and rule.fix_hint:
            payload["fix_hint"] = rule.fix_hint
        if self.details.get("suppressed"):
            payload["suppressed"] = True
        return payload

    @property
    def location(self) -> str:
        if not self.path:
            return ""
        if self.line:
            return f"{self.path}:{self.line}"
        return self.path


@dataclass
class ComplianceReport:
    """Quotation-limit figures for one file."""

    path: str
    citation_count: int
    verse_occurrences: int
    unique_verses: int
    scripture_words: int
    prose_words: int
    total_words: int
    scripture_percent: float
    copyright_notice: bool
    max_verses: int
    max_percent: float
    over_verse_limit: bool
    over_percent_limit: bool
    missing_copyright: bool
    citations: list[dict] = field(default_factory=list)
    findings: list[Finding] = field(default_factory=list)
    profile: dict | None = None
    max_book_percent: float | None = None
    over_book_limit: bool = False
    book_shares: list[dict] = field(default_factory=list)

    def to_dict(self) -> dict:
        payload = {
            "path": self.path,
            "citation_count": self.citation_count,
            "verse_occurrences": self.verse_occurrences,
            "unique_verses": self.unique_verses,
            "scripture_words": self.scripture_words,
            "prose_words": self.prose_words,
            "total_words": self.total_words,
            "scripture_percent": self.scripture_percent,
            "copyright_notice": self.copyright_notice,
            "max_verses": self.max_verses,
            "max_percent": self.max_percent,
            "over_verse_limit": self.over_verse_limit,
            "over_percent_limit": self.over_percent_limit,
            "missing_copyright": self.missing_copyright,
            "max_book_percent": self.max_book_percent,
            "over_book_limit": self.over_book_limit,
            "book_shares": self.book_shares,
            "citations": self.citations,
        }
        if self.profile is not None:
            payload["profile"] = self.profile
        return payload


def default_dimensions() -> dict[str, str]:
    return {
        "reference_exists": "not_checked",
        "quotation_match": "not_checked",
        "lexical_occurrence": "not_checked",
        "permissions_status": "not_checked",
        "source_availability": "not_checked",
    }


@dataclass
class AuditReport:
    """Combined result of every enabled verifier."""

    files: list[str]
    findings: list[Finding] = field(default_factory=list)
    compliance: list[ComplianceReport] = field(default_factory=list)
    dimensions: dict[str, str] = field(default_factory=default_dimensions)
    file_dimensions: list[dict] = field(default_factory=list)
    attested_dimensions: dict[str, str] | None = None
    observed_dimensions: dict[str, str] | None = None
    effective_dimensions: dict[str, str] | None = None
    dimension_counts: dict[str, dict[str, int]] = field(default_factory=dict)
    dimension_pointers: dict[str, list[str]] = field(default_factory=dict)
    suppressed_findings: list[Finding] = field(default_factory=list)

    def count(self, severity: str) -> int:
        return sum(1 for finding in self.findings if finding.severity == severity)

    @property
    def error_count(self) -> int:
        return self.count(ERROR)

    @property
    def warning_count(self) -> int:
        return self.count(WARNING)

    @property
    def info_count(self) -> int:
        return self.count(INFO)

    def to_dict(self) -> dict:
        observed = dict(self.observed_dimensions) if self.observed_dimensions is not None else dict(self.dimensions)
        effective = dict(self.effective_dimensions) if self.effective_dimensions is not None else dict(self.dimensions)
        payload = {
            "version": __version__,
            "files": self.files,
            "dimensions": dict(self.dimensions),
            "observed_dimensions": observed,
            "effective_dimensions": effective,
            "summary": {
                "errors": self.error_count,
                "warnings": self.warning_count,
                "infos": self.info_count,
            },
            "compliance": [item.to_dict() for item in self.compliance],
            "findings": [item.to_dict() for item in self.findings],
        }
        if self.dimension_pointers:
            payload["dimension_pointers"] = {
                key: list(values) for key, values in self.dimension_pointers.items()
            }
        if self.dimension_counts:
            payload["dimension_counts"] = {
                key: {
                    "raw_findings_count": int(counts.get("raw_findings_count", 0)),
                    "suppressed_findings_count": int(counts.get("suppressed_findings_count", 0)),
                    "active_findings_count": int(counts.get("active_findings_count", 0)),
                }
                for key, counts in self.dimension_counts.items()
            }
        if self.suppressed_findings:
            payload["suppressed_findings"] = [item.to_dict() for item in self.suppressed_findings]
        if self.attested_dimensions is not None:
            payload["attested_dimensions"] = dict(self.attested_dimensions)
        if self.file_dimensions:
            rendered = []
            for item in self.file_dimensions:
                entry = {"path": item.get("path", ""), "dimensions": dict(item.get("dimensions", {}))}
                attested = item.get("attested_dimensions")
                if isinstance(attested, dict):
                    entry["attested_dimensions"] = dict(attested)
                rendered.append(entry)
            payload["file_dimensions"] = rendered
        return payload
