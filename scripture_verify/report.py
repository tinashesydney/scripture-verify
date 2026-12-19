"""Render audit reports as Rich terminal text, JSON, Markdown, or SARIF 2.1.0."""

from __future__ import annotations

import hashlib
import html
import json
import re
from pathlib import Path
from urllib.parse import quote

from rich.console import Console
from rich.markup import escape as escape_markup
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

from scripture_verify.diagnostics import DIAGNOSTICS, DiagnosticRule, help_uri
from scripture_verify.models import ERROR, INFO, WARNING, AuditReport, Finding
from scripture_verify.textutil import write_stdout
from scripture_verify.version import __version__

_SEVERITY_STYLE = {
    ERROR: "bold red",
    WARNING: "yellow",
    INFO: "cyan",
}

_SARIF_LEVEL = {
    ERROR: "error",
    WARNING: "warning",
    INFO: "note",
}


def _utf8_safe(text: str) -> str:
    """Drop lone surrogates so a report can be encoded as UTF-8."""

    return str(text).encode("utf-8", errors="backslashreplace").decode("utf-8")


def _markdown_cell(text: str) -> str:
    safe = _utf8_safe(text).replace("\r", " ").replace("\n", " ")
    escaped = html.escape(safe, quote=True).replace("|", "\\|").replace("`", "&#96;")
    return escaped


def render_json(report: AuditReport) -> str:
    return json.dumps(report.to_dict(), indent=2, ensure_ascii=False) + "\n"


def _rule_texts(rule: DiagnosticRule) -> tuple[str, str]:
    full = rule.full_description or rule.short_description
    help_text = rule.help_text or (
        f"{rule.code} ({rule.name}) is reported at {rule.default_level} "
        f"in the {rule.category} category. {rule.short_description}"
    )
    if rule.fix_hint:
        help_text = f"{help_text} Fix: {rule.fix_hint}"
    return full, help_text


def _dimension_properties(report: AuditReport) -> dict:
    observed = report.observed_dimensions if report.observed_dimensions is not None else report.dimensions
    effective = report.effective_dimensions if report.effective_dimensions is not None else report.dimensions
    properties: dict = {
        "dimensions": dict(report.dimensions),
        "observed_dimensions": dict(observed),
        "effective_dimensions": dict(effective),
    }
    if report.dimension_counts:
        properties["dimension_counts"] = {
            key: {
                "raw_findings_count": int(value.get("raw_findings_count", 0)),
                "suppressed_findings_count": int(value.get("suppressed_findings_count", 0)),
                "active_findings_count": int(value.get("active_findings_count", 0)),
            }
            for key, value in report.dimension_counts.items()
        }
    if report.attested_dimensions:
        properties["attested_dimensions"] = dict(report.attested_dimensions)
    return properties


def _percent_encode_uri(path: str) -> str:
    """Percent-encode each URI path segment and keep ``/`` separators."""

    return "/".join(quote(segment, safe="") for segment in path.split("/"))


def _repository_uri(path: str) -> str:
    """Repository-relative POSIX path. Absolute paths outside the cwd keep a POSIX tail."""

    candidate = Path(path)
    try:
        text = candidate.resolve().relative_to(Path.cwd().resolve()).as_posix()
    except (OSError, ValueError):
        text = candidate.as_posix()
        if len(text) >= 2 and text[1] == ":":
            text = text[2:]
        text = text.lstrip("/") or candidate.name
    return _percent_encode_uri(text)


def _normalized_ref(finding: Finding) -> str:
    source = finding.ref or finding.message or ""
    return re.sub(r"\s+", " ", source.strip().lower())


def render_sarif(report: AuditReport, *, verbose: bool = False) -> str:
    """Render an AuditReport as valid SARIF 2.1.0 JSON for GitHub Code Scanning.

    Informational notes are omitted unless ``verbose`` is set. Result URIs are
    repository-relative POSIX paths with ``uriBaseId`` ``%SRCROOT%``.
    """
    rules = []
    for rule in DIAGNOSTICS.values():
        full, help_text = _rule_texts(rule)
        level = rule.default_level if rule.default_level in {"error", "warning", "note"} else "warning"
        rules.append(
            {
                "id": rule.code,
                "name": rule.name,
                "shortDescription": {"text": rule.short_description},
                "fullDescription": {"text": full},
                "help": {"text": help_text},
                "helpUri": help_uri(rule.code),
                "defaultConfiguration": {"level": level},
                "properties": {"category": rule.category},
            }
        )
    visible = [
        finding
        for finding in report.findings
        if verbose or finding.severity != INFO
    ]
    seen: dict[tuple[str, str], int] = {}
    results = []
    for finding in visible:
        rule_id = finding.code or "SV701"
        normalized = _normalized_ref(finding)
        key = (rule_id, normalized)
        seen[key] = seen.get(key, 0) + 1
        occurrence = seen[key]
        fingerprint = hashlib.sha256(
            f"{rule_id}\n{normalized}\n{occurrence}".encode("utf-8")
        ).hexdigest()
        result: dict = {
            "ruleId": rule_id,
            "level": _SARIF_LEVEL.get(finding.severity, "note"),
            "message": {"text": _utf8_safe(finding.message)},
            "partialFingerprints": {"scriptureVerify/v1": fingerprint},
        }
        if finding.path:
            region: dict = {"startLine": finding.line if finding.line and finding.line >= 1 else 1}
            if finding.column and finding.column >= 1:
                region["startColumn"] = finding.column
            result["locations"] = [
                {
                    "physicalLocation": {
                        "artifactLocation": {
                            "uri": _repository_uri(finding.path),
                            "uriBaseId": "%SRCROOT%",
                        },
                        "region": region,
                    }
                }
            ]
        rule = DIAGNOSTICS.get(finding.code)
        if rule is not None and rule.fix_hint:
            result["properties"] = {"fix_hint": rule.fix_hint}
        results.append(result)
    for finding in report.suppressed_findings:
        if not verbose and finding.severity == INFO:
            continue
        suppression = finding.details.get("suppression") if isinstance(finding.details, dict) else None
        if not isinstance(suppression, dict):
            suppression = {"kind": "inSource", "status": "accepted", "justification": finding.code}
        rule_id = finding.code or "SV701"
        normalized = _normalized_ref(finding)
        key = (rule_id, normalized)
        seen[key] = seen.get(key, 0) + 1
        occurrence = seen[key]
        fingerprint = hashlib.sha256(
            f"{rule_id}\n{normalized}\n{occurrence}\nsuppressed".encode("utf-8")
        ).hexdigest()
        result = {
            "ruleId": rule_id,
            "level": _SARIF_LEVEL.get(finding.severity, "note"),
            "message": {"text": _utf8_safe(finding.message)},
            "partialFingerprints": {"scriptureVerify/v1": fingerprint},
            "suppressions": [
                {
                    "kind": suppression.get("kind", "inSource"),
                    "status": suppression.get("status", "accepted"),
                    "justification": _utf8_safe(str(suppression.get("justification", ""))),
                }
            ],
        }
        if finding.path:
            comment_line = suppression.get("line")
            start = comment_line if isinstance(comment_line, int) and comment_line >= 1 else (
                finding.line if finding.line and finding.line >= 1 else 1
            )
            result["suppressions"][0]["location"] = {
                "physicalLocation": {
                    "artifactLocation": {
                        "uri": _repository_uri(finding.path),
                        "uriBaseId": "%SRCROOT%",
                    },
                    "region": {"startLine": start},
                }
            }
            region = {"startLine": finding.line if finding.line and finding.line >= 1 else 1}
            if finding.column and finding.column >= 1:
                region["startColumn"] = finding.column
            result["locations"] = [
                {
                    "physicalLocation": {
                        "artifactLocation": {
                            "uri": _repository_uri(finding.path),
                            "uriBaseId": "%SRCROOT%",
                        },
                        "region": region,
                    }
                }
            ]
        rule = DIAGNOSTICS.get(finding.code)
        if rule is not None and rule.fix_hint:
            result["properties"] = {"fix_hint": rule.fix_hint}
        results.append(result)

    sarif = {
        "$schema": "https://json.schemastore.org/sarif-2.1.0.json",
        "version": "2.1.0",
        "runs": [
            {
                "columnKind": "unicodeCodePoints",
                "tool": {
                    "driver": {
                        "name": "scripture-verify",
                        "version": __version__,
                        "informationUri": "https://github.com/tinashesydney/scripture-verify",
                        "rules": rules,
                    }
                },
                "originalUriBaseIds": {
                    "%SRCROOT%": {
                        "description": "Repository root for repository-relative result URIs.",
                    }
                },
                "results": results,
                "properties": _dimension_properties(report),
            }
        ],
    }
    return json.dumps(sarif, indent=2, ensure_ascii=False) + "\n"


def _limit_text(item) -> str:
    text = f"{item.max_verses} verses, {item.max_percent:g}%"
    if item.max_book_percent is not None:
        text += f", <{item.max_book_percent:g}% of any book"
    return text


def _over_limit(item) -> bool:
    return bool(
        item.over_verse_limit or item.over_percent_limit or item.over_book_limit or item.missing_copyright
    )


def render_markdown(report: AuditReport, *, verbose: bool = False) -> str:
    lines = [
        "# Scripture Verify Report",
        "",
        (
            f"- Summary: {report.error_count} errors, "
            f"{report.warning_count} warnings, {report.info_count} notes"
        ),
        (
            "- Dimensions: "
            + ", ".join(f"{k}={v}" for k, v in report.dimensions.items())
        ),
        (
            "- Observed dimensions: "
            + ", ".join(
                f"{key}={value}"
                for key, value in (report.observed_dimensions or report.dimensions).items()
            )
        ),
        (
            "- Effective dimensions: "
            + ", ".join(
                f"{key}={value}"
                for key, value in (report.effective_dimensions or report.dimensions).items()
            )
        ),
        "",
    ]
    if report.dimension_counts:
        lines.append("- Suppression counts:")
        for key, counts in report.dimension_counts.items():
            lines.append(
                f"  - {key}: raw={counts.get('raw_findings_count', 0)}, "
                f"suppressed={counts.get('suppressed_findings_count', 0)}, "
                f"active={counts.get('active_findings_count', 0)}"
            )
        lines.append("")
    for item in report.compliance:
        notice = "present" if item.copyright_notice else "not detected"
        profile_txt = f" ({item.profile['id']})" if item.profile else ""
        lines.extend(
            [
                f"## Compliance: `{_markdown_cell(str(item.path))}`{_markdown_cell(profile_txt)}",
                "",
                f"- Citations: {item.citation_count}",
                f"- Verse occurrences: {item.verse_occurrences} ({item.unique_verses} unique)",
                (
                    f"- Scripture words: {item.scripture_words} / {item.total_words} "
                    f"({item.scripture_percent:.2f}%)"
                ),
                f"- Prose words: {item.prose_words}",
                f"- Configured limits: {_limit_text(item)}",
                f"- Copyright notice: {notice}",
                "",
            ]
        )
    rows = [
        finding
        for finding in report.findings
        if verbose or finding.severity != INFO
    ]
    if rows:
        lines.extend(
            [
                "## Findings",
                "",
                "| Code | Severity | Check | Location | Detail | Fix |",
                "| --- | --- | --- | --- | --- | --- |",
            ]
        )
        for finding in rows:
            detail = _markdown_cell(finding.message)
            location = _markdown_cell(finding.location)
            rule = DIAGNOSTICS.get(finding.code)
            fix = _markdown_cell(rule.fix_hint if rule is not None else "")
            lines.append(
                f"| {_markdown_cell(finding.code or '-')} | {_markdown_cell(finding.severity)} | "
                f"{_markdown_cell(finding.verifier)} | {location} | {detail} | {fix} |"
            )
        lines.append("")
    if report.suppressed_findings:
        lines.extend(["## Suppressed findings", ""])
        for finding in report.suppressed_findings:
            suppression = finding.details.get("suppression", {})
            justification = suppression.get("justification", "") if isinstance(suppression, dict) else ""
            lines.append(
                f"- `{_markdown_cell(finding.code)}` at {_markdown_cell(finding.location)} "
                f"suppressed in source: {_markdown_cell(str(justification))}"
            )
        lines.append("")
    else:
        lines.append("No errors or warnings.")
        lines.append("")
    return "\n".join(lines)


def render_text(report: AuditReport, *, verbose: bool = False, console: Console | None = None) -> None:
    console = console or Console()
    for item in report.compliance:
        notice = "present" if item.copyright_notice else "not detected"
        if _over_limit(item):
            state = "[bold red]over a configured limit[/bold red]"
        else:
            state = "[green]within the configured limits[/green]"
        parts = [
            f"Citations: {item.citation_count}",
            f"Verse occurrences: {item.verse_occurrences} ({item.unique_verses} unique)",
            (
                f"Scripture words: {item.scripture_words} / {item.total_words} "
                f"({item.scripture_percent:.2f}%)"
            ),
            f"Prose words: {item.prose_words}",
            f"Limits: {_limit_text(item)}",
            f"Copyright notice: {notice}",
        ]
        if item.profile:
            parts.insert(0, f"Profile: {item.profile['id']} ({item.profile['publisher']}, effective {item.profile['effective_date']})")
        body = "\n".join(_utf8_safe(part) for part in parts)
        console.print(
            Panel(
                Text(escape_markup(body)),
                title=escape_markup(_utf8_safe(f"Compliance · {item.path}")),
                subtitle=state,
            )
        )
    rows = [
        finding
        for finding in report.findings
        if verbose or finding.severity != INFO
    ]
    if rows:
        table = Table(show_lines=False, pad_edge=False)
        table.add_column("Code", no_wrap=True)
        table.add_column("Severity", no_wrap=True)
        table.add_column("Check", no_wrap=True)
        table.add_column("Location")
        table.add_column("Detail")
        table.add_column("Fix")
        for finding in rows:
            style = _SEVERITY_STYLE.get(finding.severity, "")
            rule = DIAGNOSTICS.get(finding.code)
            table.add_row(
                escape_markup(_utf8_safe(finding.code or "-")),
                Text(escape_markup(_utf8_safe(finding.severity)), style=style),
                escape_markup(_utf8_safe(finding.verifier)),
                escape_markup(_utf8_safe(finding.location)),
                Text(escape_markup(_utf8_safe(finding.message))),
                Text(escape_markup(_utf8_safe(rule.fix_hint if rule is not None else ""))),
            )
        console.print(table)
    if report.suppressed_findings:
        console.print(f"{len(report.suppressed_findings)} suppressed in source.")
    else:
        console.print("No errors or warnings.")
    observed = report.observed_dimensions or report.dimensions
    effective = report.effective_dimensions or report.dimensions
    console.print(
        "Observed dimensions: " + ", ".join(f"{key}={value}" for key, value in observed.items()),
        soft_wrap=True,
    )
    console.print(
        "Effective dimensions: " + ", ".join(f"{key}={value}" for key, value in effective.items()),
        soft_wrap=True,
    )
    console.print(
        f"{report.error_count} errors, {report.warning_count} warnings, {report.info_count} notes."
    )


def emit_report(
    report: AuditReport,
    fmt: str,
    *,
    verbose: bool = False,
    output: Path | None = None,
) -> None:
    if fmt == "text" and output is None:
        render_text(report, verbose=verbose)
        return
    if fmt == "text":
        import io

        buffer = io.StringIO()
        render_text(
            report,
            verbose=verbose,
            console=Console(file=buffer, force_terminal=False, no_color=True, width=120),
        )
        text = buffer.getvalue()
    elif fmt == "json":
        text = render_json(report)
    elif fmt == "sarif":
        text = render_sarif(report, verbose=verbose)
    elif fmt == "markdown":
        text = render_markdown(report, verbose=verbose)
    else:
        text = render_markdown(report, verbose=verbose)
    text = _utf8_safe(text)
    if output is not None:
        output.write_text(text, encoding="utf-8")
        return
    write_stdout(text)
