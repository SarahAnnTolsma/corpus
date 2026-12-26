"""The unreadable character, U+FFFD (�), in converted markdown.

A PDF's text layer gives it for a glyph the font does not name, and a converter
passes it on. The page still shows the glyph: an asterisk that marks an
autapomorphy, a degree sign, an accent, a "ft" ligature. One in a diagnosis
matters as much as a page of them, so it is counted, never rated by share.

In the target of a link, or in an e-mail address, it is an optional line break
and stands for nothing.
"""
from __future__ import annotations

import re

from corpus.pages import MARKER

CHAR = "\ufffd"
RUN = re.compile(CHAR + "+")
# a link's target, a bare web address, an e-mail address
ADDRESS = re.compile(r"\]\((?:mailto:|https?:|www\.)[^)\s]*\)?|https?://[^\s)\]]*|[^\s\[\](]*@[^\s\[\]()]*")


def in_text(text: str) -> list[re.Match]:
    """The runs of the character outside addresses, in order."""
    if CHAR not in text:
        return []
    spans = [m.span() for m in ADDRESS.finditer(text) if CHAR in m[0]]
    return [m for m in RUN.finditer(text) if not any(a <= m.start() < b for a, b in spans)]


def clean_addresses(text: str) -> tuple[str, int]:
    """The text without the character in addresses, and how many went."""
    out = ADDRESS.sub(lambda m: m[0].replace(CHAR, ""), text)
    return out, len(text) - len(out)


def page_at(text: str, pos: int) -> int | None:
    """The PDF page a position is filed under, or None before the first marker."""
    page = None
    for m in MARKER.finditer(text):
        if m.start() > pos:
            break
        page = int(m[1])
    return page


def around(text: str, start: int, end: int, reach: int = 25) -> str:
    """One line of context for a report."""
    return " ".join(text[max(0, start - reach):end + reach].split())
