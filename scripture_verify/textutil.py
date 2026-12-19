"""Small text helpers shared by the verifiers."""

from __future__ import annotations

import re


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
