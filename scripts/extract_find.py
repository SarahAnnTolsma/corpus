#!/usr/bin/env python3
# corpus-command: extract find | every current extraction for a question and subject, across all papers
"""
List the extractions for a subject across all papers
(`corpus extract find --question NAME --subject NAME`).

--question   the question's name, or its file (the file's version then
             decides which extractions are stale; a value ending
             in .json or holding a "/" that is not a file is an error, for
             --subject too)
--subject    the subject's slug, or its file (extractions made with other
             content for the same slug are then stale)
--context    the subject's context file as it is now (extractions made under
             other context are then stale); without it, the context of the
             latest `extract run` for the subject is what counts
--depth      only extractions made at this depth (full or tail); every row
             says which it is
--statements include each current extraction's statements (not the
             statements of image-only reads, which are kept apart: see them
             with `corpus extract show --key K`)
--with-replaced  with each current extraction, the statements of the
             extraction it replaced (the newest one superseded by it), under
             "replaced": to compare a re-read with the read before it, as
             after a text repair made the earlier one stale
--keys FILE  only these papers (JSON array or one per line); the ones with
             no current extraction are listed under "without_current"
--trial NAME the runs of this trial (extract run --trial) instead of the
             extractions, in the same form: "current" is the newest
             complete run of each paper in the trial

"current" holds only current extractions, at most one per paper. Superseded,
stale, incomplete and evicted ones are listed under "not_current" with their
reason, never with statements.
Prints JSON; an empty list is not a failure.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from corpus import extract
from corpus.io import read_json
from corpus.keys import nfc


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--question", required=True)
    ap.add_argument("--subject", required=True)
    ap.add_argument("--context")
    ap.add_argument("--depth", choices=("full", "tail", "custom"), help="only extractions made at this depth")
    ap.add_argument("--statements", action="store_true")
    ap.add_argument("--with-replaced", action="store_true")
    ap.add_argument("--keys")
    ap.add_argument("--trial")
    args = ap.parse_args()
    for flag, value in (("--question", args.question), ("--subject", args.subject)):
        # A name is a bare word; anything that reads as a path must be a file that exists.
        if (value.endswith(".json") or "/" in value) and not Path(value).is_file():
            print(f"{flag} {value}: no such file (give the file's path, or the bare name)", file=sys.stderr)
            return 1
    try:
        known = extract.latest()
        name, subject, slug = args.question, None, args.subject
        if Path(args.question).is_file():
            question = extract.load_question(args.question)
            name = question["name"]
            known["questions"][name] = max(question["version"], known["questions"].get(name, 0))
        if Path(args.subject).is_file():
            subject = extract.load_subject(args.subject)
            slug = subject["slug"]
        context = extract.load_context(args.context) if args.context else extract.NOT_GIVEN
    except extract.Problem as problem:
        print(str(problem), file=sys.stderr)
        return 1
    wanted = None
    if args.keys:
        text = Path(args.keys).read_text(encoding="utf-8")
        try:
            wanted = [nfc(k) for k in json.loads(text)]
        except json.JSONDecodeError:
            wanted = [nfc(line.split("#", 1)[0].strip()) for line in text.splitlines() if line.split("#", 1)[0].strip()]

    current, other = [], []
    replaced: dict[tuple, list] = {}       # (key, id of the extraction that replaced them) -> folders
    pattern = f"*/{extract.TRIALS}/{args.trial}/{name}.{slug}.*" if args.trial else f"*/{name}.{slug}.*"
    folders = sorted(extract.DIR.glob(pattern)) if extract.DIR.is_dir() else []
    for folder in folders:
        ident = (read_json(folder / "request.json", {}) or {}).get("identity") or {}
        if ident.get("question") != name or ident.get("subject") != slug:
            continue
        if wanted is not None and ident["key"] not in wanted:
            continue
        row = extract.describe(folder, known=known, subject=subject, context=context,
                               statements=args.statements)
        if args.depth and row["depth"] != args.depth:
            continue
        if row["status"] == "current":
            current.append(row)
        else:
            if args.with_replaced and row["status"] == "superseded":
                replaced.setdefault((row["key"], row.get("by")), []).append(folder)
            row.pop("statements", None)
            row.pop("fields", None)
            other.append(row)
    for row in current if args.with_replaced else []:
        earlier = replaced.get((row["key"], row["id"]))
        if earlier:
            before = extract.describe(max(earlier, key=lambda f: f.name), known=known, subject=subject,
                                      context=context, statements=True)
            row["replaced"] = {k: before.get(k) for k in ("id", "status", "reason", "depth", "created",
                                                          "fields", "disagreements", "statements")}
    out = {"question": name, "subject": slug, **({"trial": args.trial} if args.trial else {}),
           "current": current, "not_current": other}
    if wanted is not None:
        have = {row["key"] for row in current}
        out["without_current"] = [k for k in wanted if k not in have]
    json.dump(out, sys.stdout, ensure_ascii=False, indent=1)
    print()
    return 0


if __name__ == "__main__":
    sys.exit(main())
