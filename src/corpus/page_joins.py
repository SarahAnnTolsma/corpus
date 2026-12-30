"""Vision conversions that skipped the top of a page.

A vision read of a page that prints the end of one text above the title of
another can start at the title. zan2005a p. 10 lost its Chinese half so
(comparison, conclusion, acknowledgments): the read began at the title of the
English summary. A scan has no text layer to compare with, and the page still
looks whole. What shows it is the join: the page before stops in the middle of
a sentence, and this one opens with a heading and a new sentence.

The join nominates a page; the page image decides. Where the PDF has a text
layer the top of the page is looked up in it first, and a page whose words are
all there is not reported.
"""
from __future__ import annotations

import collections
import re
from pathlib import Path

CJK = re.compile("[぀-ヿ一-鿿가-힯]")
MARK = re.compile(r"<!-- page (\d+) -->")
# Blocks that are not running prose: figures, tables, headings, quotations,
# lists, captions and footnotes. A page may end on one while its text goes on.
NOT_PROSE = re.compile(
    r"^(\[FIGURE|\||</?t|#|>|!\[|- |\* |\d+[.)] |\$|\\\*|\[\^|<sup>|[¹²³⁴⁵⁶⁷⁸⁹*†‡]\s*\w|"
    r"[*_]*(fig|table|plate|text-fig|abb|taf|tab|lám|lam|cuadro|quadro|图|圖|表|図|рис|табл))", re.I)
# Headings that open a page inside a sentence without anything being lost.
APART = re.compile(r"(table|plate|tafel|tabelle|taf|tab|fig|figure|legend|explanation|lámina|cuadro|quadro|tabla|"
                   r"таблица|табл|рис|vol|图|圖|表|図|continued)\b|[图圖表図]", re.I)
MIN_PROSE = 150                              # characters: a shorter last paragraph may be a label or an address
TOP_WORDS = 60                               # words of the text layer's page top that are looked up
FOUND = 0.60                                 # share of them in the markdown that clears the page


def pages_of(text: str) -> dict[int, str]:
    """Each PDF page's text. A two-page spread has its marker twice, once for
    each book page (galton1998a): both halves belong to the page."""
    parts = MARK.split(text)
    out: dict[int, str] = {}
    for number, body in zip(map(int, parts[1::2]), parts[2::2]):
        out[number] = f"{out[number]}\n\n{body}" if number in out else body
    return out


def blocks(body: str) -> list[str]:
    found = (b.strip() for b in re.split(r"\n\s*\n", body))
    return [b for b in found if b and not re.fullmatch(r"[-*_\s]+", b)]


def plain(text: str) -> str:
    return re.sub(r"<[^>]+>", "", text)


def stops_midway(body: str) -> str | None:
    """The page's last prose paragraph when it ends inside a sentence."""
    prose = next((b for b in reversed(blocks(body)) if not NOT_PROSE.match(b)), None)
    if prose is None or len(prose) < MIN_PROSE:
        return None
    last = re.sub(r"[*_\s]+$", "", plain(prose))[-1:]
    return prose if last.islower() or last == "," or CJK.match(last) else None


def opening_heading(body: str) -> str | None:
    first = next(iter(blocks(body)), "")
    line = first.splitlines()[0] if first else ""
    return line if re.match(r"#{1,4}\s+\S", line) else None


def letters(heading: str) -> str:
    return re.sub(r"[\W\d_]+", "", heading).lower()


def begins_a_sentence(body: str) -> bool:
    """Whether the first prose under the page's headings starts afresh. When
    it carries on in lower case the heading was the running head."""
    for block in blocks(body):
        if block.startswith("#"):
            block = "\n".join(block.splitlines()[1:])
        start = re.sub(r"^[*_\s\"“‘'(\[]+", "", plain(block))
        if re.search(r"[^\W\d_]", start):
            return not start[:1].islower()
    return False


def candidates(text: str) -> list[int]:
    """Pages that open with a heading while the page before stops mid-sentence."""
    pages = pages_of(text)
    seen = collections.Counter(letters(opening_heading(body) or "") for body in pages.values())
    out = []
    for number, body in sorted(pages.items()):
        heading = opening_heading(body)
        if heading is None or number - 1 not in pages:
            continue
        name = letters(heading)
        if len(name) < 4 and not CJK.search(heading) or seen[name] > 1:
            continue                         # a page number, or a running head that comes back
        if APART.match(heading.lstrip("#*_ ")) or not begins_a_sentence(body):
            continue
        if stops_midway(pages[number - 1]):
            out.append(number)
    return out


def words(text: str) -> list[str]:
    return re.findall(r"[^\W\d_]{4,}", re.sub(r"-\s*\r?\n\s*", "", text).lower())


def in_layer(layer: str, text: str, number: int) -> bool | None:
    """Whether the top of the page, as the PDF's text layer has it, is in the
    markdown of that page or its neighbours; None when the layer has no text
    to go by. The first words are passed over: they are the running head."""
    top = words(layer)
    if len(top) < 2 * TOP_WORDS:
        return None
    top = top[8:8 + TOP_WORDS]
    pages = pages_of(text)
    held = set(words(" ".join(pages.get(n, "") for n in (number - 1, number, number + 1))))
    return sum(w in held for w in top) / len(top) >= FOUND


def skipped_tops(text: str, pdf: Path | None) -> list[int]:
    """The candidates, less those the PDF's text layer clears."""
    found = candidates(text)
    if not found or pdf is None or not pdf.is_file():
        return found
    import pypdfium2 as pdfium

    document = pdfium.PdfDocument(pdf)
    try:
        return [n for n in found if n > len(document)
                or not in_layer(document[n - 1].get_textpage().get_text_bounded(), text, n)]
    finally:
        document.close()
