"""Open Study Format (OSF v1) JSON Schema 2020-12 loader, hasher, and validator.

A leading UTF-8 BOM is ignored. The same bytes are accepted from Windows
editors and from a BOM-free Unix file. Duplicate keys inside one JSON object
are rejected. JSON Schema patterns use ASCII classes and absolute end anchors
so they agree with Ajv (``abc\\n`` does not match ``$``, and Arabic-Indic
digits do not match ``\\d``).
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import tempfile
import unicodedata
from decimal import Decimal, InvalidOperation
from functools import lru_cache
from pathlib import Path

from scripture_verify.jcs import JcsError, canonical_dumps
from scripture_verify.models import ERROR, WARNING, AuditReport, Finding, default_dimensions
from scripture_verify.textutil import read_utf8_bounded

_PACKAGE_OSF = Path(__file__).resolve().parent / "data" / "osf_v1"
_DATA_SCHEMA = Path(__file__).resolve().parent / "data" / "osf_v1_schema.json"
_REPO_OSF = Path(__file__).resolve().parents[1] / "osf" / "v1"
_REPO_SCHEMA = _REPO_OSF / "schema.json"
_MAX_SAFE_INTEGER = 2**53 - 1
_MAX_SAFE = Decimal(_MAX_SAFE_INTEGER)
_JSON_NUMBER = re.compile(r"-?(?:0|[1-9]\d*)(?:\.\d+)?(?:[eE][+-]?\d+)?")

# Portable OSF documents stay within 5,000,000 UTF-8 bytes and this nesting depth.
OSF_MAX_BYTES = 5_000_000
OSF_MAX_DEPTH = 32
# JavaScript `\s` includes these non-ASCII spaces. Python `re.ASCII` `\S` does not
# treat them as whitespace, so a pattern copied from the schema would accept a
# URL that Ajv rejects unless the validator checks them itself.
_JS_UNICODE_SPACE = frozenset(
    chr(code)
    for code in (
        0x00A0,
        0x1680,
        0x2028,
        0x2029,
        0x202F,
        0x205F,
        0x3000,
        0xFEFF,
        *range(0x2000, 0x200B),
    )
)
_STRUCTURAL_EXIT_CODES = frozenset({"SV601", "SV602", "SV603", "SV604", "SV605"})

# Reference field -> the top-level collection whose ``id`` values may satisfy it.
_REF_FIELDS = {
    "topic_id": "topics",
    "topic_ids": "topics",
    "passage_ids": "passages",
    "word_bridge_ids": "word_studies",
    "rabbinic_ids": "rabbinic_notes",
    "parallel_ids": "ancient_parallels",
    "location_ids": "locations",
}

HASH_FIX = "scripture-verify osf hash --write"


def osf_v1_dir() -> Path:
    """Directory that holds ``schema.json`` and ``conformance/``.

    An installed wheel ships them under ``scripture_verify/data/osf_v1``.
    A source checkout uses ``osf/v1`` so the conformance suite stays the
    source of truth without copying the large fixtures into the package tree.
    """

    packaged = _PACKAGE_OSF / "conformance" / "expected.json"
    if packaged.is_file() and (_PACKAGE_OSF / "schema.json").is_file():
        return _PACKAGE_OSF
    if (_REPO_OSF / "schema.json").is_file():
        return _REPO_OSF
    if (_PACKAGE_OSF / "schema.json").is_file():
        return _PACKAGE_OSF
    return _REPO_OSF


def load_osf_schema() -> dict:
    """Load the bundled OSF v1 JSON Schema 2020-12 document."""
    packaged = _PACKAGE_OSF / "schema.json"
    if _REPO_SCHEMA.is_file():
        schema_path = _REPO_SCHEMA
    elif packaged.is_file():
        schema_path = packaged
    else:
        schema_path = _DATA_SCHEMA
    return json.loads(schema_path.read_text(encoding="utf-8"))


def _hash_payload(study: dict) -> dict:
    return {
        key: value
        for key, value in study.items()
        if key not in {"content_hash", "evidence"}
    }


def compute_content_hash(study: dict, *, canonical: str | None = None) -> str:
    """SHA-256 over the RFC 8785 canonical form, excluding ``content_hash`` and ``evidence``.

    Pass ``canonical`` when the caller already serialized the hash payload so
    a validation does not canonicalize that object twice.
    """

    if canonical is None:
        canonical = canonical_dumps(_hash_payload(study))
    return "sha256:" + hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def compute_legacy_content_hash(study: dict) -> str | None:
    """Pre-2.3.0 hash (``json.dumps`` with sorted keys). ``None`` when it cannot be encoded."""

    try:
        encoded = json.dumps(
            _hash_payload(study),
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
        ).encode("utf-8")
    except (UnicodeEncodeError, TypeError, ValueError):
        return None
    return "sha256:" + hashlib.sha256(encoded).hexdigest()


def _ecma_pattern(pattern: str) -> str:
    """Turn Ajv-style ``$`` anchors into Python ``\\Z`` anchors.

    ``$`` inside a character class or after a backslash is left alone.
    """

    pieces: list[str] = []
    index = 0
    in_class = False
    while index < len(pattern):
        char = pattern[index]
        if char == "\\" and index + 1 < len(pattern):
            pieces.append(pattern[index : index + 2])
            index += 2
            continue
        if char == "[" and not in_class:
            in_class = True
        elif char == "]" and in_class:
            in_class = False
        if char == "$" and not in_class:
            pieces.append(r"\Z")
        else:
            pieces.append(char)
        index += 1
    return "".join(pieces)


@lru_cache(maxsize=256)
def _compile_schema_pattern(pattern: str) -> re.Pattern[str]:
    return re.compile(_ecma_pattern(pattern), re.ASCII)


def osf_schema_validator(schema: dict):
    """JSON Schema 2020-12 validator whose ``pattern`` keyword matches Ajv.

    Python's ``\\d`` matches non-ASCII digits and ``$`` matches before a
    trailing newline. Ajv does neither. Patterns are compiled with
    :data:`re.ASCII` and ``$`` is an absolute end anchor.
    """

    from jsonschema import Draft202012Validator
    from jsonschema.exceptions import ValidationError
    from jsonschema.validators import extend

    def pattern(validator, patrn, instance, _schema):
        if not validator.is_type(instance, "string"):
            return
        if not _compile_schema_pattern(patrn).search(instance) or _json_whitespace_disagrees(patrn, instance):
            yield ValidationError(f"{instance!r} does not match {patrn!r}")

    validator_cls = extend(Draft202012Validator, validators={"pattern": pattern})
    return validator_cls(schema)


def _json_whitespace_disagrees(pattern: str, instance: str) -> bool:
    """True when ASCII ``\\S`` accepts a character JavaScript ``\\S`` rejects."""

    if "\\S" not in pattern and "\\s" not in pattern:
        return False
    return any(char in _JS_UNICODE_SPACE for char in instance)


def _schema_findings(data: dict, path: str) -> list[Finding]:
    """Validate with JSON Schema 2020-12. Missing ``jsonschema`` is a hard error."""

    schema = load_osf_schema()
    try:
        validator = osf_schema_validator(schema)
    except ImportError:
        return [
            Finding(
                verifier="osf",
                severity=ERROR,
                code="SV601",
                message=(
                    "jsonschema is required to validate OSF documents and is not installed. "
                    "Validation fails closed and does not fall back to a weaker field check."
                ),
                path=path,
                details={"schema_path": "<root>"},
            )
        ]
    findings: list[Finding] = []
    errors = sorted(validator.iter_errors(data), key=lambda err: list(err.path))
    for err in errors:
        loc = ".".join(str(part) for part in err.path) or "<root>"
        message = f"OSF schema error at {loc}: {err.message}"
        if loc.endswith("source_url") and isinstance(getattr(err, "instance", None), str):
            if err.instance.strip() == "":
                message += (
                    " Omit an optional URL property when it has no value; "
                    "an empty string is not a URI."
                )
        findings.append(
            Finding(
                verifier="osf",
                severity=ERROR,
                code="SV601",
                message=message,
                path=path,
                details={"schema_path": loc},
            )
        )
    return findings


def _pointer_token(token: str) -> str:
    return token.replace("~", "~0").replace("/", "~1")


def _pointer(base: str, token: str) -> str:
    return f"{base}/{_pointer_token(token)}"


def max_container_depth(text: str) -> int:
    """Maximum ``{`` / ``[`` nesting in JSON text, ignoring braces inside strings."""

    depth = 0
    maximum = 0
    in_string = False
    escaped = False
    for char in text:
        if in_string:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                in_string = False
            continue
        if char == '"':
            in_string = True
        elif char in "{[":
            depth += 1
            if depth > maximum:
                maximum = depth
        elif char in "}]" and depth:
            depth -= 1
    return maximum


def exceeds_depth(node: object, limit: int = OSF_MAX_DEPTH, depth: int = 1) -> bool:
    """Return whether ``node`` nests containers deeper than ``limit``.

    Scalars do not add a level. A document whose deepest ``{`` or ``[`` is at
    ``limit`` is accepted; the next container is not.
    """

    if isinstance(node, dict):
        if depth > limit:
            return True
        return any(exceeds_depth(value, limit, depth + 1) for value in node.values())
    if isinstance(node, list):
        if depth > limit:
            return True
        return any(exceeds_depth(item, limit, depth + 1) for item in node)
    return False


class OsfJsonError(ValueError):
    """OSF JSON that parses but is not accepted, with a stable diagnostic code."""

    def __init__(self, message: str, code: str = "SV601") -> None:
        super().__init__(message)
        self.code = code


def _no_duplicate_keys(pairs: list[tuple[str, object]]) -> dict:
    obj: dict = {}
    for key, value in pairs:
        if key in obj:
            raise OsfJsonError(f"Duplicate JSON object key {key!r}.")
        obj[key] = value
    return obj


def normalize_osf_text(text: str) -> str:
    """Drop one leading U+FEFF so a UTF-8 BOM does not fail JSON parsing."""

    if text.startswith("\ufeff"):
        return text[1:]
    return text


def loads_osf_json(text: str) -> object:
    """Parse OSF JSON, ignoring a BOM and rejecting duplicate object keys."""

    return json.loads(
        normalize_osf_text(text),
        parse_int=_bounded_json_int,
        object_pairs_hook=_no_duplicate_keys,
    )


def _bounded_json_int(text: str) -> int:
    digits = text[1:] if text.startswith("-") else text
    if len(digits) > 20:
        raise ValueError("integer exceeds the portable JSON range")
    return int(text)


def dimensions_from_study(data: object) -> dict[str, str]:
    """Copy declared evidence dimensions, leaving missing keys at ``not_checked``.

    These values are file claims. They are not the verifier's own dimensions.
    """

    dims = default_dimensions()
    if isinstance(data, dict) and isinstance(data.get("evidence"), dict):
        ev_dims = data["evidence"].get("dimensions")
        if isinstance(ev_dims, dict):
            for key in dims:
                value = ev_dims.get(key)
                if isinstance(value, str):
                    dims[key] = value
    return dims


def _collection_ids(data: dict, key: str) -> set[str]:
    items = data.get(key)
    found: set[str] = set()
    if not isinstance(items, list):
        return found
    for item in items:
        if isinstance(item, dict) and isinstance(item.get("id"), str):
            found.add(item["id"])
    return found


def _lint_references(data: dict, path: str) -> list[Finding]:
    """SV604 duplicate ids anywhere, then SV603 typed collection references.

    ``topic_id`` / ``topic_ids`` must name a ``topics`` id, ``passage_ids`` a
    ``passages`` id, and the other reference lists their own collections. A hit
    in a different collection is still SV603. The location is a JSON Pointer.
    """

    found: list[tuple[str, str]] = []

    def walk_ids(node: object, pointer: str) -> None:
        if isinstance(node, dict):
            ident = node.get("id")
            if isinstance(ident, str):
                found.append((ident, pointer or "/"))
            for key, value in node.items():
                walk_ids(value, _pointer(pointer, key))
        elif isinstance(node, list):
            for index, value in enumerate(node):
                walk_ids(value, f"{pointer}/{index}")

    walk_ids(data, "")
    findings: list[Finding] = []
    seen: dict[str, str] = {}
    for ident, loc in found:
        previous = seen.get(ident)
        if previous is not None:
            findings.append(
                Finding(
                    verifier="osf",
                    severity=ERROR,
                    code="SV604",
                    message=f"Duplicate OSF id {ident!r} at {loc} (first seen at {previous}).",
                    path=path,
                    details={"id": ident, "location": loc, "pointer": loc, "first": previous},
                )
            )
            continue
        seen[ident] = loc

    collections = {name: _collection_ids(data, name) for name in set(_REF_FIELDS.values())}

    def dangling(field: str, ident: str, pointer: str) -> None:
        collection = _REF_FIELDS[field]
        if ident in collections[collection]:
            return
        findings.append(
            Finding(
                verifier="osf",
                severity=ERROR,
                code="SV603",
                message=(
                    f"Dangling {field} {ident!r} at {pointer}; "
                    f"expected an id in the {collection} collection."
                ),
                path=path,
                details={
                    "id": ident,
                    "location": pointer,
                    "pointer": pointer,
                    "field": field,
                    "collection": collection,
                },
            )
        )

    def walk_refs(node: object, pointer: str) -> None:
        if isinstance(node, dict):
            for key, value in node.items():
                child = _pointer(pointer, key)
                if key in _REF_FIELDS:
                    if key == "topic_id" and isinstance(value, str):
                        dangling(key, value, child)
                    elif isinstance(value, list):
                        for index, item in enumerate(value):
                            if isinstance(item, str):
                                dangling(key, item, f"{child}/{index}")
                    else:
                        walk_refs(value, child)
                else:
                    walk_refs(value, child)
        elif isinstance(node, list):
            for index, value in enumerate(node):
                walk_refs(value, f"{pointer}/{index}")

    walk_refs(data, "")
    return findings


def _is_nonportable_integer_token(token: str) -> bool:
    """True when ``token`` is an integer with absolute value above 2^53-1.

    Decimal and exponent spellings count. ``32.0`` and ``1e-7`` do not.
    ``1e16``, ``1.0e16``, ``-1e16``, and ``10000000000000000`` do. This is an
    OSF portability rule. RFC 8785 still serializes ``1e16`` as digits.
    """

    try:
        value = Decimal(token)
    except InvalidOperation:
        return False
    if not value.is_finite():
        return False
    if value != value.to_integral_value():
        return False
    return abs(value) > _MAX_SAFE


def _pointer_escape(token: str) -> str:
    return token.replace("~", "~0").replace("/", "~1")


def nonportable_number_pointers(text: str) -> list[tuple[str, str]]:
    """Return ``(json pointer, token)`` for non-portable integer spellings in JSON text."""

    hits: list[tuple[str, str]] = []
    length = len(text)
    index = 0

    def skip() -> None:
        nonlocal index
        while index < length and text[index] in " \t\r\n":
            index += 1

    def read_string() -> str | None:
        nonlocal index
        if index >= length or text[index] != '"':
            return None
        index += 1
        chars: list[str] = []
        while index < length:
            char = text[index]
            if char == "\\":
                if index + 1 >= length:
                    return None
                escaped = text[index + 1]
                mapping = {'"': '"', "\\": "\\", "/": "/", "b": "\b", "f": "\f", "n": "\n", "r": "\r", "t": "\t"}
                if escaped in mapping:
                    chars.append(mapping[escaped])
                    index += 2
                    continue
                if escaped == "u" and index + 5 < length:
                    chars.append(chr(int(text[index + 2 : index + 6], 16)))
                    index += 6
                    continue
                return None
            if char == '"':
                index += 1
                return "".join(chars)
            chars.append(char)
            index += 1
        return None

    def parse(pointer: str) -> None:
        nonlocal index
        skip()
        if index >= length:
            return
        char = text[index]
        if char == '"':
            read_string()
            return
        if char == "{":
            parse_object(pointer)
            return
        if char == "[":
            parse_array(pointer)
            return
        if text.startswith("true", index) or text.startswith("null", index):
            index += 4
            return
        if text.startswith("false", index):
            index += 5
            return
        matched = _JSON_NUMBER.match(text, index)
        if matched is None:
            index = length
            return
        token = matched.group(0)
        index = matched.end()
        if _is_nonportable_integer_token(token):
            hits.append((pointer or "/", token))

    def parse_object(pointer: str) -> None:
        nonlocal index
        index += 1
        skip()
        if index < length and text[index] == "}":
            index += 1
            return
        while index < length:
            skip()
            key = read_string()
            if key is None:
                return
            skip()
            if index < length and text[index] == ":":
                index += 1
            parse(f"{pointer}/{_pointer_escape(key)}")
            skip()
            if index < length and text[index] == ",":
                index += 1
                continue
            if index < length and text[index] == "}":
                index += 1
            return

    def parse_array(pointer: str) -> None:
        nonlocal index
        index += 1
        skip()
        if index < length and text[index] == "]":
            index += 1
            return
        cursor = 0
        while index < length:
            parse(f"{pointer}/{cursor}")
            cursor += 1
            skip()
            if index < length and text[index] == ",":
                index += 1
                continue
            if index < length and text[index] == "]":
                index += 1
            return

    parse("")
    return hits


def _walk_nonportable(node: object, pointer: str = "") -> list[tuple[str, str]]:
    found: list[tuple[str, str]] = []

    def visit(item: object, loc: str) -> None:
        if isinstance(item, bool) or item is None:
            return
        if isinstance(item, int):
            if abs(item) > _MAX_SAFE_INTEGER:
                found.append((loc or "/", str(item)))
            return
        if isinstance(item, float):
            if math.isfinite(item) and item.is_integer() and abs(item) > _MAX_SAFE_INTEGER:
                found.append((loc or "/", format(item, ".0f")))
            return
        if isinstance(item, str):
            return
        if isinstance(item, list):
            for index, value in enumerate(item):
                visit(value, f"{loc}/{index}")
            return
        if isinstance(item, dict):
            for key, value in item.items():
                if isinstance(key, str):
                    visit(value, f"{loc}/{_pointer_escape(key)}")

    visit(node, pointer)
    return found


def _nfc_findings(data: object, path: str) -> list[Finding]:
    findings: list[Finding] = []

    def visit(item: object, pointer: str) -> None:
        if len(findings) >= 32:
            return
        if isinstance(item, str):
            if unicodedata.normalize("NFC", item) != item:
                findings.append(
                    Finding(
                        verifier="osf",
                        severity=WARNING,
                        code="SV607",
                        message=(
                            f"OSF string at {pointer or '/'} is not Unicode NFC. "
                            "Normalize combining marks before publishing."
                        ),
                        path=path,
                        details={"pointer": pointer or "/", "location": pointer or "/"},
                    )
                )
            return
        if isinstance(item, list):
            for index, value in enumerate(item):
                visit(value, f"{pointer}/{index}")
            return
        if isinstance(item, dict):
            for key, value in item.items():
                if isinstance(key, str):
                    if unicodedata.normalize("NFC", key) != key and len(findings) < 32:
                        child = f"{pointer}/{_pointer_escape(key)}"
                        findings.append(
                            Finding(
                                verifier="osf",
                                severity=WARNING,
                                code="SV607",
                                message=f"OSF object key at {child} is not Unicode NFC.",
                                path=path,
                                details={"pointer": child, "location": child},
                            )
                        )
                    visit(value, f"{pointer}/{_pointer_escape(key)}")

    visit(data, "")
    return findings


def describe_evidence(data: object, path: str = "<memory>") -> tuple[dict[str, str] | None, list[Finding]]:
    """Return attested dimensions, or SV601 when ``evidence`` is not an object.

    ``null``, a list, and a string are schema errors. A missing ``evidence``
    field is left to JSON Schema. File, CLI, and inline MCP validation all use
    this helper so a non-object cannot raise ``AttributeError``.
    """

    if not isinstance(data, dict) or "evidence" not in data:
        return None, []
    evidence = data.get("evidence")
    if isinstance(evidence, dict):
        dimensions = evidence.get("dimensions")
        if dimensions is None:
            return None, []
        if not isinstance(dimensions, dict):
            return None, [
                Finding(
                    verifier="osf",
                    severity=ERROR,
                    code="SV601",
                    message="OSF evidence.dimensions must be a JSON object.",
                    path=path,
                    details={"schema_path": "evidence.dimensions", "pointer": "/evidence/dimensions"},
                )
            ]
        return dimensions_from_study(data), []
    kind = "null" if evidence is None else type(evidence).__name__
    return None, [
        Finding(
            verifier="osf",
            severity=ERROR,
            code="SV601",
            message=f"OSF evidence must be a JSON object, not {kind}.",
            path=path,
            details={"schema_path": "evidence", "pointer": "/evidence"},
        )
    ]


def _sv605(path: str, message: str, *, pointer: str | None = None, token: str | None = None) -> Finding:
    details: dict[str, str] = {"reason": message}
    if pointer:
        details["pointer"] = pointer
        details["location"] = pointer
    if token:
        details["token"] = token
    return Finding(
        verifier="osf",
        severity=ERROR,
        code="SV605",
        message=message,
        path=path,
        details=details,
    )


def _portability_findings(data: object, path: str, text: str | None = None) -> list[Finding]:
    """OSF numeric portability plus RFC 8785 structural rejections.

    Integer-valued numbers outside ±(2^53-1) are SV605 even when RFC 8785
    would serialize them (the ``large-1e16`` vector). Lone surrogates and
    non-finite numbers stay SV605 through the JCS serializer.
    """

    spotted = nonportable_number_pointers(text) if text else []
    if not spotted:
        spotted = _walk_nonportable(data)
    findings = [
        _sv605(
            path,
            f"Non-portable JSON number {token} at {pointer} is an integer outside ±(2^53-1).",
            pointer=pointer,
            token=token,
        )
        for pointer, token in spotted[:32]
    ]
    findings.extend(_structural_portability(data, path))
    return findings


def _structural_portability(data: object, path: str) -> list[Finding]:
    """Lone surrogates and non-finite numbers, without a second JCS serialization."""

    found: list[Finding] = []

    def visit(item: object) -> None:
        if len(found) >= 8:
            return
        if isinstance(item, str):
            for char in item:
                code = ord(char)
                if 0xD800 <= code <= 0xDFFF:
                    found.append(_sv605(path, "Non-portable JSON value: lone UTF-16 surrogate is not portable JSON"))
                    return
            return
        if isinstance(item, float) and not isinstance(item, bool):
            if math.isnan(item) or math.isinf(item):
                found.append(_sv605(path, f"Non-portable JSON value: non-finite number {item!r}"))
            return
        if isinstance(item, list):
            for value in item:
                visit(value)
            return
        if isinstance(item, dict):
            for key, value in item.items():
                if isinstance(key, str):
                    visit(key)
                visit(value)

    visit(data)
    return found


def validate_osf_data(
    data: object,
    *,
    path: str = "<memory>",
    verify_hash: bool = False,
    source_text: str | None = None,
) -> list[Finding]:
    """Validate an OSF v1 study object against JSON Schema 2020-12 and optional content_hash."""
    findings: list[Finding] = []
    if not isinstance(data, dict):
        return [
            Finding(
                verifier="osf",
                severity=ERROR,
                code="SV601",
                message="OSF document root must be a JSON object.",
                path=path,
            )
        ]
    if exceeds_depth(data, OSF_MAX_DEPTH):
        return [
            Finding(
                verifier="osf",
                severity=ERROR,
                code="SV601",
                message=f"OSF document exceeds the nesting limit of {OSF_MAX_DEPTH}.",
                path=path,
            )
        ]
    try:
        encoded_size = len(json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
    except UnicodeEncodeError:
        encoded_size = 0
    if encoded_size > OSF_MAX_BYTES:
        return [
            Finding(
                verifier="osf",
                severity=ERROR,
                code="SV601",
                message=f"OSF document exceeds the {OSF_MAX_BYTES} byte limit.",
                path=path,
            )
        ]

    _attested, evidence_findings = describe_evidence(data, path)
    findings.extend(evidence_findings)
    schema_findings = _schema_findings(data, path)
    if any(item.details.get("pointer") == "/evidence" for item in evidence_findings):
        schema_findings = [
            item
            for item in schema_findings
            if not str(item.details.get("schema_path", "")).startswith("evidence")
        ]
    elif any(item.details.get("pointer") == "/evidence/dimensions" for item in evidence_findings):
        schema_findings = [
            item
            for item in schema_findings
            if not str(item.details.get("schema_path", "")).startswith("evidence.dimensions")
        ]
    findings.extend(schema_findings)
    portability = _portability_findings(data, path, source_text)
    findings.extend(portability)
    findings.extend(_nfc_findings(data, path))
    findings.extend(_lint_references(data, path))

    canonical_payload: str | None = None
    if not portability:
        try:
            canonical_payload = canonical_dumps(_hash_payload(data))
        except JcsError as exc:
            findings.append(
                Finding(
                    verifier="osf",
                    severity=ERROR,
                    code="SV605",
                    message=f"Non-portable JSON value: {exc}",
                    path=path,
                    details={"reason": str(exc)},
                )
            )
            portability = findings
    if verify_hash and isinstance(data.get("content_hash"), str) and canonical_payload is not None:
        try:
            expected = compute_content_hash(data, canonical=canonical_payload)
        except JcsError as exc:
            findings.append(
                Finding(
                    verifier="osf",
                    severity=ERROR,
                    code="SV605",
                    message=f"Non-portable JSON value: {exc}",
                    path=path,
                    details={"reason": str(exc)},
                )
            )
        else:
            actual = data["content_hash"]
            if actual != expected:
                legacy = compute_legacy_content_hash(data)
                if legacy is not None and actual == legacy:
                    findings.append(
                        Finding(
                            verifier="osf",
                            severity=WARNING,
                            code="SV606",
                            message=(
                                "OSF content_hash matches the legacy canonical JSON hash, not RFC 8785. "
                                f"Fix: {HASH_FIX} {path}"
                            ),
                            path=path,
                            details={"expected": expected, "actual": actual, "legacy": legacy},
                        )
                    )
                else:
                    findings.append(
                        Finding(
                            verifier="osf",
                            severity=ERROR,
                            code="SV602",
                            message=f"OSF content_hash mismatch: expected {expected}, found {actual}.",
                            path=path,
                            details={"expected": expected, "actual": actual},
                        )
                    )

    return findings


def _osf_read_error(path: Path, *, code: str, message: str) -> AuditReport:
    return AuditReport(
        files=[str(path)],
        findings=[
            Finding(
                verifier="osf",
                severity=ERROR,
                code=code,
                message=message,
                path=str(path),
            )
        ],
        dimensions=default_dimensions(),
    )


def _attested_dimensions(data: object) -> dict[str, str] | None:
    if not isinstance(data, dict) or not isinstance(data.get("evidence"), dict):
        return None
    claimed = data["evidence"].get("dimensions")
    if not isinstance(claimed, dict):
        return None
    return dimensions_from_study(data)


def read_osf_document(path: Path) -> tuple[object, str] | AuditReport:
    """Read one OSF file without writing it.

    A returned report is a read or parse failure. Callers that also need
    schema and semantic checks run ``validate_osf_data`` on the object.
    """

    try:
        text = normalize_osf_text(read_utf8_bounded(path, OSF_MAX_BYTES))
    except UnicodeError as exc:
        return _osf_read_error(path, code="SV605", message=f"Could not decode OSF JSON file {path}: {exc}")
    except ValueError as exc:
        return _osf_read_error(path, code="SV601", message=f"Could not parse OSF JSON file {path}: {exc}")
    except OSError as exc:
        return _osf_read_error(path, code="SV601", message=f"Could not parse OSF JSON file {path}: {exc}")
    if max_container_depth(text) > OSF_MAX_DEPTH:
        return _osf_read_error(
            path,
            code="SV605",
            message=f"OSF document exceeds the nesting limit of {OSF_MAX_DEPTH}.",
        )
    try:
        raw = loads_osf_json(text)
    except RecursionError as exc:
        return _osf_read_error(path, code="SV605", message=f"OSF JSON is too deep to validate: {exc}")
    except OsfJsonError as exc:
        return _osf_read_error(path, code=exc.code, message=exc.args[0])
    except json.JSONDecodeError as exc:
        return _osf_read_error(path, code="SV601", message=f"Could not parse OSF JSON file {path}: {exc}")
    except ValueError as exc:
        return _osf_read_error(path, code="SV605", message=f"Non-portable JSON value: {exc}")
    return raw, text


def validate_osf_file(path: Path, *, verify_hash: bool = False) -> AuditReport:
    """Read and validate an OSF v1 JSON file, returning an AuditReport.

    ``dimensions`` records only what this verifier checked. File-supplied
    ``evidence.dimensions`` are returned separately as ``attested_dimensions``.
    """
    loaded = read_osf_document(path)
    if isinstance(loaded, AuditReport):
        return loaded
    raw, text = loaded
    try:
        findings = validate_osf_data(raw, path=str(path), verify_hash=verify_hash, source_text=text)
    except RecursionError as exc:
        return _osf_read_error(path, code="SV605", message=f"OSF JSON is too deep to validate: {exc}")
    except ValueError as exc:
        return _osf_read_error(path, code="SV605", message=f"Non-portable JSON value: {exc}")
    return AuditReport(
        files=[str(path)],
        findings=findings,
        dimensions=default_dimensions(),
        attested_dimensions=_attested_dimensions(raw),
    )


def encode_osf_document(data: dict) -> bytes:
    """Serialize ``data`` to UTF-8, using compact JSON when pretty output is too big.

    The bytes are produced before any destination file is opened. A lone
    surrogate raises ``UnicodeEncodeError`` here, not while truncating the
    original. ``OsfJsonError`` means even the compact form exceeds
    ``OSF_MAX_BYTES``.
    """

    try:
        pretty = (json.dumps(data, indent=2, ensure_ascii=False) + "\n").encode("utf-8")
    except UnicodeEncodeError:
        raise
    if len(pretty) <= OSF_MAX_BYTES:
        return pretty
    compact = (json.dumps(data, separators=(",", ":"), ensure_ascii=False) + "\n").encode("utf-8")
    if len(compact) <= OSF_MAX_BYTES:
        return compact
    raise OsfJsonError(
        f"Rewritten OSF document would exceed the {OSF_MAX_BYTES} byte limit.",
        code="SV601",
    )


def atomic_replace(path: Path, payload: bytes) -> None:
    """Replace ``path`` with ``payload``, keeping its mode if the replace fails.

    The temporary file is a sibling, so ``os.replace`` stays on one filesystem.
    The original is not opened for writing. A failure deletes the temporary
    file and leaves the destination bytes and mode unchanged.
    """

    mode = path.stat().st_mode & 0o777
    directory = path.parent if path.parent != Path("") else Path(".")
    descriptor, name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=directory)
    destination = Path(name)
    pending: Path | None = destination
    try:
        os.fchmod(descriptor, mode)
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(destination, path)
        pending = None
    finally:
        if pending is not None:
            try:
                pending.unlink()
            except OSError:
                pass


def _blocking_findings(findings: list[Finding]) -> list[Finding]:
    """Structural errors that must not be rewritten over the original file.

    ``SV602`` and ``SV606`` describe the hash this command is about to replace.
    """

    return [
        finding
        for finding in findings
        if finding.severity == ERROR and finding.code not in {"SV602", "SV606"}
    ]


def hash_osf_file(path: Path, *, write: bool = False) -> tuple[str | None, AuditReport]:
    """Return the RFC 8785 digest, optionally storing it without a partial write.

    The digest covers the study with ``content_hash`` and ``evidence`` removed.
    Portability is checked on the whole document, including ``evidence``, and
    the encoded rewrite is validated before the destination is replaced.
    ``None`` means the file was not a document this command can hash. The
    original bytes are unchanged unless ``write`` is true and the rewrite
    validates.
    """

    loaded = read_osf_document(path)
    if isinstance(loaded, AuditReport):
        return None, loaded
    data, text = loaded
    if not isinstance(data, dict):
        return None, _osf_read_error(path, code="SV601", message="OSF document root must be a JSON object.")
    try:
        findings = validate_osf_data(data, path=str(path), verify_hash=False, source_text=text)
    except RecursionError as exc:
        return None, _osf_read_error(path, code="SV605", message=f"OSF JSON is too deep to validate: {exc}")
    except ValueError as exc:
        return None, _osf_read_error(path, code="SV605", message=f"Non-portable JSON value: {exc}")
    blocking = _blocking_findings(findings)
    if blocking:
        return None, AuditReport(
            files=[str(path)],
            findings=findings,
            dimensions=default_dimensions(),
            attested_dimensions=_attested_dimensions(data),
        )
    try:
        digest = compute_content_hash(data)
    except JcsError as exc:
        return None, _osf_read_error(path, code="SV605", message=f"SV605: {exc}")
    except UnicodeEncodeError as exc:
        return None, _osf_read_error(path, code="SV605", message=f"SV605: {exc}")
    updated = dict(data)
    updated["content_hash"] = digest
    try:
        payload = encode_osf_document(updated)
    except UnicodeEncodeError as exc:
        return None, _osf_read_error(path, code="SV605", message=f"SV605: {exc}")
    except OsfJsonError as exc:
        if write:
            return None, _osf_read_error(path, code=exc.code, message=str(exc))
        return digest, AuditReport(
            files=[str(path)],
            findings=findings,
            dimensions=default_dimensions(),
            attested_dimensions=_attested_dimensions(data),
        )
    try:
        rewritten_text = payload.decode("utf-8")
        rewritten = loads_osf_json(rewritten_text)
        confirmed = validate_osf_data(
            rewritten,
            path=str(path),
            verify_hash=True,
            source_text=rewritten_text,
        )
    except (RecursionError, ValueError, UnicodeError, json.JSONDecodeError) as exc:
        return None, _osf_read_error(path, code="SV605", message=f"Non-portable JSON value: {exc}")
    if _blocking_findings(confirmed) or any(
        finding.code == "SV602" and finding.severity == ERROR for finding in confirmed
    ):
        return None, AuditReport(
            files=[str(path)],
            findings=confirmed,
            dimensions=default_dimensions(),
            attested_dimensions=_attested_dimensions(data),
        )
    if write:
        try:
            atomic_replace(path, payload)
        except OSError as exc:
            return None, _osf_read_error(
                path,
                code="SV601",
                message=f"Could not write OSF JSON file {path}: {exc}",
            )
    return digest, AuditReport(
        files=[str(path)],
        findings=[finding for finding in confirmed if finding.severity != ERROR],
        dimensions=default_dimensions(),
        attested_dimensions=_attested_dimensions(data),
    )


_CHECK_GOODNESS = {"fail": 0, "not_checked": 1, "warn": 2, "pass": 3}
_SOURCE_GOODNESS = {"unavailable": 0, "not_checked": 1, "offline_snapshot": 2, "available": 3}


def attestation_is_stronger(dimension: str, attested: str, derived: str) -> bool:
    """True when the file claims a better result than the verifier derived."""

    scale = _SOURCE_GOODNESS if dimension == "source_availability" else _CHECK_GOODNESS
    return scale.get(attested, -1) > scale.get(derived, -1)


def _stamp_pointer(findings: list[Finding], pointer: str) -> list[Finding]:
    stamped: list[Finding] = []
    for finding in findings:
        details = dict(finding.details)
        details["pointer"] = pointer
        stamped.append(
            Finding(
                verifier=finding.verifier,
                severity=finding.severity,
                message=finding.message,
                path=finding.path,
                line=finding.line,
                column=finding.column,
                ref=finding.ref,
                url=finding.url,
                details=details,
                code=finding.code,
            )
        )
    return stamped


def verify_osf_data(
    data: object,
    *,
    path: str = "<memory>",
    offline: bool = False,
    lock: dict | None = None,
) -> AuditReport:
    """Derive verification dimensions for passages, Strong's steps, and rabbinic notes.

    ``osf validate`` checks the document shape. This checks the citations inside
    it and compares them with ``evidence.dimensions``. A file that attests a
    stronger result than the one derived here is ``SV608``.
    """

    from scripture_verify.audit import derive_dimensions
    from scripture_verify.scripture import find_scripture_refs, scripture_findings
    from scripture_verify.sefaria import SefariaClient, check_sefaria
    from scripture_verify.strongs import load_lexicon, structured_strongs_findings

    if not isinstance(data, dict):
        return AuditReport(
            files=[path],
            findings=[
                Finding(
                    verifier="osf",
                    severity=ERROR,
                    code="SV601",
                    message="OSF document root must be a JSON object.",
                    path=path,
                )
            ],
            dimensions=default_dimensions(),
        )
    findings: list[Finding] = []
    checked: dict[str, list[str]] = {key: [] for key in default_dimensions()}

    def remember(dimension: str, pointer: str) -> None:
        if pointer not in checked[dimension]:
            checked[dimension].append(pointer)

    passages = data.get("passages")
    checked_scripture = isinstance(passages, list) and bool(passages)
    if isinstance(passages, list):
        for index, passage in enumerate(passages):
            if not isinstance(passage, dict):
                continue
            reference = passage.get("reference")
            pointer = f"/passages/{index}/reference"
            remember("reference_exists", pointer)
            if not isinstance(reference, str) or not reference.strip():
                findings.append(
                    Finding(
                        verifier="scripture",
                        severity=ERROR,
                        code="SV101",
                        message="OSF passage reference is missing.",
                        path=path,
                        details={"pointer": pointer},
                    )
                )
                continue
            refs = find_scripture_refs(reference)
            parsed = scripture_findings(refs, path)
            if not parsed and not refs:
                parsed = [
                    Finding(
                        verifier="scripture",
                        severity=ERROR,
                        code="SV101",
                        message=f"Could not parse scripture reference {reference!r}.",
                        path=path,
                        ref=reference,
                    )
                ]
            findings.extend(_stamp_pointer(parsed, pointer))

    lexicon = load_lexicon()
    studies = data.get("word_studies")
    checked_strongs = False
    if isinstance(studies, list):
        for study_index, study in enumerate(studies):
            if not isinstance(study, dict) or not isinstance(study.get("steps"), list):
                continue
            for step_index, step in enumerate(study["steps"]):
                if not isinstance(step, dict) or not isinstance(step.get("strong"), str):
                    continue
                checked_strongs = True
                strong = step["strong"]
                gloss_value = step.get("gloss")
                gloss = gloss_value if isinstance(gloss_value, str) else ""
                pointer = f"/word_studies/{study_index}/steps/{step_index}/strong"
                remember("lexical_occurrence", pointer)
                findings.extend(
                    _stamp_pointer(structured_strongs_findings(strong, path, lexicon, gloss), pointer)
                )

    notes = data.get("rabbinic_notes")
    checked_sefaria = False
    client = None
    if isinstance(notes, list) and any(isinstance(item, dict) and isinstance(item.get("citation"), str) for item in notes):
        checked_sefaria = True
        client = SefariaClient(offline=offline, lock=lock)
    if client is not None and isinstance(notes, list):
        for index, note in enumerate(notes):
            if not isinstance(note, dict) or not isinstance(note.get("citation"), str):
                continue
            citation = note["citation"]
            pointer = f"/rabbinic_notes/{index}/citation"
            remember("reference_exists", pointer)
            remember("source_availability", pointer)
            parsed = check_sefaria(citation, path, client)
            if not parsed:
                parsed = [
                    Finding(
                        verifier="sefaria",
                        severity=ERROR,
                        code="SV401",
                        message=f"Could not parse rabbinic citation {citation!r}.",
                        path=path,
                        ref=citation,
                    )
                ]
            findings.extend(_stamp_pointer(parsed, pointer))

    dimensions = derive_dimensions(
        findings,
        scripture=checked_scripture or checked_sefaria,
        sefaria=checked_sefaria,
        strongs=checked_strongs,
        offline=offline,
        permissions=False,
    )
    attested, _evidence_findings = describe_evidence(data, path)
    if attested is not None:
        for key, claimed in attested.items():
            derived = dimensions.get(key, "not_checked")
            if not attestation_is_stronger(key, claimed, derived):
                continue
            findings.append(
                Finding(
                    verifier="osf",
                    severity=WARNING,
                    code="SV608",
                    message=(
                        f"OSF evidence.dimensions.{key} attests {claimed}, "
                        f"which is stronger than the derived result {derived}."
                    ),
                    path=path,
                    details={
                        "pointer": f"/evidence/dimensions/{key}",
                        "dimension": key,
                        "attested": claimed,
                        "derived": derived,
                    },
                )
            )
    return AuditReport(
        files=[path],
        findings=findings,
        dimensions=dimensions,
        observed_dimensions=dict(dimensions),
        effective_dimensions=dict(dimensions),
        attested_dimensions=attested,
        dimension_pointers=checked,
    )


def verify_osf_file(
    path: Path,
    *,
    offline: bool = False,
    lock: dict | None = None,
) -> AuditReport:
    """Read an OSF file, validate its structure, and derive verification dimensions.

    Schema, reference, duplicate-id, portability, and content-hash checks are
    the same ones ``osf validate --verify-hash`` reports. Citation checks are
    added after them and stay distinguishable by their ``SV1xx``–``SV5xx`` codes.
    """

    loaded = read_osf_document(path)
    if isinstance(loaded, AuditReport):
        return loaded
    data, text = loaded
    try:
        structural = validate_osf_data(data, path=str(path), verify_hash=True, source_text=text)
    except RecursionError as exc:
        return _osf_read_error(path, code="SV605", message=f"OSF JSON is too deep to validate: {exc}")
    except ValueError as exc:
        return _osf_read_error(path, code="SV605", message=f"Non-portable JSON value: {exc}")
    if not isinstance(data, dict):
        return AuditReport(
            files=[str(path)],
            findings=structural,
            dimensions=default_dimensions(),
        )
    report = verify_osf_data(data, path=str(path), offline=offline, lock=lock)
    report.findings = [*structural, *report.findings]
    return report


def conformance_record(path: Path, *, root: Path | None = None) -> dict:
    """Describe one OSF fixture for ``osf/v1/conformance/expected.json``.

    ``schema_valid`` is the JSON Schema result. ``semantic_errors`` are the
    error codes ``osf validate`` reports, including byte and depth limits.
    ``canonical_sha256`` is the RFC 8785 digest of the hash payload when the
    value can be serialized. It stays present for the ``large-1e16`` JCS
    vector's OSF twin even though OSF rejects that number.
    """

    base = root or path.parents[1]
    try:
        relative = path.resolve().relative_to(base.resolve()).as_posix()
    except ValueError:
        relative = path.name
    record: dict = {
        "path": relative,
        "schema_valid": False,
        "semantic_errors": [],
        "json_pointers": [],
        "canonical_sha256": None,
        "hash_status": "absent",
        "integrity_status": "fail",
        "outcome": "fail",
    }
    try:
        blob = path.read_bytes()
    except OSError as exc:
        record["semantic_errors"] = ["SV601"]
        record["integrity_status"] = "read"
        record["hash_status"] = "not-checked"
        record["outcome"] = "fail"
        return record
    oversized = len(blob) > OSF_MAX_BYTES
    if len(blob) > OSF_MAX_BYTES + 1_000_000:
        record["semantic_errors"] = ["SV601"]
        record["hash_status"] = "not-checked"
        record["integrity_status"] = "size"
        return record
    try:
        text = normalize_osf_text(blob.decode("utf-8"))
    except UnicodeError:
        record["semantic_errors"] = ["SV605"]
        record["hash_status"] = "nonportable"
        record["integrity_status"] = "encoding"
        return record
    try:
        data = loads_osf_json(text)
    except (json.JSONDecodeError, RecursionError, ValueError):
        record["semantic_errors"] = ["SV601"]
        record["hash_status"] = "not-checked"
        record["integrity_status"] = "parse"
        return record
    try:
        record["schema_valid"] = not list(osf_schema_validator(load_osf_schema()).iter_errors(data))
    except ImportError:
        record["schema_valid"] = False
    if isinstance(data, dict):
        try:
            canonical = canonical_dumps(_hash_payload(data))
        except JcsError:
            record["hash_status"] = "nonportable"
        else:
            digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
            record["canonical_sha256"] = digest
            actual = data.get("content_hash")
            if not isinstance(actual, str):
                record["hash_status"] = "absent"
            elif actual in {digest, "sha256:" + digest}:
                record["hash_status"] = "match"
            else:
                legacy = compute_legacy_content_hash(data)
                record["hash_status"] = "legacy" if legacy is not None and actual == legacy else "mismatch"
    report = validate_osf_file(path, verify_hash=True)
    errors: list[str] = []
    pointers: list[str] = []
    warnings: list[str] = []
    for finding in report.findings:
        pointer = finding.details.get("pointer") if isinstance(finding.details, dict) else None
        if isinstance(pointer, str) and pointer not in pointers and finding.severity in {ERROR, WARNING}:
            pointers.append(pointer)
        if finding.severity == ERROR and finding.code not in errors:
            errors.append(finding.code)
        elif finding.severity == WARNING and finding.code not in warnings:
            warnings.append(finding.code)
    record["semantic_errors"] = errors
    record["json_pointers"] = pointers
    if report.error_count:
        record["outcome"] = "fail"
    elif warnings:
        record["outcome"] = "warn"
    else:
        record["outcome"] = "pass"
    if record["outcome"] == "pass":
        record["integrity_status"] = "ok"
    elif oversized:
        record["integrity_status"] = "size"
    elif max_container_depth(text) > OSF_MAX_DEPTH:
        record["integrity_status"] = "depth"
    elif "SV605" in errors:
        record["integrity_status"] = "nonportable"
    elif "SV604" in errors:
        record["integrity_status"] = "duplicate"
    elif "SV603" in errors:
        record["integrity_status"] = "reference"
    elif record["hash_status"] == "legacy":
        record["integrity_status"] = "legacy-hash"
    elif record["hash_status"] == "mismatch" and "SV602" in errors:
        record["integrity_status"] = "hash-mismatch"
    elif not record["schema_valid"]:
        record["integrity_status"] = "schema"
    elif "SV607" in warnings:
        record["integrity_status"] = "nfc"
    elif record["outcome"] == "warn":
        record["integrity_status"] = "warn"
    else:
        record["integrity_status"] = "fail"
    return record
