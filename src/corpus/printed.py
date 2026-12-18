"""The page number a paper prints on a PDF page.

A quote's page is a PDF page (the page markers count the file's pages); a
citation needs the printed one. Nothing records the difference, so it is
read from the pages: the first and last lines of each page's text (the PDF
text layer, else the converted markdown) are searched for a number standing
alone at a line's start or end ("372 SULLIVAN AND LUCAS", "STRATIGRAPHY 25",
"Q26 Geologic Assessment ..."), and the difference from the PDF page that
most pages agree on is the paper's offset.

printed_page() says how it knows: the number is printed on the page itself,
or the page prints none (a chapter opening, a plate) and its neighbours do.
A page whose own numbers fit no run nearby is not counted from its
neighbours: it gets no answer and its numbers as "candidates".
"""
from __future__ import annotations

import re
from collections import Counter
from functools import lru_cache

from corpus.config import PDF_DIR
from corpus.pages import MARKER, segments
from corpus.quotes import paper_paths

NUMBER = re.compile(r"^(?P<a>[A-Z]{0,2}-?\d{1,4})\b(?![.,:]\d)|\b(?P<b>[A-Z]{0,2}-?\d{1,4})$")
EDGE = 3                                     # lines looked at, at the head and at the foot


def split(label: str) -> tuple[str, int]:
    m = re.fullmatch(r"([A-Z]{0,2}-?)(\d+)", label)
    return m.group(1), int(m.group(2))


@lru_cache(maxsize=64)
def edge_lines(key: str) -> dict[int, list[str]]:
    """{PDF page: its first and last lines}, from the text layer where it has text."""
    out: dict[int, list[str]] = {}
    pdf = PDF_DIR / f"{key}.pdf"
    if pdf.is_file():
        import pypdfium2 as pdfium
        doc = pdfium.PdfDocument(str(pdf))
        for n in range(len(doc)):
            lines = [line.strip() for line in doc[n].get_textpage().get_text_bounded().replace("\r", "").splitlines() if line.strip()]
            if lines:
                out[n + 1] = lines[:EDGE] + lines[-EDGE:]
        doc.close()
    paths = paper_paths(key)
    if paths:                                # pages with no text layer: what the conversion kept
        text = paths[-1][1].read_text(encoding="utf-8", errors="replace")
        for opener, body in segments(text):
            m = MARKER.match(opener) if opener else None
            if m and int(m.group(1)) not in out:
                lines = [re.sub(r"[*_#`]|<[^>]+>", "", line).strip() for line in body.splitlines() if line.strip()]
                if lines:
                    out[int(m.group(1))] = lines[:EDGE] + lines[-EDGE:]
    return out


def numbers_on(lines: list[str]) -> list[str]:
    found = []
    for line in lines:
        m = NUMBER.search(line)
        if m and len(line) <= 120:
            found.append(m.group("a") or m.group("b"))
    return found


@lru_cache(maxsize=64)
def offsets(key: str) -> dict[int, tuple[str, int]]:
    """{PDF page: (prefix, printed - PDF page)} for each page that prints the
    number most pages around it agree on. A paper can have several runs
    (roman front matter aside, a volume's articles): the offset is settled
    per page from the pages within 12 of it."""
    pages = edge_lines(key)
    seen = {p: {(split(n)[0], split(n)[1] - p) for n in numbers_on(lines)} for p, lines in pages.items()}
    out, support = {}, {}
    for p in pages:
        near = Counter(o for q in range(p - 12, p + 13) for o in seen.get(q, ()))
        # Of the numbers on this page, the one most pages nearby agree with,
        # and at least three: a misread number ("04" for 94) agrees with a
        # few stray numbers elsewhere by chance. Not simply the commonest
        # offset nearby: an excerpt of two page runs has two, and the pages
        # of the shorter run print theirs as plainly as the longer's.
        own = sorted(((near[o], o) for o in seen[p]), reverse=True)
        if own and own[0][0] >= 3 and (len(own) == 1 or own[0][0] > own[1][0]):
            out[p], support[p] = own[0][1], own[0][0]
    # Printed numbers rise with the PDF page. Two close pages whose numbers
    # do not (footnote markers "3 U.S. Geological Survey", "4 1611-C ..." on
    # an article's unnumbered first page, PDF 6, against "2 Utah Geological
    # Survey" on PDF 7) cannot both be right: the one fewer pages agree with
    # goes, or both when as many agree with each.
    while True:
        known = sorted(out)
        clash = next(((p, q) for p, q in zip(known, known[1:])
                      if q - p <= 3 and out[p][0] == out[q][0] and p + out[p][1] >= q + out[q][1]), None)
        if clash is None:
            return out
        p, q = clash
        for page in ([p] if support[p] < support[q] else [q] if support[q] < support[p] else [p, q]):
            del out[page]


def printed_page(key: str, page: int) -> dict:
    """{"printed": "373" or None, "how", "lines"} for one PDF page."""
    known = offsets(key)
    lines = edge_lines(key).get(page, [])
    if page in known:
        prefix, offset = known[page]
        return {"printed": f"{prefix}{page + offset}", "how": "printed on the page", "lines": lines}
    own = numbers_on(lines)
    edges = edge_lines(key)
    around = sorted((abs(q - page), q) for q in known if abs(q - page) <= 3)
    agree = {known[q] for _, q in around}
    sides = {q < page for _, q in around}
    # A count from one side only is not safe where this page, or one nearby,
    # prints a number outside the run: an excerpt of two page runs, an insert.
    unsettled = own or [q for q in range(page - 3, page + 4) if q not in known and numbers_on(edges.get(q, []))]
    if len(agree) == 1 and page + next(iter(agree))[1] >= 1 and (len(sides) == 2 or not unsettled):
        prefix, offset = next(iter(agree))
        near = ", ".join(f"{prefix}{q + offset} on PDF p. {q}" for _, q in sorted(around, key=lambda r: r[1])[:4])
        which = "the pages on both sides" if len(sides) == 2 else "the pages before it only" if sides == {True} \
            else "the pages after it only"
        also = f"; its own edges show {', '.join(own)}, which is not that number" if own else ""
        return {"printed": f"{prefix}{page + offset}", "how": f"not printed on this page; counted from {which} ({near}){also}",
                "lines": lines}
    if own:
        return {"printed": None, "how": "the numbers at this page's edges (" + ", ".join(own) + ") fit no run of "
                "neighbouring pages; look at the page", "candidates": own, "lines": lines}
    return {"printed": None, "how": "no page number found on this page or its neighbours", "lines": lines}
