"""Dated publisher scripture quotation profiles and boundary evaluators."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class PublisherProfile:
    """Versioned quotation-rights profile for a Bible translation publisher."""

    id: str
    publisher: str
    translation: str
    effective_date: str
    max_verses: int
    max_percent: float
    percent_operator: str  # "gt" (> max_percent) or "gte" (>= max_percent)
    verse_operator: str  # "gt" (> max_verses) or "gte" (>= max_verses)
    max_book_percent: float | None
    book_percent_operator: str  # "gt" (> max) or "gte" (>= max)
    require_copyright: bool
    ai_policy: str
    ai_requires_license: bool
    notes: str
    source_url: str

    def is_over_verses(self, verse_occurrences: int) -> bool:
        if self.verse_operator == "gte":
            return verse_occurrences >= self.max_verses
        return verse_occurrences > self.max_verses

    def is_over_percent(self, scripture_percent: float) -> bool:
        """Compare an unrounded scripture-word percentage with the profile cap."""

        if self.percent_operator == "gte":
            return scripture_percent >= self.max_percent
        return scripture_percent > self.max_percent

    def is_over_book_percent(self, quoted_verses: int, book_verses: int) -> bool:
        """Return whether unique verses breach this profile's single-book rule.

        The comparison is exact: ``quoted / book`` against ``max_book_percent``,
        with no rounding. ``gt`` fails only above the cap (19/38 passes a 50%
        cap; 20/38 fails). ``gte`` fails on the cap itself (a complete book
        fails a 100% cap; 12/13 passes). ``max_book_percent is None`` applies
        no single-book cap.
        """

        if self.max_book_percent is None or book_verses <= 0:
            return False
        measured = quoted_verses * 100
        threshold = self.max_book_percent * book_verses
        if self.book_percent_operator == "gte":
            return measured >= threshold
        return measured > threshold

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "publisher": self.publisher,
            "translation": self.translation,
            "effective_date": self.effective_date,
            "max_verses": self.max_verses,
            "max_percent": self.max_percent,
            "percent_operator": self.percent_operator,
            "verse_operator": self.verse_operator,
            "max_book_percent": self.max_book_percent,
            "book_percent_operator": self.book_percent_operator,
            "require_copyright": self.require_copyright,
            "ai_policy": self.ai_policy,
            "ai_requires_license": self.ai_requires_license,
            "notes": self.notes,
            "source_url": self.source_url,
        }


PROFILES: dict[str, PublisherProfile] = {
    "lockman-nasb": PublisherProfile(
        id="lockman-nasb",
        publisher="The Lockman Foundation",
        translation="NASB (1995 / 2020)",
        effective_date="2024-01-01",
        max_verses=1000,
        max_percent=50.0,
        percent_operator="gt",
        verse_operator="gt",
        max_book_percent=100.0,
        book_percent_operator="gte",
        require_copyright=True,
        ai_policy=(
            "Lockman Foundation permits limited dynamic AI quotation responses under separate "
            "non-commercial terms; bulk model training or dataset redistribution is prohibited."
        ),
        ai_requires_license=False,
        notes="Up to and including 1,000 verses provided the quotation is not a complete book and does not exceed 50% of the total work.",
        source_url="https://www.lockman.org/permission-to-quote-copyright-trademark-information/",
    ),
    "crossway-esv-2025": PublisherProfile(
        id="crossway-esv-2025",
        publisher="Crossway",
        translation="ESV (2025 Edition Guidelines)",
        effective_date="2025-01-01",
        max_verses=500,
        max_percent=25.0,
        percent_operator="gte",
        verse_operator="gt",
        max_book_percent=50.0,
        book_percent_operator="gt",
        require_copyright=True,
        ai_policy=(
            "Crossway ESV 2025 guidelines restrict quotations to 500 verses, strictly less than 25% of "
            "the total text (<25%), and no more than 50% of any single Bible book. ESV quotations "
            "in Creative Commons-licensed or AI-training corpora need express permission."
        ),
        ai_requires_license=True,
        notes=(
            "Strict wording: 25% or more of the total work fails (>= 25.0%). "
            "More than 50% of any single book fails; an exact half passes. "
            "Excludes commentaries and reference works."
        ),
        source_url="https://www.crossway.org/permissions/",
    ),
    "biblica-niv": PublisherProfile(
        id="biblica-niv",
        publisher="Biblica",
        translation="NIV",
        effective_date="2025-01-01",
        max_verses=500,
        max_percent=25.0,
        percent_operator="gte",
        verse_operator="gt",
        max_book_percent=100.0,
        book_percent_operator="gte",
        require_copyright=True,
        ai_policy=(
            "Biblica explicitly requires express written licensing for AI, LLM, or automated "
            "retrieval/generation use of NIV text."
        ),
        ai_requires_license=True,
        notes=(
            "Up to 500 verses and less than 25% of the total text (>= 25.0% fails). "
            "A complete book fails; less than the whole book passes."
        ),
        source_url="https://www.biblica.com/terms-of-use/",
    ),
    "tyndale-nlt": PublisherProfile(
        id="tyndale-nlt",
        publisher="Tyndale House Publishers",
        translation="NLT",
        effective_date="2024-01-01",
        max_verses=500,
        max_percent=25.0,
        percent_operator="gt",
        verse_operator="gt",
        max_book_percent=100.0,
        book_percent_operator="gte",
        require_copyright=True,
        ai_policy=(
            "Tyndale NLT standard quotation guidelines cover print/digital publications up to 500 verses "
            "and not more than 25% of the total text; verify AI/commercial redistribution separately."
        ),
        ai_requires_license=False,
        notes=(
            "Up to 500 verses and not more than 25% of the total text (> 25.0% fails). "
            "A complete book fails; less than the whole book passes."
        ),
        source_url="https://www.tyndale.com/permissions",
    ),
    "thomas-nelson-nkjv": PublisherProfile(
        id="thomas-nelson-nkjv",
        publisher="Thomas Nelson",
        translation="NKJV",
        effective_date="2026-01-01",
        max_verses=500,
        max_percent=25.0,
        percent_operator="gte",
        verse_operator="gt",
        max_book_percent=50.0,
        book_percent_operator="gt",
        require_copyright=True,
        ai_policy=(
            "Thomas Nelson gratis-use guidelines cover quotation inside the verse, total-text, and "
            "single-book caps when the NKJV notice is included. AI training, dataset redistribution, "
            "and automated generation are outside that checklist and need a separate permissions request "
            "from HarperCollins Christian."
        ),
        ai_requires_license=False,
        notes=(
            "Up to 500 verses inclusive and less than 25% of the total text (>= 25.0% fails). "
            "More than 50% of any single book fails; an exact half passes. Excludes commentaries, "
            "biblical reference works, and standalone verse products."
        ),
        source_url="https://www.harpercollinschristian.com/sales-and-rights/permissions/",
    ),
}

DEFAULT_PROFILE_ID = "lockman-nasb"


def get_profile(profile_id: str) -> PublisherProfile:
    key = profile_id.strip().lower()
    if key not in PROFILES:
        valid = ", ".join(sorted(PROFILES))
        raise ValueError(f"Unknown publisher profile {profile_id!r}. Valid profiles: {valid}")
    return PROFILES[key]


def list_profiles() -> list[PublisherProfile]:
    return [PROFILES[key] for key in sorted(PROFILES)]
