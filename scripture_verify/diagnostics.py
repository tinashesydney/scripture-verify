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
    fix_hint: str = ""


DIAGNOSTICS: dict[str, DiagnosticRule] = {
    "SV101": DiagnosticRule(
        code="SV101",
        name="ScriptureOutOfBounds",
        short_description="Scripture chapter or verse is outside canonical bounds.",
        default_level="error",
        category="reference_exists",
        fix_hint="Correct the chapter or verse so it falls inside the book's canonical bounds, or remove the citation.",
    ),
    "SV102": DiagnosticRule(
        code="SV102",
        name="MalformedVerseRange",
        short_description="Scripture verse range is reversed or malformed.",
        default_level="error",
        category="reference_exists",
        fix_hint="Rewrite the range so the end chapter and verse come after the start.",
    ),
    "SV103": DiagnosticRule(
        code="SV103",
        name="OpenEndedOrAmbiguousReference",
        short_description="Scripture reference is open-ended (f/ff) or chapter-only.",
        default_level="warning",
        category="reference_exists",
        fix_hint="Replace f/ff or a chapter-only citation with an explicit verse range.",
    ),
    "SV104": DiagnosticRule(
        code="SV104",
        name="VersificationOffset",
        short_description="Citation matches Hebrew/MT versification rather than English numbering.",
        default_level="note",
        category="reference_exists",
        fix_hint="Cite the English verse when the manuscript uses English versification; the Masoretic form is only a note.",
    ),
    "SV201": DiagnosticRule(
        code="SV201",
        name="QuotationMismatch",
        short_description="Quoted scripture text does not match the referenced edition.",
        default_level="error",
        category="quotation_match",
        fix_hint="Quote the text of the cited edition, or cite the edition the quotation actually comes from.",
    ),
    "SV301": DiagnosticRule(
        code="SV301",
        name="StrongsOutOfRange",
        short_description="Strong's number is outside canonical Hebrew (H1-H8674) or Greek (G1-G5624) bounds.",
        default_level="error",
        category="lexical_occurrence",
        fix_hint="Use a Hebrew number from H1 to H8674 or a Greek number from G1 to G5624.",
    ),
    "SV302": DiagnosticRule(
        code="SV302",
        name="StrongsGlossMismatch",
        short_description="Gloss beside Strong's number does not match the bundled lexicon entry.",
        default_level="warning",
        category="lexical_occurrence",
        fix_hint="Use the bundled lexicon gloss for this Strong's number, or remove the gloss.",
    ),
    "SV303": DiagnosticRule(
        code="SV303",
        name="StrongsNotInLexicon",
        short_description="Strong's number is in range but absent from the bundled lexicon subset.",
        default_level="note",
        category="lexical_occurrence",
        fix_hint="Confirm the number or supply it in a lexicon extension; it is in range but absent from the bundled subset.",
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
        fix_hint="Remove this unassigned or excluded Strong's number; it is not a usable concordance key.",
    ),
    "SV305": DiagnosticRule(
        code="SV305",
        name="StrongsMalformed",
        short_description="Strong's identifier is malformed and is not a canonical H or G number.",
        default_level="error",
        category="lexical_occurrence",
        fix_hint="Write a canonical Strong's number such as H2617 or G3056, without a trailing letter.",
    ),
    "SV401": DiagnosticRule(
        code="SV401",
        name="RabbinicCitationNotFound",
        short_description="Rabbinic or Sefaria citation is invalid or out of tractate bounds.",
        default_level="error",
        category="reference_exists",
        fix_hint="Correct the tractate, folio, or section so the citation names a known work.",
    ),
    "SV402": DiagnosticRule(
        code="SV402",
        name="RabbinicCitationVerified",
        short_description="Rabbinic citation verified against Sefaria or bundled offline snapshot.",
        default_level="note",
        category="reference_exists",
        fix_hint="No change required; the citation matched Sefaria or the bundled offline snapshot.",
    ),
    "SV403": DiagnosticRule(
        code="SV403",
        name="SefariaSourceUnavailable",
        short_description="Sefaria source unavailable (offline cache miss or network error); reference was not invalidated.",
        default_level="warning",
        category="source_availability",
        fix_hint="Retry when Sefaria is reachable, or verify the citation with --offline --lock and a lockfile.",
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
        fix_hint=(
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
        fix_hint="Shorten the quotations or choose a publisher profile with a higher verse ceiling.",
    ),
    "SV502": DiagnosticRule(
        code="SV502",
        name="PublisherPercentQuotaExceeded",
        short_description="Quoted scripture word share exceeds the selected publisher profile ceiling.",
        default_level="error",
        category="permissions_status",
        fix_hint="Reduce the share of quoted scripture, or select a profile whose percentage ceiling allows it.",
    ),
    "SV503": DiagnosticRule(
        code="SV503",
        name="MissingCopyrightNotice",
        short_description="No publisher copyright or permission notice was detected.",
        default_level="error",
        category="permissions_status",
        fix_hint="Add the publisher's copyright or permission notice, including a year, the © sign, or the word by.",
    ),
    "SV504": DiagnosticRule(
        code="SV504",
        name="PublisherAiLicenseAdvisory",
        short_description="Selected publisher profile restricts AI/LLM usage and requires express licensing.",
        default_level="warning",
        category="permissions_status",
        fix_hint="Obtain an express AI/LLM license from the publisher before using this text in a model workflow.",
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
        fix_hint="Quote less of this book so the unique-verse share stays inside the profile's single-book rule.",
    ),
    "SV601": DiagnosticRule(
        code="SV601",
        name="OsfSchemaViolation",
        short_description="Open Study Format (OSF v1) document failed JSON Schema validation.",
        default_level="error",
        category="schema",
        fix_hint="Edit the document so it matches OSF v1: required objects, types, identifiers, and the schema size limits.",
    ),
    "SV602": DiagnosticRule(
        code="SV602",
        name="OsfContentHashMismatch",
        short_description="Open Study Format (OSF v1) content_hash does not match canonical study content.",
        default_level="error",
        category="schema",
        help_text="Recompute the RFC 8785 content hash with `scripture-verify osf hash --write PATH`.",
        fix_hint="Recompute the hash with `scripture-verify osf hash --write PATH`.",
    ),
    "SV603": DiagnosticRule(
        code="SV603",
        name="OsfDanglingReference",
        short_description="OSF reference does not name an id in the collection that field expects.",
        default_level="error",
        category="schema",
        help_text=(
            "SV603 resolves each reference inside the collection that field declares. "
            "topic_id and topic_ids look in topics, passage_ids in passages, "
            "word_bridge_ids in word_studies, rabbinic_ids in rabbinic_notes, "
            "parallel_ids in ancient_parallels, and location_ids in locations. "
            "An id that exists only in a different collection is still dangling. "
            "SV604 is a separate rule: it requires every id in the document to be unique."
        ),
        fix_hint="Point the reference at an id in the collection that field expects, or add the missing entry.",
    ),
    "SV604": DiagnosticRule(
        code="SV604",
        name="OsfDuplicateId",
        short_description="OSF document contains the same id more than once.",
        default_level="error",
        category="schema",
        help_text=(
            "SV604 puts every id in one global namespace. That includes the study id, "
            "ids on passages, topics, word studies, rabbinic notes, parallels, locations, "
            "sources, and id fields inside extension objects. Two collections may not reuse "
            "an id, and a passage may not reuse the study id. SV603 still checks that a "
            "reference names an id in its own collection."
        ),
        fix_hint=(
            "Give one of the duplicate entries a new id. The study id and every nested id "
            "share one namespace, including ids on extension objects."
        ),
    ),
    "SV605": DiagnosticRule(
        code="SV605",
        name="OsfNonPortableJson",
        short_description="OSF JSON contains a non-portable number or a lone UTF-16 surrogate.",
        default_level="error",
        category="schema",
        help_text=(
            "OSF rejects integers whose mathematical value is outside ±(2^53-1), including "
            "decimal and exponent spellings such as 1e16, plus non-finite numbers and lone surrogates. "
            "RFC 8785 may still serialize 1e16; that vector is not a portable OSF number."
        ),
        fix_hint=(
            "Replace integers outside ±(2^53-1), including 1e16, 1.0e16, and 10000000000000000, "
            "and remove lone UTF-16 surrogates."
        ),
    ),
    "SV606": DiagnosticRule(
        code="SV606",
        name="OsfLegacyContentHash",
        short_description="OSF content_hash matches the pre-2.3.0 JSON hash rather than RFC 8785.",
        default_level="warning",
        category="schema",
        help_text="Rewrite the hash with `scripture-verify osf hash --write PATH`.",
        fix_hint="Rewrite the hash with `scripture-verify osf hash --write PATH`.",
    ),
    "SV607": DiagnosticRule(
        code="SV607",
        name="OsfNonNfcUnicode",
        short_description="OSF text is not in Unicode Normalization Form C.",
        default_level="warning",
        category="schema",
        help_text=(
            "OSF strings should be NFC. Hebrew combining points and other decompositions "
            "compare unequal to their precomposed form."
        ),
        fix_hint="Normalize the text to Unicode NFC before publishing the study.",
    ),
    "SV608": DiagnosticRule(
        code="SV608",
        name="OsfAttestationStrongerThanDerived",
        short_description="OSF evidence attests a stronger verification result than this run derived.",
        default_level="warning",
        category="attestation",
        help_text=(
            "evidence.dimensions is the file's claim. osf verify derives reference_exists "
            "from passage references and rabbinic citations, lexical_occurrence from "
            "structured Strong's identifiers, and source_availability from Sefaria lookups. "
            "permissions_status and quotation_match stay not_checked: an OSF document does "
            "not carry the publication's quotation totals, so this command does not grade "
            "publisher permissions. A claim of pass is stronger than warn, not_checked, or fail. "
            "Update only the dimensions this run actually graded."
        ),
        fix_hint=(
            "Lower only the evidence.dimensions claims that this run showed are stronger "
            "than the derived result. Leave a dimension unchanged when this run reports "
            "not_checked; do not copy unchecked dimensions over evidence established elsewhere."
        ),
    ),
    "SV701": DiagnosticRule(
        code="SV701",
        name="InputAuditNotice",
        short_description="Input file could not be read, exceeded size limits, or directory contained no auditable files.",
        default_level="warning",
        category="audit",
        fix_hint="Pass a readable Markdown, text, or JSON file inside the audit size and file-count budgets.",
    ),
    "SV702": DiagnosticRule(
        code="SV702",
        name="UnusedOrUnknownSuppression",
        short_description="An inline suppression names an unknown code or does not match a finding.",
        default_level="warning",
        category="audit",
        help_text=(
            "<!-- scripture-verify: disable=CODE --> suppresses that code from the comment "
            "through the end of the file. The code must be a known diagnostic, and at least "
            "one finding of that code must fall in the disabled region."
        ),
        fix_hint="Remove the comment or name a diagnostic code that this file actually reports.",
    ),
}


def _fill_help(rule: DiagnosticRule) -> DiagnosticRule:
    if rule.help_text:
        return rule
    text = rule.short_description
    if rule.fix_hint:
        text = f"{text} {rule.fix_hint}"
    return DiagnosticRule(
        code=rule.code,
        name=rule.name,
        short_description=rule.short_description,
        default_level=rule.default_level,
        category=rule.category,
        full_description=rule.full_description,
        help_text=text,
        fix_hint=rule.fix_hint,
    )


DIAGNOSTICS = {code: _fill_help(rule) for code, rule in DIAGNOSTICS.items()}


def emitted_severity(code: str) -> str:
    """Runtime severity for a catalogue level. Notes are emitted as info."""

    rule = DIAGNOSTICS.get(code)
    if rule is None:
        return "warning"
    if rule.default_level == "note":
        return "info"
    return rule.default_level


def help_uri(code: str) -> str:
    return f"https://github.com/tinashesydney/scripture-verify#{code}"


def get_rule(code: str) -> DiagnosticRule | None:
    return DIAGNOSTICS.get(code)


REFERENCE_ERROR_CODES = frozenset({"SV101", "SV102", "SV401"})
LEXICAL_ERROR_CODES = frozenset({"SV301", "SV304", "SV305"})
LEXICAL_WARNING_CODES = frozenset({"SV302"})
PERMISSION_ERROR_CODES = frozenset({"SV501", "SV502", "SV503", "SV505"})
PERMISSION_WARNING_CODES = frozenset({"SV504"})
# SV504 is emitted, but `--strict` treats it as an advisory and does not fail the run on it alone.
ADVISORY_WARNING_CODES = frozenset({"SV504"})
