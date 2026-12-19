"""Inline finding suppressions.

``<!-- scripture-verify: disable=SV103 -->`` disables that code from the
comment's line through the end of the file. Several codes may be listed:
``disable=SV103,SV104``.
"""

from __future__ import annotations

import re

from scripture_verify.models import Finding

_DISABLE = re.compile(
    r"<!--\s*scripture-verify:\s*disable=([A-Za-z0-9,\s]+?)\s*-->",
    re.IGNORECASE,
)


def disabled_codes(text: str) -> dict[str, int]:
    """Map a diagnostic code to the first line on which it is disabled."""

    found: dict[str, int] = {}
    for match in _DISABLE.finditer(text):
        line = text.count("\n", 0, match.start()) + 1
        for raw in match.group(1).split(","):
            code = raw.strip().upper()
            if not code:
                continue
            previous = found.get(code)
            if previous is None or line < previous:
                found[code] = line
    return found


def apply_suppressions(findings: list[Finding], text: str) -> list[Finding]:
    """Drop findings disabled at or after their line."""

    disabled = disabled_codes(text)
    if not disabled:
        return findings
    kept: list[Finding] = []
    for finding in findings:
        start = disabled.get(finding.code)
        line = finding.line if finding.line is not None else 1
        if start is not None and line >= start:
            continue
        kept.append(finding)
    return kept
