#!/usr/bin/env python3
# corpus-command: extract commit | commit chosen extractions only, with their lines of index.md and latest.json
"""
Commit chosen extractions and nothing else (`corpus extract commit --question Q --subject S -m "..."`).

Takes the finished extractions that match, new or changed, with their figure
reads, and writes the committed index.md and latest.json itself: only the
lines of these extractions and of those already committed, in the order the
files have on disk. Other sessions' uncommitted reads, and whatever is staged,
are left alone. Statuses are brought up to date first, so a read that is now
stale or superseded is committed as such.

--question NAME   only this question
--subject NAME    only this subject; repeatable, and may be a pattern ("wangshi*", quoted)
--key K, --keys-file F
                  only these papers
--all             every finished extraction, trials included, and every paper's index.md
-m TEXT, -F FILE  the commit message (-F - reads it from standard input)
--dry-run         change nothing; print what would be committed

Prints JSON: the commit, and for each question and subject how many folders
are new and changed, and how many the selection holds by status. "commit" is
null when there was nothing to commit. Never pushes. Exits 1 on a refusal.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from corpus import extract, extract_commit
from corpus.keys import key_arg, read_keys_file


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--question")
    ap.add_argument("--subject", action="append", default=[])
    papers = ap.add_mutually_exclusive_group()
    papers.add_argument("--key", type=key_arg)
    papers.add_argument("--keys-file")
    ap.add_argument("--all", action="store_true")
    text = ap.add_mutually_exclusive_group()
    text.add_argument("-m", "--message")
    text.add_argument("-F", "--file")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()
    if args.all and (args.question or args.subject or args.key or args.keys_file):
        ap.error("--all takes every extraction: leave out --question, --subject, --key and --keys-file")
    message = args.message
    if args.file:
        message = sys.stdin.read() if args.file == "-" else Path(args.file).read_text(encoding="utf-8")
    keys = [args.key] if args.key else read_keys_file(args.keys_file) if args.keys_file else None
    try:
        out = extract_commit.commit(message, question=args.question, subjects=args.subject, keys=keys,
                                    everything=args.all, dry_run=args.dry_run)
    except extract.Problem as problem:
        print(str(problem), file=sys.stderr)
        return 1
    json.dump(out, sys.stdout, ensure_ascii=False, indent=1)
    print()
    return 0


if __name__ == "__main__":
    sys.exit(main())
