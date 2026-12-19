"""Canon totals and alias folding."""

from scripture_verify.canon import BOOKS, normalize_alias


def test_protestant_verse_totals():
    old = sum(book.verse_total for book in BOOKS if book.testament == "ot")
    new = sum(book.verse_total for book in BOOKS if book.testament == "nt")
    assert old == 23145
    assert new == 7958


def test_alias_folding_and_known_exceptions():
    assert normalize_alias("I Sam.") == "1sam"
    by_name = {book.name: book for book in BOOKS}
    assert by_name["Song of Songs"].aliases
    assert normalize_alias("Song of Solomon") in {
        normalize_alias(alias) for alias in by_name["Song of Songs"].aliases
    }
    assert by_name["John"].chapters[2] == 36
    assert by_name["3 John"].chapters == (15,)
    assert by_name["Numbers"].ambiguous_chapter is True
