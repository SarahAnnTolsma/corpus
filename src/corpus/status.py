"""`corpus status`: how much of the bib this corpus holds, and what is missing.

    corpus status                      counts: bib, held, converted, indexed
    corpus status --missing            plus one line per missing key
    corpus status --missing --has-doi  only what the fetchers can try
    corpus status --genus Iguanodon    restrict everything to keys a genus cites
    corpus status --missing --markdown the missing list as Markdown, by decade and
                                       venue, with each key's tags (corpus annotate)

"Held" and "converted" are read from disk (pdfs/{key}.pdf, a non-empty
markdown/{key}.md), not from manifest.acquisition, whose source field also
records failed attempts. A key is missing when it is in the bib and has
neither. --genus/--clade match the genera and clades that cite a key
directly (manifest genera[]/clades[]), not the taxa nested under a clade.
"""
from __future__ import annotations

import argparse
import sqlite3
import sys
from collections import Counter

from corpus import annotations
from corpus.config import DB, MD_DIR, PDF_DIR
from corpus.keys import keys_in
from corpus.manifest import acquisition, conversion, load as manifest_load
from corpus.pages import is_empty as md_is_empty


def _on_disk(folder, suffix: str, nonempty: bool = False) -> set[str]:
    """corpus.keys.keys_in, without translation backups and, if nonempty,
    without empty files (a converted paper has text)."""
    keys = {k for k in keys_in(folder, suffix) if not k.endswith(".original")}
    if nonempty:
        keys = {k for k in keys if not md_is_empty(folder / f"{k}{suffix}")}
    return keys


def _indexed() -> set[str] | None:
    if not DB.exists():
        return None
    try:
        with sqlite3.connect(f"file:{DB}?mode=ro", uri=True) as conn:
            return {r[0] for r in conn.execute("SELECT citation_key FROM papers")}
    except sqlite3.Error:
        return None


def held_keys() -> set[str]:
    """Keys with a PDF or a converted (non-empty) markdown on disk."""
    return _on_disk(PDF_DIR, ".pdf") | _on_disk(MD_DIR, ".md", nonempty=True)


def missing_keys(manifest: dict, keys=None, held: set[str] | None = None) -> list[str]:
    """Sorted keys (of `keys`, default all) in the bib with neither."""
    held = held_keys() if held is None else held
    return sorted(k for k in (manifest if keys is None else keys)
                  if manifest[k].get("in_bib") and k not in held)


def _label(entry: dict, width: int = 70) -> str:
    cit = entry.get("citation") or {}
    author = (cit.get("author") or "").split(" and ")[0].split(",")[0]
    title = cit.get("title") or ""
    text = f"{author}: {title}" if author else title
    return text if len(text) <= width else text[:width - 1] + "…"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="corpus status", description=__doc__.split("\n\n")[0])
    ap.add_argument("--missing", action="store_true", help="list the missing keys")
    ap.add_argument("--genus", action="append", default=[],
                    help="only keys this genus cites (repeatable)")
    ap.add_argument("--clade", action="append", default=[],
                    help="only keys this clade cites directly (repeatable)")
    doi = ap.add_mutually_exclusive_group()
    doi.add_argument("--has-doi", action="store_true", help="only keys with a DOI")
    doi.add_argument("--no-doi", action="store_true", help="only keys without a DOI")
    ap.add_argument("--limit", type=int, default=0, help="list at most N missing keys")
    ap.add_argument("--markdown", action="store_true",
                    help="with --missing: print only the list, as Markdown with each key's "
                         "tags (save it to a file and use `corpus annotate --sync FILE`)")
    args = ap.parse_args(argv)

    manifest = manifest_load(track=False)
    from corpus import books as B
    shelf = B.load()
    if not manifest:
        print("manifest.json is empty or missing: run `corpus manifest refresh` first", file=sys.stderr)
        return 2
    genera = {g.lower() for g in args.genus}
    clades = {c.lower() for c in args.clade}

    def wanted(entry: dict) -> bool:
        if genera and not genera & {g.lower() for g in entry.get("genera") or []}:
            return False
        if clades and not clades & {c.lower() for c in entry.get("clades") or []}:
            return False
        if args.has_doi and not entry.get("doi"):
            return False
        if args.no_doi and entry.get("doi"):
            return False
        return True

    keys = {k for k, e in manifest.items() if wanted(e)}
    pdfs, mds = _on_disk(PDF_DIR, ".pdf") & keys, _on_disk(MD_DIR, ".md", nonempty=True) & keys
    indexed = _indexed()
    in_bib = {k for k in keys if manifest[k].get("in_bib")}
    missing = missing_keys(manifest, in_bib, pdfs | mds)
    no_md = [k for k in keys if k in pdfs and k not in mds]
    skipped = sorted(k for k in no_md if conversion(manifest[k]).get("skipped"))
    pending = sorted(k for k in no_md if not conversion(manifest[k]).get("skipped"))
    vision = sorted(k for k in keys if conversion(manifest[k]).get("vision_ocr_needed"))

    sources = Counter(acquisition(manifest[k]).get("source") or "unrecorded" for k in pdfs)
    tools = Counter(conversion(manifest[k]).get("tool") or "unrecorded" for k in mds)
    n_doi = sum(1 for k in missing if manifest[k].get("doi"))

    scope = [f"genus {g}" for g in args.genus] + [f"clade {c}" for c in args.clade]
    scope += ["with a DOI"] if args.has_doi else ["without a DOI"] if args.no_doi else []
    if args.markdown:
        if not args.missing:
            ap.error("--markdown goes with --missing")
        shown = missing[:args.limit] if args.limit else missing
        sys.stdout.write(annotations.render(manifest, shown, scope=", ".join(scope), books=shelf))
        return 0
    print(f"Corpus status{' (' + ', '.join(scope) + ')' if scope else ''}")
    print(f"  bib entries        {len(in_bib):6d}"
          + (f"   (+{len(keys) - len(in_bib)} not in the bib)" if len(keys) > len(in_bib) else ""))
    print(f"  held (PDF)         {len(pdfs):6d}   "
          + ", ".join(f"{s} {n}" for s, n in sources.most_common(6)))
    print(f"  converted          {len(mds):6d}   "
          + ", ".join(f"{t} {n}" for t, n in tools.most_common(4)))
    if skipped:
        print(f"  held, not converted{len(skipped):6d}   conversion.skipped (citation-only)")
    if pending:
        print(f"  PDF, no markdown   {len(pending):6d}   run /intake (corpus intake discover): "
              + ", ".join(pending[:5]) + (" ..." if len(pending) > 5 else ""))
    if vision:
        print(f"  vision OCR flagged {len(vision):6d}   corpus convert vision")
    if indexed is not None:
        stale = len(mds - indexed)
        print(f"  indexed            {len(indexed & keys):6d}"
              + (f"   ({stale} converted but not indexed: corpus index)" if stale else ""))
    else:
        print("  indexed               -   no index yet: corpus index")
    print(f"  missing            {len(missing):6d}   {n_doi} with a DOI "
          "(corpus fetch unpaywall / oa-direct can try these)")
    if shelf:
        in_print = sum(1 for k in missing if B.held(shelf, k))
        maybe = sum(1 for k in missing if not B.held(shelf, k) and B.possible(shelf, k, manifest[k]))
        files = sum(1 for b in shelf.values() if B.is_file(b))
        print(f"  books              {len(shelf):6d}   {len(shelf) - files} in print, {files} as files; "
              f"{in_print} missing papers held in one, {maybe} possibly (corpus books)")

    if args.missing:
        shown = missing[:args.limit] if args.limit else missing
        print()
        for k in shown:
            e = manifest[k]
            tags = "".join(f"({a}) " for a in annotations.tags(e))
            note = B.shelf_note(shelf, k, e) if shelf else ""
            print(f"  {k:<28} {str(e.get('year') or ''):>4}  {tags}{_label(e)}"
                  + (f"  doi:{e['doi']}" if e.get("doi") else "")
                  + (f"  [{note}]" if note else ""))
        if len(shown) < len(missing):
            print(f"  ... {len(missing) - len(shown)} more (--limit 0 for all)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
