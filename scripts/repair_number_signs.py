#!/usr/bin/env python3
# corpus-command: repair number-signs | signs lost beside numbers in tables and lists (0.0315 ± 0.00069), placed by the numbers
"""Command line of corpus.repair.number_signs: see there for what is repaired and what is left.

    corpus repair number-signs --key KEY [--key K2]     # dry run: prints every edit
    corpus repair number-signs --keys-file F --apply    # totals per paper; --verbose for the edits
"""
from __future__ import annotations

import argparse
import sys
from collections import Counter

from corpus.config import MD_DIR, PDF_DIR
from corpus.keys import key_arg, read_keys_file
from corpus.pages import write_markdown
from corpus.pdf.text import open_pdf
from corpus.repair.number_signs import repair


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--key", type=key_arg, action="append", default=[])
    ap.add_argument("--keys-file")
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--verbose", action="store_true", help="print the edits with --apply too")
    args = ap.parse_args()
    keys = args.key + (read_keys_file(args.keys_file) if args.keys_file else [])
    if not keys:
        ap.error("give --key or --keys-file")
    total, signs = Counter(), Counter()
    for key in dict.fromkeys(keys):
        pdf, original = PDF_DIR / f"{key}.pdf", MD_DIR / f"{key}.original.md"
        path = original if original.is_file() else MD_DIR / f"{key}.md"
        if not pdf.is_file() or not path.is_file():
            print(f"{key}: no PDF or no markdown", file=sys.stderr)
            continue
        old = path.read_text(encoding="utf-8")
        doc = open_pdf(pdf)
        try:
            new, result = repair(doc, old, key, quiet=args.apply and not args.verbose)
        finally:
            doc.close()
        if args.apply and new != old:
            write_markdown(path, new, old)
        if result["applied"] or result["left"]:
            print(f"  {key}: {result['applied']} {'restored' if args.apply else 'to restore'}, {result['left']} left uncertain"
                  + (" (the original text; translate those pages again)" if path == original and result["applied"] else ""))
        total.update(papers=bool(result["applied"]), applied=result["applied"], left=result["left"])
        signs.update(result["signs"])
    print(f"{total['applied']} signs in {total['papers']} papers {'restored' if args.apply else 'to restore (dry run)'}; "
          f"{total['left']} left uncertain; " + ", ".join(f"{s} {n}" for s, n in signs.most_common()))
    return 0


if __name__ == "__main__":
    sys.exit(main())
