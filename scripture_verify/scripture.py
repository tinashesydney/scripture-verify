"""Parse Protestant and deuterocanonical scripture references."""

from __future__ import annotations

import re
from dataclasses import dataclass

from scripture_verify.canon import ALIAS_INDEX, BY_NAME, Book, alias_patterns, normalize_alias
from scripture_verify.models import ERROR, INFO, WARNING, Finding
from scripture_verify.versification import check_mt_versification, mt_chapter_length
from scripture_verify.textutil import line_number, mask_unsearchable

_DASH = r"[\-\u2010-\u2015\u2212]"
_VERSE_MARK = re.compile(
    r"(?:"
    r"[ \t]*:[ \t]*(\d{1,3})(?!\d)"
    r"|\.(\d{1,3})(?!\d)"
    r"|[ \t]+(?:verses|verse|vv\.?|v\.)[ \t]*(\d{1,3})(?!\d)"
    r")",
    re.IGNORECASE,
)
_RANGE = re.compile(
    rf"[ \t]*(?:{_DASH}|through)[ \t]*(\d{{1,3}})(?!\d)",
    re.IGNORECASE,
)
_FOLLOW = re.compile(r"[ \t]*(ff|f)\b\.?", re.IGNORECASE)
_SEPARATOR = re.compile(r"(?:[ \t]*[,;][ \t]*|[ \t]+and[ \t]+)", re.IGNORECASE)
_CHAPTER_WORD = re.compile(r"(?:chapter|ch\.)[ \t]+", re.IGNORECASE)
_PROSE_FOLLOW = re.compile(
    r"[ \t]+(times|time|of|people|persons|men|women|ways|percent|items|things|"
    r"days|years|months|hours|reasons|kinds|types|parts|points|more|less|others|other)\b",
    re.IGNORECASE,
)
_CUE = re.compile(
    r"(?i)(?:\b(?:see|cf|compare|read|quote|quoting|chapter|scripture|verse|cit)\b|\bch\.|\bv\.|\bvv\.)[ \t]*$"
)
_NUMBER = re.compile(r"(\d{1,3})(?!\d)")


def _alias_regex(alias: str) -> str:
    tokens = [re.escape(token) + r"\.?" for token in alias.split()]
    if len(tokens) == 1:
        return tokens[0]
    return r"[ \t]+".join(tokens)


def _compile_books() -> re.Pattern[str]:
    parts = [_alias_regex(alias) for alias, _book in alias_patterns()]
    return re.compile(rf"(?<![A-Za-z])(?:{'|'.join(parts)})(?![A-Za-z])", re.IGNORECASE)


BOOK_RE = _compile_books()


@dataclass(frozen=True)
class VerseSpan:
    """An inclusive chapter-and-verse range inside one book."""

    start_chapter: int
    start_verse: int
    end_chapter: int
    end_verse: int


@dataclass(frozen=True)
class ScriptureRef:
    """One citation, which may list more than one range after the book name."""

    raw: str
    book: str
    start: int
    end: int
    line: int
    spans: tuple[VerseSpan, ...]
    explicit_verses: bool
    chapter_range: bool
    open_ended: bool
    problems: tuple[str, ...]

    @property
    def valid(self) -> bool:
        return not self.problems


def _skip_ws(text: str, index: int) -> int:
    length = len(text)
    saw_newline = False
    while index < length:
        char = text[index]
        if char in " \t\r":
            index += 1
            continue
        if char == "\n" and not saw_newline:
            saw_newline = True
            index += 1
            continue
        break
    return index


def _verse_from_mark(match: re.Match[str]) -> int:
    raw = match.group(1) or match.group(2) or match.group(3)
    return int(raw)


def _read_range_end(text: str, index: int, chapter: int, verse: int) -> tuple[int, int, int]:
    match = _RANGE.match(text, index)
    if not match:
        return chapter, verse, index
    number = int(match.group(1))
    cursor = match.end()
    marked = _VERSE_MARK.match(text, cursor)
    if marked:
        return number, _verse_from_mark(marked), marked.end()
    return chapter, number, cursor


def _apply_following(
    text: str,
    index: int,
    span: tuple[int, int, int, int],
    explicit_verse: bool,
) -> tuple[tuple[int, int, int, int], int, bool, str | None]:
    match = _FOLLOW.match(text, index)
    if not match:
        return span, index, False, None
    kind = match.group(1).lower()
    cursor = match.end()
    start_chapter, start_verse, end_chapter, end_verse = span
    if not explicit_verse:
        return span, cursor, False, "f/ff after a chapter citation was ignored; only the chapter was counted"
    if kind == "f":
        return (start_chapter, start_verse, end_chapter, end_verse + 1), cursor, False, None
    return (start_chapter, start_verse, end_chapter, end_verse), cursor, True, None


def _parse_tail(
    text: str,
    index: int,
    book: Book,
    *,
    implicit_chapter: int | None,
) -> tuple[list[tuple[int, int, int, int]], int, bool, bool, bool, list[str]] | None:
    """Parse the numeric tail after a book name.

    Returns spans as ``(start_chapter, start_verse, end_chapter, end_verse)``
    before bounds are checked. ``end_verse`` may be ``0`` when a whole chapter
    does not exist and the validator will report that.
    """

    pos = _skip_ws(text, index)
    chapter_word = _CHAPTER_WORD.match(text, pos)
    if chapter_word:
        pos = _skip_ws(text, chapter_word.end())

    spans: list[tuple[int, int, int, int]] = []
    problems: list[str] = []
    explicit_verses = False
    chapter_range = False
    open_ended = False
    context_chapter: int | None = implicit_chapter
    expect_separator = False
    previous_explicit = False
    started = False

    if implicit_chapter is not None and not _NUMBER.match(text, pos):
        marked = _VERSE_MARK.match(text, pos)
        if marked is None:
            length = book.chapter_length(implicit_chapter) or 0
            return [(implicit_chapter, 1, implicit_chapter, length)], pos, False, False, False, []
        verse = _verse_from_mark(marked)
        end_chapter, end_verse, pos = _read_range_end(text, marked.end(), implicit_chapter, verse)
        span = (implicit_chapter, verse, end_chapter, end_verse)
        span, pos, opened, note = _apply_following(text, pos, span, True)
        if note:
            problems.append(note)
        open_ended = open_ended or opened
        spans.append(span)
        explicit_verses = True
        previous_explicit = True
        context_chapter = implicit_chapter
        started = True
        expect_separator = True

    while True:
        if expect_separator:
            separator = _SEPARATOR.match(text, pos)
            if not separator:
                break
            after = separator.end()
            if not _NUMBER.match(text, _skip_ws(text, after)):
                break
            pos = after
        pos = _skip_ws(text, pos)
        number_match = _NUMBER.match(text, pos)
        if not number_match:
            break
        number = int(number_match.group(1))
        cursor = number_match.end()
        marked = _VERSE_MARK.match(text, cursor)
        explicit_this = False
        if marked:
            chapter = number
            verse = _verse_from_mark(marked)
            end_chapter, end_verse, cursor = _read_range_end(text, marked.end(), chapter, verse)
            span = (chapter, verse, end_chapter, end_verse)
            explicit_this = True
            explicit_verses = True
            context_chapter = chapter
        elif book.single_chapter and context_chapter is None and implicit_chapter is None:
            end_chapter, end_verse, cursor = _read_range_end(text, cursor, 1, number)
            # A dash without a second verse marker is a verse range in chapter 1.
            if end_chapter != 1:
                end_verse = end_chapter
                end_chapter = 1
            span = (1, number, end_chapter, end_verse)
            explicit_this = True
            explicit_verses = True
            context_chapter = 1
        elif context_chapter is not None and expect_separator and previous_explicit:
            end_chapter, end_verse, cursor = _read_range_end(text, cursor, context_chapter, number)
            span = (context_chapter, number, end_chapter, end_verse)
            explicit_this = True
            explicit_verses = True
        else:
            range_match = _RANGE.match(text, cursor)
            if range_match:
                end_chapter = int(range_match.group(1))
                cursor = range_match.end()
                start_length = book.chapter_length(number) or 0
                end_length = book.chapter_length(end_chapter) or 0
                span = (number, 1, end_chapter, end_length if end_length else 0)
                if start_length == 0:
                    span = (number, 1, end_chapter, end_length)
                chapter_range = True
                context_chapter = end_chapter
            else:
                length = book.chapter_length(number) or 0
                span = (number, 1, number, length)
                context_chapter = number
            explicit_this = False
        span, cursor, opened, note = _apply_following(text, cursor, span, explicit_this)
        if note:
            problems.append(note)
        if opened:
            open_ended = True
            start_chapter, start_verse, end_chapter, end_verse = span
            length = book.chapter_length(end_chapter) or end_verse
            span = (start_chapter, start_verse, end_chapter, length)
        spans.append(span)
        pos = cursor
        started = True
        expect_separator = True
        previous_explicit = explicit_this

    if not started:
        return None
    return spans, pos, explicit_verses, chapter_range, open_ended, problems


def _validate(book: Book, spans: list[tuple[int, int, int, int]]) -> list[str]:
    problems: list[str] = []
    last_chapter = len(book.chapters)
    for start_chapter, start_verse, end_chapter, end_verse in spans:
        start_mt = check_mt_versification(book.name, start_chapter, start_verse, book.chapter_length(start_chapter))
        end_mt = check_mt_versification(book.name, end_chapter, end_verse, book.chapter_length(end_chapter))
        if (start_chapter < 1 or start_chapter > last_chapter) and start_mt is None:
            problems.append(
                f"{book.name} {start_chapter} is outside {book.name} (chapters 1-{last_chapter})"
            )
            continue
        if (end_chapter < 1 or end_chapter > last_chapter) and end_mt is None:
            problems.append(
                f"{book.name} {end_chapter} is outside {book.name} (chapters 1-{last_chapter})"
            )
            continue
        if (end_chapter, end_verse) < (start_chapter, start_verse):
            problems.append(
                f"{book.name} {start_chapter}:{start_verse}-{end_chapter}:{end_verse} is reversed"
            )
            continue
        start_length = mt_chapter_length(book.name, start_chapter, book.chapter_length(start_chapter)) or 0
        end_length = mt_chapter_length(book.name, end_chapter, book.chapter_length(end_chapter)) or 0
        same_point = (start_chapter, start_verse) == (end_chapter, end_verse)
        if start_verse < 1 or start_verse > start_length:
            eng_len = book.chapter_length(start_chapter) or start_length
            problems.append(
                f"{book.name} {start_chapter}:{start_verse} is outside chapter {start_chapter} (verses 1-{eng_len})"
            )
        if not same_point and (end_verse < 1 or end_verse > end_length):
            eng_len = book.chapter_length(end_chapter) or end_length
            problems.append(
                f"{book.name} {end_chapter}:{end_verse} is outside chapter {end_chapter} (verses 1-{eng_len})"
            )
    return problems


def _reject_ambiguous(text: str, book: Book, start: int, end: int, explicit: bool, chapter_range: bool) -> bool:
    if explicit or chapter_range or not book.ambiguous_chapter:
        return False
    before = text[max(0, start - 40) : start]
    if _CUE.search(before):
        return False
    matched = text[start:end]
    book_token = matched.lstrip()[:1]
    if book_token.islower():
        return True
    if _PROSE_FOLLOW.match(text, end):
        return True
    return False


def _looks_like_url(text: str, start: int) -> bool:
    window = text[max(0, start - 12) : start].lower()
    return "http" in window or "://" in window or window.endswith("/")


def _book_for_match(match: re.Match[str]) -> Book | None:
    return ALIAS_INDEX.get(normalize_alias(match.group(0)))


def _reference_from_match(
    text: str,
    match: re.Match[str],
    *,
    source: str | None = None,
) -> ScriptureRef | None:
    book = _book_for_match(match)
    if book is None:
        return None
    raw_source = source if source is not None else text
    alias = match.group(0)
    implicit = 1 if book.single_chapter and re.search(r"\d\s*$", alias) else None
    parsed = _parse_tail(text, match.end(), book, implicit_chapter=implicit)
    if parsed is None:
        return None
    spans_raw, end, explicit, chapter_range, open_ended, notes = parsed
    if _reject_ambiguous(text, book, match.start(), end, explicit, chapter_range):
        return None
    problems = list(notes)
    problems.extend(_validate(book, spans_raw))
    # Drop the chapter-level f/ff note from hard problems; it is a warning via open flag.
    hard = tuple(problem for problem in problems if not problem.startswith("f/ff"))
    warning_note = any(problem.startswith("f/ff") for problem in problems)
    spans = tuple(
        VerseSpan(start_chapter, start_verse, end_chapter, end_verse)
        for start_chapter, start_verse, end_chapter, end_verse in spans_raw
    )
    raw = raw_source[match.start() : end].strip()
    return ScriptureRef(
        raw=raw,
        book=book.name,
        start=match.start(),
        end=end,
        line=line_number(raw_source, match.start()),
        spans=spans,
        explicit_verses=explicit,
        chapter_range=chapter_range,
        open_ended=open_ended or warning_note,
        problems=hard,
    )


def find_scripture_refs(text: str) -> list[ScriptureRef]:
    """Return scripture citations in ``text``, in reading order."""

    masked = mask_unsearchable(text)
    refs: list[ScriptureRef] = []
    cursor = 0
    for match in BOOK_RE.finditer(masked):
        if match.start() < cursor or _looks_like_url(masked, match.start()):
            continue
        ref = _reference_from_match(masked, match, source=text)
        if ref is None:
            continue
        refs.append(ref)
        cursor = ref.end
    return refs


def parse_ref_at(text: str, index: int) -> ScriptureRef | None:
    """Parse one scripture reference beginning at ``index``.

    Leading whitespace and an optional ``on`` / ``to`` are skipped so commentator
    lines such as ``Rashi on Genesis 1:1`` can hand the parser the word ``on``.
    """

    masked = mask_unsearchable(text)
    pos = index
    while pos < len(masked) and masked[pos] in " \t\r\n,":
        pos += 1
    lead = re.match(r"(?i)(?:on|to|ad)\b[ \t]*", masked[pos:])
    if lead:
        pos += lead.end()
    match = BOOK_RE.match(masked, pos)
    if not match:
        return None
    return _reference_from_match(masked, match, source=text)


def iter_verse_keys(ref: ScriptureRef):
    """Yield ``(book, chapter, verse)`` for a valid reference."""

    if ref.problems:
        return
    book = BY_NAME[ref.book]
    for span in ref.spans:
        for chapter in range(span.start_chapter, span.end_chapter + 1):
            length = book.chapters[chapter - 1]
            start_verse = span.start_verse if chapter == span.start_chapter else 1
            end_verse = span.end_verse if chapter == span.end_chapter else length
            for verse in range(start_verse, end_verse + 1):
                yield (ref.book, chapter, verse)


def occurrence_count(ref: ScriptureRef) -> int:
    if ref.problems:
        return 0
    return sum(1 for _ in iter_verse_keys(ref))


def scripture_findings(refs: list[ScriptureRef], path: str) -> list[Finding]:
    findings: list[Finding] = []
    for ref in refs:
        for problem in ref.problems:
            code = "SV102" if "reversed" in problem else "SV101"
            findings.append(
                Finding(
                    verifier="scripture",
                    severity=ERROR,
                    code=code,
                    message=problem,
                    path=path,
                    line=ref.line,
                    ref=ref.raw,
                )
            )
        if ref.valid:
            book = BY_NAME.get(ref.book)
            if book is not None:
                for span in ref.spans:
                    for ch, vs in ((span.start_chapter, span.start_verse), (span.end_chapter, span.end_verse)):
                        mt_match = check_mt_versification(book.name, ch, vs, book.chapter_length(ch))
                        if mt_match is not None:
                            findings.append(
                                Finding(
                                    verifier="scripture",
                                    severity=INFO,
                                    code="SV104",
                                    message=mt_match.note,
                                    path=path,
                                    line=ref.line,
                                    ref=ref.raw,
                                    details={"english_ref": mt_match.english_ref},
                                )
                            )
                            break
        if ref.open_ended and ref.valid:
            findings.append(
                Finding(
                    verifier="scripture",
                    severity=WARNING,
                    code="SV103",
                    message=(
                        f"{ref.raw} uses f/ff. An open-ended verse citation was counted "
                        "through the end of the chapter; a chapter-level f/ff was not expanded."
                    ),
                    path=path,
                    line=ref.line,
                    ref=ref.raw,
                )
            )
    return findings
