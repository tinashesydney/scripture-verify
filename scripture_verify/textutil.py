"""Small text helpers shared by the verifiers."""

from __future__ import annotations

import bisect
import re
import sys
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path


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


@dataclass(frozen=True)
class PreparedText:
    """One manuscript, its code-masked copy, and a newline index.

    Masking preserves newlines and length, so indexes into ``masked`` still
    address ``text``. Line and column lookups use the newline index instead of
    scanning the manuscript again for every citation.
    """

    text: str
    masked: str
    newlines: tuple[int, ...]

    def line_number(self, index: int) -> int:
        return bisect.bisect_left(self.newlines, index) + 1

    def column_number(self, index: int) -> int:
        """1-based column of ``index``, counting Unicode code points on that line."""

        line = self.line_number(index)
        line_start = 0 if line == 1 else self.newlines[line - 2] + 1
        return index - line_start + 1

    def line_column(self, index: int) -> tuple[int, int]:
        return self.line_number(index), self.column_number(index)


@lru_cache(maxsize=4)
def prepare_text(text: str) -> PreparedText:
    """Return the masked document and newline index for ``text``.

    The last few manuscripts stay cached so quotation, rabbinic, and lexical
    passes over the same file reuse one mask and one newline index.
    """

    newlines = tuple(index for index, char in enumerate(text) if char == "\n")
    return PreparedText(text=text, masked=mask_unsearchable(text), newlines=newlines)


def line_number(text: str, index: int) -> int:
    return prepare_text(text).line_number(index)


def column_number(text: str, index: int) -> int:
    """1-based column of ``index``, counting Unicode code points on that line."""

    return prepare_text(text).column_number(index)


def read_utf8_bounded(path: Path, limit: int) -> str:
    """Read UTF-8 text, refusing a file larger than ``limit`` bytes.

    The read asks for ``limit + 1`` bytes so a file that grows past the budget
    between a size check and the read is still rejected.
    """

    with path.open("rb") as handle:
        blob = handle.read(limit + 1)
    if len(blob) > limit:
        raise ValueError(f"{path} exceeds the {limit} byte limit.")
    return blob.decode("utf-8")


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
