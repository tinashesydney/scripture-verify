"""Estimate scripture quotation share, copyright-notice presence, and publisher profile compliance."""

from __future__ import annotations

import bisect
import re
import unicodedata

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

_APOSTROPHE = frozenset("'\u2019\u02bc\u05f3")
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


def _char_class(char: str) -> str:
    """Letter, mark (including Hebrew points), number, internal apostrophe, or other."""

    if char in _APOSTROPHE:
        return "A"
    category = unicodedata.category(char)
    kind = category[0]
    if kind in {"L", "M", "N"}:
        return kind
    return "O"


def iter_word_spans(text: str):
    """Yield ``[start, end)`` word spans using a UAX #29-style iterator.

    A word is a run of letters, numbers, and combining marks (Hebrew points
    included). An apostrophe stays inside the word only when it sits between
    those characters. The manuscript is not normalized or rewritten.
    """

    length = len(text)
    index = 0
    while index < length:
        if _char_class(text[index]) not in {"L", "N"}:
            index += 1
            continue
        start = index
        index += 1
        while index < length:
            kind = _char_class(text[index])
            if kind in {"L", "N", "M"}:
                index += 1
                continue
            if kind == "A":
                look = index + 1
                while look < length and _char_class(text[look]) == "M":
                    look += 1
                if look < length and _char_class(text[look]) in {"L", "N"}:
                    index = look
                    continue
            break
        yield start, index


def count_words(text: str) -> int:
    """Count Unicode words in ``text`` without changing it."""

    return sum(1 for _ in iter_word_spans(text))


def _paired_quote_spans(text: str, opener: str, closer: str) -> list[tuple[int, int]]:
    """Match quote pairs with one forward scan.

    A missing closer stops the search. Retrying every opener against the rest
    of the manuscript is quadratic for German closers (U+201C without U+201D)
    and for a run of unclosed curly quotes. The pair must contain at least one
    character, matching the previous ``+`` quantifier.
    """

    spans: list[tuple[int, int]] = []
    cursor = 0
    open_len = len(opener)
    close_len = len(closer)
    while True:
        start = text.find(opener, cursor)
        if start < 0:
            return spans
        content = start + open_len
        end = text.find(closer, content)
        if end < 0:
            return spans
        if end > content:
            spans.append((start, end + close_len))
        cursor = end + close_len


def _quote_spans(text: str) -> list[tuple[int, int]]:
    spans = _paired_quote_spans(text, '"', '"')
    spans.extend(_paired_quote_spans(text, "“", "”"))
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


def _paragraph_breaks(text: str) -> list[int]:
    breaks: list[int] = []
    start = 0
    while True:
        found = text.find("\n\n", start)
        if found < 0:
            return breaks
        breaks.append(found)
        start = found + 1


def _gap_has_paragraph(breaks: list[int], gap_start: int, gap_end: int) -> bool:
    if gap_end - gap_start < 2:
        return False
    index = bisect.bisect_left(breaks, gap_start)
    return index < len(breaks) and breaks[index] + 2 <= gap_end


def _links(start: int, end: int, ref: ScriptureRef, breaks: list[int]) -> bool:
    if ref.start < end and start < ref.end:
        return True
    if start >= ref.end:
        distance = start - ref.end
        gap_start, gap_end = ref.end, start
    elif ref.start >= end:
        distance = ref.start - end
        gap_start, gap_end = end, ref.start
    else:
        return False
    if distance > _NEAR:
        return False
    return not _gap_has_paragraph(breaks, gap_start, gap_end)


def _associated_spans(
    spans: list[tuple[int, int]],
    refs: list[ScriptureRef],
    text: str,
) -> list[tuple[int, int]]:
    """Keep quotation spans within 120 characters of a citation, without crossing a blank line.

    Reference spans are sorted once. Each quotation then binary-searches the
    nearby window and walks only that window, so a long manuscript does not
    compare every quotation with every citation.
    """

    valid = sorted((ref for ref in refs if ref.valid), key=lambda ref: ref.start)
    if not valid or not spans:
        return []
    monotonic = all(valid[index].end <= valid[index + 1].end for index in range(len(valid) - 1))
    breaks = _paragraph_breaks(text)
    chosen: list[tuple[int, int]] = []
    left = 0
    for start, end in sorted(spans):
        if monotonic:
            threshold = start - _NEAR
            while left < len(valid) and valid[left].end < threshold:
                left += 1
            cursor = left
        else:
            cursor = 0
        limit = end + _NEAR
        while cursor < len(valid) and valid[cursor].start <= limit:
            if _links(start, end, valid[cursor], breaks):
                chosen.append((start, end))
                break
            cursor += 1
    return chosen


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


def _count_words(text: str, spans: list[tuple[int, int]]) -> tuple[int, int]:
    """Return ``(total, inside)`` with one pass over the words and a moving span cursor."""

    total = 0
    inside = 0
    cursor = 0
    for start, _end in iter_word_spans(text):
        total += 1
        while cursor < len(spans) and spans[cursor][1] <= start:
            cursor += 1
        if cursor < len(spans) and spans[cursor][0] <= start < spans[cursor][1]:
            inside += 1
    return total, inside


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
    quote_spans = _merge(_associated_spans(_quote_spans(text), valid, text))
    total_words, scripture_words = _count_words(text, quote_spans)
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
