"""Biblical book names, aliases, and English verse counts.

Chapter lengths follow the 1769 King James versification, including the
Apocrypha as printed in that tradition. Three acceptance exceptions are
applied on top of that table:

- 3 John allows 15 verses so an NASB or ESV citation of 3 John 15 is
  accepted. The KJV prints that closing sentence as verse 14.
- Prayer of Manasseh allows 15 verses. Some editions print one paragraph;
  others number verses 1 through 15.
- 3 Maccabees and 4 Maccabees use a per-chapter cap of 40 verses. Those
  books are outside the King James Apocrypha table this module was drawn
  from, and the cap is only an acceptance limit.
"""

from __future__ import annotations

import re
from dataclasses import dataclass


@dataclass(frozen=True)
class Book:
    """One biblical book and the verse counts used to measure citations."""

    name: str
    testament: str
    chapters: tuple[int, ...]
    aliases: tuple[str, ...]
    ambiguous_chapter: bool = False
    sefaria_name: str = ""

    @property
    def verse_total(self) -> int:
        return sum(self.chapters)

    @property
    def single_chapter(self) -> bool:
        return len(self.chapters) == 1

    def chapter_length(self, chapter: int) -> int | None:
        if 1 <= chapter <= len(self.chapters):
            return self.chapters[chapter - 1]
        return None

    @property
    def usfm(self) -> str:
        """USFM 3-letter book code, uppercase. Empty for books outside the protocanon."""

        return USFM_CODE.get(self.name, "")

    @property
    def osis(self) -> str:
        """OSIS book identifier. Empty for books outside the protocanon."""

        return OSIS_CODE.get(self.name, "")


BOOKS: tuple[Book, ...] = (
    Book(
        name='Genesis',
        testament='ot',
        chapters=(31, 25, 24, 26, 32, 22, 24, 22, 29, 32, 32, 20, 18, 24, 21, 16, 27, 33, 38, 18, 34, 24, 20, 67, 34, 35, 46, 22, 35, 43, 55, 32, 20, 31, 29, 43, 36, 30, 23, 23, 57, 38, 34, 34, 28, 34, 31, 22, 33, 26,),
        aliases=('genesis', 'gen', 'ge', 'gn',),
        ambiguous_chapter=False,
        sefaria_name='Genesis',
    ),
    Book(
        name='Exodus',
        testament='ot',
        chapters=(22, 25, 22, 31, 23, 30, 25, 32, 35, 29, 10, 51, 22, 31, 27, 36, 16, 27, 25, 26, 36, 31, 33, 18, 40, 37, 21, 43, 46, 38, 18, 35, 23, 35, 35, 38, 29, 31, 43, 38,),
        aliases=('exodus', 'exod', 'exo', 'ex',),
        ambiguous_chapter=False,
        sefaria_name='Exodus',
    ),
    Book(
        name='Leviticus',
        testament='ot',
        chapters=(17, 16, 17, 35, 19, 30, 38, 36, 24, 20, 47, 8, 59, 57, 33, 34, 16, 30, 37, 27, 24, 33, 44, 23, 55, 46, 34,),
        aliases=('leviticus', 'lev', 'le', 'lv',),
        ambiguous_chapter=False,
        sefaria_name='Leviticus',
    ),
    Book(
        name='Numbers',
        testament='ot',
        chapters=(54, 34, 51, 49, 31, 27, 89, 26, 23, 36, 35, 16, 33, 45, 41, 50, 13, 32, 22, 29, 35, 41, 30, 25, 18, 65, 23, 31, 40, 16, 54, 42, 56, 29, 34, 13,),
        aliases=('numbers', 'num', 'nu', 'nm', 'nb',),
        ambiguous_chapter=True,
        sefaria_name='Numbers',
    ),
    Book(
        name='Deuteronomy',
        testament='ot',
        chapters=(46, 37, 29, 49, 33, 25, 26, 20, 29, 22, 32, 32, 18, 29, 23, 22, 20, 22, 21, 20, 23, 30, 25, 22, 19, 19, 26, 68, 29, 20, 30, 52, 29, 12,),
        aliases=('deuteronomy', 'deut', 'deu', 'dt',),
        ambiguous_chapter=False,
        sefaria_name='Deuteronomy',
    ),
    Book(
        name='Joshua',
        testament='ot',
        chapters=(18, 24, 17, 24, 15, 27, 26, 35, 27, 43, 23, 24, 33, 15, 63, 10, 18, 28, 51, 9, 45, 34, 16, 33,),
        aliases=('joshua', 'josh', 'jos',),
        ambiguous_chapter=True,
        sefaria_name='Joshua',
    ),
    Book(
        name='Judges',
        testament='ot',
        chapters=(36, 23, 31, 24, 31, 40, 25, 35, 57, 18, 40, 15, 25, 20, 20, 31, 13, 31, 30, 48, 25,),
        aliases=('judges', 'judg', 'jdg', 'jg', 'jdgs',),
        ambiguous_chapter=False,
        sefaria_name='Judges',
    ),
    Book(
        name='Ruth',
        testament='ot',
        chapters=(22, 23, 18, 22,),
        aliases=('ruth', 'rth', 'ru', 'rut',),
        ambiguous_chapter=True,
        sefaria_name='Ruth',
    ),
    Book(
        name='1 Samuel',
        testament='ot',
        chapters=(28, 36, 21, 22, 12, 21, 17, 22, 27, 27, 15, 25, 23, 52, 35, 23, 58, 30, 24, 42, 15, 23, 29, 22, 44, 25, 12, 25, 11, 31, 13,),
        aliases=('1 samuel', '1samuel', '1 sam', '1sam', '1 sa', '1sa', '1 sm', '1sm', 'i samuel', 'i sam', 'i sa', 'i sm', '1st samuel', '1st sam', '1st sa', '1st sm', 'first samuel', 'first sam', 'first sa', 'first sm',),
        ambiguous_chapter=False,
        sefaria_name='1 Samuel',
    ),
    Book(
        name='2 Samuel',
        testament='ot',
        chapters=(27, 32, 39, 12, 25, 23, 29, 18, 13, 19, 27, 31, 39, 33, 37, 23, 29, 33, 43, 26, 22, 51, 39, 25,),
        aliases=('2 samuel', '2samuel', '2 sam', '2sam', '2 sa', '2sa', '2 sm', '2sm', 'ii samuel', 'ii sam', 'ii sa', 'ii sm', '2nd samuel', '2nd sam', '2nd sa', '2nd sm', 'second samuel', 'second sam', 'second sa', 'second sm',),
        ambiguous_chapter=False,
        sefaria_name='2 Samuel',
    ),
    Book(
        name='1 Kings',
        testament='ot',
        chapters=(53, 46, 28, 34, 18, 38, 51, 66, 28, 29, 43, 33, 34, 31, 34, 34, 24, 46, 21, 43, 29, 53,),
        aliases=('1 kings', '1kings', '1 kgs', '1kgs', '1 ki', '1ki', 'i kings', 'i kgs', 'i ki', '1st kings', '1st kgs', '1st ki', 'first kings', 'first kgs', 'first ki',),
        ambiguous_chapter=False,
        sefaria_name='1 Kings',
    ),
    Book(
        name='2 Kings',
        testament='ot',
        chapters=(18, 25, 27, 44, 27, 33, 20, 29, 37, 36, 21, 21, 25, 29, 38, 20, 41, 37, 37, 21, 26, 20, 37, 20, 30,),
        aliases=('2 kings', '2kings', '2 kgs', '2kgs', '2 ki', '2ki', 'ii kings', 'ii kgs', 'ii ki', '2nd kings', '2nd kgs', '2nd ki', 'second kings', 'second kgs', 'second ki',),
        ambiguous_chapter=False,
        sefaria_name='2 Kings',
    ),
    Book(
        name='1 Chronicles',
        testament='ot',
        chapters=(54, 55, 24, 43, 26, 81, 40, 40, 44, 14, 47, 40, 14, 17, 29, 43, 27, 17, 19, 8, 30, 19, 32, 31, 31, 32, 34, 21, 30,),
        aliases=('1 chronicles', '1chronicles', '1 chron', '1chron', '1 chr', '1chr', '1 ch', '1ch', 'i chronicles', 'i chron', 'i chr', 'i ch', '1st chronicles', '1st chron', '1st chr', '1st ch', 'first chronicles', 'first chron', 'first chr', 'first ch',),
        ambiguous_chapter=False,
        sefaria_name='1 Chronicles',
    ),
    Book(
        name='2 Chronicles',
        testament='ot',
        chapters=(17, 18, 17, 22, 14, 42, 22, 18, 31, 19, 23, 16, 22, 15, 19, 14, 19, 34, 11, 37, 20, 12, 21, 27, 28, 23, 9, 27, 36, 27, 21, 33, 25, 33, 27, 23,),
        aliases=('2 chronicles', '2chronicles', '2 chron', '2chron', '2 chr', '2chr', '2 ch', '2ch', 'ii chronicles', 'ii chron', 'ii chr', 'ii ch', '2nd chronicles', '2nd chron', '2nd chr', '2nd ch', 'second chronicles', 'second chron', 'second chr', 'second ch',),
        ambiguous_chapter=False,
        sefaria_name='2 Chronicles',
    ),
    Book(
        name='Ezra',
        testament='ot',
        chapters=(11, 70, 13, 24, 17, 22, 28, 36, 15, 44,),
        aliases=('ezra', 'ezr',),
        ambiguous_chapter=True,
        sefaria_name='Ezra',
    ),
    Book(
        name='Nehemiah',
        testament='ot',
        chapters=(11, 20, 32, 23, 19, 19, 73, 18, 38, 39, 36, 47, 31,),
        aliases=('nehemiah', 'neh', 'ne',),
        ambiguous_chapter=False,
        sefaria_name='Nehemiah',
    ),
    Book(
        name='Esther',
        testament='ot',
        chapters=(22, 23, 15, 17, 14, 14, 10, 17, 32, 3,),
        aliases=('esther', 'esth', 'est',),
        ambiguous_chapter=True,
        sefaria_name='Esther',
    ),
    Book(
        name='Job',
        testament='ot',
        chapters=(22, 13, 26, 21, 27, 30, 21, 22, 35, 22, 20, 25, 28, 22, 35, 22, 16, 21, 29, 29, 34, 30, 17, 25, 6, 14, 23, 28, 25, 31, 40, 22, 33, 37, 16, 33, 24, 41, 30, 24, 34, 17,),
        aliases=('job', 'jb',),
        ambiguous_chapter=True,
        sefaria_name='Job',
    ),
    Book(
        name='Psalms',
        testament='ot',
        chapters=(6, 12, 8, 8, 12, 10, 17, 9, 20, 18, 7, 8, 6, 7, 5, 11, 15, 50, 14, 9, 13, 31, 6, 10, 22, 12, 14, 9, 11, 12, 24, 11, 22, 22, 28, 12, 40, 22, 13, 17, 13, 11, 5, 26, 17, 11, 9, 14, 20, 23, 19, 9, 6, 7, 23, 13, 11, 11, 17, 12, 8, 12, 11, 10, 13, 20, 7, 35, 36, 5, 24, 20, 28, 23, 10, 12, 20, 72, 13, 19, 16, 8, 18, 12, 13, 17, 7, 18, 52, 17, 16, 15, 5, 23, 11, 13, 12, 9, 9, 5, 8, 28, 22, 35, 45, 48, 43, 13, 31, 7, 10, 10, 9, 8, 18, 19, 2, 29, 176, 7, 8, 9, 4, 8, 5, 6, 5, 6, 8, 8, 3, 18, 3, 3, 21, 26, 9, 8, 24, 13, 10, 7, 12, 15, 21, 10, 20, 14, 9, 6,),
        aliases=('psalms', 'psalm', 'psa', 'pss', 'ps',),
        ambiguous_chapter=False,
        sefaria_name='Psalms',
    ),
    Book(
        name='Proverbs',
        testament='ot',
        chapters=(33, 22, 35, 27, 23, 35, 27, 36, 18, 32, 31, 28, 25, 35, 33, 33, 28, 24, 29, 30, 31, 29, 35, 34, 28, 28, 27, 28, 27, 33, 31,),
        aliases=('proverbs', 'proverb', 'prov', 'prv', 'pr', 'pro',),
        ambiguous_chapter=False,
        sefaria_name='Proverbs',
    ),
    Book(
        name='Ecclesiastes',
        testament='ot',
        chapters=(18, 26, 22, 16, 20, 12, 29, 17, 18, 20, 10, 14,),
        aliases=('ecclesiastes', 'eccles', 'eccl', 'ecc', 'qoh', 'qoheleth',),
        ambiguous_chapter=False,
        sefaria_name='Ecclesiastes',
    ),
    Book(
        name='Song of Songs',
        testament='ot',
        chapters=(17, 17, 11, 16, 16, 13, 13, 14,),
        aliases=('song of songs', 'song of solomon', 'canticles', 'canticle of canticles', 'cant', 'song', 'sng',),
        ambiguous_chapter=False,
        sefaria_name='Song of Songs',
    ),
    Book(
        name='Isaiah',
        testament='ot',
        chapters=(31, 22, 26, 6, 30, 13, 25, 22, 21, 34, 16, 6, 22, 32, 9, 14, 14, 7, 25, 6, 17, 25, 18, 23, 12, 21, 13, 29, 24, 33, 9, 20, 24, 17, 10, 22, 38, 22, 8, 31, 29, 25, 28, 28, 25, 13, 15, 22, 26, 11, 23, 15, 12, 17, 13, 12, 21, 14, 21, 22, 11, 12, 19, 12, 25, 24,),
        aliases=('isaiah', 'isa',),
        ambiguous_chapter=False,
        sefaria_name='Isaiah',
    ),
    Book(
        name='Jeremiah',
        testament='ot',
        chapters=(19, 37, 25, 31, 31, 30, 34, 22, 26, 25, 23, 17, 27, 22, 21, 21, 27, 23, 15, 18, 14, 30, 40, 10, 38, 24, 22, 17, 32, 24, 40, 44, 26, 22, 19, 32, 21, 28, 18, 16, 18, 22, 13, 30, 5, 28, 7, 47, 39, 46, 64, 34,),
        aliases=('jeremiah', 'jer',),
        ambiguous_chapter=False,
        sefaria_name='Jeremiah',
    ),
    Book(
        name='Lamentations',
        testament='ot',
        chapters=(22, 22, 66, 22, 22,),
        aliases=('lamentations', 'lam',),
        ambiguous_chapter=False,
        sefaria_name='Lamentations',
    ),
    Book(
        name='Ezekiel',
        testament='ot',
        chapters=(28, 10, 27, 17, 17, 14, 27, 18, 11, 22, 25, 28, 23, 23, 8, 63, 24, 32, 14, 49, 32, 31, 49, 27, 17, 21, 36, 26, 21, 26, 18, 32, 33, 31, 15, 38, 28, 23, 29, 49, 26, 20, 27, 31, 25, 24, 23, 35,),
        aliases=('ezekiel', 'ezek', 'eze', 'ezk',),
        ambiguous_chapter=False,
        sefaria_name='Ezekiel',
    ),
    Book(
        name='Daniel',
        testament='ot',
        chapters=(21, 49, 30, 37, 31, 28, 28, 27, 27, 21, 45, 13,),
        aliases=('daniel', 'dan', 'dn',),
        ambiguous_chapter=True,
        sefaria_name='Daniel',
    ),
    Book(
        name='Hosea',
        testament='ot',
        chapters=(11, 23, 5, 19, 15, 11, 16, 14, 17, 15, 12, 14, 16, 9,),
        aliases=('hosea', 'hos',),
        ambiguous_chapter=True,
        sefaria_name='Hosea',
    ),
    Book(
        name='Joel',
        testament='ot',
        chapters=(20, 32, 21,),
        aliases=('joel', 'jl', 'jol',),
        ambiguous_chapter=True,
        sefaria_name='Joel',
    ),
    Book(
        name='Amos',
        testament='ot',
        chapters=(15, 16, 15, 13, 27, 14, 17, 14, 15,),
        aliases=('amos', 'amo',),
        ambiguous_chapter=True,
        sefaria_name='Amos',
    ),
    Book(
        name='Obadiah',
        testament='ot',
        chapters=(21,),
        aliases=('obadiah', 'obad', 'ob', 'oba',),
        ambiguous_chapter=False,
        sefaria_name='Obadiah',
    ),
    Book(
        name='Jonah',
        testament='ot',
        chapters=(17, 10, 10, 11,),
        aliases=('jonah', 'jnh', 'jon',),
        ambiguous_chapter=True,
        sefaria_name='Jonah',
    ),
    Book(
        name='Micah',
        testament='ot',
        chapters=(16, 13, 12, 13, 15, 16, 20,),
        aliases=('micah', 'mic',),
        ambiguous_chapter=True,
        sefaria_name='Micah',
    ),
    Book(
        name='Nahum',
        testament='ot',
        chapters=(15, 13, 19,),
        aliases=('nahum', 'nah', 'nam',),
        ambiguous_chapter=True,
        sefaria_name='Nahum',
    ),
    Book(
        name='Habakkuk',
        testament='ot',
        chapters=(17, 20, 19,),
        aliases=('habakkuk', 'hab',),
        ambiguous_chapter=False,
        sefaria_name='Habakkuk',
    ),
    Book(
        name='Zephaniah',
        testament='ot',
        chapters=(18, 15, 20,),
        aliases=('zephaniah', 'zeph', 'zep',),
        ambiguous_chapter=False,
        sefaria_name='Zephaniah',
    ),
    Book(
        name='Haggai',
        testament='ot',
        chapters=(15, 23,),
        aliases=('haggai', 'hag',),
        ambiguous_chapter=True,
        sefaria_name='Haggai',
    ),
    Book(
        name='Zechariah',
        testament='ot',
        chapters=(21, 13, 10, 14, 11, 15, 14, 23, 17, 12, 17, 14, 9, 21,),
        aliases=('zechariah', 'zech', 'zec',),
        ambiguous_chapter=False,
        sefaria_name='Zechariah',
    ),
    Book(
        name='Malachi',
        testament='ot',
        chapters=(14, 17, 18, 6,),
        aliases=('malachi', 'mal',),
        ambiguous_chapter=False,
        sefaria_name='Malachi',
    ),
    Book(
        name='1 Esdras',
        testament='dc',
        chapters=(58, 30, 24, 63, 73, 34, 15, 96, 55,),
        aliases=('1 esdras', '1esdras', '1 esd', '1esd', 'i esdras', 'i esd', '1st esdras', '1st esd', 'first esdras', 'first esd',),
        ambiguous_chapter=False,
        sefaria_name='1 Esdras',
    ),
    Book(
        name='2 Esdras',
        testament='dc',
        chapters=(40, 48, 36, 52, 56, 59, 70, 63, 47, 59, 46, 51, 58, 48, 63, 78,),
        aliases=('2 esdras', '2esdras', '2 esd', '2esd', 'ii esdras', 'ii esd', '2nd esdras', '2nd esd', 'second esdras', 'second esd', '4 ezra', '4ezra', 'iv ezra',),
        ambiguous_chapter=False,
        sefaria_name='2 Esdras',
    ),
    Book(
        name='Tobit',
        testament='dc',
        chapters=(22, 14, 17, 21, 22, 17, 18, 21, 6, 12, 19, 22, 18, 15,),
        aliases=('tobit', 'tob',),
        ambiguous_chapter=False,
        sefaria_name='Tobit',
    ),
    Book(
        name='Judith',
        testament='dc',
        chapters=(16, 28, 10, 15, 24, 21, 32, 36, 14, 23, 23, 20, 20, 19, 13, 25,),
        aliases=('judith', 'jdt',),
        ambiguous_chapter=False,
        sefaria_name='Judith',
    ),
    Book(
        name='Additions to Esther',
        testament='dc',
        chapters=(1, 1, 1, 1, 1, 1, 1, 1, 1, 13, 12, 6, 18, 19, 16, 24,),
        aliases=('additions to esther', 'greek esther', 'add esth',),
        ambiguous_chapter=False,
        sefaria_name='Additions to Esther',
    ),
    Book(
        name='Wisdom of Solomon',
        testament='dc',
        chapters=(16, 24, 19, 20, 23, 25, 30, 21, 18, 21, 26, 27, 19, 31, 19, 29, 21, 25, 22,),
        aliases=('wisdom of solomon', 'wisdom', 'wisd', 'wis',),
        ambiguous_chapter=False,
        sefaria_name='Wisdom of Solomon',
    ),
    Book(
        name='Sirach',
        testament='dc',
        chapters=(30, 18, 31, 31, 15, 37, 36, 19, 18, 31, 34, 18, 26, 27, 20, 30, 32, 33, 30, 32, 28, 27, 28, 34, 26, 29, 30, 26, 28, 25, 31, 24, 31, 26, 20, 26, 31, 34, 35, 30, 24, 25, 33, 22, 26, 20, 25, 25, 16, 29, 30,),
        aliases=('sirach', 'sir', 'ecclesiasticus', 'ecclus', 'ben sira',),
        ambiguous_chapter=False,
        sefaria_name='Sirach',
    ),
    Book(
        name='Baruch',
        testament='dc',
        chapters=(22, 35, 37, 37, 9, 73,),
        aliases=('baruch', 'bar',),
        ambiguous_chapter=False,
        sefaria_name='Baruch',
    ),
    Book(
        name='Prayer of Azariah',
        testament='dc',
        chapters=(68,),
        aliases=('prayer of azariah', 'song of the three young men', 'song of the three', 'pr azar',),
        ambiguous_chapter=False,
        sefaria_name='Prayer of Azariah',
    ),
    Book(
        name='Susanna',
        testament='dc',
        chapters=(64,),
        aliases=('susanna', 'sus',),
        ambiguous_chapter=False,
        sefaria_name='Susanna',
    ),
    Book(
        name='Bel and the Dragon',
        testament='dc',
        chapters=(42,),
        aliases=('bel and the dragon',),
        ambiguous_chapter=False,
        sefaria_name='Bel and the Dragon',
    ),
    Book(
        name='Prayer of Manasseh',
        testament='dc',
        chapters=(15,),
        aliases=('prayer of manasseh', 'prayer of manasses', 'pr man',),
        ambiguous_chapter=False,
        sefaria_name='Prayer of Manasseh',
    ),
    Book(
        name='1 Maccabees',
        testament='dc',
        chapters=(64, 70, 60, 61, 68, 63, 50, 32, 73, 89, 74, 53, 53, 49, 41, 24,),
        aliases=('1 maccabees', '1maccabees', '1 macc', '1macc', '1 mac', '1mac', 'i maccabees', 'i macc', 'i mac', '1st maccabees', '1st macc', '1st mac', 'first maccabees', 'first macc', 'first mac',),
        ambiguous_chapter=False,
        sefaria_name='1 Maccabees',
    ),
    Book(
        name='2 Maccabees',
        testament='dc',
        chapters=(36, 32, 40, 50, 27, 31, 42, 36, 29, 38, 38, 45, 26, 46, 39,),
        aliases=('2 maccabees', '2maccabees', '2 macc', '2macc', '2 mac', '2mac', 'ii maccabees', 'ii macc', 'ii mac', '2nd maccabees', '2nd macc', '2nd mac', 'second maccabees', 'second macc', 'second mac',),
        ambiguous_chapter=False,
        sefaria_name='2 Maccabees',
    ),
    Book(
        name='Matthew',
        testament='nt',
        chapters=(25, 23, 17, 25, 48, 34, 29, 34, 38, 42, 30, 50, 58, 36, 39, 28, 27, 35, 30, 34, 46, 46, 39, 51, 46, 75, 66, 20,),
        aliases=('matthew', 'matt', 'mt', 'mat',),
        ambiguous_chapter=True,
        sefaria_name='Matthew',
    ),
    Book(
        name='Mark',
        testament='nt',
        chapters=(45, 28, 35, 41, 43, 56, 37, 38, 50, 52, 33, 44, 37, 72, 47, 20,),
        aliases=('mark', 'mrk', 'mk',),
        ambiguous_chapter=True,
        sefaria_name='Mark',
    ),
    Book(
        name='Luke',
        testament='nt',
        chapters=(80, 52, 38, 44, 39, 49, 50, 56, 62, 42, 54, 59, 35, 35, 32, 31, 37, 43, 48, 47, 38, 71, 56, 53,),
        aliases=('luke', 'lk', 'luk',),
        ambiguous_chapter=True,
        sefaria_name='Luke',
    ),
    Book(
        name='John',
        testament='nt',
        chapters=(51, 25, 36, 54, 47, 71, 53, 59, 41, 42, 57, 50, 38, 31, 27, 33, 26, 40, 42, 31, 25,),
        aliases=('john', 'joh', 'jhn', 'jn',),
        ambiguous_chapter=True,
        sefaria_name='John',
    ),
    Book(
        name='Acts',
        testament='nt',
        chapters=(26, 47, 26, 37, 42, 15, 60, 40, 43, 48, 30, 25, 52, 28, 41, 40, 34, 28, 41, 38, 40, 30, 35, 27, 27, 32, 44, 31,),
        aliases=('acts', 'ac', 'act',),
        ambiguous_chapter=True,
        sefaria_name='Acts',
    ),
    Book(
        name='Romans',
        testament='nt',
        chapters=(32, 29, 31, 25, 21, 23, 25, 39, 33, 21, 36, 21, 14, 23, 33, 27,),
        aliases=('romans', 'rom', 'rm',),
        ambiguous_chapter=False,
        sefaria_name='Romans',
    ),
    Book(
        name='1 Corinthians',
        testament='nt',
        chapters=(31, 16, 23, 21, 13, 20, 40, 13, 27, 33, 34, 31, 13, 40, 58, 24,),
        aliases=('1 corinthians', '1corinthians', '1 cor', '1cor', '1 co', '1co', 'i corinthians', 'i cor', 'i co', '1st corinthians', '1st cor', '1st co', 'first corinthians', 'first cor', 'first co',),
        ambiguous_chapter=False,
        sefaria_name='1 Corinthians',
    ),
    Book(
        name='2 Corinthians',
        testament='nt',
        chapters=(24, 17, 18, 18, 21, 18, 16, 24, 15, 18, 33, 21, 14,),
        aliases=('2 corinthians', '2corinthians', '2 cor', '2cor', '2 co', '2co', 'ii corinthians', 'ii cor', 'ii co', '2nd corinthians', '2nd cor', '2nd co', 'second corinthians', 'second cor', 'second co',),
        ambiguous_chapter=False,
        sefaria_name='2 Corinthians',
    ),
    Book(
        name='Galatians',
        testament='nt',
        chapters=(24, 21, 29, 31, 26, 18,),
        aliases=('galatians', 'gal',),
        ambiguous_chapter=False,
        sefaria_name='Galatians',
    ),
    Book(
        name='Ephesians',
        testament='nt',
        chapters=(23, 22, 21, 32, 33, 24,),
        aliases=('ephesians', 'eph',),
        ambiguous_chapter=False,
        sefaria_name='Ephesians',
    ),
    Book(
        name='Philippians',
        testament='nt',
        chapters=(30, 30, 21, 23,),
        aliases=('philippians', 'phil', 'php',),
        ambiguous_chapter=False,
        sefaria_name='Philippians',
    ),
    Book(
        name='Colossians',
        testament='nt',
        chapters=(29, 23, 25, 18,),
        aliases=('colossians', 'col',),
        ambiguous_chapter=False,
        sefaria_name='Colossians',
    ),
    Book(
        name='1 Thessalonians',
        testament='nt',
        chapters=(10, 20, 13, 18, 28,),
        aliases=('1 thessalonians', '1thessalonians', '1 thess', '1thess', '1 thes', '1thes', '1 th', '1th', 'i thessalonians', 'i thess', 'i th', '1st thessalonians', '1st thess', '1st th', 'first thessalonians', 'first thess', 'first th',),
        ambiguous_chapter=False,
        sefaria_name='1 Thessalonians',
    ),
    Book(
        name='2 Thessalonians',
        testament='nt',
        chapters=(12, 17, 18,),
        aliases=('2 thessalonians', '2thessalonians', '2 thess', '2thess', '2 thes', '2thes', '2 th', '2th', 'ii thessalonians', 'ii thess', 'ii th', '2nd thessalonians', '2nd thess', '2nd th', 'second thessalonians', 'second thess', 'second th',),
        ambiguous_chapter=False,
        sefaria_name='2 Thessalonians',
    ),
    Book(
        name='1 Timothy',
        testament='nt',
        chapters=(20, 15, 16, 16, 25, 21,),
        aliases=('1 timothy', '1timothy', '1 tim', '1tim', '1 ti', '1ti', 'i timothy', 'i tim', 'i ti', '1st timothy', '1st tim', '1st ti', 'first timothy', 'first tim', 'first ti',),
        ambiguous_chapter=False,
        sefaria_name='1 Timothy',
    ),
    Book(
        name='2 Timothy',
        testament='nt',
        chapters=(18, 26, 17, 22,),
        aliases=('2 timothy', '2timothy', '2 tim', '2tim', '2 ti', '2ti', 'ii timothy', 'ii tim', 'ii ti', '2nd timothy', '2nd tim', '2nd ti', 'second timothy', 'second tim', 'second ti',),
        ambiguous_chapter=False,
        sefaria_name='2 Timothy',
    ),
    Book(
        name='Titus',
        testament='nt',
        chapters=(16, 15, 15,),
        aliases=('titus', 'tit',),
        ambiguous_chapter=True,
        sefaria_name='Titus',
    ),
    Book(
        name='Philemon',
        testament='nt',
        chapters=(25,),
        aliases=('philemon', 'philem', 'phlm', 'phm',),
        ambiguous_chapter=False,
        sefaria_name='Philemon',
    ),
    Book(
        name='Hebrews',
        testament='nt',
        chapters=(14, 18, 19, 16, 14, 20, 28, 13, 28, 39, 40, 29, 25,),
        aliases=('hebrews', 'heb',),
        ambiguous_chapter=True,
        sefaria_name='Hebrews',
    ),
    Book(
        name='James',
        testament='nt',
        chapters=(27, 26, 18, 17, 20,),
        aliases=('james', 'jas',),
        ambiguous_chapter=True,
        sefaria_name='James',
    ),
    Book(
        name='1 Peter',
        testament='nt',
        chapters=(25, 25, 22, 19, 14,),
        aliases=('1 peter', '1peter', '1 pet', '1pet', '1 pt', '1pt', '1 pe', '1pe', 'i peter', 'i pet', 'i pt', '1st peter', '1st pet', '1st pt', 'first peter', 'first pet', 'first pt',),
        ambiguous_chapter=False,
        sefaria_name='1 Peter',
    ),
    Book(
        name='2 Peter',
        testament='nt',
        chapters=(21, 22, 18,),
        aliases=('2 peter', '2peter', '2 pet', '2pet', '2 pt', '2pt', '2 pe', '2pe', 'ii peter', 'ii pet', 'ii pt', '2nd peter', '2nd pet', '2nd pt', 'second peter', 'second pet', 'second pt',),
        ambiguous_chapter=False,
        sefaria_name='2 Peter',
    ),
    Book(
        name='1 John',
        testament='nt',
        chapters=(10, 29, 24, 21, 21,),
        aliases=('1 john', '1john', '1 jn', '1jn', 'i john', 'i jn', '1st john', '1st jn', 'first john', 'first jn',),
        ambiguous_chapter=False,
        sefaria_name='1 John',
    ),
    Book(
        name='2 John',
        testament='nt',
        chapters=(13,),
        aliases=('2 john', '2john', '2 jn', '2jn', 'ii john', 'ii jn', '2nd john', '2nd jn', 'second john', 'second jn',),
        ambiguous_chapter=False,
        sefaria_name='2 John',
    ),
    Book(
        name='3 John',
        testament='nt',
        chapters=(15,),
        aliases=('3 john', '3john', '3 jn', '3jn', 'iii john', 'iii jn', '3rd john', '3rd jn', 'third john', 'third jn',),
        ambiguous_chapter=False,
        sefaria_name='3 John',
    ),
    Book(
        name='Jude',
        testament='nt',
        chapters=(25,),
        aliases=('jude', 'jud',),
        ambiguous_chapter=True,
        sefaria_name='Jude',
    ),
    Book(
        name='Revelation',
        testament='nt',
        chapters=(20, 29, 22, 11, 14, 17, 17, 13, 21, 11, 19, 17, 18, 20, 8, 21, 18, 24, 21, 15, 27, 21,),
        aliases=('revelation', 'rev', 'rv', 'apocalypse',),
        ambiguous_chapter=False,
        sefaria_name='Revelation',
    ),
    Book(
        name='Psalm 151',
        testament='dc',
        chapters=(7,),
        aliases=('psalm 151', 'ps 151',),
        ambiguous_chapter=False,
        sefaria_name='Psalm 151',
    ),
    Book(
        name='3 Maccabees',
        testament='dc',
        chapters=(40, 40, 40, 40, 40, 40, 40,),
        aliases=('3 maccabees', '3maccabees', '3 macc', '3macc', '3 mac', '3mac', 'iii maccabees', 'iii macc', 'iii mac', '3rd maccabees', '3rd macc', '3rd mac', 'third maccabees', 'third macc', 'third mac',),
        ambiguous_chapter=False,
        sefaria_name='3 Maccabees',
    ),
    Book(
        name='4 Maccabees',
        testament='dc',
        chapters=(40, 40, 40, 40, 40, 40, 40, 40, 40, 40, 40, 40, 40, 40, 40, 40, 40, 40,),
        aliases=('4 maccabees', '4maccabees', '4 macc', '4macc', '4 mac', 'iv maccabees', 'iv macc',),
        ambiguous_chapter=False,
        sefaria_name='4 Maccabees',
    ),
    Book(
        name='Letter of Jeremiah',
        testament='dc',
        chapters=(73,),
        aliases=('letter of jeremiah', 'epistle of jeremiah', 'ep jer',),
        ambiguous_chapter=False,
        sefaria_name='Letter of Jeremiah',
    ),
)

USFM_CODE: dict[str, str] = {
    "Genesis": "GEN",
    "Exodus": "EXO",
    "Leviticus": "LEV",
    "Numbers": "NUM",
    "Deuteronomy": "DEU",
    "Joshua": "JOS",
    "Judges": "JDG",
    "Ruth": "RUT",
    "1 Samuel": "1SA",
    "2 Samuel": "2SA",
    "1 Kings": "1KI",
    "2 Kings": "2KI",
    "1 Chronicles": "1CH",
    "2 Chronicles": "2CH",
    "Ezra": "EZR",
    "Nehemiah": "NEH",
    "Esther": "EST",
    "Job": "JOB",
    "Psalms": "PSA",
    "Proverbs": "PRO",
    "Ecclesiastes": "ECC",
    "Song of Songs": "SNG",
    "Isaiah": "ISA",
    "Jeremiah": "JER",
    "Lamentations": "LAM",
    "Ezekiel": "EZK",
    "Daniel": "DAN",
    "Hosea": "HOS",
    "Joel": "JOL",
    "Amos": "AMO",
    "Obadiah": "OBA",
    "Jonah": "JON",
    "Micah": "MIC",
    "Nahum": "NAM",
    "Habakkuk": "HAB",
    "Zephaniah": "ZEP",
    "Haggai": "HAG",
    "Zechariah": "ZEC",
    "Malachi": "MAL",
    "Matthew": "MAT",
    "Mark": "MRK",
    "Luke": "LUK",
    "John": "JHN",
    "Acts": "ACT",
    "Romans": "ROM",
    "1 Corinthians": "1CO",
    "2 Corinthians": "2CO",
    "Galatians": "GAL",
    "Ephesians": "EPH",
    "Philippians": "PHP",
    "Colossians": "COL",
    "1 Thessalonians": "1TH",
    "2 Thessalonians": "2TH",
    "1 Timothy": "1TI",
    "2 Timothy": "2TI",
    "Titus": "TIT",
    "Philemon": "PHM",
    "Hebrews": "HEB",
    "James": "JAS",
    "1 Peter": "1PE",
    "2 Peter": "2PE",
    "1 John": "1JN",
    "2 John": "2JN",
    "3 John": "3JN",
    "Jude": "JUD",
    "Revelation": "REV",
}

OSIS_CODE: dict[str, str] = {
    "Genesis": "Gen",
    "Exodus": "Exod",
    "Leviticus": "Lev",
    "Numbers": "Num",
    "Deuteronomy": "Deut",
    "Joshua": "Josh",
    "Judges": "Judg",
    "Ruth": "Ruth",
    "1 Samuel": "1Sam",
    "2 Samuel": "2Sam",
    "1 Kings": "1Kgs",
    "2 Kings": "2Kgs",
    "1 Chronicles": "1Chr",
    "2 Chronicles": "2Chr",
    "Ezra": "Ezra",
    "Nehemiah": "Neh",
    "Esther": "Esth",
    "Job": "Job",
    "Psalms": "Ps",
    "Proverbs": "Prov",
    "Ecclesiastes": "Eccl",
    "Song of Songs": "Song",
    "Isaiah": "Isa",
    "Jeremiah": "Jer",
    "Lamentations": "Lam",
    "Ezekiel": "Ezek",
    "Daniel": "Dan",
    "Hosea": "Hos",
    "Joel": "Joel",
    "Amos": "Amos",
    "Obadiah": "Obad",
    "Jonah": "Jonah",
    "Micah": "Mic",
    "Nahum": "Nah",
    "Habakkuk": "Hab",
    "Zephaniah": "Zeph",
    "Haggai": "Hag",
    "Zechariah": "Zech",
    "Malachi": "Mal",
    "Matthew": "Matt",
    "Mark": "Mark",
    "Luke": "Luke",
    "John": "John",
    "Acts": "Acts",
    "Romans": "Rom",
    "1 Corinthians": "1Cor",
    "2 Corinthians": "2Cor",
    "Galatians": "Gal",
    "Ephesians": "Eph",
    "Philippians": "Phil",
    "Colossians": "Col",
    "1 Thessalonians": "1Thess",
    "2 Thessalonians": "2Thess",
    "1 Timothy": "1Tim",
    "2 Timothy": "2Tim",
    "Titus": "Titus",
    "Philemon": "Phlm",
    "Hebrews": "Heb",
    "James": "Jas",
    "1 Peter": "1Pet",
    "2 Peter": "2Pet",
    "1 John": "1John",
    "2 John": "2John",
    "3 John": "3John",
    "Jude": "Jude",
    "Revelation": "Rev",
}

BY_NAME: dict[str, Book] = {book.name: book for book in BOOKS}

_ROMAN_PREFIXES: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"^(?:third|3rd|iii)\s+"), "3 "),
    (re.compile(r"^(?:fourth|4th|iv)\s+"), "4 "),
    (re.compile(r"^(?:second|2nd|ii)\s+"), "2 "),
    (re.compile(r"^(?:first|1st|i)\s+"), "1 "),
)


def normalize_alias(text: str) -> str:
    """Fold a book label to the key used in the alias index."""

    folded = text.lower().replace(".", "")
    folded = folded.replace("\u2019", "'").replace("`", "'")
    folded = re.sub(r"\s+", " ", folded).strip()
    for pattern, repl in _ROMAN_PREFIXES:
        if pattern.match(folded):
            folded = pattern.sub(repl, folded, count=1)
            break
    folded = re.sub(r"^([1-4])\s+", r"\1", folded)
    return re.sub(r"\s+", "", folded)


def _build_alias_index() -> dict[str, Book]:
    index: dict[str, Book] = {}
    for book in BOOKS:
        for alias in book.aliases:
            key = normalize_alias(alias)
            previous = index.get(key)
            if previous is not None and previous.name != book.name:
                raise RuntimeError(
                    f"alias collision {key!r}: {previous.name} / {book.name}"
                )
            index[key] = book
    return index


ALIAS_INDEX: dict[str, Book] = _build_alias_index()


def alias_patterns() -> list[tuple[str, Book]]:
    """Alias strings, longest first, paired with their book."""

    pairs = [(alias, book) for book in BOOKS for alias in book.aliases]
    pairs.sort(key=lambda item: len(normalize_alias(item[0])), reverse=True)
    return pairs

