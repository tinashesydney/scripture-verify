"""Inline finding suppressions.

``<!-- scripture-verify: disable=SV103 -->`` disables that code from the
comment's line through the end of the file. Several codes may be listed:
``disable=SV103,SV104``.
"""

from __future__ import annotations

import bisect
import re

from scripture_verify.models import Finding

_DISABLE = re.compile(
    r"<!--\s*scripture-verify:\s*disable=([A-Za-z0-9,\s]+?)\s*-->",
    re.IGNORECASE,
)


def _newline_index(text: str) -> list[int]:
    """Byte-free newline offsets, built once so line lookup stays logarithmic."""

    return [index for index, char in enumerate(text) if char == "\n"]


def _line_number(newlines: list[int], index: int) -> int:
    return bisect.bisect_left(newlines, index) + 1


def disabled_codes(text: str) -> dict[str, tuple[int, str]]:
    """Map a diagnostic code to ``(line, comment)`` for the earliest disable."""

    newlines = _newline_index(text)
    found: dict[str, tuple[int, str]] = {}
    for match in _DISABLE.finditer(text):
        line = _line_number(newlines, match.start())
        comment = match.group(0)
        for raw in match.group(1).split(","):
            code = raw.strip().upper()
            if not code:
                continue
            previous = found.get(code)
            if previous is None or line < previous[0]:
                found[code] = (line, comment)
    return found


def partition_suppressions(findings: list[Finding], text: str) -> tuple[list[Finding], list[Finding]]:
    """Split findings into active and in-source suppressed copies.

    Suppressed copies keep the original diagnostic and record the comment that
    disabled them. The active list is what exit codes and dimension *effects*
    use. Callers that still want the pre-suppression list should keep their
    own copy; this function does not mutate ``findings``.
    """

    disabled = disabled_codes(text)
    if not disabled:
        return list(findings), []
    active: list[Finding] = []
    suppressed: list[Finding] = []
    for finding in findings:
        rule = disabled.get(finding.code)
        line = finding.line if finding.line is not None else 1
        if rule is None or line < rule[0]:
            active.append(finding)
            continue
        comment_line, comment = rule
        details = dict(finding.details)
        details["suppressed"] = True
        details["suppression"] = {
            "kind": "inSource",
            "status": "accepted",
            "justification": comment,
            "line": comment_line,
        }
        suppressed.append(
            Finding(
                verifier=finding.verifier,
                severity=finding.severity,
                message=finding.message,
                path=finding.path,
                line=finding.line,
                column=finding.column,
                ref=finding.ref,
                url=finding.url,
                details=details,
                code=finding.code,
            )
        )
    return active, suppressed


def apply_suppressions(findings: list[Finding], text: str) -> list[Finding]:
    """Drop findings disabled at or after their line."""

    active, _suppressed = partition_suppressions(findings, text)
    return active
