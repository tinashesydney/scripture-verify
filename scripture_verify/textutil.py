"""Small text helpers shared by the verifiers."""

from __future__ import annotations

import re
import sys


def mask_unsearchable(text: str) -> str:
    """Blank fenced and inline code so sample citations inside it are ignored.

    Newlines are preserved, so indexes and line numbers still match ``text``.
    """

    chars = list(text)

    def blank(start: int, end: int) -> None:
        for index in range(start, end):
            if chars[index] != "\n":
                chars[index] = " "

    for match in re.finditer(r"```.*?```", text, flags=re.DOTALL):
        blank(match.start(), match.end())
    for match in re.finditer(r"`[^`\n]+`", text):
        blank(match.start(), match.end())
    return "".join(chars)


def line_number(text: str, index: int) -> int:
    return text.count("\n", 0, index) + 1


def column_number(text: str, index: int) -> int:
    """1-based column of ``index``, counting Unicode code points on that line."""

    line_start = text.rfind("\n", 0, index) + 1
    return index - line_start + 1


def configure_utf8_stdio() -> None:
    """Make stdout and stderr UTF-8 so JSON survives PYTHONIOENCODING=cp1252."""

    for name in ("stdout", "stderr"):
        stream = getattr(sys, name)
        encoding = getattr(stream, "encoding", None)
        if isinstance(encoding, str) and encoding.lower().replace("-", "") in {"utf8", "utf8sig"}:
            continue
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is None:
            continue
        try:
            reconfigure(encoding="utf-8")
        except (OSError, ValueError, AttributeError, TypeError):
            continue


def write_stdout(text: str) -> None:
    """Write ``text`` as UTF-8, even when the text stream was opened as cp1252."""

    stream = sys.stdout
    try:
        stream.write(text)
        stream.flush()
    except UnicodeEncodeError:
        buffer = getattr(stream, "buffer", None)
        data = text.encode("utf-8")
        if buffer is not None:
            buffer.write(data)
            buffer.flush()
            return
        stream.write(data.decode("ascii", "backslashreplace"))
        stream.flush()
