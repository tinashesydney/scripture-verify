"""Hypothesis checks for Unicode word counts and the 120-character association rule."""

from __future__ import annotations

import unicodedata

from hypothesis import given, settings
from hypothesis import strategies as st

from scripture_verify.compliance import check_compliance, count_words

_TEXT = st.text(
    alphabet=st.characters(blacklist_categories=("Cs",), max_codepoint=0xFFFF),
    max_size=80,
)


@given(text=_TEXT)
@settings(max_examples=40, deadline=None)
def test_quoted_words_never_exceed_total_words(text):
    report = check_compliance(text, "hypothesis.md")
    assert 0 <= report.scripture_words <= report.total_words
    assert report.prose_words == report.total_words - report.scripture_words


@given(text=_TEXT)
@settings(max_examples=40, deadline=None)
def test_nfc_and_nfd_have_the_same_word_count(text):
    composed = unicodedata.normalize("NFC", text)
    decomposed = unicodedata.normalize("NFD", text)
    assert count_words(composed) == count_words(decomposed)


@given(
    word=st.text(alphabet=st.characters(min_codepoint=97, max_codepoint=122), min_size=1, max_size=8),
    pad=st.sampled_from((" ", ".")),
)
@settings(max_examples=30, deadline=None)
def test_association_boundary_is_120_characters(word, pad):
    def quoted(distance: int) -> int:
        text = f'"{word}"' + (pad * distance) + "John 3:16"
        return check_compliance(text, "boundary.md").scripture_words

    associated = quoted(119)
    assert associated > 0
    assert quoted(120) == associated
    assert quoted(121) == 0
    broken = check_compliance(f'"{word}"\n\n' + (pad * 10) + "John 3:16", "boundary.md")
    assert broken.scripture_words == 0
    assert broken.verse_occurrences == 1
