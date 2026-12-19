"""Verse-reference parsing."""

from scripture_verify.scripture import find_scripture_refs, occurrence_count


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
