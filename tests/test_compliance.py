"""Quotation share and copyright detection."""

from scripture_verify.compliance import check_compliance


def test_exact_limits_pass_and_one_past_fails():
    text = '"alpha beta John 3:16 gamma" delta delta delta delta delta delta'
    at_limit = check_compliance(text, "note.md", max_verses=1, max_percent=50)
    assert at_limit.verse_occurrences == 1
    assert at_limit.scripture_words == at_limit.prose_words
    assert at_limit.scripture_percent == 50
    assert at_limit.over_verse_limit is False
    assert at_limit.over_percent_limit is False

    over_verses = check_compliance(text, "note.md", max_verses=0, max_percent=50)
    assert over_verses.over_verse_limit is True
    over_share = check_compliance(text, "note.md", max_verses=1, max_percent=49)
    assert over_share.over_percent_limit is True


def test_blank_line_breaks_quotation_association():
    text = "> For God so loved the world. (John 3:16)\n\nHe said \"hello there\" and moved on."
    report = check_compliance(text, "n.md", require_copyright=True)
    quoted_only = check_compliance("> For God so loved the world. (John 3:16)\n", "n.md")
    assert report.verse_occurrences == 1
    assert report.scripture_words == quoted_only.scripture_words
    assert report.prose_words > quoted_only.prose_words
    assert report.missing_copyright is True
    assert any("copyright" in finding.message.lower() for finding in report.findings)


def test_copyright_notice_is_detected():
    text = "John 1:1. Scripture quotations marked KJV are from the King James Version."
    report = check_compliance(text, "n.md", require_copyright=True)
    assert report.copyright_notice is True
    assert report.missing_copyright is False


def test_repeated_verse_is_one_unique_verse():
    report = check_compliance("John 3:16 and again John 3:16.", "n.md")
    assert report.verse_occurrences == 2
    assert report.unique_verses == 1
