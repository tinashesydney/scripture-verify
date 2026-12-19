"""Verse-reference parsing."""

import pytest

from scripture_verify.canon import BY_NAME
from scripture_verify.scripture import find_scripture_refs, occurrence_count, scripture_findings


def _verses(text: str) -> int:
    refs = [ref for ref in find_scripture_refs(text) if ref.valid]
    return sum(occurrence_count(ref) for ref in refs)


def _problems(text: str) -> list[str]:
    return [problem for ref in find_scripture_refs(text) for problem in ref.problems]


def test_ranges_abbreviations_and_single_chapter_books():
    assert _verses("John 3:16") == 1
    assert _verses("Jn 3:16") == 1
    assert _verses("Gen 1:1-5") == 5
    assert _verses("Gen 1:1-2:3") == 34
    assert _verses("John 3:16-4:2") == 23
    assert _verses("Psalm 23") == 6
    assert _verses("Ps 23:1-6") == 6
    assert _verses("1 Cor. 13:4-7") == 4
    assert _verses("Mt 5:3–12") == 10
    assert _verses("Rom 8:28, 31-39") == 10
    assert _verses("John 1:1; 3:16") == 2
    assert _verses("Jude 3") == 1
    assert _verses("Philemon 10") == 1
    assert _verses("Obadiah 21") == 1
    assert _verses("3 John 15") == 1
    assert _verses("Tobit 4:15") == 1
    assert _verses("Sirach 6:14-17") == 4
    assert _verses("Psalm 151") == 7
    assert _verses("Psalm 151:3") == 1
    assert _verses("I Samuel 3:1") == 1
    assert _verses("Genesis chapter 1 verse 1") == 1
    assert _verses("John 3:16f") == 2
    assert _verses("Psalm 23 and 24") == 16
    assert _verses("Numbers 6:24-26") == 3


def test_open_ended_ff_warns_and_counts_the_chapter():
    refs = find_scripture_refs("John 3:16ff")
    assert len(refs) == 1
    assert refs[0].open_ended
    assert occurrence_count(refs[0]) == 21


def test_out_of_range_verse_is_one_problem():
    problems = _problems("John 3:99")
    assert problems == ["John 3:99 is outside chapter 3 (verses 1-36)"]
    john3 = _problems("3 John 16")
    assert len(john3) == 1
    assert "1-15" in john3[0]


def test_prose_and_code_are_not_citations():
    assert find_scripture_refs("John 3 times the choir sang.") == []
    assert find_scripture_refs("the numbers 6 and 7 were chosen") == []
    assert find_scripture_refs("Job 1 of the series") == []
    assert _verses("see Job 1 today") == 22
    assert find_scripture_refs("See `John 3:99` in the draft.") == []
    fenced = "Before\n\n```\nJohn 3:99\n```\n\nAfter John 3:16."
    refs = find_scripture_refs(fenced)
    assert [ref.raw for ref in refs] == ["John 3:16"]


def test_midrash_title_is_not_a_genesis_citation():
    assert find_scripture_refs("Genesis Rabbah 1:1") == []
    refs = find_scripture_refs("Rashi on Genesis 1:1")
    assert [ref.raw for ref in refs] == ["Genesis 1:1"]


def test_repeated_citations_count_again():
    assert _verses("John 3:16. Later, John 3:16.") == 2


@pytest.mark.parametrize("separator", [",", ";"])
@pytest.mark.parametrize(
    "tail,book",
    [
        ("1 John 1:1", "1 John"),
        ("2 John 1", "2 John"),
        ("3 John 1", "3 John"),
        ("1 Corinthians 1:1", "1 Corinthians"),
        ("2 Corinthians 5:17", "2 Corinthians"),
        ("1 Peter 1:1", "1 Peter"),
        ("1 Thes 1:1", "1 Thessalonians"),
    ],
)
def test_numbered_books_are_not_continuations(separator, tail, book):
    refs = find_scripture_refs(f"John 3:16{separator} {tail}")
    assert [ref.book for ref in refs] == ["John", book]
    assert refs[0].valid
    assert len(refs[0].spans) == 1
    assert refs[0].spans[0].start_chapter == 3
    assert refs[0].spans[0].start_verse == 16
    assert refs[1].valid


@pytest.mark.parametrize(
    "text,verses",
    [
        ("John 3:16,18", 2),
        ("John 3:16; 4:2", 2),
    ],
)
def test_same_book_continuations_stay_intact(text, verses):
    refs = find_scripture_refs(text)
    assert len(refs) == 1
    assert refs[0].book == "John"
    assert refs[0].valid
    assert occurrence_count(refs[0]) == verses


def test_invalid_numbered_book_after_separator_is_sv101():
    refs = find_scripture_refs("Romans 8:28; 1 Corinthians 99:99")
    assert [ref.book for ref in refs] == ["Romans", "1 Corinthians"]
    assert refs[0].valid
    assert not refs[1].valid
    findings = scripture_findings(refs, "t.md")
    assert any(finding.code == "SV101" and "1 Corinthians" in finding.message for finding in findings)


def test_john_does_not_absorb_following_numbered_john():
    refs = find_scripture_refs("John 3:16; 1 John 4:99")
    assert [ref.book for ref in refs] == ["John", "1 John"]
    assert refs[0].valid
    assert refs[0].spans == refs[0].spans[:1]
    assert refs[0].spans[0].start_verse == 16
    assert not any(span.start_verse == 1 and span.start_chapter == 3 for span in refs[0].spans)
    assert not refs[1].valid


def test_song_jon_and_first_thes_abbreviations():
    song = find_scripture_refs("Song 2:1")
    assert song[0].book == "Song of Songs" and song[0].valid
    jonah = find_scripture_refs("Jon 2:1")
    assert jonah[0].book == "Jonah" and jonah[0].valid
    thes = find_scripture_refs("1 Thes 5:16")
    assert thes[0].book == "1 Thessalonians" and thes[0].valid


def test_four_ezra_is_not_ezra():
    refs = find_scripture_refs("4 Ezra 7:28")
    assert len(refs) == 1
    assert refs[0].book == "2 Esdras"
    assert refs[0].valid
    assert find_scripture_refs("5 Ezra 7:28") == []
    ezra = find_scripture_refs("Ezra 7:28")
    assert ezra[0].book == "Ezra" and ezra[0].valid


def test_mt_joel_expansion_and_english_joel():
    joel_verse = find_scripture_refs("Joel 4:21")
    assert joel_verse[0].valid
    assert joel_verse[0].versification == "mt"
    assert occurrence_count(joel_verse[0]) == 1

    joel_chapter = find_scripture_refs("Joel 4")
    assert joel_chapter[0].valid
    assert occurrence_count(joel_chapter[0]) == 21

    crossing = find_scripture_refs("Joel 3:5-4:2")
    assert crossing[0].valid
    assert crossing[0].versification == "mt"
    assert occurrence_count(crossing[0]) == 3

    too_far = find_scripture_refs("Joel 4:22")
    assert not too_far[0].valid
    assert any(finding.code == "SV101" for finding in scripture_findings(too_far, "joel.md"))

    english = find_scripture_refs("Joel 3:21")
    assert english[0].valid
    assert english[0].versification == "english"
    assert occurrence_count(english[0]) == 1

    assert occurrence_count(find_scripture_refs("Joel 3", versification="mt")[0]) == 5
    assert occurrence_count(find_scripture_refs("Joel 3", versification="english")[0]) == 21


def test_mt_offsets_for_malachi_psalms_jonah_and_isaiah():
    malachi = find_scripture_refs("Malachi 3:19-24")[0]
    assert malachi.valid and malachi.versification == "mt"
    assert occurrence_count(malachi) == 6

    psalms = BY_NAME["Psalms"]
    for chapter in (51, 52, 54, 60):
        english_length = psalms.chapter_length(chapter)
        ref = find_scripture_refs(f"Psalms {chapter}:{english_length + 2}")[0]
        assert ref.valid and ref.versification == "mt"
        assert occurrence_count(ref) == 1
        whole = find_scripture_refs(f"Psalms {chapter}", versification="mt")[0]
        assert occurrence_count(whole) == english_length + 2
        over = find_scripture_refs(f"Psalms {chapter}:{english_length + 3}")[0]
        assert not over.valid

    isaiah = find_scripture_refs("Isaiah 8:23")[0]
    assert isaiah.valid and isaiah.versification == "mt"
    note = scripture_findings([isaiah], "isa.md")
    assert any(finding.code == "SV104" and "9:1" in finding.message for finding in note)
    english_isaiah = find_scripture_refs("Isaiah 9:1")[0]
    assert english_isaiah.valid and english_isaiah.versification == "english"

    jonah = find_scripture_refs("Jonah 1:17")[0]
    assert jonah.valid and jonah.versification == "english"
    jonah_mt = find_scripture_refs("Jonah 2:11")[0]
    assert jonah_mt.valid and jonah_mt.versification == "mt"
    jonah_note = scripture_findings([jonah_mt], "jonah.md")
    assert any(finding.code == "SV104" and "1:17" in finding.message for finding in jonah_note)
