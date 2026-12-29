#!/usr/bin/env python3
# corpus-command: qc dropped-text | paragraphs, captions and tables the PDF prints that the conversion left out
"""
Find text the PDF prints that is nowhere in the markdown (corpus.dropped_text).

Compares each page's words with the PDF's own text layer, with no model, and
lists every long stretch that is missing: a paragraph marker left out below a
figure, a caption, a table taken for a picture, the top of a page a vision
read skipped. A translated paper is checked in its original.

By default it checks marker conversions, their vision-repaired pages included;
--any-tool also checks papers read by vision, where a poor text layer gives
false alarms. A scan with no text layer cannot be checked. With --all, a book
whose chapters are filed as papers of their own is passed over, and gaps on a
paper's first or last page, mostly a neighbouring article cut out on purpose,
are counted but not listed (--edges lists them).

Each finding is a question: look at the page (corpus page image --key K
--page N). To read the page again: corpus repair table-pages --key K --pages N
(it works on pages with no table too). A page whose earlier vision read is the
one that skipped the text is read from the cache: remove
.runtime/cache/vision/K/table-pages/page-NNNN.json first. When our page also
holds text of the next one, add the missing passage by hand instead.

Usage:
  corpus qc dropped-text --key K [--key K2] | --keys-file F | --all
  corpus qc dropped-text --all --json out.json --jobs 6
  corpus qc dropped-text --key K --labels          # figure lettering and publisher notices as well

Exit code 1 when text or a caption is missing.
"""
from __future__ import annotations

import argparse
import sys
from concurrent.futures import ProcessPoolExecutor
from dataclasses import asdict
from pathlib import Path

from corpus import dropped_text
from corpus.config import MD_DIR, PDF_DIR
from corpus.io import atomic_write_json
from corpus.keys import key_arg, read_keys_file
from corpus.manifest import load


def check(key: str) -> tuple[str, list[dict] | str]:
    pdf, original, markdown = PDF_DIR / f"{key}.pdf", MD_DIR / f"{key}.original.md", MD_DIR / f"{key}.md"
    source = original if original.is_file() else markdown
    if not pdf.is_file() or not source.is_file():
        return key, "no PDF or no markdown"
    try:
        return key, [asdict(g) for g in dropped_text.in_paper(pdf, source.read_text(encoding="utf-8", errors="replace"))]
    except Exception as error:                               # an unreadable PDF must not stop a sweep
        return key, f"{type(error).__name__}: {error}"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    which = ap.add_mutually_exclusive_group(required=True)
    which.add_argument("--key", type=key_arg, action="append")
    which.add_argument("--keys-file", type=Path)
    which.add_argument("--all", action="store_true")
    ap.add_argument("--any-tool", action="store_true", help="papers read by vision as well")
    ap.add_argument("--edges", action="store_true", help="with --all: list gaps on first and last pages too")
    ap.add_argument("--labels", action="store_true", help="also list figure lettering and publisher notices")
    ap.add_argument("--json", type=Path, metavar="FILE", help="write the findings to FILE")
    ap.add_argument("--jobs", type=int, default=4)
    args = ap.parse_args()

    manifest = load()
    keys = args.key or (read_keys_file(args.keys_file) if args.keys_file else sorted(manifest))
    if args.all and not args.any_tool:
        keys = [k for k in keys if ((manifest[k].get("conversion") or {}).get("tool") or "").startswith("marker")]
    if args.all:
        keys = [k for k in keys if not manifest[k].get("chapters")]
    hide_edges, edges = args.all and not args.edges, 0
    wanted = ("text", "caption", "labels", "boilerplate") if args.labels else ("text", "caption")
    if len(keys) > 1:
        with ProcessPoolExecutor(args.jobs) as pool:
            results = list(pool.map(check, keys, chunksize=4))
    else:
        results = [check(k) for k in keys]

    rows, failed = {}, {k: r for k, r in results if isinstance(r, str)}
    for key, found in results:
        if key in failed:
            continue
        found = [g for g in found if g["kind"] in wanted]
        if hide_edges:
            edges += sum(g["edge"] for g in found)
            found = [g for g in found if not g["edge"]]
        if found:
            rows[key] = found
            for g in found:
                print(f"{key}  p. {g['page']}  {g['words']} words  {g['kind']}: {g['text'][:150]}")
    for key, why in failed.items():
        if not args.all or why != "no PDF or no markdown":
            print(f"{key}  not checked: {why}")
    print(f"{len(keys) - len(failed)} paper(s) checked; {sum(map(len, rows.values()))} gap(s) in {len(rows)}"
          + (f"; {edges} more on first and last pages (--edges)" if edges else ""))
    if args.json:
        atomic_write_json(args.json, rows)
    return 1 if any(g["kind"] in ("text", "caption") for found in rows.values() for g in found) else 0


if __name__ == "__main__":
    sys.exit(main())
