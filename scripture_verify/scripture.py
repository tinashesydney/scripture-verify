"""Parse Protestant and deuterocanonical scripture references."""

from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache

from scripture_verify.canon import ALIAS_INDEX, BY_NAME, Book, alias_patterns, normalize_alias
from scripture_verify.models import ERROR, INFO, WARNING, Finding
from scripture_verify.versification import (
    Versification,
    chapter_verse_count,
    check_mt_versification,
    scheme_chapter_count,
)
from scripture_verify.textutil import prepare_text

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
    versification: str = "english"
    column: int = 1

    @property
    def valid(self) -> bool:
        return not self.problems

    def to_osis(self) -> str:
        """OSIS reference, for example ``John.3.16`` or ``John.3.16-John.3.18``."""

        return self._format_book(BY_NAME[self.book].osis, dotted=True)

    def to_usfm(self) -> str:
        """USFM reference, for example ``JHN 3:16`` or ``JHN 3:16-18``."""

        return self._format_book(BY_NAME[self.book].usfm or self.book, dotted=False)

    def _format_book(self, book_id: str, *, dotted: bool) -> str:
        if not self.spans:
            return self.raw
        parts: list[str] = []
        for span in self.spans:
            parts.append(self._format_span(book_id, span, dotted=dotted))
        return "; ".join(parts)

    def _format_span(self, book_id: str, span: VerseSpan, *, dotted: bool) -> str:
        if not self.explicit_verses:
            if span.start_chapter == span.end_chapter:
                if dotted:
                    return f"{book_id}.{span.start_chapter}"
                return f"{book_id} {span.start_chapter}"
            if dotted:
                return f"{book_id}.{span.start_chapter}-{book_id}.{span.end_chapter}"
            return f"{book_id} {span.start_chapter}-{span.end_chapter}"
        if dotted:
            start = f"{book_id}.{span.start_chapter}.{span.start_verse}"
            if span.start_chapter == span.end_chapter and span.start_verse == span.end_verse:
                return start
            end = f"{book_id}.{span.end_chapter}.{span.end_verse}"
            return f"{start}-{end}"
        if span.start_chapter == span.end_chapter and span.start_verse == span.end_verse:
            return f"{book_id} {span.start_chapter}:{span.start_verse}"
        if span.start_chapter == span.end_chapter:
            return f"{book_id} {span.start_chapter}:{span.start_verse}-{span.end_verse}"
        return (
            f"{book_id} {span.start_chapter}:{span.start_verse}-"
            f"{span.end_chapter}:{span.end_verse}"
        )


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


def _chapter_span_length(book: Book, chapter: int, mode: Versification) -> int:
    """Verse count used while a citation is still being parsed.

    ``AUTO`` keeps an English chapter on the English table. A chapter that does
    not exist in English (Joel 4) takes the MT length so the span can be
    validated and expanded without an index error.
    """

    english = book.chapter_length(chapter)
    if mode == Versification.MT:
        return chapter_verse_count(book.name, chapter, english, Versification.MT) or 0
    if mode == Versification.ENGLISH:
        return english or 0
    if english:
        return english
    return chapter_verse_count(book.name, chapter, None, Versification.MT) or 0


def _book_starts_at(text: str, index: int) -> bool:
    """True when a book name, including ``1 John``, begins at ``index``."""

    return BOOK_RE.match(text, _skip_ws(text, index)) is not None


def _parse_tail(
    text: str,
    index: int,
    book: Book,
    *,
    implicit_chapter: int | None,
    mode: Versification,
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
            length = _chapter_span_length(book, implicit_chapter, mode)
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
            # Numbered books ("1 John", "2 Corinthians") start with a digit.
            # A new book name ends this citation before that digit is read as
            # another verse or chapter of the book already in hand.
            if _book_starts_at(text, after):
                break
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
                end_length = _chapter_span_length(book, end_chapter, mode)
                span = (number, 1, end_chapter, end_length)
                chapter_range = True
                context_chapter = end_chapter
            else:
                length = _chapter_span_length(book, number, mode)
                span = (number, 1, number, length)
                context_chapter = number
            explicit_this = False
        span, cursor, opened, note = _apply_following(text, cursor, span, explicit_this)
        if note:
            problems.append(note)
        if opened:
            open_ended = True
            start_chapter, start_verse, end_chapter, end_verse = span
            length = _chapter_span_length(book, end_chapter, mode) or end_verse
            span = (start_chapter, start_verse, end_chapter, length)
        spans.append(span)
        pos = cursor
        started = True
        expect_separator = True
        previous_explicit = explicit_this

    if not started:
        return None
    return spans, pos, explicit_verses, chapter_range, open_ended, problems


def _chapter_problem(book: Book, chapter: int, scheme: Versification) -> str | None:
    last = scheme_chapter_count(book.name, len(book.chapters), scheme)
    length = chapter_verse_count(book.name, chapter, book.chapter_length(chapter), scheme)
    if chapter < 1 or chapter > last or not length:
        return f"{book.name} {chapter} is outside {book.name} (chapters 1-{last})"
    return None


def _verse_problem(book: Book, chapter: int, verse: int, scheme: Versification) -> str | None:
    length = chapter_verse_count(book.name, chapter, book.chapter_length(chapter), scheme) or 0
    if verse < 1 or verse > length:
        return f"{book.name} {chapter}:{verse} is outside chapter {chapter} (verses 1-{length})"
    return None


def _problems_for_scheme(
    book: Book,
    spans: list[tuple[int, int, int, int]],
    scheme: Versification,
) -> list[str]:
    problems: list[str] = []
    for start_chapter, start_verse, end_chapter, end_verse in spans:
        start_chapter_problem = _chapter_problem(book, start_chapter, scheme)
        if start_chapter_problem:
            if start_chapter_problem not in problems:
                problems.append(start_chapter_problem)
            continue
        if (start_chapter, start_verse) != (end_chapter, end_verse):
            end_chapter_problem = _chapter_problem(book, end_chapter, scheme)
            if end_chapter_problem:
                if end_chapter_problem not in problems:
                    problems.append(end_chapter_problem)
                continue
        if (end_chapter, end_verse) < (start_chapter, start_verse):
            problems.append(
                f"{book.name} {start_chapter}:{start_verse}-{end_chapter}:{end_verse} is reversed"
            )
            continue
        points = [(start_chapter, start_verse)]
        if (start_chapter, start_verse) != (end_chapter, end_verse):
            points.append((end_chapter, end_verse))
        for chapter, verse in points:
            verse_problem = _verse_problem(book, chapter, verse, scheme)
            if verse_problem and verse_problem not in problems:
                problems.append(verse_problem)
    return problems


def _uses_mt_only_chapter(book: Book, spans: list[tuple[int, int, int, int]]) -> bool:
    """True when a span reaches a chapter that exists in the MT and not in English."""

    last = len(book.chapters)
    for start_chapter, _start_verse, end_chapter, _end_verse in spans:
        for chapter in (start_chapter, end_chapter):
            if chapter <= last:
                continue
            if chapter_verse_count(book.name, chapter, None, Versification.MT):
                return True
    return False


def _resolve_spans(
    book: Book,
    spans: list[tuple[int, int, int, int]],
    mode: Versification,
) -> tuple[str, list[str]]:
    """Resolve ``AUTO`` and return ``(english|mt, problems)``."""

    if mode == Versification.ENGLISH:
        return Versification.ENGLISH.value, _problems_for_scheme(book, spans, Versification.ENGLISH)
    if mode == Versification.MT:
        return Versification.MT.value, _problems_for_scheme(book, spans, Versification.MT)
    english_problems = _problems_for_scheme(book, spans, Versification.ENGLISH)
    if not english_problems:
        return Versification.ENGLISH.value, []
    mt_problems = _problems_for_scheme(book, spans, Versification.MT)
    if not mt_problems:
        return Versification.MT.value, []
    if _uses_mt_only_chapter(book, spans):
        return Versification.MT.value, mt_problems
    return Versification.ENGLISH.value, english_problems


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


def _lxx_marked(text: str, end: int) -> bool:
    """True when the citation is explicitly labeled as Septuagint numbering."""

    window = text[end : end + 32]
    return re.match(r"[ \t]*(?:LXX|Septuagint)\b", window, re.IGNORECASE) is not None


def _looks_like_url(text: str, start: int) -> bool:
    window = text[max(0, start - 12) : start].lower()
    return "http" in window or "://" in window or window.endswith("/")


def _book_for_match(match: re.Match[str]) -> Book | None:
    return ALIAS_INDEX.get(normalize_alias(match.group(0)))


_ORPHAN_NUMBER = re.compile(r"([1-9])[ \t]*$")


def _orphan_book_number(text: str, match: re.Match[str]) -> bool:
    """True when a leading numeral belongs to another book, or to none.

    ``4 Ezra`` is 2 Esdras, not Ezra. ``5 Ezra`` is not a book this canon
    knows, so the trailing ``Ezra`` must not be read on its own.
    """

    start = match.start()
    window = text[max(0, start - 6) : start]
    found = _ORPHAN_NUMBER.search(window)
    if not found:
        return False
    # ``$`` matches before a trailing newline, so a verse number that ends the
    # previous line is not a prefix of the next book (``Genesis 1:1`` / ``Exodus``).
    if "\n" in window[found.end() :]:
        return False
    number_at = start - (len(window) - found.start(1))
    if number_at > 0 and (text[number_at - 1].isdigit() or text[number_at - 1].isalpha()):
        return False
    combined = normalize_alias(f"{found.group(1)} {match.group(0)}")
    numbered = ALIAS_INDEX.get(combined)
    current = _book_for_match(match)
    if numbered is None or current is None:
        return True
    return numbered.name != current.name


def _display_raw(fragment: str) -> str:
    """Citation text safe to embed in a report.

    The slice comes from the masked manuscript. Newlines, backticks, and C0/C1
    controls collapse to spaces so a fenced sample cannot inject a command.
    """

    chars: list[str] = []
    for char in fragment:
        code = ord(char)
        if char in "`\n\r\t" or code < 0x20 or 0x7F <= code <= 0x9F:
            chars.append(" ")
        else:
            chars.append(char)
    return re.sub(r" {2,}", " ", "".join(chars)).strip()


def _reference_from_match(
    text: str,
    match: re.Match[str],
    *,
    source: str | None = None,
    mode: Versification = Versification.AUTO,
) -> ScriptureRef | None:
    book = _book_for_match(match)
    if book is None:
        return None
    raw_source = source if source is not None else text
    alias = match.group(0)
    implicit = 1 if book.single_chapter and re.search(r"\d\s*$", alias) else None
    parsed = _parse_tail(text, match.end(), book, implicit_chapter=implicit, mode=mode)
    if parsed is None:
        return None
    spans_raw, end, explicit, chapter_range, open_ended, notes = parsed
    if _reject_ambiguous(text, book, match.start(), end, explicit, chapter_range):
        return None
    resolved, bounds = _resolve_spans(book, spans_raw, mode)
    problems = list(notes)
    problems.extend(bounds)
    # Drop the chapter-level f/ff note from hard problems; it is a warning via open flag.
    hard = tuple(problem for problem in problems if not problem.startswith("f/ff"))
    # "Jeremiah 38:31 LXX" is Septuagint numbering, not an English bounds error.
    if _lxx_marked(raw_source, end):
        hard = tuple(problem for problem in hard if "reversed" in problem)
    warning_note = any(problem.startswith("f/ff") for problem in problems)
    spans = tuple(
        VerseSpan(start_chapter, start_verse, end_chapter, end_verse)
        for start_chapter, start_verse, end_chapter, end_verse in spans_raw
    )
    raw = _display_raw(text[match.start() : end])
    line, column = prepare_text(raw_source).line_column(match.start())
    return ScriptureRef(
        raw=raw,
        book=book.name,
        start=match.start(),
        end=end,
        line=line,
        spans=spans,
        explicit_verses=explicit,
        chapter_range=chapter_range,
        open_ended=open_ended or warning_note,
        problems=hard,
        versification=resolved,
        column=column,
    )


def find_scripture_refs(
    text: str,
    *,
    versification: Versification | str = Versification.AUTO,
) -> list[ScriptureRef]:
    """Return scripture citations in ``text``, in reading order."""

    mode = Versification.parse(versification)
    masked = prepare_text(text).masked
    refs: list[ScriptureRef] = []
    cursor = 0
    for match in BOOK_RE.finditer(masked):
        if match.start() < cursor or _looks_like_url(masked, match.start()):
            continue
        if _orphan_book_number(masked, match):
            continue
        ref = _reference_from_match(masked, match, source=text, mode=mode)
        if ref is None:
            continue
        refs.append(ref)
        cursor = ref.end
    return refs


def parse_ref_at(
    text: str,
    index: int,
    *,
    versification: Versification | str = Versification.AUTO,
) -> ScriptureRef | None:
    """Parse one scripture reference beginning at ``index``.

    Leading whitespace and an optional ``on`` / ``to`` are skipped so commentator
    lines such as ``Rashi on Genesis 1:1`` can hand the parser the word ``on``.
    """

    masked = prepare_text(text).masked
    pos = index
    while pos < len(masked) and masked[pos] in " \t\r\n,":
        pos += 1
    lead = re.match(r"(?i)(?:on|to|ad)\b[ \t]*", masked[pos:])
    if lead:
        pos += lead.end()
    match = BOOK_RE.match(masked, pos)
    if not match or _orphan_book_number(masked, match):
        return None
    return _reference_from_match(
        masked,
        match,
        source=text,
        mode=Versification.parse(versification),
    )


@lru_cache(maxsize=4096)
def _cached_verse_keys(
    book_name: str,
    versification: str,
    spans: tuple[VerseSpan, ...],
) -> tuple[tuple[str, int, int], ...]:
    """Expand one citation. Repeated verses in a long manuscript hit this cache."""

    book = BY_NAME[book_name]
    scheme = Versification.parse(versification)
    if scheme == Versification.AUTO:
        scheme = Versification.ENGLISH
    keys: list[tuple[str, int, int]] = []
    for span in spans:
        for chapter in range(span.start_chapter, span.end_chapter + 1):
            length = chapter_verse_count(book.name, chapter, book.chapter_length(chapter), scheme)
            if not length:
                return tuple(keys)
            start_verse = span.start_verse if chapter == span.start_chapter else 1
            end_verse = span.end_verse if chapter == span.end_chapter else length
            for verse in range(start_verse, end_verse + 1):
                keys.append((book_name, chapter, verse))
    return tuple(keys)


def iter_verse_keys(ref: ScriptureRef):
    """Yield ``(book, chapter, verse)`` for a valid reference.

    Chapter lengths come from the versification stored on ``ref``. An MT
    citation of Joel 4 never indexes the English chapter table.
    """

    if ref.problems:
        return
    yield from _cached_verse_keys(ref.book, ref.versification, ref.spans)


def occurrence_count(ref: ScriptureRef) -> int:
    if ref.problems:
        return 0
    return len(_cached_verse_keys(ref.book, ref.versification, ref.spans))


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
                    column=ref.column,
                    ref=ref.raw,
                )
            )
        if ref.valid and ref.versification == Versification.MT.value:
            book = BY_NAME.get(ref.book)
            mt_match = None
            if book is not None:
                for span in ref.spans:
                    for ch, vs in ((span.start_chapter, span.start_verse), (span.end_chapter, span.end_verse)):
                        mt_match = check_mt_versification(book.name, ch, vs, book.chapter_length(ch))
                        if mt_match is not None:
                            break
                    if mt_match is not None:
                        break
            if mt_match is not None:
                findings.append(
                    Finding(
                        verifier="scripture",
                        severity=INFO,
                        code="SV104",
                        message=mt_match.note,
                        path=path,
                        line=ref.line,
                        column=ref.column,
                        ref=ref.raw,
                        details={"english_ref": mt_match.english_ref},
                    )
                )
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
                    column=ref.column,
                    ref=ref.raw,
                )
            )
    return findings
