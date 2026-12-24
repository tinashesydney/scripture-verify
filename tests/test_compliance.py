"""Quotation share, copyright detection, and the single-book cap."""

import pytest

from scripture_verify.canon import BY_NAME
from scripture_verify.compliance import check_compliance
from scripture_verify.profiles import get_profile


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


NOTICE = "Scripture quotations. Copyright © 2026. Used by permission."
HALF_BOOK_PROFILES = ("crossway-esv-2025", "thomas-nelson-nkjv")
COMPLETE_BOOK_PROFILES = ("biblica-niv", "tyndale-nlt", "lockman-nasb")
CAPPED_PROFILES = HALF_BOOK_PROFILES + COMPLETE_BOOK_PROFILES
SHORT_BOOK_FAILURES = (
    ("2 John 1-7", "2 John", 7, 13),
    ("3 John 1-8", "3 John", 8, 15),
    ("Obadiah 1-11", "Obadiah", 11, 21),
    ("Philemon 1-13", "Philemon", 13, 25),
    ("Jude 1-13", "Jude", 13, 25),
)


def test_short_book_canonical_verse_counts():
    assert BY_NAME["2 John"].verse_total == 13
    assert BY_NAME["3 John"].verse_total == 15
    assert BY_NAME["Obadiah"].verse_total == 21
    assert BY_NAME["Philemon"].verse_total == 25
    assert BY_NAME["Jude"].verse_total == 25
    assert BY_NAME["Haggai"].verse_total == 38


def test_capped_profiles_use_exact_single_book_rules():
    for profile_id in HALF_BOOK_PROFILES:
        profile = get_profile(profile_id)
        assert profile.max_verses == 500
        assert profile.max_book_percent == 50.0
        assert profile.book_percent_operator == "gt"
        assert profile.is_over_book_percent(6, 13) is False
        assert profile.is_over_book_percent(7, 13) is True
        assert profile.is_over_book_percent(19, 38) is False
        assert profile.is_over_book_percent(20, 38) is True
    for profile_id in COMPLETE_BOOK_PROFILES:
        profile = get_profile(profile_id)
        assert profile.max_book_percent == 100.0
        assert profile.book_percent_operator == "gte"
        assert profile.is_over_book_percent(12, 13) is False
        assert profile.is_over_book_percent(13, 13) is True
    nkjv = get_profile("thomas-nelson-nkjv")
    assert nkjv.publisher == "Thomas Nelson"
    assert nkjv.max_percent == 25.0
    assert nkjv.percent_operator == "gte"
    assert nkjv.verse_operator == "gt"
    assert nkjv.require_copyright is True
    assert get_profile("crossway-esv-2025").max_verses == 500
    assert get_profile("biblica-niv").max_verses == 500
    assert get_profile("tyndale-nlt").max_verses == 500


@pytest.mark.parametrize("profile_id", HALF_BOOK_PROFILES)
@pytest.mark.parametrize("citation,book,quoted,total", SHORT_BOOK_FAILURES)
def test_short_book_over_half_fails_every_capped_profile(profile_id, citation, book, quoted, total):
    report = check_compliance(f"{citation}. {NOTICE}", "cap.md", profile=profile_id)
    assert report.verse_occurrences == quoted
    assert report.max_book_percent == 50.0
    assert report.over_book_limit is True
    assert report.over_verse_limit is False
    hits = [finding for finding in report.findings if finding.code == "SV505"]
    assert len(hits) == 1
    assert hits[0].severity == "error"
    assert hits[0].ref == book
    assert hits[0].details["quoted_verses"] == quoted
    assert hits[0].details["book_verses"] == total
    assert hits[0].details["book_percent"] > 50
    assert "not under the single-book limit of 50%" in hits[0].message


@pytest.mark.parametrize("profile_id", CAPPED_PROFILES)
def test_two_john_six_of_thirteen_passes(profile_id):
    report = check_compliance(f"2 John 1-6. {NOTICE}", "cap.md", profile=profile_id)
    assert report.verse_occurrences == 6
    assert report.unique_verses == 6
    assert report.over_book_limit is False
    assert report.over_verse_limit is False
    assert report.over_percent_limit is False
    assert report.missing_copyright is False
    assert not any(finding.code == "SV505" for finding in report.findings)
    assert report.book_shares == [
        {
            "book": "2 John",
            "quoted_verses": 6,
            "book_verses": 13,
            "book_percent": round(6 / 13 * 100, 2),
            "over_limit": False,
        }
    ]


def test_lockman_complete_book_fails_and_partial_passes():
    partial = check_compliance(f"2 John 1-12. {NOTICE}", "cap.md", profile="lockman-nasb")
    assert partial.verse_occurrences == 12
    assert partial.max_book_percent == 100.0
    assert partial.over_book_limit is False
    assert not any(finding.code == "SV505" for finding in partial.findings)

    complete = check_compliance(f"2 John 1-13. {NOTICE}", "cap.md", profile="lockman-nasb")
    assert complete.verse_occurrences == 13
    assert complete.over_book_limit is True
    hits = [finding for finding in complete.findings if finding.code == "SV505"]
    assert len(hits) == 1
    assert hits[0].details["quoted_verses"] == 13
    assert hits[0].details["book_verses"] == 13


def test_exact_half_of_haggai_passes_and_one_verse_over_fails():
    half = check_compliance(f"Haggai 1:1-15; Haggai 2:1-4. {NOTICE}", "half.md", profile="crossway-esv-2025")
    assert half.verse_occurrences == 19
    assert half.book_shares[0]["book"] == "Haggai"
    assert half.book_shares[0]["quoted_verses"] == 19
    assert half.book_shares[0]["book_verses"] == 38
    assert half.book_shares[0]["book_percent"] == 50.0
    assert half.over_book_limit is False

    over = check_compliance(f"Haggai 1:1-15; Haggai 2:1-5. {NOTICE}", "half.md", profile="thomas-nelson-nkjv")
    assert over.verse_occurrences == 20
    assert over.book_shares[0]["quoted_verses"] == 20
    assert over.over_book_limit is True
    assert any(finding.code == "SV505" for finding in over.findings)


def test_book_cap_uses_unique_verses_not_repeated_occurrences():
    overlap = check_compliance(f"2 John 1-4. 2 John 4-7. {NOTICE}", "overlap.md", profile="crossway-esv-2025")
    assert overlap.verse_occurrences == 8
    assert overlap.unique_verses == 7
    assert overlap.book_shares[0]["quoted_verses"] == 7
    assert overlap.over_book_limit is True

    under_complete = check_compliance(f"2 John 1-4. 2 John 4-7. {NOTICE}", "overlap.md", profile="tyndale-nlt")
    assert under_complete.book_shares[0]["quoted_verses"] == 7
    assert under_complete.over_book_limit is False

    repeated = check_compliance(f"2 John 1. 2 John 1. 2 John 1. {NOTICE}", "repeat.md", profile="biblica-niv")
    assert repeated.verse_occurrences == 3
    assert repeated.unique_verses == 1
    assert repeated.book_shares[0]["quoted_verses"] == 1
    assert repeated.over_book_limit is False


def test_book_cap_sets_permissions_dimension(tmp_path):
    from scripture_verify.audit import AuditOptions, audit_path

    over = tmp_path / "over.md"
    over.write_text(f"2 John 1-7. {NOTICE}\n", encoding="utf-8")
    over_report = audit_path(over, AuditOptions(sefaria=False, profile="crossway-esv-2025"))
    assert over_report.dimensions["permissions_status"] == "fail"
    assert any(finding.code == "SV505" for finding in over_report.findings)

    under = tmp_path / "under.md"
    under.write_text(f"2 John 1-6. {NOTICE}\n", encoding="utf-8")
    under_report = audit_path(under, AuditOptions(sefaria=False, profile="thomas-nelson-nkjv"))
    assert under_report.compliance[0].over_book_limit is False
    assert under_report.dimensions["permissions_status"] == "pass"


@pytest.mark.parametrize("profile_id", COMPLETE_BOOK_PROFILES)
def test_complete_book_fails_and_twelve_of_thirteen_passes(profile_id):
    under = check_compliance(f"2 John 1-12. {NOTICE}", "cap.md", profile=profile_id)
    assert under.verse_occurrences == 12
    assert under.over_book_limit is False
    assert not any(finding.code == "SV505" for finding in under.findings)

    over = check_compliance(f"2 John 1-13. {NOTICE}", "cap.md", profile=profile_id)
    assert over.verse_occurrences == 13
    assert over.over_book_limit is True
    hits = [finding for finding in over.findings if finding.code == "SV505"]
    assert len(hits) == 1
    assert hits[0].details["quoted_verses"] == 13
    assert hits[0].details["book_verses"] == 13


def _quotation_of_ratio(scripture_words: int, total_words: int) -> str:
    quoted = " ".join(["alpha"] * scripture_words)
    notice = "Scripture quotations are from the ESV Bible. Copyright © 2001 by Crossway."
    core = f'John 3:16 "{quoted}" {notice}'
    from scripture_verify.compliance import count_words

    have = count_words(core)
    pad = total_words - have
    assert pad >= 0
    return core + " " + " ".join(["beta"] * pad)


def test_unrounded_percent_boundaries():
    under = check_compliance(_quotation_of_ratio(2499, 9997), "under.md", profile="crossway-esv-2025")
    assert under.scripture_words == 2499
    assert under.total_words == 9997
    assert under.scripture_percent == 25.0
    assert under.over_percent_limit is False
    assert not any(finding.code == "SV502" for finding in under.findings)

    over = check_compliance(_quotation_of_ratio(6251, 25000), "over.md", profile="tyndale-nlt")
    assert over.scripture_words == 6251
    assert over.total_words == 25000
    assert over.scripture_percent == 25.0
    assert over.over_percent_limit is True
    assert any(finding.code == "SV502" for finding in over.findings)


def test_unicode_words_cover_hebrew_points_and_greek():
    import unicodedata

    from scripture_verify.compliance import count_words

    hebrew = "בְּרֵאשִׁית"
    assert count_words(hebrew) == 1
    assert count_words(unicodedata.normalize("NFC", hebrew)) == count_words(unicodedata.normalize("NFD", hebrew))
    assert count_words("ἐν ἀρχῇ") == 2
    assert count_words("God's word") == 2
    report = check_compliance(f'John 1:1 "{hebrew} ἐν ἀρχῇ"', "unicode.md")
    assert report.scripture_words == 3
    assert report.scripture_words <= report.total_words


def test_thousand_quotations_stay_fast():
    import time

    parts = [f'John 1:{(index % 50) + 1} "alpha beta gamma word{index}"' for index in range(1000)]
    text = "\n".join(parts)
    check_compliance(text, "bulk.md")
    started = time.perf_counter()
    report = check_compliance(text, "bulk.md")
    elapsed = time.perf_counter() - started
    assert report.citation_count == 1000
    assert report.scripture_words == 4000
    assert report.scripture_words <= report.total_words
    assert elapsed < 0.5


def test_long_quotation_is_not_dropped():
    words = " ".join(["alpha"] * 1200)
    assert len(words) > 4000
    report = check_compliance(f'John 3:16 "{words}"', "long.md")
    assert report.scripture_words == 1200


def test_bare_copyright_tokens_do_not_satisfy_notice():
    for text in ("ESV John 3:16.", "copyright John 3:16.", "See the ESV copyright page. John 3:16."):
        report = check_compliance(text, "bare.md", require_copyright=True)
        assert report.copyright_notice is False
        assert report.missing_copyright is True
        assert any(finding.code == "SV503" for finding in report.findings)


def test_long_book_partial_quotation_stays_under_the_cap():
    report = check_compliance(f"John 1:1-7. {NOTICE}", "john.md", profile="thomas-nelson-nkjv")
    assert report.verse_occurrences == 7
    share = report.book_shares[0]
    assert share["book"] == "John"
    assert share["book_verses"] == BY_NAME["John"].verse_total
    assert share["book_verses"] > 100
    assert share["book_percent"] < 50
    assert report.over_book_limit is False
