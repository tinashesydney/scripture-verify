"""Hebrew (Masoretic Text) vs English versification offset mapping.

One resolver is shared by parsing, validation, and verse expansion. ``AUTO``
keeps a citation on the English chapter table when it fits, and uses Hebrew/MT
chapter lengths only when the citation is outside English bounds but inside
the MT table (Joel 3/4, Malachi 3:19–24, Psalm superscriptions, Jonah 2,
Isaiah 8:23).
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum


class Versification(str, Enum):
    """Requested or resolved chapter-and-verse numbering."""

    ENGLISH = "english"
    MT = "mt"
    AUTO = "auto"

    @classmethod
    def parse(cls, value: "Versification | str | None") -> "Versification":
        if isinstance(value, cls):
            return value
        if value is None:
            return cls.AUTO
        key = str(value).strip().lower()
        try:
            return cls(key)
        except ValueError as exc:
            raise ValueError(
                f"Unknown versification {value!r}. Use english, mt, or auto."
            ) from exc


@dataclass(frozen=True)
class VersificationMatch:
    book: str
    mt_chapter: int
    mt_verse: int
    english_ref: str
    note: str


# Psalms whose Masoretic Hebrew numbering adds +1 verse for the superscription
# (and +2 for Psalms 51, 52, 54, 60 where the superscription spans two MT verses).
_PSALM_SUPERSCRIPTION_PLUS_1: frozenset[int] = frozenset({
    3, 4, 5, 6, 7, 8, 9, 12, 13, 18, 19, 20, 21, 22, 30, 31, 34, 36, 38, 39,
    40, 41, 42, 44, 45, 46, 47, 48, 49, 53, 55, 56, 57, 58, 59, 61, 62, 63,
    64, 65, 67, 68, 69, 70, 75, 76, 77, 80, 81, 83, 84, 85, 88, 89, 92, 102,
    108, 140, 142,
})
_PSALM_SUPERSCRIPTION_PLUS_2: frozenset[int] = frozenset({51, 52, 54, 60})

# Additional MT chapter/verse extensions beyond English (KJV/NASB/ESV) chapter lengths.
# Maps (book_name, mt_chapter) -> (mt_max_verse, explanation, english_mapping_hint)
_MT_CHAPTER_OVERRIDES: dict[tuple[str, int], tuple[int, str, str]] = {
    ("Genesis", 32): (33, "Hebrew MT Genesis 32:1 corresponds to English Genesis 31:55 (+1 offset).", "Genesis 31:55-32:32"),
    ("Exodus", 7): (29, "Hebrew MT Exodus 7:26-29 corresponds to English Exodus 8:1-4.", "Exodus 8:1-4"),
    ("Exodus", 21): (37, "Hebrew MT Exodus 21:37 corresponds to English Exodus 22:1.", "Exodus 22:1"),
    ("Leviticus", 5): (26, "Hebrew MT Leviticus 5:20-26 corresponds to English Leviticus 6:1-7.", "Leviticus 6:1-7"),
    ("Numbers", 17): (28, "Hebrew MT Numbers 17:1-15 corresponds to English Numbers 16:36-50.", "Numbers 16:36-17:13"),
    ("Numbers", 30): (17, "Hebrew MT Numbers 30:1 corresponds to English Numbers 29:40.", "Numbers 29:40-30:16"),
    ("Deuteronomy", 13): (19, "Hebrew MT Deuteronomy 13:1 corresponds to English Deuteronomy 12:32.", "Deuteronomy 12:32-13:18"),
    ("Deuteronomy", 23): (26, "Hebrew MT Deuteronomy 23:1 corresponds to English Deuteronomy 22:30.", "Deuteronomy 22:30-23:25"),
    ("Deuteronomy", 28): (69, "Hebrew MT Deuteronomy 28:69 corresponds to English Deuteronomy 29:1.", "Deuteronomy 29:1"),
    ("1 Samuel", 24): (23, "Hebrew MT 1 Samuel 24:1 corresponds to English 1 Samuel 23:29.", "1 Samuel 23:29-24:22"),
    ("1 Kings", 5): (32, "Hebrew MT 1 Kings 5:1-14 corresponds to English 1 Kings 4:21-34.", "1 Kings 4:21-5:18"),
    ("1 Kings", 22): (54, "Hebrew MT 1 Kings 22:44-54 differs by +1 from English.", "1 Kings 22:43-53"),
    ("2 Kings", 12): (22, "Hebrew MT 2 Kings 12:1 corresponds to English 2 Kings 11:21.", "2 Kings 11:21-12:21"),
    ("Isaiah", 8): (23, "Hebrew MT Isaiah 8:23 corresponds to English Isaiah 9:1.", "Isaiah 9:1"),
    ("Jeremiah", 8): (23, "Hebrew MT Jeremiah 8:23 corresponds to English Jeremiah 9:1.", "Jeremiah 9:1"),
    ("Ezekiel", 21): (37, "Hebrew MT Ezekiel 21:1-5 corresponds to English Ezekiel 20:45-49.", "Ezekiel 20:45-21:32"),
    ("Daniel", 3): (33, "Hebrew/Aramaic MT Daniel 3:31-33 corresponds to English Daniel 4:1-3.", "Daniel 4:1-3"),
    ("Daniel", 6): (29, "Hebrew/Aramaic MT Daniel 6:1 corresponds to English Daniel 5:31.", "Daniel 5:31-6:28"),
    ("Hosea", 2): (25, "Hebrew MT Hosea 2:1-2 corresponds to English Hosea 1:10-11.", "Hosea 1:10-2:23"),
    ("Hosea", 12): (15, "Hebrew MT Hosea 12:1 corresponds to English Hosea 11:12.", "Hosea 11:12-12:14"),
    ("Hosea", 14): (10, "Hebrew MT Hosea 14:1 corresponds to English Hosea 13:16.", "Hosea 13:16-14:9"),
    ("Joel", 3): (5, "Hebrew MT Joel 3:1-5 corresponds to English Joel 2:28-32.", "Joel 2:28-32"),
    ("Joel", 4): (21, "Hebrew MT Joel 4:1-21 corresponds to English Joel 3:1-21.", "Joel 3:1-21"),
    ("Jonah", 2): (11, "Hebrew MT Jonah 2:1 corresponds to English Jonah 1:17.", "Jonah 1:17-2:10"),
    ("Micah", 4): (14, "Hebrew MT Micah 4:14 corresponds to English Micah 5:1.", "Micah 5:1"),
    ("Nahum", 2): (14, "Hebrew MT Nahum 2:1 corresponds to English Nahum 1:15.", "Nahum 1:15-2:13"),
    ("Zechariah", 2): (17, "Hebrew MT Zechariah 2:1-4 corresponds to English Zechariah 1:18-21.", "Zechariah 1:18-2:13"),
    ("Malachi", 3): (24, "Hebrew MT Malachi 3:19-24 corresponds to English Malachi 4:1-6.", "Malachi 4:1-6"),
}

# Extra MT chapters that do not exist in English chapter numbering.
_MT_EXTRA_CHAPTERS: dict[tuple[str, int], tuple[int, str, str]] = {
    ("Joel", 4): (21, "Hebrew MT Joel chapter 4 corresponds to English Joel chapter 3.", "Joel 3:1-21"),
}


def mt_verse_count(book: str, chapter: int, english_length: int | None) -> int | None:
    """Return the Hebrew/MT verse count for one chapter.

    The count is the MT length itself. Joel 3 is 5 verses in the MT even though
    the English chapter has 21. Chapters that exist only in the MT (Joel 4)
    return that length. Chapters with no MT difference keep the English length.
    """

    if book == "Psalms" and english_length is not None:
        if chapter in _PSALM_SUPERSCRIPTION_PLUS_2:
            return english_length + 2
        if chapter in _PSALM_SUPERSCRIPTION_PLUS_1:
            return english_length + 1
    override = _MT_CHAPTER_OVERRIDES.get((book, chapter))
    if override is not None:
        return override[0]
    extra = _MT_EXTRA_CHAPTERS.get((book, chapter))
    if extra is not None:
        return extra[0]
    return english_length


def mt_chapter_length(book: str, chapter: int, english_length: int | None) -> int | None:
    """Return the Hebrew/MT verse count for one chapter."""

    return mt_verse_count(book, chapter, english_length)


def chapter_verse_count(
    book: str,
    chapter: int,
    english_length: int | None,
    scheme: Versification,
) -> int | None:
    """Verse count for ``chapter`` once versification has been resolved.

    ``AUTO`` is a request mode, not a length table. Callers resolve it to
    ``ENGLISH`` or ``MT`` before asking for a count.
    """

    if scheme == Versification.MT:
        return mt_verse_count(book, chapter, english_length)
    return english_length


def scheme_chapter_count(book: str, english_chapters: int, scheme: Versification) -> int:
    """Last chapter number that exists in ``scheme``."""

    if scheme != Versification.MT:
        return english_chapters
    highest = english_chapters
    for name, chapter in _MT_EXTRA_CHAPTERS:
        if name == book:
            highest = max(highest, chapter)
    for name, chapter in _MT_CHAPTER_OVERRIDES:
        if name == book:
            highest = max(highest, chapter)
    return highest


def check_mt_versification(
    book: str,
    chapter: int,
    verse: int,
    english_length: int | None,
) -> VersificationMatch | None:
    """If (book, chapter, verse) is out of English bounds but valid in Hebrew/MT, return details."""
    if book == "Psalms" and english_length is not None and verse > english_length:
        offset = 2 if chapter in _PSALM_SUPERSCRIPTION_PLUS_2 else (1 if chapter in _PSALM_SUPERSCRIPTION_PLUS_1 else 0)
        if offset and verse <= english_length + offset:
            eng_v = max(1, verse - offset)
            return VersificationMatch(
                book=book,
                mt_chapter=chapter,
                mt_verse=verse,
                english_ref=f"Psalms {chapter}:{eng_v}",
                note=(
                    f"Psalms {chapter}:{verse} is valid in Hebrew/MT versification "
                    f"(+{offset} superscription offset; English Psalms {chapter}:{eng_v})."
                ),
            )
    if english_length is None:
        extra = _MT_EXTRA_CHAPTERS.get((book, chapter))
        if extra and 1 <= verse <= extra[0]:
            return VersificationMatch(
                book=book,
                mt_chapter=chapter,
                mt_verse=verse,
                english_ref=extra[2],
                note=f"{book} {chapter}:{verse} is valid in Hebrew/MT versification ({extra[1]}).",
            )
        return None
    override = _MT_CHAPTER_OVERRIDES.get((book, chapter))
    if override and verse > english_length and verse <= override[0]:
        return VersificationMatch(
            book=book,
            mt_chapter=chapter,
            mt_verse=verse,
            english_ref=override[2],
            note=f"{book} {chapter}:{verse} is valid in Hebrew/MT versification ({override[1]}).",
        )
    return None
