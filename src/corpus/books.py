"""books.json: the books this checkout's owner holds, in print or as files.

A short list, kept beside manifest.json rather than in it: the manifest has
one entry per citation key and its readers treat every entry as a paper, and
most books worth listing are not cited works themselves but edited volumes
and bulletins whose chapters are.

    {
     "dinosauria-2004": {
      "title": "The Dinosauria, Second Edition",
      "editors": "Weishampel, D. B., Dodson, P., and Osmólska, H.",
      "year": 2004,
      "publisher": "University of California Press",
      "isbn": ["9780520242098"],
      "key": null,
      "contains": [{"key": "weishampel2004b", "pages": "517-606"}],
      "notes": "shelf 3"
     }
    }

Only `title` is required. `key` is the manifest key of the book when the
book is itself a cited work; `contains` lists the cited works printed in it.
`series` and `volume` hold a numbered series ("New Mexico Museum of Natural
History and Science Bulletin", "36"). ISBNs are stored as ISBN-13 digits.

`format` is "print" (the default, when absent) for a book on the shelf, or
"file" for a digital copy kept outside the archive (a whole volume, a book
scan), with `file` its path ("~/..." allowed). Every answer says which: "in
print" or "held as a file". A file is not a paper of the archive: a work in
it is still missing until its pages are extracted into pdfs/.

Two kinds of answer, kept apart everywhere they are shown:
- held(): the book is the work, or lists it in `contains`. A fact the owner
  recorded.
- possible(): the work's citation names the book (same ISBN, its title as
  the citation's booktitle, or its series and volume). A guess to check on
  the shelf, never reported as held: one series title covers many volumes.

Writes go through update(), which holds an flock on books.json.lock, reads
the file again under it and writes atomically, as corpus.manifest.update()
does for the manifest.
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Callable

from corpus.cite_match import norm
from corpus.config import BOOKS
from corpus.io import atomic_write_json, read_json
from corpus.manifest import locked

FIELDS = ("title", "authors", "editors", "year", "publisher", "series", "volume",
          "edition", "isbn", "key", "contains", "format", "file", "notes")
FORMATS = ("print", "file")


def is_file(book: dict) -> bool:
    return book.get("format") == "file"


def file_path(book: dict) -> Path | None:
    """The digital copy's path, "~" expanded; None for a print book."""
    return Path(book["file"]).expanduser() if book.get("file") else None


def load(path: Path = BOOKS) -> dict[str, dict]:
    """{book id: book}; {} when the file does not exist."""
    data = read_json(Path(path), {})
    if not isinstance(data, dict):
        raise SystemExit(f"{path}: expected a JSON object of books by id")
    return data


def update(mutate: Callable[[dict], object], path: Path = BOOKS) -> dict:
    """Apply `mutate(books)` to a fresh read under the lock, then write."""
    with locked(Path(path)):
        books = load(path)
        mutate(books)
        atomic_write_json(Path(path), books, indent=1, ensure_ascii=False)
        return books


# ---- ISBNs ------------------------------------------------------------------

def isbn13(raw: str) -> str:
    """The ISBN-13 digits of an ISBN-10 or ISBN-13, hyphens and spaces
    ignored; ValueError if it is neither or its check digit is wrong."""
    s = re.sub(r"[\s-]", "", str(raw)).upper()
    s = re.sub(r"^ISBN(?:-1[03])?:?", "", s)
    if re.fullmatch(r"\d{9}[\dX]", s):
        if sum((10 - i) * (10 if c == "X" else int(c)) for i, c in enumerate(s)) % 11:
            raise ValueError(f"ISBN-10 {raw!r}: wrong check digit")
        s = "978" + s[:9]
        return s + str((10 - sum((1, 3)[i % 2] * int(c) for i, c in enumerate(s)) % 10) % 10)
    if re.fullmatch(r"97[89]\d{10}", s):
        if sum((1, 3)[i % 2] * int(c) for i, c in enumerate(s)) % 10:
            raise ValueError(f"ISBN-13 {raw!r}: wrong check digit")
        return s
    raise ValueError(f"{raw!r} is not an ISBN-10 or ISBN-13")


_ISBN_IN_TEXT = re.compile(r"(?:97[89][\s-]?)?(?:\d[\s-]?){9}[\dXx]")


def isbns_in(text: str) -> set[str]:
    """Every valid ISBN printed in `text`, as ISBN-13."""
    found = set()
    for m in _ISBN_IN_TEXT.finditer(text or ""):
        try:
            found.add(isbn13(m.group(0)))
        except ValueError:
            pass
    return found


# ---- ids and display --------------------------------------------------------

def new_id(title: str, year, taken) -> str:
    """A short id from the title's first words and the year, unique in `taken`."""
    words = [w for w in re.findall(r"[a-z0-9]+", norm_words(title)) if w not in _STOP][:4]
    base = "-".join(words or ["book"]) + (f"-{year}" if year else "")
    out, n = base, 2
    while out in taken:
        out, n = f"{base}-{n}", n + 1
    return out


_STOP = {"the", "a", "an", "of", "and", "in", "on", "to", "for", "de", "la", "le", "der", "die", "das"}


def norm_words(s: str) -> str:
    from corpus.cite_match import deacc
    return deacc(s or "").lower()


def label(book: dict) -> str:
    """'Title (Series 36, 2006)' for a list line; a digital copy says so."""
    bits = []
    if book.get("series"):
        bits.append(" ".join(str(x) for x in (book["series"], book.get("volume")) if x))
    if book.get("year"):
        bits.append(str(book["year"]))
    return book.get("title", "?") + (f" ({', '.join(bits)})" if bits else "")


def where(book: dict) -> str:
    """'in print' or 'held as a file', for an answer about this book."""
    return "held as a file" if is_file(book) else "in print"


# ---- what a book holds ------------------------------------------------------

def held(books: dict, key: str) -> list[tuple[str, str]]:
    """[(book id, "is the book" | "contains, pp. X")] for a manifest key the
    owner recorded in a book."""
    out = []
    for bid, b in books.items():
        if b.get("key") == key:
            out.append((bid, "is the book"))
        for c in b.get("contains") or []:
            if c.get("key") == key:
                out.append((bid, "contains" + (f", pp. {c['pages']}" if c.get("pages") else "")))
    return out


def _clean_booktitle(s: str) -> str:
    """A citation's booktitle without its parenthetical editor note."""
    return re.sub(r"\s*\([^()]*\beds?\.?\)\s*$", "", s or "").strip()


def _same_title(a: str, b: str) -> bool:
    na, nb = norm(a), norm(b)
    if len(na) < 20 or len(nb) < 20:
        return na == nb and bool(na)
    return na == nb or na.startswith(nb) or nb.startswith(na)


def _volume_matches(book: dict, volume) -> bool:
    return bool(book.get("volume")) and norm(str(book["volume"])) == norm(str(volume or ""))


def possible(books: dict, key: str, entry: dict) -> list[tuple[str, str]]:
    """[(book id, why)] for books the manifest entry's citation names but
    the owner has not recorded it in. Never includes held() books."""
    cit = entry.get("citation") or {}
    already = {bid for bid, _ in held(books, key)}
    if not cit:
        # A stub not yet in the bib has no citation fields, only the citation
        # it was acquired for, as text: test that as a reference entry.
        recorded = ((entry.get("acquisition") or {}).get("acquired_for") or "").strip()
        return [(bid, why) for bid, why in for_reference(books, recorded) if bid not in already] if recorded else []
    out = []
    cit_isbns = isbns_in(str(cit.get("isbn") or ""))
    for bid, b in books.items():
        if bid in already:
            continue
        isbns = set(b.get("isbn") or [])
        if isbns & cit_isbns:
            out.append((bid, "same ISBN"))
        elif cit.get("booktitle") and _same_title(b.get("title", ""), _clean_booktitle(cit["booktitle"])):
            out.append((bid, "its title is the citation's book title"))
        elif (cit.get("entry_type") == "book" and cit.get("title")
              and _same_title(b.get("title", ""), cit["title"]) and not b.get("key")):
            out.append((bid, "same title"))
        elif b.get("series") and _same_title(b["series"], cit.get("journal") or cit.get("series") or "") \
                and _volume_matches(b, cit.get("volume")) and _years_agree(b.get("year"), [cit.get("year")]):
            out.append((bid, "same series and volume"))
    return out


def for_reference(books: dict, cite: str) -> list[tuple[str, str]]:
    """[(book id, why)] for books a reference-list entry names: an ISBN it
    prints, the book's title inside it, or its series with the volume."""
    out = []
    nc = norm(cite)
    printed_isbns = isbns_in(cite)
    for bid, b in books.items():
        if set(b.get("isbn") or []) & printed_isbns:
            out.append((bid, "ISBN printed in the entry"))
            continue
        nt = norm(b.get("title", ""))
        if len(nt) >= 20 and nt in nc:
            out.append((bid, "the book's title is in the entry"))
            continue
        if _series_volume_in(b, cite) and _years_agree(b.get("year"), re.findall(r"(?<!\d)(1[6-9]\d\d|20\d\d)(?!\d)", cite)):
            out.append((bid, "the book's series and volume are in the entry"))
    return out


def _years_agree(book_year, cited) -> bool:
    """A series restarts its volume numbers (American Journal of Science,
    series 3 and 4, both have a volume 29), so a series-and-volume match also
    needs the years to agree within one, when both are known."""
    years = [int(y) for y in cited if str(y or "").isdigit()]
    if not book_year or not years:
        return True
    return any(abs(int(book_year) - y) <= 1 for y in years)


def _series_volume_in(book: dict, cite: str) -> bool:
    """The book's series name in `cite`, followed within a few characters by
    its volume ("...Science Bulletin 36", "Bulletin, v. 36"). A volume number
    anywhere else in the entry does not count: pages and years are numbers too."""
    words = re.findall(r"[a-z0-9]+", norm_words(book.get("series") or ""))
    vol = str(book.get("volume") or "").strip()
    if len("".join(words)) < 10 or not vol:
        return False
    series = r"\W+".join(map(re.escape, words))
    pattern = rf"{series}\W{{0,3}}(?:(?:v|vol|no|nr|n|bd|t|tome|band|volume|number)\.?\W{{0,2}})?{re.escape(vol.lower())}(?![\d])"
    return re.search(pattern, norm_words(cite)) is not None


def shelf_note(books: dict, key: str, entry: dict) -> str:
    """'in print: Label' and/or 'possibly in print: Label' for a missing-list
    line, or "" when no book is concerned. A paper on this list has no PDF
    or markdown here; the note says the scan can be made from a book on the
    shelf, and for a possible one that the shelf needs checking first."""
    parts = []
    for ids, prefix in (([bid for bid, _ in held(books, key)], ""),
                        ([bid for bid, _ in possible(books, key, entry)], "possibly ")):
        for kind in ("in print", "held as a file"):
            these = [b for b in ids if where(books[b]) == kind]
            if these:
                parts.append(f"{prefix}{kind}: " + "; ".join(label(books[b]) for b in these))
    return " · ".join(parts)
