"""Checking that a quotation is verbatim in a paper, and on which PDF page.

A quote and the paper are folded the same way before comparing, so that
conversion defects and markup do not fail a quotation that is really there:

- page markers and other HTML comments are removed, and HTML tags, but only
  real tags (a known element name): "<191.9 Ma ... >" is text, and a looser
  pattern would delete everything between the two signs;
- Markdown link targets, brackets, emphasis marks, backslashes, heading marks
  and table pipes are removed;
- Unicode compatibility form, accents removed, case folded, and the Latin
  letters that have no decomposition spelt out (ı i, æ ae, œ oe, ø o, ł l,
  ß ss, đ ð d, þ th, ħ h, ŋ n), as the data repository folds them: a
  quotation of "vertebræ" as "vertebrae" is the same text;
- quotation marks, apostrophes, hyphens and dashes removed (a hyphen at a
  line end may or may not be real, so none of them count), the modifier
  letters a text layer gives for a typeset apostrophe or prime (ʼ ˈ ʹ ʺ ...)
  among them, and every tilde-like sign (∼ ˜ ⁓ 〜) read as "~";
- white space removed.

fold() keeps, for every character of the folded text, the offset of the
character it came from, so a match can be placed on a page and its
surroundings read back from the file.

find_with_gaps() is the looser search `corpus quote check` falls back on:
the quote's words in order in one passage, with a few of the paper's words
left out between two of them (an inline citation, a figure or reference
number), and the words left out reported.
"""
from __future__ import annotations

import bisect
import hashlib
import re
import unicodedata
from pathlib import Path

from corpus.config import MD_DIR, SUPP_MD_DIR
from corpus.md import LINK_TAIL
from corpus.pages import MARKER

TAG_NAMES = ("a|abbr|b|blockquote|br|caption|center|code|col|colgroup|dd|del|div|dl|dt|em|font|"
             "h[1-6]|hr|i|img|ins|li|mark|math|ol|p|pre|s|small|span|strong|sub|sup|table|tbody|"
             "td|tfoot|th|thead|tr|u|ul")
REMOVED = re.compile(
    r"<!--.*?-->"                                              # comments, page markers included
    rf"|</?(?:{TAG_NAMES})(?:\s[^<>\n]*)?/?>"                  # real HTML tags
    r"|" + LINK_TAIL.pattern,                                  # the "](target)" of a link
    re.S | re.I)
DROPPED = set("[]*_`\\#|"
              "'\"‘’‚‛“”„‟«»‹›′″"
              "-‐‑‒–—―−­")
# Apostrophes, primes and double primes as a text layer extracts them, as
# spacing modifier letters (Aguerd-n ˈTazoult); and the signs printed for
# "approximately" (post ∼92 Ma). Not in folded_hash's folding (current=False).
MODIFIER_QUOTES = set("ʹʺʻʼʽʾʿˈˊˋˮ")
TILDES = set("∼˜⁓〜")


# A quote split by a page break: each piece at least MIN_SPLIT folded
# characters, with at most PAGE_FURNITURE between (a running head and page
# number, or a figure that vision OCR described in words at the top of the page).
MIN_SPLIT, PAGE_FURNITURE = 12, 2500
# One side of a split may be as short as SHORT_SPLIT ("... a thin coal (Hunt," /
# "1984).") when the other side is at least LONG_SPLIT.
SHORT_SPLIT, LONG_SPLIT = 4, 40
# Letters that NFKD leaves whole, spelt as the data repository's foldLetters
# spells them (after case folding, so the capitals come here as small letters).
LETTERS = {"ı": "i", "æ": "ae", "œ": "oe", "ø": "o", "ł": "l", "ß": "ss", "đ": "d", "ð": "d",
           "þ": "th", "ħ": "h", "ŋ": "n"}
# find_with_gaps: at most GAP_WORDS of the paper's words between two quoted
# words, and at least MIN_GAP_QUOTE words in the quote.
GAP_WORDS, MIN_GAP_QUOTE = 14, 4
FOOTNOTES = 1200           # folded characters of footnotes allowed between the first piece and the page break
# A quote that stops on one of these has stopped before its sentence did.
UNFINISHED = {"the", "a", "an", "of", "and", "or", "to", "in", "on", "at", "with", "by", "for", "from", "that",
              "which", "all", "its", "their", "is", "are", "was", "were", "as", "into", "between", "than"}


def fold(text: str, current: bool = True) -> tuple[str, list[int]]:
    """The folded text, and for each of its characters the offset in `text`
    of the character it came from. current=False folds as stored
    extractions were hashed (see folded_hash): the LETTERS left whole and
    the "^" of Pandoc superscripts ("^[18]^") kept."""
    out: list[str] = []
    index: list[int] = []
    at = 0
    spans = [(m.start(), m.end()) for m in REMOVED.finditer(text)]
    spans.append((len(text), len(text)))
    for start, end in spans:
        for i in range(at, start):
            ch = text[i]
            if ch.isspace() or ch in DROPPED or (current and (ch == "^" or ch in MODIFIER_QUOTES)):
                continue
            if current and ch in TILDES:
                ch = "~"
            if ch.isascii():
                out.append(ch.lower())
                index.append(i)
                continue
            for part in unicodedata.normalize("NFKD", ch):
                if unicodedata.combining(part) or part.isspace() or part in DROPPED:
                    continue
                for low in part.casefold():
                    for letter in (LETTERS.get(low, low) if current else low):
                        out.append(letter)
                        index.append(i)
        at = max(at, end)
    return "".join(out), index


def folded(text: str) -> str:
    return fold(text)[0]


def folded_hash(text: str) -> str:
    """SHA-256 of the folded text: unchanged by a repair that touches only
    markup, dashes, spacing or accents. Stored extractions compare it, so it
    keeps the folding they were made with (fold(current=False)): folding
    more letters or marks must not make every paper that prints an æ, or a
    reference number as ^[18]^, look changed."""
    return hashlib.sha256(fold(text, current=False)[0].encode("utf-8")).hexdigest()


class Part:
    """One file of a paper, folded once, for any number of quote lookups."""

    def __init__(self, label: str, path: Path, text: str | None = None):
        self.label = label
        self.path = Path(path)
        self.text = self.path.read_text(encoding="utf-8", errors="replace") if text is None else text
        self.folded, self.index = fold(self.text)
        self._marker_at = [m.start() for m in MARKER.finditer(self.text)]
        self._marker_page = [int(m.group(1)) for m in MARKER.finditer(self.text)]

    def _has_words(self, start: int, end: int) -> bool:
        """Whether text[start:end] holds a word other than a footnote mark."""
        return bool(re.search(r"\w", folded(re.sub(r"<sup>.*?</sup>", "", self.text[start:end]))))

    def page_at(self, offset: int) -> int | None:
        """The PDF page whose marker precedes `offset`; None without markers."""
        i = bisect.bisect_right(self._marker_at, offset) - 1
        return self._marker_page[i] if i >= 0 else None

    def find(self, quote: str) -> tuple[int, int] | None:
        """(start, end) offsets in the file of the quote's first occurrence.

        A sentence that runs over a page break has the page's running head
        and number in the middle of it; such a quote is found when it starts
        before a page marker and goes on within PAGE_FURNITURE folded
        characters after it."""
        needle = folded(quote)
        if not needle:
            return None
        at = self.folded.find(needle)
        if at >= 0:
            return self.index[at], self.index[at + len(needle) - 1] + 1
        for marker in self._marker_at:
            m = bisect.bisect_left(self.index, marker)
            # The first piece ends at the page's foot, or FOOTNOTES before it
            # when footnotes are printed under the broken sentence.
            window_at = max(0, m - len(needle) - FOOTNOTES)
            window = self.folded[window_at:m]
            for k in range(min(len(window), len(needle) - SHORT_SPLIT), SHORT_SPLIT - 1, -1):
                if min(k, len(needle) - k) < MIN_SPLIT and max(k, len(needle) - k) < LONG_SPLIT:
                    continue
                head = window.rfind(needle[:k])
                if head < 0:
                    continue
                gap = len(window) - head - k
                if gap and (k < MIN_SPLIT or len(needle) - k < MIN_SPLIT):
                    continue                 # a short piece is accepted only right at the break
                rest = self.folded.find(needle[k:], m, m + len(needle) - k + PAGE_FURNITURE)
                if rest < 0:
                    continue
                # The first piece must end its line and the second begin one:
                # words between either and the break on the same line are words
                # the quote left out, and the quote is not verbatim. Whole lines
                # between (footnotes, the other column's reference entries,
                # which marker lists without a blank line) are passed over.
                head_end, tail_at = self.index[window_at + head + k - 1] + 1, self.index[rest]
                line_end = self.text.find("\n", head_end)
                line_end = len(self.text) if line_end < 0 else line_end
                line_start = self.text.rfind("\n", 0, tail_at) + 1
                if self._has_words(head_end, min(line_end, marker)) or self._has_words(max(line_start, marker), tail_at):
                    continue
                return self.index[window_at + head], self.index[rest + len(needle) - k - 1] + 1
        return None

    def count(self, quote: str) -> int:
        needle = folded(quote)
        return (self.folded.count(needle) or int(self.find(quote) is not None)) if needle else 0

    def paragraphs(self) -> list[tuple[int, int]]:
        """(start, end) of each block of text between blank lines."""
        return [(m.start(), m.start() + len(m.group(0).rstrip()))
                for m in re.finditer(r"[^\n](?:[^\n]|\n(?!\s*\n))*", self.text)
                if not MARKER.fullmatch(m.group(0).strip()) and m.group(0).strip() != "---"]


def whole_item(text: str, span: tuple[int, int]) -> bool:
    """Whether the span is a whole list item or a whole table cell: a label,
    not a sentence ("- DM107:DM109, fill #CCFFCC: Kirtland Taxon A", a chart
    block of a converted sheet, was flagged for ending on "A")."""
    line_at = text.rfind("\n", 0, span[0]) + 1
    line_end = text.find("\n", span[1])
    line = text[line_at:line_end if line_end >= 0 else len(text)]
    before, after = text[line_at:span[0]], text[span[1]:line_at + len(line)]
    edge = " \t*_`"
    if line.lstrip().startswith("|"):
        return not before.rsplit("|", 1)[-1].strip(edge) and not after.split("|", 1)[0].strip(edge)
    return bool(re.match(r"\s*(?:[-*•]|\d{1,3}[.)])\s", line)) and not after.strip(edge) \
        and not re.sub(r"^\s*(?:[-*•]|\d{1,3}[.)])\s+", "", before).strip(edge)


def ends_mid_sentence(part: Part, span: tuple[int, int]) -> bool:
    """Whether a matched quote stops before its sentence does: it does not
    end in closing punctuation, and the text that follows it in the same
    paragraph and table cell goes on in lower case (or with a comma); or it
    ends on a comma, an opening bracket, or inside brackets it opened
    ("... a thin coal (Hunt,"), whatever follows."""
    matched = part.text[span[0]:span[1]].rstrip(" \t\n*_`\"'’”»|")
    last = matched.rstrip(")]")
    if not last or last[-1] in ".!?:;…":
        return False
    if matched.endswith((",", "(", "[")) or matched.rfind("(") > matched.rfind(")"):
        return True
    if whole_item(part.text, span):
        return False
    words = re.findall(r"[A-Za-z]+", matched[-20:])
    if words and words[-1].lower() in UNFINISHED and matched[-1].isalpha():
        return True
    after = REMOVED.sub("", part.text[span[1]:span[1] + 400])
    gap = re.match(r"[\s*_`\\]*", after).group(0)
    rest = after[len(gap):]
    if "\n\n" in gap or not rest or rest[0] == "|":
        return False
    return rest[0] == "," or rest[0].islower()


def paper_paths(key: str) -> list[tuple[str, Path]]:
    """The markdown files that make up a paper, labelled.

    A translated paper is [("translation", K.md), ("original", K.original.md)];
    any other is [("text", K.md)]. A supplement is addressed as
    {parent}-{name} and lives in markdown/supplementary/.
    """
    main = MD_DIR / f"{key}.md"
    if main.is_file():
        original = MD_DIR / f"{key}.original.md"
        if original.is_file():
            return [("translation", main), ("original", original)]
        return [("text", main)]
    supplement = SUPP_MD_DIR / f"{key}.md"
    if supplement.is_file():
        return [("supplement", supplement)]
    return []


def paper_parts(key: str) -> list[Part]:
    return [Part(label, path) for label, path in paper_paths(key)]


def check(parts: list[Part], quote: str) -> dict:
    """Whether the quote is verbatim (after folding) in any part, and where.

    When a translated paper holds the quote in both halves, the original wins.
    """
    for part in sorted(parts, key=lambda p: p.label != "original"):
        span = part.find(quote)
        if span:
            last = part.page_at(span[1] - 1)
            out = {"found": True, "in": part.label, "page": part.page_at(span[0]),
                   "occurrences": part.count(quote), "span": span}
            if last != out["page"]:
                out["to_page"] = last
            if ends_mid_sentence(part, span):
                out["ends_mid_sentence"] = True
            return out
    cells = table_cells(parts, quote)
    if cells:
        return cells
    return {"found": False, "in": None, "page": None, "occurrences": 0, "span": None}


def table_cells(parts: list[Part], quote: str) -> dict | None:
    """A quote given as cells joined by " | " (a reader copying one column
    down a table, or a row without some of its cells): found when every
    cell is verbatim, in order, within one page of one part. The result says
    so ("cells"), since the quote as a whole is not one run of the text."""
    cells = [c.strip() for c in quote.split("|") if len(folded(c)) >= 3]
    if len(cells) < 2 or "|" not in quote:
        return None
    for part in sorted(parts, key=lambda p: p.label != "original"):
        first = part.find(cells[0])
        if not first:
            continue
        page, at, last = part.page_at(first[0]), bisect.bisect_left(part.index, first[1] - 1), first
        for cell in cells[1:]:
            needle = folded(cell)
            hit = part.folded.find(needle, at)
            if hit < 0:
                break
            last = (part.index[hit], part.index[hit + len(needle) - 1] + 1)
            if part.page_at(last[0]) != page:
                break
            at = hit + len(needle)
        else:
            return {"found": True, "in": part.label, "page": page, "occurrences": 1,
                    "span": (first[0], last[1]), "cells": len(cells)}
    return None


# A word: a run of word characters, except that Chinese and Japanese, set
# without spaces, count each character as a word of its own.
CJK = "\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff"
WORD = re.compile(rf"[{CJK}]|(?:(?![{CJK}])\w)+")


def words(text: str) -> list[tuple[str, int, int]]:
    """The words of `text` outside markup (as fold() removes it), each
    folded, with its (start, end) offsets in `text`."""
    out: list[tuple[str, int, int]] = []
    at = 0
    for start, end in [(m.start(), m.end()) for m in REMOVED.finditer(text)] + [(len(text), len(text))]:
        for m in WORD.finditer(text, at, start):
            word = folded(m.group(0))
            if word:
                out.append((word, m.start(), m.end()))
        at = max(at, end)
    return out


# A paragraph a sentence can be interrupted by: a figure or table and its
# caption, a footnote, a running head or page number (few words).
INTERRUPTION = re.compile(r"(\[(FIGURE|MAP|TABLE|PLATE|IMAGE)|!\[|\||<table|<sup>|\*\)|\d+[.)]?\s"
                          r"|(\\?\*|[†‡§¶‖])+\s"
                          r"|[*_]{0,2}(Fig|FIG|Figure|FIGURE|Text-fig|Table|TABLE|Plate|PLATE)\b)")
FEW_WORDS = 15


def _layout(part: Part) -> None:
    """Words, paragraph of each word, and paragraph offsets, kept on the part."""
    if getattr(part, "_words", None) is not None:
        return
    part._words = words(part.text)
    part._para_breaks = [m.start() for m in re.finditer(r"\n[ \t]*\n", part.text)]
    part._para = [bisect.bisect_left(part._para_breaks, s) for _, s, _ in part._words]
    part._first = {}
    for i, p in enumerate(part._para):
        part._first.setdefault(p, i)


def _interruption(text: str) -> bool:
    return bool(INTERRUPTION.match(text)) or len(WORD.findall(text)) < FEW_WORDS


def _continuations(part: Part, at: int) -> list[tuple[int, int, dict]]:
    """Where a sentence ending its paragraph at word `at` may go on: the
    first words of later paragraphs past a page break or past figures,
    tables, captions and footnotes, up to the first paragraph of prose.
    Each with the words left out at the end of `at`'s paragraph and what
    lies between."""
    tokens, para = part._words, part._para
    end = at + 1
    while end < len(tokens) and para[end] == para[at]:
        end += 1
    tail = end - at - 1
    if tail > GAP_WORDS:
        return []
    breaks, limit = part._para_breaks, tokens[at][2] + FOOTNOTES + PAGE_FURNITURE
    out, passed, page_break = [], [], False
    for i in range(para[at] + 1, len(breaks) + 1):
        if breaks[i - 1] > limit:
            break
        text = part.text[breaks[i - 1]:breaks[i] if i < len(breaks) else len(part.text)].strip()
        if not text or text == "---":
            continue
        if MARKER.fullmatch(text):
            page_break = True
            continue
        if i not in part._first:
            continue
        if page_break or passed:
            out.append((part._first[i], tail, {"page_break": page_break, "passed_over": list(passed)}))
        if not _interruption(text):
            break
        passed.append(text[:60] + ("…" if len(text) > 60 else ""))
    return out


def find_with_gaps(parts: list[Part], quote: str) -> dict | None:
    """The quote's words, in order, in one paragraph of one part, with at
    most GAP_WORDS of the paper's words between two of them; punctuation and
    markup ignored. For a quote that left out an inline citation, a figure
    reference or a reference number without marking it. The words left out
    are reported ("skipped": what the paper has there, and after which
    quoted word), so that a reader can judge whether leaving them out
    changes the sense; "skipped" is empty when only punctuation differs.

    The match may go on once from the end of a paragraph to the start of a
    later one, over a page break or over figures, tables, captions and
    footnotes set in the middle of the sentence, but not over a paragraph of
    prose (`_continuations`). What it passed over is reported ("across"),
    not counted; words left out at the end of the one paragraph or the
    start of the other are, against the same GAP_WORDS. Within a part the
    match leaving out the fewest words wins; parts are tried in the order
    of check()."""
    wanted = [w for w, _, _ in words(quote)]
    if len(wanted) < MIN_GAP_QUOTE:
        return None
    for part in sorted(parts, key=lambda p: p.label != "original"):
        _layout(part)
        tokens, para = part._words, part._para

        def match(k: int, at: int, across: dict | None, left_out: int):
            """(words left out, path, crossing) for wanted[k:], after token `at`."""
            if k == len(wanted):
                return left_out, [], across
            for j in range(at + 1, min(len(tokens), at + 2 + GAP_WORDS)):
                if para[j] != para[at]:
                    break
                if tokens[j][0] == wanted[k]:
                    rest = match(k + 1, j, across, left_out + j - at - 1)
                    return None if rest is None else (rest[0], [j] + rest[1], rest[2])
            if across is not None:
                return None
            best = None
            for first, tail, what in _continuations(part, at):
                for j in range(first, min(len(tokens), first + 1 + GAP_WORDS - tail)):
                    if para[j] != para[first]:
                        break
                    if tokens[j][0] == wanted[k]:
                        crossing = {"after": part.text[tokens[at][1]:tokens[at][2]], **what}
                        rest = match(k + 1, j, crossing, left_out + tail + j - first)
                        if rest and (best is None or rest[0] < best[0]):
                            best = (rest[0], [j] + rest[1], rest[2])
                        break
            return best

        best = None                          # (words left out, path, crossing): the fewest wins
        for first, (word, _, _) in enumerate(tokens):
            if word != wanted[0]:
                continue
            found = match(1, first, None, 0)
            if found and (best is None or found[0] < best[0]):
                best = (found[0], [first] + found[1], found[2])
                if not found[0]:
                    break
        if best is None:
            continue
        _, path, crossing = best
        span = (tokens[path[0]][1], tokens[path[-1]][2])
        skipped = []
        for a, b in zip(path, path[1:]):
            if para[a] == para[b]:
                pieces = [part.text[tokens[a][2]:tokens[b][1]].strip()] if b > a + 1 else []
            else:                            # the two paragraphs' own words only
                breaks = part._para_breaks
                para_end = breaks[para[a]] if para[a] < len(breaks) else len(part.text)
                para_start = breaks[para[b] - 1] if para[b] else 0
                pieces = ([part.text[tokens[a][2]:para_end].strip()] if para[a + 1] == para[a] else []) + \
                         ([part.text[para_start:tokens[b][1]].strip()] if b > part._first[para[b]] else [])
            if pieces:
                skipped.append({"after": part.text[tokens[a][1]:tokens[a][2]], "words": " … ".join(pieces)})
        page, last = part.page_at(span[0]), part.page_at(span[1] - 1)
        out = {"found": False, "found_with_gaps": True, "in": part.label, "page": page,
               "occurrences": 1, "span": span, "skipped": skipped}
        if crossing:
            out["across"] = crossing
        if last != page:
            out["to_page"] = last
        return out
    return None


def context(part: Part, span: tuple[int, int], around: int = 1) -> dict:
    """The paragraph(s) a match lies in, with `around` paragraphs each side."""
    paragraphs = part.paragraphs()
    hit = [i for i, (a, b) in enumerate(paragraphs) if a < span[1] and b > span[0]]
    if not hit:
        return {"before": [], "paragraph": part.text[span[0]:span[1]], "after": []}
    first, last = hit[0], hit[-1]
    cut = lambda rows: [part.text[a:b] for a, b in rows]                     # noqa: E731
    return {"before": cut(paragraphs[max(0, first - around):first]),
            "paragraph": "\n\n".join(cut(paragraphs[first:last + 1])),
            "after": cut(paragraphs[last + 1:last + 1 + around])}
