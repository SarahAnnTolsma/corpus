"""Text the PDF prints that is nowhere in our conversion of the page.

Marker can leave out the paragraph that starts a page below a figure, a
caption, or a table it took for a picture; a vision read of a page can start
below its first paragraphs. The page still looks whole. Where the PDF has a
text layer the gap can be found with no model: walk the layer's words, and
list each long stretch whose five-word sequences are in neither this page of
the markdown nor the pages beside it.

In 300 marker papers this found something real in 8 (body text in 2, captions
in 4, tables in 2), and 372 of 395 paragraphs deleted on purpose. A finding is
a question: figure lettering, hidden text under a photograph and a layer with
broken letters look the same. Look at the page. The first and last page of a
paper can also hold another article, cut out on purpose (`edge`).
"""
from __future__ import annotations

import collections
import html
import re
import unicodedata
from dataclasses import dataclass
from pathlib import Path

NGRAM = 5                                    # words in a row that count as found
BRIDGE = 6                                   # found words inside a gap that do not end it
MIN_WORDS = 25                               # a shorter gap is figure lettering more often than text
MIN_CJK = 40                                 # the same for Chinese, Japanese and Korean, in characters
WINDOW = 15                                  # letters in a row, for text that differs only in its spaces

_CJK = "\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af"
_TOKEN = re.compile(rf"[{_CJK}]|[^\W\d_{_CJK}]+")
_IS_CJK = re.compile(f"[{_CJK}]")
_MARK = re.compile(r"<!-- page (\d+) -->")
_COMMON = set("""the of and in to a is that for with as on by from are was were at this which be or an it these have
has not de la el los las en del que y un una por con se der die und des den von im mit ist das le les et du dans par
sur est une o os da do em no na и в на с по из для что как не к от""".split())
_BOILERPLATE = re.compile(
    r"bioone|tandfonline|open access|creative commons|licen[cs]e|copyright|private study|downloaded|"
    r"all rights reserved|please scroll|jstor|wiley|accepted for publication|terms and conditions|published by|"
    r"supplemental data for this|email alert|royal ?society ?publishing|personal use|reprints|permission|issn|"
    r"manuscripts submitted|guide for authors|world wide web site")
_CAPTION = re.compile(r"\b(fig|figs|figure|figures|figura|figuras|table|tables|tabla|plate|abb|taf|рис|табл)\b")


@dataclass
class Gap:
    page: int
    words: int                               # characters, in Chinese, Japanese and Korean
    kind: str                                # "text", "caption", "labels" or "boilerplate"
    text: str                                # how it begins, letters only
    edge: bool = False                       # on the first or last page, where a neighbouring article can stand


def _pages(markdown: str) -> dict[int, str]:
    """Each PDF page's markdown; both halves of a page that has its marker twice."""
    parts, out = _MARK.split(markdown), {}
    for number, body in zip(map(int, parts[1::2]), parts[2::2]):
        out[number] = f"{out[number]}\n\n{body}" if number in out else body
    return out


def tokens(text: str) -> list[str]:
    """Words without accents, digits or punctuation; each CJK character alone."""
    folded = unicodedata.normalize("NFKD", text)
    folded = "".join(c for c in folded if not unicodedata.combining(c))
    return _TOKEN.findall(unicodedata.normalize("NFKC", folded).lower())


def _layer(text: str) -> str:
    """The PDF's text with words cut at a line end joined."""
    return re.sub(r"[\u00ad\x02¬-]\s*\r?\n\s*", "", text).replace("\x02", "")


def _printed(markdown: str) -> str:
    """Markdown without links' targets, tags and emphasis. A tag starts with a
    letter: "<190 Ma ... >20" is text."""
    out = re.sub(r"\]\([^()\s]*(?:\([^()]*\)[^()\s]*)*\)", "] ", markdown)
    out = re.sub(r"<br\s*/?>", " ", out)
    out = re.sub(r"<!--.*?-->|</?[a-zA-Z][a-zA-Z0-9]*(?:\s[^<>]*)?/?>", "", out)
    return re.sub(r"[*\\]", "", html.unescape(out))


def _grams(words: list[str]) -> set[tuple[str, ...]]:
    return {tuple(words[i:i + NGRAM]) for i in range(len(words) - NGRAM + 1)}


def _gaps(words: list[str], held: set, repeated: set) -> list[tuple[int, int]]:
    found = [False] * len(words)
    for i in range(len(words) - NGRAM + 1):
        gram = tuple(words[i:i + NGRAM])
        if gram in held or gram in repeated:
            found[i:i + NGRAM] = [True] * NGRAM
    out, i = [], 0
    while i < len(words):
        if found[i]:
            i += 1
            continue
        end, j, bridge = i, i, 0
        while j < len(words) and bridge <= BRIDGE:
            bridge = bridge + 1 if found[j] else 0
            if not found[j]:
                end = j
            j += 1
        if sum(found[i:end + 1]) <= 0.3 * (end + 1 - i):
            out.append((i, end + 1))
        i = end + 1
    return out


def _only_spaced_otherwise(words: list[str], letters: str) -> bool:
    """Whether the letters are there with the spaces in other places: glued
    words, or words a displaced accent cut in two."""
    run = "".join(words)
    windows = [run[i:i + WINDOW] for i in range(0, max(1, len(run) - WINDOW + 1), 5)]
    return sum(w in letters for w in windows) >= 0.4 * len(windows)


def _kind(words: list[str], of: int) -> str | None:
    """What a gap holds; None when it is too short to report."""
    cjk = sum(bool(_IS_CJK.match(w)) for w in words)
    if cjk > 0.6 * len(words):
        return "text" if len(words) >= MIN_CJK else None
    if len(words) < MIN_WORDS:
        return None
    text = " ".join(words)
    if _BOILERPLATE.search(text):
        return "boilerplate"
    n = len(words)
    if (sum(w in _COMMON for w in words) < 0.2 * n or sum(len(w) >= 4 for w in words) < 0.35 * n
            or sum(len(w) == 1 for w in words) >= 0.2 * n):
        return "labels"
    return "caption" if _CAPTION.search(" ".join(words[:12])) else "text"


def gaps(layers: list[str], markdown: str) -> list[Gap]:
    """The gaps, page by page, given each PDF page's text and the markdown.
    Text found on a page further off was moved, not lost, and is left out."""
    pages = {n: tokens(_printed(body)) for n, body in _pages(markdown).items()}
    if not pages:
        return []
    held = {n: _grams(words) for n, words in pages.items()}
    anywhere = set().union(*held.values())
    printed = [tokens(_layer(text)) for text in layers]
    counts = collections.Counter(g for words in printed for g in _grams(words))
    often = max(3, len(layers) * 0.25)       # a running head or a download stamp
    repeated = {g for g, n in counts.items() if n >= often}
    out = []
    for number, words in enumerate(printed, start=1):
        near = [n for n in (number - 1, number, number + 1) if n in pages]
        beside = set().union(*(held[n] for n in near)) if near else set()
        letters = None
        for a, b in _gaps(words, beside, repeated):
            run = words[a:b]
            kind = _kind(run, len(words))
            if kind is None:
                continue
            grams = _grams(run)
            if grams and sum(g in anywhere for g in grams) >= 0.6 * len(grams):
                continue
            if letters is None:
                letters = "".join(w for n in near for w in pages[n])
            if _only_spaced_otherwise(run, letters):
                continue
            cjk = bool(_IS_CJK.match(run[0]))
            out.append(Gap(number, len(run), kind, ("" if cjk else " ").join(run[:40]),
                           number in (1, len(layers))))
    return out


def in_paper(pdf: Path, markdown: str) -> list[Gap]:
    import pypdfium2 as pdfium

    document = pdfium.PdfDocument(pdf)
    try:
        return gaps([document[i].get_textpage().get_text_bounded() for i in range(len(document))], markdown)
    finally:
        document.close()
