"""Estimate scripture quotation share, copyright-notice presence, and publisher profile compliance."""

from __future__ import annotations

import re

from scripture_verify.canon import BOOKS, BY_NAME
from scripture_verify.models import ERROR, WARNING, ComplianceReport, Finding
from scripture_verify.profiles import PublisherProfile, get_profile
from scripture_verify.scripture import (
    ScriptureRef,
    find_scripture_refs,
    iter_verse_keys,
    occurrence_count,
    scripture_findings,
)

_WORD = re.compile(r"[A-Za-z0-9]+(?:['’][A-Za-z]+)?")
_STRAIGHT_QUOTE = re.compile(r'"([^"]+)"', re.DOTALL)
_CURLY_QUOTE = re.compile(r"“([^”]+)”", re.DOTALL)
# A permission notice is a phrase, not a bare token. "ESV" or "copyright" alone
# does not satisfy SV503. A year, ©, "by", or a standard notice formula does.
_COPYRIGHT = re.compile(
    r"(?:"
    r"©|\(c\)"
    r"|\ball rights reserved\b"
    r"|\bused by permission\b"
    r"|\bused with permission\b"
    r"|\bscripture quotations?\b"
    r"|\bcopyright\b(?:\s+\S+){0,12}\s+(?:©|\(c\)|\b(?:19|20)\d{2}\b|\bby\b)"
    r"|\b(?:19|20)\d{2}\b(?:\s+\S+){0,8}\s+\bcopyright\b"
    r")",
    re.IGNORECASE,
)
_NEAR = 120


def _quote_spans(text: str) -> list[tuple[int, int]]:
    spans = [(match.start(), match.end()) for match in _STRAIGHT_QUOTE.finditer(text)]
    spans.extend((match.start(), match.end()) for match in _CURLY_QUOTE.finditer(text))
    lines = text.splitlines(keepends=True)
    position = 0
    block_start: int | None = None
    block_end: int | None = None
    for line in lines:
        if re.match(r"[ \t]*>", line):
            if block_start is None:
                block_start = position
            block_end = position + len(line)
        elif block_start is not None and block_end is not None:
            spans.append((block_start, block_end))
            block_start = None
            block_end = None
        position += len(line)
    if block_start is not None and block_end is not None:
        spans.append((block_start, block_end))
    return spans


def _associated(start: int, end: int, refs: list[ScriptureRef], text: str) -> bool:
    for ref in refs:
        if not ref.valid:
            continue
        if ref.start < end and start < ref.end:
            return True
        if start >= ref.end:
            gap = text[ref.end : start]
            distance = start - ref.end
        elif ref.start >= end:
            gap = text[end : ref.start]
            distance = ref.start - end
        else:
            continue
        if "\n\n" in gap:
            continue
        if distance <= _NEAR:
            return True
    return False


def _merge(spans: list[tuple[int, int]]) -> list[tuple[int, int]]:
    if not spans:
        return []
    ordered = sorted(spans)
    merged = [[ordered[0][0], ordered[0][1]]]
    for start, end in ordered[1:]:
        if start <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], end)
        else:
            merged.append([start, end])
    return [(start, end) for start, end in merged]


def _words_inside(text: str, spans: list[tuple[int, int]]) -> int:
    if not spans:
        return 0
    count = 0
    for match in _WORD.finditer(text):
        if any(start <= match.start() < end for start, end in spans):
            count += 1
    return count


def _percent_ratio(part: int, whole: int) -> float:
    """Unrounded share, in percent. Comparisons use this value."""

    if whole <= 0:
        return 0.0
    return part / whole * 100


def _percent(part: int, whole: int) -> float:
    """Rounded share for display only."""

    return round(_percent_ratio(part, whole), 2)


_BOOK_ORDER = {book.name: index for index, book in enumerate(BOOKS)}


def _unique_verses_by_book(refs: list[ScriptureRef]) -> dict[str, int]:
    """Count distinct canonical verses cited in each book."""

    keys: dict[str, set[tuple[int, int]]] = {}
    for ref in refs:
        if not ref.valid:
            continue
        for book, chapter, verse in iter_verse_keys(ref):
            keys.setdefault(book, set()).add((chapter, verse))
    return {book: len(verses) for book, verses in keys.items()}


def check_compliance(
    text: str,
    path: str,
    *,
    max_verses: int | None = None,
    max_percent: float | None = None,
    require_copyright: bool | None = None,
    profile: str | PublisherProfile | None = None,
    versification: str = "auto",
) -> ComplianceReport:
    """Measure verse citations and the share of words inside marked quotations."""

    resolved_profile: PublisherProfile | None = None
    if isinstance(profile, PublisherProfile):
        resolved_profile = profile
    elif isinstance(profile, str) and profile.strip():
        resolved_profile = get_profile(profile)

    effective_max_verses = (
        max_verses
        if max_verses is not None
        else (resolved_profile.max_verses if resolved_profile else 1000)
    )
    effective_max_percent = (
        max_percent
        if max_percent is not None
        else (resolved_profile.max_percent if resolved_profile else 50.0)
    )
    effective_require_copyright = (
        require_copyright
        if require_copyright is not None
        else (resolved_profile.require_copyright if resolved_profile else False)
    )

    refs = find_scripture_refs(text, versification=versification)
    valid = [ref for ref in refs if ref.valid]
    verse_occurrences = sum(occurrence_count(ref) for ref in valid)
    unique_keys = {key for ref in valid for key in iter_verse_keys(ref)}
    quote_spans = _merge(
        [span for span in _quote_spans(text) if _associated(span[0], span[1], valid, text)]
    )
    total_words = len(_WORD.findall(text))
    scripture_words = _words_inside(text, quote_spans)
    prose_words = max(0, total_words - scripture_words)
    raw_percent = _percent_ratio(scripture_words, total_words)
    scripture_percent = round(raw_percent, 2)
    copyright_notice = bool(_COPYRIGHT.search(text))

    if resolved_profile is not None and max_verses is None:
        over_verse_limit = resolved_profile.is_over_verses(verse_occurrences)
    else:
        over_verse_limit = verse_occurrences > effective_max_verses

    if resolved_profile is not None and max_percent is None:
        over_percent_limit = resolved_profile.is_over_percent(raw_percent)
    else:
        over_percent_limit = raw_percent > effective_max_percent

    missing_copyright = effective_require_copyright and not copyright_notice

    findings = scripture_findings(refs, path)
    profile_label = f" ({resolved_profile.id}, effective {resolved_profile.effective_date})" if resolved_profile else ""
    if over_verse_limit:
        findings.append(
            Finding(
                verifier="compliance",
                severity=ERROR,
                code="SV501",
                message=(
                    f"Verse citations ({verse_occurrences}) exceed the limit of "
                    f"{effective_max_verses}{profile_label}."
                ),
                path=path,
                details={
                    "verse_occurrences": verse_occurrences,
                    "max_verses": effective_max_verses,
                    "profile": resolved_profile.id if resolved_profile else None,
                },
            )
        )
    if over_percent_limit:
        op_desc = "is at or above" if (resolved_profile and resolved_profile.percent_operator == "gte" and max_percent is None) else "exceeds"
        findings.append(
            Finding(
                verifier="compliance",
                severity=ERROR,
                code="SV502",
                message=(
                    f"Quoted scripture share ({scripture_percent:.2f}%) {op_desc} the limit of "
                    f"{effective_max_percent:g}%{profile_label}."
                ),
                path=path,
                details={
                    "scripture_percent": scripture_percent,
                    "max_percent": effective_max_percent,
                    "profile": resolved_profile.id if resolved_profile else None,
                },
            )
        )
    effective_max_book_percent = resolved_profile.max_book_percent if resolved_profile else None
    book_shares: list[dict] = []
    over_book_limit = False
    if resolved_profile is not None and effective_max_book_percent is not None:
        quoted_by_book = _unique_verses_by_book(valid)
        for book_name in sorted(quoted_by_book, key=lambda name: _BOOK_ORDER.get(name, 10_000)):
            book = BY_NAME[book_name]
            quoted = quoted_by_book[book_name]
            total = book.verse_total
            share = _percent(quoted, total)
            over = resolved_profile.is_over_book_percent(quoted, total)
            book_shares.append(
                {
                    "book": book_name,
                    "quoted_verses": quoted,
                    "book_verses": total,
                    "book_percent": share,
                    "over_limit": over,
                }
            )
            if not over:
                continue
            over_book_limit = True
            findings.append(
                Finding(
                    verifier="compliance",
                    severity=ERROR,
                    code="SV505",
                    message=(
                        f"{book_name} quotations cover {quoted} of {total} canonical verses "
                        f"({share:.2f}%), which is not under the single-book limit of "
                        f"{effective_max_book_percent:g}%{profile_label}."
                    ),
                    path=path,
                    ref=book_name,
                    details={
                        "book": book_name,
                        "quoted_verses": quoted,
                        "book_verses": total,
                        "book_percent": share,
                        "max_book_percent": effective_max_book_percent,
                        "profile": resolved_profile.id,
                    },
                )
            )

    if missing_copyright:
        findings.append(
            Finding(
                verifier="compliance",
                severity=ERROR,
                code="SV503",
                message=f"No scripture copyright or permission notice was found{profile_label}.",
                path=path,
                details={"profile": resolved_profile.id if resolved_profile else None},
            )
        )
    if resolved_profile is not None and resolved_profile.ai_requires_license:
        findings.append(
            Finding(
                verifier="compliance",
                severity=WARNING,
                code="SV504",
                message=(
                    f"{resolved_profile.id} restricts AI/LLM use and requires express licensing. "
                    f"{resolved_profile.ai_policy}"
                ),
                path=path,
                details={
                    "profile": resolved_profile.id,
                    "advisory": True,
                    "ai_policy": resolved_profile.ai_policy,
                },
            )
        )

    citations = [
        {
            "raw": ref.raw,
            "book": ref.book,
            "line": ref.line,
            "verses": occurrence_count(ref) if ref.valid else 0,
            "valid": ref.valid,
        }
        for ref in refs
    ]
    return ComplianceReport(
        path=path,
        citation_count=len(refs),
        verse_occurrences=verse_occurrences,
        unique_verses=len(unique_keys),
        scripture_words=scripture_words,
        prose_words=prose_words,
        total_words=total_words,
        scripture_percent=scripture_percent,
        copyright_notice=copyright_notice,
        max_verses=effective_max_verses,
        max_percent=effective_max_percent,
        over_verse_limit=over_verse_limit,
        over_percent_limit=over_percent_limit,
        missing_copyright=missing_copyright,
        citations=citations,
        findings=findings,
        profile=resolved_profile.to_dict() if resolved_profile else None,
        max_book_percent=effective_max_book_percent,
        over_book_limit=over_book_limit,
        book_shares=book_shares,
    )
