"""Stable diagnostic code catalog (SV101-SV701) and SARIF rule metadata."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class DiagnosticRule:
    code: str
    name: str
    short_description: str
    default_level: str  # "error" | "warning" | "note"
    category: str
    full_description: str = ""
    help_text: str = ""


DIAGNOSTICS: dict[str, DiagnosticRule] = {
    "SV101": DiagnosticRule(
        code="SV101",
        name="ScriptureOutOfBounds",
        short_description="Scripture chapter or verse is outside canonical bounds.",
        default_level="error",
        category="reference_exists",
    ),
    "SV102": DiagnosticRule(
        code="SV102",
        name="MalformedVerseRange",
        short_description="Scripture verse range is reversed or malformed.",
        default_level="error",
        category="reference_exists",
    ),
    "SV103": DiagnosticRule(
        code="SV103",
        name="OpenEndedOrAmbiguousReference",
        short_description="Scripture reference is open-ended (f/ff) or chapter-only.",
        default_level="warning",
        category="reference_exists",
    ),
    "SV104": DiagnosticRule(
        code="SV104",
        name="VersificationOffset",
        short_description="Citation matches Hebrew/MT versification rather than English numbering.",
        default_level="note",
        category="reference_exists",
    ),
    "SV201": DiagnosticRule(
        code="SV201",
        name="QuotationMismatch",
        short_description="Quoted scripture text does not match the referenced edition.",
        default_level="error",
        category="quotation_match",
    ),
    "SV301": DiagnosticRule(
        code="SV301",
        name="StrongsOutOfRange",
        short_description="Strong's number is outside canonical Hebrew (H1-H8674) or Greek (G1-G5624) bounds.",
        default_level="error",
        category="lexical_occurrence",
    ),
    "SV302": DiagnosticRule(
        code="SV302",
        name="StrongsGlossMismatch",
        short_description="Gloss beside Strong's number does not match the bundled lexicon entry.",
        default_level="warning",
        category="lexical_occurrence",
    ),
    "SV303": DiagnosticRule(
        code="SV303",
        name="StrongsNotInLexicon",
        short_description="Strong's number is in range but absent from the bundled lexicon subset.",
        default_level="note",
        category="lexical_occurrence",
    ),
    "SV304": DiagnosticRule(
        code="SV304",
        name="StrongsInvalidOrUnassigned",
        short_description=(
            "Invalid or unassigned Strong's number. The Greek denylist rejects "
            "G2717, G3203–G3302, and excluded concordance keys G1400, G1418, G4452, and G5104."
        ),
        default_level="error",
        category="lexical_occurrence",
    ),
    "SV305": DiagnosticRule(
        code="SV305",
        name="StrongsMalformed",
        short_description="Strong's identifier is malformed and is not a canonical H or G number.",
        default_level="error",
        category="lexical_occurrence",
    ),
    "SV401": DiagnosticRule(
        code="SV401",
        name="RabbinicCitationNotFound",
        short_description="Rabbinic or Sefaria citation is invalid or out of tractate bounds.",
        default_level="error",
        category="reference_exists",
    ),
    "SV402": DiagnosticRule(
        code="SV402",
        name="RabbinicCitationVerified",
        short_description="Rabbinic citation verified against Sefaria or bundled offline snapshot.",
        default_level="note",
        category="reference_exists",
    ),
    "SV403": DiagnosticRule(
        code="SV403",
        name="SefariaSourceUnavailable",
        short_description="Sefaria source unavailable (offline cache miss or network error); reference was not invalidated.",
        default_level="warning",
        category="source_availability",
    ),
    "SV404": DiagnosticRule(
        code="SV404",
        name="SefariaLockMiss",
        short_description="Rabbinic citation is missing from the offline Sefaria lockfile.",
        default_level="warning",
        category="source_availability",
        help_text=(
            "Add the citation with `scripture-verify sefaria lock PATHS -o sefaria.lock.json` "
            "and pass that file to `audit --offline --lock`."
        ),
    ),
    "SV501": DiagnosticRule(
        code="SV501",
        name="PublisherVerseQuotaExceeded",
        short_description="Quoted verse count exceeds the selected publisher profile ceiling.",
        default_level="error",
        category="permissions_status",
    ),
    "SV502": DiagnosticRule(
        code="SV502",
        name="PublisherPercentQuotaExceeded",
        short_description="Quoted scripture word share exceeds the selected publisher profile ceiling.",
        default_level="error",
        category="permissions_status",
    ),
    "SV503": DiagnosticRule(
        code="SV503",
        name="MissingCopyrightNotice",
        short_description="No publisher copyright or permission notice was detected.",
        default_level="error",
        category="permissions_status",
    ),
    "SV504": DiagnosticRule(
        code="SV504",
        name="PublisherAiLicenseAdvisory",
        short_description="Selected publisher profile restricts AI/LLM usage and requires express licensing.",
        default_level="warning",
        category="permissions_status",
    ),
    "SV505": DiagnosticRule(
        code="SV505",
        name="PublisherBookQuotaExceeded",
        short_description=(
            "Quotations from one Bible book breach that profile's single-book rule "
            "(more than 50% for Crossway ESV and Thomas Nelson NKJV; a complete book "
            "for Lockman NASB, Biblica NIV, and Tyndale NLT)."
        ),
        default_level="error",
        category="permissions_status",
    ),
    "SV601": DiagnosticRule(
        code="SV601",
        name="OsfSchemaViolation",
        short_description="Open Study Format (OSF v1) document failed JSON Schema validation.",
        default_level="error",
        category="schema",
    ),
    "SV602": DiagnosticRule(
        code="SV602",
        name="OsfContentHashMismatch",
        short_description="Open Study Format (OSF v1) content_hash does not match canonical study content.",
        default_level="error",
        category="schema",
        help_text="Recompute the RFC 8785 content hash with `scripture-verify osf hash --write PATH`.",
    ),
    "SV603": DiagnosticRule(
        code="SV603",
        name="OsfDanglingReference",
        short_description="OSF topic_id or other id reference does not match an id in the document.",
        default_level="error",
        category="schema",
    ),
    "SV604": DiagnosticRule(
        code="SV604",
        name="OsfDuplicateId",
        short_description="OSF document contains the same id more than once.",
        default_level="error",
        category="schema",
    ),
    "SV605": DiagnosticRule(
        code="SV605",
        name="OsfNonPortableJson",
        short_description="OSF JSON contains a non-portable number or a lone UTF-16 surrogate.",
        default_level="error",
        category="schema",
        help_text=(
            "RFC 8785 rejects integers outside ±(2^53-1), non-finite numbers, and lone surrogates. "
            "Replace the value with a portable JSON number or a well-formed Unicode string."
        ),
    ),
    "SV606": DiagnosticRule(
        code="SV606",
        name="OsfLegacyContentHash",
        short_description="OSF content_hash matches the pre-2.3.0 JSON hash rather than RFC 8785.",
        default_level="warning",
        category="schema",
        help_text="Rewrite the hash with `scripture-verify osf hash --write PATH`.",
    ),
    "SV701": DiagnosticRule(
        code="SV701",
        name="InputAuditNotice",
        short_description="Input file could not be read, exceeded size limits, or directory contained no auditable files.",
        default_level="warning",
        category="audit",
    ),
}


def get_rule(code: str) -> DiagnosticRule | None:
    return DIAGNOSTICS.get(code)


REFERENCE_ERROR_CODES = frozenset({"SV101", "SV102", "SV401"})
LEXICAL_ERROR_CODES = frozenset({"SV301", "SV302", "SV304", "SV305"})
PERMISSION_ERROR_CODES = frozenset({"SV501", "SV502", "SV503", "SV505"})
PERMISSION_WARNING_CODES = frozenset({"SV504"})
# SV504 is emitted, but `--strict` treats it as an advisory and does not fail the run on it alone.
ADVISORY_WARNING_CODES = frozenset({"SV504"})
