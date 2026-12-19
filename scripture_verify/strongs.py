"""Validate Strong's numbers and glosses against the bundled core lexicon.

Greek numbers inside G1–G5624 are not all usable concordance keys. The
denylist below rejects the unassigned gap at G2717, the unassigned block
G3203–G3302, and four excluded concordance keys.
"""

from __future__ import annotations

import csv
import json
import re
from dataclasses import dataclass, field
from pathlib import Path

from scripture_verify.lexicon_data import CORE_ROWS
from scripture_verify.diagnostics import emitted_severity
from scripture_verify.models import Finding
from scripture_verify.textutil import prepare_text

HEBREW_MAX = 8674
GREEK_MAX = 5624

# Unassigned Greek Strong's numbers: the singleton gap G2717 and the
# 100-number gap G3203–G3302 inclusive (3302 - 3203 + 1 = 100).
GREEK_UNASSIGNED_NUMBERS: frozenset[int] = frozenset({2717, *range(3203, 3303)})
# Concordance keys that are excluded from use even though the integer falls
# inside G1–G5624.
GREEK_EXCLUDED_CONCORDANCE_KEYS: frozenset[int] = frozenset({1400, 1418, 4452, 5104})
GREEK_STRONGS_DENYLIST: frozenset[int] = GREEK_UNASSIGNED_NUMBERS | GREEK_EXCLUDED_CONCORDANCE_KEYS

_MALFORMED = re.compile(r"(?<![A-Za-z0-9])([HGhg])[ \t]*(\d+)([A-Za-z])\b")
_SIGNED = re.compile(r"(?<![A-Za-z0-9])([HGhg])[ \t]*-[ \t]*(\d+)")
_VALID = re.compile(r"(?<![A-Za-z0-9])([HGhg])[ \t]*(0*\d+)(?![A-Za-z0-9])")
_STRUCTURED_STRONGS = re.compile(r"^([HGhg])(\d+)$")
_MAX_STRONGS_DIGITS = 18
_BEFORE_GLOSS = re.compile(
    r"((?:[A-Za-z][A-Za-z'’\-/]*[ \t]+){0,5}[A-Za-z][A-Za-z'’\-/]*)[ \t]*\([ \t]*$"
)
_AFTER_GLOSS = re.compile(r"^[ \t]*\([ \t]*([^)]{1,48})\)")
_CUE = re.compile(r"(?i)strong|hebrew|greek|lemma")
_GLOSS_FUNCTION = {
    "a",
    "an",
    "and",
    "as",
    "by",
    "called",
    "for",
    "from",
    "in",
    "into",
    "greek",
    "hebrew",
    "is",
    "means",
    "meaning",
    "of",
    "or",
    "term",
    "the",
    "word",
}


@dataclass
class Lexeme:
    """One Strong's entry used to check a nearby gloss."""

    number: str
    lemma: str
    transliteration: str
    gloss: str
    aliases: tuple[str, ...] = field(default_factory=tuple)

    def to_dict(self) -> dict:
        return {
            "number": self.number,
            "lemma": self.lemma,
            "transliteration": self.transliteration,
            "gloss": self.gloss,
            "aliases": list(self.aliases),
        }


def core_lexicon() -> dict[str, Lexeme]:
    entries: dict[str, Lexeme] = {}
    for number, lemma, transliteration, gloss, aliases in CORE_ROWS:
        entries[number] = Lexeme(
            number=number,
            lemma=lemma,
            transliteration=transliteration,
            gloss=gloss,
            aliases=tuple(part.strip() for part in aliases.split("|") if part.strip()),
        )
    return entries


def load_lexicon(path: Path | None = None) -> dict[str, Lexeme]:
    """Return the bundled lexicon, extended by a JSON or CSV file when given."""

    entries = core_lexicon()
    if path is None:
        return entries
    extra = _read_extension(path)
    for number, lexeme in extra.items():
        current = entries.get(number)
        if current is None:
            entries[number] = lexeme
            continue
        aliases = list(dict.fromkeys((*current.aliases, *lexeme.aliases)))
        entries[number] = Lexeme(
            number=number,
            lemma=lexeme.lemma or current.lemma,
            transliteration=lexeme.transliteration or current.transliteration,
            gloss=lexeme.gloss or current.gloss,
            aliases=tuple(aliases),
        )
    return entries


def _read_extension(path: Path) -> dict[str, Lexeme]:
    suffix = path.suffix.lower()
    if suffix == ".json":
        payload = json.loads(path.read_text(encoding="utf-8"))
        return _lexemes_from_json(payload)
    if suffix == ".csv":
        with path.open(encoding="utf-8", newline="") as handle:
            return _lexemes_from_csv(csv.DictReader(handle))
    raise ValueError(f"lexicon extension {path} must be .json or .csv")


def _split_aliases(value: object) -> tuple[str, ...]:
    if value is None:
        return ()
    if isinstance(value, list):
        return tuple(str(item).strip() for item in value if str(item).strip())
    text = str(value).strip()
    if not text:
        return ()
    return tuple(part.strip() for part in re.split(r"[|;]", text) if part.strip())


def _clean_number(value: str) -> str:
    text = value.strip().upper().replace(" ", "")
    match = re.fullmatch(r"([HG])0*(\d+)", text)
    if not match:
        raise ValueError(f"invalid Strong's number in lexicon extension: {value}")
    return f"{match.group(1)}{int(match.group(2))}"


def _lexemes_from_json(payload: object) -> dict[str, Lexeme]:
    if isinstance(payload, list):
        items = payload
    elif isinstance(payload, dict):
        items = []
        for key, value in payload.items():
            if isinstance(value, dict):
                row = dict(value)
                row.setdefault("number", key)
                items.append(row)
            else:
                raise ValueError("JSON lexicon values must be objects")
    else:
        raise ValueError("JSON lexicon must be an object or a list")
    entries: dict[str, Lexeme] = {}
    for row in items:
        if not isinstance(row, dict) or "number" not in row:
            raise ValueError("each JSON lexicon entry needs a number")
        number = _clean_number(str(row["number"]))
        entries[number] = Lexeme(
            number=number,
            lemma=str(row.get("lemma") or ""),
            transliteration=str(row.get("transliteration") or ""),
            gloss=str(row.get("gloss") or ""),
            aliases=_split_aliases(row.get("aliases")),
        )
    return entries


def _lexemes_from_csv(reader: csv.DictReader) -> dict[str, Lexeme]:
    entries: dict[str, Lexeme] = {}
    for row in reader:
        if not row.get("number"):
            continue
        number = _clean_number(row["number"])
        entries[number] = Lexeme(
            number=number,
            lemma=(row.get("lemma") or "").strip(),
            transliteration=(row.get("transliteration") or "").strip(),
            gloss=(row.get("gloss") or "").strip(),
            aliases=_split_aliases(row.get("aliases")),
        )
    return entries


def _compact(text: str) -> str:
    folded = text.lower().replace("’", "'")
    return re.sub(r"[^a-z0-9]+", "", folded)


def gloss_matches(gloss: str, lexeme: Lexeme) -> bool:
    """Return whether an explicit gloss agrees with the lexicon entry."""

    if lexeme.lemma and lexeme.lemma in gloss:
        return True
    target = _compact(gloss)
    if not target:
        return False
    candidates = [lexeme.transliteration, lexeme.gloss, *lexeme.aliases]
    compacts = [folded for item in candidates if (folded := _compact(item))]
    if target in compacts:
        return True
    words = [_compact(word) for word in re.split(r"[^A-Za-z0-9]+", gloss)]
    words = [word for word in words if len(word) >= 4]
    if len(words) >= 2 and all(word in compacts for word in words):
        return True
    return False


def _gloss_words(phrase: str) -> str | None:
    """Keep the lexical words next to a Strong's number, not the whole sentence."""

    words = phrase.split()
    if not words:
        return None
    while len(words) > 1 and words[0].lower() in _GLOSS_FUNCTION:
        words = words[1:]
    last_function = -1
    for index, word in enumerate(words[:-1]):
        if word.lower() in _GLOSS_FUNCTION:
            last_function = index
    if last_function >= 0:
        words = words[last_function + 1 :]
    if not words:
        return None
    return " ".join(words)


def _explicit_gloss(text: str, start: int, end: int) -> str | None:
    before = text[max(0, start - 80) : start]
    leading = _BEFORE_GLOSS.search(before)
    if leading:
        return _gloss_words(leading.group(1))
    following = _AFTER_GLOSS.match(text[end : end + 80])
    if following:
        return following.group(1).strip()
    return None


def _canonical_strongs(language: str, digits: str) -> tuple[str, int]:
    """Drop zero-padding so ``G02717`` and ``H0001`` use the same key as ``G2717`` and ``H1``."""

    number = int(digits)
    return f"{language.upper()}{number}", number


def _low_number_kept(text: str, start: int, end: int, number: int, digits: str) -> bool:
    if number < 1:
        return True
    if number > 6:
        return True
    if len(digits) > len(str(number)):
        return True
    if start > 0 and text[start - 1] == "(":
        return True
    if _CUE.search(text[max(0, start - 30) : start]):
        return True
    return False


def _overlaps(start: int, end: int, spans: list[tuple[int, int]]) -> bool:
    return any(start < right and left < end for left, right in spans)


@dataclass(frozen=True)
class StrongsIdentifier:
    """One structured Strong's token and the diagnostic it produces, if any."""

    raw: str
    canonical: str
    language: str
    number: int
    code: str | None = None
    reason: str | None = None


def classify_strongs_identifier(token: str) -> StrongsIdentifier:
    """Classify a complete Strong's identifier.

    The token must be the whole value: ``H`` or ``G``, then digits, with no
    spaces or trailing letters. Zero-padding is canonicalized before the
    range and denylist checks, so ``G02717`` is ``G2717``. More than 18 digits
    cannot be a concordance key and is malformed rather than a silent miss.
    """

    match = _STRUCTURED_STRONGS.fullmatch(token)
    if match is None or len(match.group(2)) > _MAX_STRONGS_DIGITS:
        return StrongsIdentifier(token, token, "", -1, "SV305", "malformed")
    language = match.group(1).upper()
    canonical, number = _canonical_strongs(language, match.group(2))
    limit = HEBREW_MAX if language == "H" else GREEK_MAX
    kind = "Hebrew" if language == "H" else "Greek"
    if number < 1 or number > limit:
        return StrongsIdentifier(
            token,
            canonical,
            language,
            number,
            "SV301",
            f"outside the {kind} range {language}1–{language}{limit}",
        )
    if language == "G":
        denied = _denylist_reason(number)
        if denied is not None:
            return StrongsIdentifier(token, canonical, language, number, "SV304", denied)
    return StrongsIdentifier(token, canonical, language, number, None, None)


def _denylist_reason(number: int) -> str | None:
    """Why a Greek Strong's number is rejected, or None when it may be used."""

    if number in GREEK_EXCLUDED_CONCORDANCE_KEYS:
        return "excluded concordance key"
    if number in GREEK_UNASSIGNED_NUMBERS:
        return "unassigned Greek Strong's number"
    return None


def check_strongs(text: str, path: str, lexicon: dict[str, Lexeme] | None = None) -> list[Finding]:
    """Check Strong's numbers in ``text``.

    Malformed numbers and numbers outside H1-H8674 or G1-G5624 are errors.
    Greek numbers on the 105-entry denylist (G2717, G3203–G3302, and the
    excluded keys G1400, G1418, G4452, G5104) are SV304 errors even though
    they sit inside G1–G5624. A gloss in parentheses that contradicts the
    bundled or extended lexicon is also an error. In-range numbers that are
    not denied are notes. H1-H6 and G1-G6 are ignored unless they are padded,
    parenthesized, or cued with a word such as "Strong's" or "Hebrew", so a
    Markdown heading level is not a hit. A lexicon extension cannot make a
    denied number valid.
    """

    entries = lexicon if lexicon is not None else core_lexicon()
    prepared = prepare_text(text)
    masked = prepared.masked
    findings: list[Finding] = []
    occupied: list[tuple[int, int]] = []

    for match in _MALFORMED.finditer(masked):
        raw = text[match.start() : match.end()]
        findings.append(
            Finding(
                verifier="strongs",
                severity=emitted_severity("SV305"),
                code="SV305",
                message=f"Malformed Strong's number {raw!r}.",
                path=path,
                line=prepared.line_number(match.start()),
                ref=raw,
            )
        )
        occupied.append((match.start(), match.end()))

    for match in _SIGNED.finditer(masked):
        if _overlaps(match.start(), match.end(), occupied):
            continue
        raw = text[match.start() : match.end()]
        findings.append(
            Finding(
                verifier="strongs",
                severity=emitted_severity("SV305"),
                code="SV305",
                message=f"Malformed Strong's number {raw!r}.",
                path=path,
                line=prepared.line_number(match.start()),
                ref=raw,
            )
        )
        occupied.append((match.start(), match.end()))

    for match in _VALID.finditer(masked):
        if _overlaps(match.start(), match.end(), occupied):
            continue
        language = match.group(1).upper()
        digits = match.group(2)
        raw = text[match.start() : match.end()]
        line = prepared.line_number(match.start())
        if len(digits) > _MAX_STRONGS_DIGITS:
            limit = HEBREW_MAX if language == "H" else GREEK_MAX
            kind = "Hebrew" if language == "H" else "Greek"
            findings.append(
                Finding(
                    verifier="strongs",
                    severity=emitted_severity("SV301"),
                    code="SV301",
                    message=(
                        f"{raw} is outside the {kind} Strong's range "
                        f"{language}1–{language}{limit}."
                    ),
                    path=path,
                    line=line,
                    ref=raw,
                    details={"raw": raw},
                )
            )
            continue
        canonical, number = _canonical_strongs(language, digits)
        if not _low_number_kept(masked, match.start(), match.end(), number, digits):
            continue
        limit = HEBREW_MAX if language == "H" else GREEK_MAX
        kind = "Hebrew" if language == "H" else "Greek"
        if number < 1 or number > limit:
            findings.append(
                Finding(
                    verifier="strongs",
                    severity=emitted_severity("SV301"),
                    code="SV301",
                    message=f"{canonical} is outside the {kind} Strong's range {language}1–{language}{limit}.",
                    path=path,
                    line=line,
                    ref=canonical,
                    details={"raw": raw},
                )
            )
            continue
        if language == "G":
            denied = _denylist_reason(number)
            if denied is not None:
                findings.append(
                    Finding(
                        verifier="strongs",
                        severity=emitted_severity("SV304"),
                        code="SV304",
                        message=(
                            f"{canonical} is an invalid/unassigned Strong's number ({denied}). "
                            f"It falls inside G1–G{GREEK_MAX} but is not a usable concordance key."
                        ),
                        path=path,
                        line=line,
                        ref=canonical,
                        details={"raw": raw, "reason": denied},
                    )
                )
                continue
        lexeme = entries.get(canonical)
        gloss = _explicit_gloss(masked, match.start(), match.end())
        if lexeme and gloss and not gloss_matches(gloss, lexeme):
            findings.append(
                Finding(
                    verifier="strongs",
                    severity=emitted_severity("SV302"),
                    code="SV302",
                    message=(
                        f"Suspicious gloss for {canonical} ({lexeme.lemma}, {lexeme.transliteration}, {lexeme.gloss}): "
                        f"{gloss!r} does not match the lexicon."
                    ),
                    path=path,
                    line=line,
                    ref=canonical,
                    details={"gloss": gloss, "lemma": lexeme.lemma, "expected": lexeme.gloss},
                )
            )
            continue
        if lexeme:
            continue
        findings.append(
            Finding(
                verifier="strongs",
                severity=emitted_severity("SV303"),
                code="SV303",
                message=(
                    f"{canonical} is within the {kind} range {language}1–{language}{limit}. "
                    "It is not in the bundled core lexicon, so no gloss was checked."
                ),
                path=path,
                line=line,
                ref=canonical,
            )
        )
    return findings


def structured_strongs_findings(
    token: str,
    path: str,
    lexicon: dict[str, Lexeme] | None = None,
    gloss: str = "",
) -> list[Finding]:
    """Validate one OSF ``strong`` field as a complete identifier.

    Prose scanning can miss a long digit run or treat ``G27 17`` as ``G27``.
    A structured field has to match entirely, including the numeric range and
    the Greek denylist, before a gloss is compared with the lexicon.
    """

    classified = classify_strongs_identifier(token)
    if classified.code == "SV305":
        return [
            Finding(
                verifier="strongs",
                severity=emitted_severity("SV305"),
                code="SV305",
                message=f"Malformed Strong's number {token!r}.",
                path=path,
                ref=token,
                details={"raw": token},
            )
        ]
    if classified.code == "SV301":
        return [
            Finding(
                verifier="strongs",
                severity=emitted_severity("SV301"),
                code="SV301",
                message=f"{classified.canonical} is {classified.reason}.",
                path=path,
                ref=classified.canonical,
                details={"raw": token},
            )
        ]
    if classified.code == "SV304":
        return [
            Finding(
                verifier="strongs",
                severity=emitted_severity("SV304"),
                code="SV304",
                message=(
                    f"{classified.canonical} is an invalid/unassigned Strong's number "
                    f"({classified.reason}). "
                    f"It falls inside G1–G{GREEK_MAX} but is not a usable concordance key."
                ),
                path=path,
                ref=classified.canonical,
                details={"raw": token, "reason": classified.reason},
            )
        ]
    sample = f"{gloss} ({classified.canonical})" if gloss else f"({classified.canonical})"
    return [
        finding
        for finding in check_strongs(sample, path, lexicon)
        if finding.code in {"SV302", "SV303"}
    ]
