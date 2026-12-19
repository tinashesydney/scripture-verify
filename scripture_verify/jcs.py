"""RFC 8785 JSON Canonicalization Scheme (JCS), pure Python.

Numbers follow the ECMAScript ``Number`` serialization that RFC 8785 requires:
``32.0`` is ``32``, ``-0.0`` is ``0``, ``1e-7`` stays ``1e-7``, and ``1e16`` is
``10000000000000000``. Object keys sort by UTF-16 code units. Integers outside
``±(2^53-1)`` and lone surrogates are rejected instead of being silently
rewritten or crashing in the UTF-8 encoder.
"""

from __future__ import annotations

import math
import re

_MAX_SAFE_INTEGER = 2**53 - 1
_EXPONENT = re.compile(r"e([+-])(\d+)$")


class JcsError(ValueError):
    """A value cannot be serialized as portable RFC 8785 JSON."""


def _reject_surrogates(text: str) -> None:
    for char in text:
        if 0xD800 <= ord(char) <= 0xDFFF:
            raise JcsError("lone UTF-16 surrogate is not portable JSON")


def _es6_number(value: float) -> str:
    """Serialize a finite float the way ECMAScript ``JSON.stringify`` does."""

    if value == 0.0:
        return "0"
    text = str(value)
    if "n" in text or "N" in text:
        raise JcsError(f"non-finite number {value!r}")
    sign = ""
    if text[0] == "-":
        sign = "-"
        text = text[1:]
    exp_val = 0
    exp_str = ""
    marker = text.find("e")
    if marker == -1:
        marker = text.find("E")
    if marker > 0:
        matched = _EXPONENT.fullmatch(text[marker:].lower())
        if matched is None:
            raise JcsError(f"unreadable exponent in {value!r}")
        exp_sign, digits = matched.group(1), matched.group(2)
        exp_val = int(exp_sign + digits)
        exp_str = f"e{exp_sign}{int(digits)}"
        text = text[:marker]
    first = text
    last = ""
    dot = ""
    if "." in text:
        first, last = text.split(".", 1)
        dot = "."
    if last == "0":
        dot = ""
        last = ""
    if 0 < exp_val < 21:
        first = first + last
        remaining = exp_val - len(first)
        zeros = 0
        while remaining >= 0:
            remaining -= 1
            zeros += 1
        first += "0" * zeros
        last = ""
        dot = ""
        exp_str = ""
    elif -7 < exp_val < 0:
        last = first + last
        first = "0"
        dot = "."
        exp_str = ""
        cursor = exp_val
        while cursor < -1:
            cursor += 1
            last = "0" + last
    return sign + first + dot + last + exp_str


def _serialize_number(value: int | float) -> str:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise JcsError(f"not a JSON number: {value!r}")
    if isinstance(value, int):
        if abs(value) > _MAX_SAFE_INTEGER:
            raise JcsError(
                f"integer {value} is outside the portable range ±(2^53-1)"
            )
        return str(value)
    if math.isnan(value) or math.isinf(value):
        raise JcsError(f"non-finite number {value!r}")
    return _es6_number(float(value))


_STRING_ESCAPES = {
    '"': '\\"',
    "\\": "\\\\",
    "\b": "\\b",
    "\f": "\\f",
    "\n": "\\n",
    "\r": "\\r",
    "\t": "\\t",
}


def _serialize_string(value: str) -> str:
    """Escape one JSON string.

    Clean strings are wrapped in one slice. Characters that need escaping are
    copied in runs so a long study is not appended one code point at a time.
    The escapes match the previous per-character serializer, including
    lowercase ``\\u00xx`` for the remaining C0 controls.
    """

    pieces: list[str] = ['"']
    start = 0
    length = len(value)
    for index, char in enumerate(value):
        code = ord(char)
        if 0xD800 <= code <= 0xDFFF:
            raise JcsError("lone UTF-16 surrogate is not portable JSON")
        escaped = _STRING_ESCAPES.get(char)
        if escaped is None and code >= 0x20:
            continue
        if index > start:
            pieces.append(value[start:index])
        pieces.append(escaped if escaped is not None else f"\\u{code:04x}")
        start = index + 1
    if start < length:
        pieces.append(value[start:])
    elif start == 0 and length:
        return '"' + value + '"'
    pieces.append('"')
    return "".join(pieces)


def _sort_key(key: str) -> bytes:
    _reject_surrogates(key)
    return key.encode("utf-16-be")


def canonical_dumps(value: object) -> str:
    """Return the RFC 8785 canonical JSON form of ``value``."""

    seen: set[int] = set()

    def dump(item: object) -> str:
        if item is None:
            return "null"
        if item is True:
            return "true"
        if item is False:
            return "false"
        if isinstance(item, str):
            return _serialize_string(item)
        if isinstance(item, (int, float)) and not isinstance(item, bool):
            return _serialize_number(item)
        if isinstance(item, list):
            marker = id(item)
            if marker in seen:
                raise JcsError("circular JSON array")
            seen.add(marker)
            try:
                return "[" + ",".join(dump(entry) for entry in item) + "]"
            finally:
                seen.discard(marker)
        if isinstance(item, dict):
            marker = id(item)
            if marker in seen:
                raise JcsError("circular JSON object")
            seen.add(marker)
            try:
                pairs: list[tuple[str, object]] = []
                for key, entry in item.items():
                    if not isinstance(key, str):
                        raise JcsError(f"JSON object key is not a string: {key!r}")
                    pairs.append((key, entry))
                pairs.sort(key=lambda pair: _sort_key(pair[0]))
                body = ",".join(
                    _serialize_string(key) + ":" + dump(entry) for key, entry in pairs
                )
                return "{" + body + "}"
            finally:
                seen.discard(marker)
        raise JcsError(f"value of type {type(item).__name__} is not portable JSON")

    return dump(value)


def jcs_self_check() -> None:
    """Raise ``JcsError`` when the serializer drifts from the RFC 8785 edge cases."""

    expected = {
        "float-32": ({"n": 32.0}, '{"n":32}'),
        "neg-zero": ({"n": -0.0}, '{"n":0}'),
        "tiny": ({"n": 1e-7}, '{"n":1e-7}'),
        "large": ({"n": 1e16}, '{"n":10000000000000000}'),
        "numeric-keys": ({"2": 1, "10": 2}, '{"10":2,"2":1}'),
        # U+10900 encodes as the UTF-16 surrogate pair D802 DD00, which sorts
        # before the BMP character U+FB33. Code-point order is the reverse.
        "utf16-bmp-astral": (
            {"\ufb33": 1, "\U00010900": 2},
            '{"\U00010900":2,"\ufb33":1}',
        ),
    }
    for name, (payload, canonical) in expected.items():
        actual = canonical_dumps(payload)
        if actual != canonical:
            raise JcsError(f"{name}: expected {canonical}, got {actual}")
    try:
        canonical_dumps({"n": _MAX_SAFE_INTEGER + 1})
    except JcsError:
        pass
    else:
        raise JcsError("oversized integer was accepted")
    try:
        canonical_dumps({"s": "\ud800"})
    except JcsError:
        pass
    else:
        raise JcsError("lone surrogate was accepted")
