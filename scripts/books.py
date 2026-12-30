#!/usr/bin/env python3
# corpus-command: books | books held in print or as files: add, link papers, find a paper in one
"""
The books this checkout's owner holds (books.json, beside the manifest; see
corpus.books): on the shelf (`--format print`, the default) or as a digital
copy kept outside the archive (`--format file --file PATH`).

    corpus books add --title "The Dinosauria" --edition 2 --year 2004 \\
        --editors "Weishampel, D. B., Dodson, P., and Osmólska, H." --isbn 0520242092
    corpus books add --title "Palaeontographica 55" --year 1908 --series Palaeontographica \\
        --volume 55 --format file --file "~/Books/Palaeontographica 55 (1908).pdf"
    corpus books link dinosauria-2004 weishampel2004b --pages 517-606
    corpus books unlink dinosauria-2004 weishampel2004b
    corpus books edit dinosauria-2004 --notes "shelf 3"
    corpus books remove dinosauria-2004
    corpus books list [--json]
    corpus books find "Dinosauria"            # title, id, ISBN or key
    corpus books find --key weishampel2004b   # is this paper in a book I hold?
    corpus books find --reference "ENTRY"     # a reference-list entry as printed
    corpus books suggest [--book ID]          # manifest keys a book may hold, to link

`find --key` and `find --reference` give two kinds of answer. "held": the
book is the work, or the work was linked to it. "possible": the work's
citation names the book (same ISBN, its title as the citation's book title,
or its series and volume), so check the book, then `link` it. `suggest`
lists the possible keys for every book. Each answer says "in print" or
"held as a file"; `list` marks a file that is no longer at its path.

`--isbn` takes an ISBN-10 or ISBN-13 (hyphens allowed, repeatable) and
stores ISBN-13; a wrong check digit is refused. Nothing is looked up online.
"""
from __future__ import annotations

import argparse
import json
import sys

from corpus import books as B
from corpus.manifest import load as manifest_load


def _book_fields(ap: argparse.ArgumentParser, *, required_title: bool) -> None:
    ap.add_argument("--title", required=required_title)
    ap.add_argument("--authors", help="authors as printed, for an authored book")
    ap.add_argument("--editors", help="editors as printed, for an edited volume")
    ap.add_argument("--year", type=int)
    ap.add_argument("--publisher")
    ap.add_argument("--series", help='a numbered series, e.g. "New Mexico Museum of Natural History and Science Bulletin"')
    ap.add_argument("--volume", help="its volume or number in the series")
    ap.add_argument("--edition")
    ap.add_argument("--isbn", action="append", help="ISBN-10 or -13 (repeatable)")
    ap.add_argument("--key", help="the manifest key of the book, when the book itself is a cited work")
    ap.add_argument("--format", choices=B.FORMATS, help="print (default) or file: a digital copy")
    ap.add_argument("--file", help="the digital copy's path (with --format file)")
    ap.add_argument("--notes", help="shelf, condition, anything")


def _apply(book: dict, args, manifest: dict) -> None:
    for f in ("title", "authors", "editors", "year", "publisher", "series", "volume", "edition", "notes",
              "format", "file"):
        v = getattr(args, f, None)
        if v is not None:
            if v == "":
                book.pop(f, None)
            else:
                book[f] = v
    if args.isbn is not None:
        try:
            book["isbn"] = sorted({B.isbn13(i) for i in args.isbn if i})
        except ValueError as e:
            raise SystemExit(f"corpus books: {e}")
        if not book["isbn"]:
            book.pop("isbn")
    if args.key is not None:
        if args.key and args.key not in manifest:
            raise SystemExit(f"corpus books: {args.key!r} is not a manifest key")
        book["key"] = args.key or None
    if book.get("file") and not book.get("format"):
        book["format"] = "file"
    if B.is_file(book) and not book.get("file"):
        raise SystemExit("corpus books: --format file needs --file PATH")
    if book.get("format") == "print":
        book.pop("format")                      # the default
        if book.get("file"):
            raise SystemExit("corpus books: a print book has no --file")


def _check(bid: str, books: dict) -> dict:
    if bid not in books:
        close = [b for b in books if bid.lower() in b.lower()]
        raise SystemExit(f"corpus books: no book {bid!r}" + (f" (did you mean {', '.join(close)}?)" if close else ""))
    return books[bid]


def _show(bid: str, b: dict) -> str:
    lines = [f"{bid}: {B.label(b)}"]
    if B.is_file(b):
        p = B.file_path(b)
        lines.append(f"    file: {b['file']}" + ("" if p and p.exists() else "   (NOT FOUND at this path)"))
    for f in ("authors", "editors", "publisher", "edition"):
        if b.get(f):
            lines.append(f"    {f}: {b[f]}")
    if b.get("isbn"):
        lines.append(f"    isbn: {', '.join(b['isbn'])}")
    if b.get("key"):
        lines.append(f"    is the cited work: {b['key']}")
    for c in b.get("contains") or []:
        lines.append(f"    contains: {c['key']}" + (f", pp. {c['pages']}" if c.get("pages") else ""))
    if b.get("notes"):
        lines.append(f"    notes: {b['notes']}")
    return "\n".join(lines)


def main() -> int:
    ap = argparse.ArgumentParser(prog="corpus books", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("add", help="add a book")
    _book_fields(a, required_title=True)
    a.add_argument("--id", help="the book's id (default: from title and year)")
    e = sub.add_parser("edit", help="change a book's fields (an empty value removes one)")
    e.add_argument("id")
    _book_fields(e, required_title=False)
    r = sub.add_parser("remove", help="remove a book")
    r.add_argument("id")
    ln = sub.add_parser("link", help="record that a book holds a cited work")
    ln.add_argument("id")
    ln.add_argument("keys", nargs="+")
    ln.add_argument("--pages", help="the work's pages in the book (one key only)")
    un = sub.add_parser("unlink", help="undo link")
    un.add_argument("id")
    un.add_argument("keys", nargs="+")
    ls = sub.add_parser("list", help="list the books")
    ls.add_argument("--json", action="store_true")
    f = sub.add_parser("find", help="find books by text, or the books that hold a paper")
    f.add_argument("query", nargs="?", help="words of a title, an id, an ISBN or a key")
    f.add_argument("--key", action="append", default=[], help="a manifest key (repeatable)")
    f.add_argument("--reference", action="append", default=[], help="a reference-list entry (repeatable)")
    f.add_argument("--json", action="store_true")
    sg = sub.add_parser("suggest", help="manifest keys a book may hold, from their citations")
    sg.add_argument("--book", help="one book id")
    sg.add_argument("--json", action="store_true")
    args = ap.parse_args()

    manifest = manifest_load(track=False)

    if args.cmd == "add":
        made = {}

        def add(books: dict) -> None:
            bid = args.id or B.new_id(args.title, args.year, books)
            if bid in books:
                raise SystemExit(f"corpus books: id {bid!r} is taken")
            book: dict = {"contains": []}
            _apply(book, args, manifest)
            books[bid] = book
            made[bid] = book
        B.update(add)
        bid, book = next(iter(made.items()))
        print(_show(bid, book))
        maybe = [(k, why) for k, entry in manifest.items()
                 for b2, why in B.possible({bid: book}, k, entry)]
        if maybe:
            print(f"\n{len(maybe)} manifest key(s) this book may hold; link the ones it does:")
            for k, why in maybe[:20]:
                print(f"    {k}  ({why})")
        return 0

    if args.cmd == "edit":
        def edit(books: dict) -> None:
            _apply(_check(args.id, books), args, manifest)
        books = B.update(edit)
        print(_show(args.id, books[args.id]))
        return 0

    if args.cmd == "remove":
        def remove(books: dict) -> None:
            _check(args.id, books)
            del books[args.id]
        B.update(remove)
        print(f"removed {args.id}")
        return 0

    if args.cmd in ("link", "unlink"):
        if args.cmd == "link" and args.pages and len(args.keys) > 1:
            ap.error("--pages goes with one key")
        unknown = [k for k in args.keys if k not in manifest]
        if unknown and args.cmd == "link":
            raise SystemExit(f"corpus books: not manifest keys: {', '.join(unknown)}")

        def change(books: dict) -> None:
            book = _check(args.id, books)
            rows = [c for c in book.get("contains") or [] if c.get("key") not in args.keys]
            if args.cmd == "link":
                for k in args.keys:
                    rows.append({"key": k, **({"pages": args.pages} if args.pages else {})})
                rows.sort(key=lambda c: c["key"])
            book["contains"] = rows
        books = B.update(change)
        print(_show(args.id, books[args.id]))
        return 0

    books = B.load()

    if args.cmd == "list":
        if args.json:
            json.dump(books, sys.stdout, ensure_ascii=False, indent=1)
            print()
        else:
            for bid in sorted(books):
                print(_show(bid, books[bid]))
            print(f"{len(books)} book(s)", file=sys.stderr)
        return 0

    if args.cmd == "suggest":
        ids = [args.book] if args.book else sorted(books)
        out = {}
        for bid in ids:
            _check(bid, books)
            out[bid] = [{"key": k, "why": why} for k, entry in sorted(manifest.items())
                        for _, why in B.possible({bid: books[bid]}, k, entry)]
        if args.json:
            json.dump(out, sys.stdout, ensure_ascii=False, indent=1)
            print()
        else:
            for bid, rows in out.items():
                print(f"{bid}: {len(rows)} possible")
                for row in rows:
                    print(f"    {row['key']}  ({row['why']})")
        return 0

    # find
    results = []
    if args.query:
        q = args.query.strip()
        isbn = None
        try:
            isbn = B.isbn13(q)
        except ValueError:
            pass
        words = B.norm_words(q).split()
        hits = []
        for bid, b in sorted(books.items()):
            text = B.norm_words(" ".join(str(b.get(f) or "") for f in
                                         ("title", "authors", "editors", "series", "volume", "publisher", "notes")))
            if (bid == q or (isbn and isbn in (b.get("isbn") or [])) or b.get("key") == q
                    or any(c.get("key") == q for c in b.get("contains") or [])
                    or (words and all(w in text or w in bid for w in words))):
                hits.append(bid)
        results.append({"query": q, "books": [{"id": bid, **books[bid]} for bid in hits]})
    for key in args.key:
        if key not in manifest:
            raise SystemExit(f"corpus books: {key!r} is not a manifest key")
        results.append({"key": key,
                        "held": [{"id": bid, "how": how, "label": B.label(books[bid])} for bid, how in B.held(books, key)],
                        "possible": [{"id": bid, "why": why, "label": B.label(books[bid])}
                                     for bid, why in B.possible(books, key, manifest[key])]})
    if args.reference:
        from corpus import cite_match
        index = cite_match.build_index(manifest)
        for ref in args.reference:
            keys = [row["key"] for row in cite_match.candidates(ref, index) if row["accepted"]]
            held = [{"id": bid, "how": how, "key": k, "label": B.label(books[bid])}
                    for k in keys for bid, how in B.held(books, k)]
            got = {h["id"] for h in held}
            maybe = [{"id": bid, "why": why, "key": k, "label": B.label(books[bid])}
                     for k in keys for bid, why in B.possible(books, k, manifest[k]) if bid not in got]
            got |= {m["id"] for m in maybe}
            maybe += [{"id": bid, "why": why, "label": B.label(books[bid])}
                      for bid, why in B.for_reference(books, ref) if bid not in got]
            results.append({"reference": ref, "matched_keys": keys, "held": held, "possible": maybe})
    if not results:
        ap.error("give a query, --key or --reference")
    if args.json:
        json.dump(results[0] if len(results) == 1 else results, sys.stdout, ensure_ascii=False, indent=1)
        print()
        return 0
    for res in results:
        if "query" in res:
            print(f"{res['query']!r}: {len(res['books'])} book(s)")
            for b in res["books"]:
                print("  " + _show(b["id"], b).replace("\n", "\n  "))
            continue
        head = res.get("key") or res["reference"][:90]
        print(head + (f"  (matched {', '.join(res['matched_keys'])})" if res.get("matched_keys") else ""))
        for h in res["held"]:
            print(f"    {B.where(books[h['id']])}: {h['label']} [{h['id']}], {h['how']}")
        for m in res["possible"]:
            print(f"    possibly {B.where(books[m['id']])}: {m['label']} [{m['id']}] ({m['why']}); "
                  "check, then `corpus books link`")
        if not res["held"] and not res["possible"]:
            print("    not in any book listed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
