#!/usr/bin/env python3
# corpus-command: annotate | tag manifest entries (Closed access, In book, ...), by key or from the missing list
"""Tag manifest entries, and keep the Markdown list of missing papers.

    corpus annotate KEY                        show KEY's tags and note
    corpus annotate KEY "Closed access" ...    add tags
    corpus annotate KEY --remove "In book"     remove a tag (repeatable)
    corpus annotate KEY --clear                remove every tag
    corpus annotate KEY --note "IA scan; pp. 111-255"   set the note ("" clears it)
    corpus annotate --list                     every tag, with how many keys carry it
    corpus annotate --list "In book"           the keys carrying a tag
    corpus annotate --sync FILE [--dry-run]    save the tags edited in FILE, then
                                               write FILE again from the manifest

Tags are free text, kept in the order given; a note says where a copy is.
FILE is the list `corpus status --missing --markdown` prints: one line per
missing paper, its tags in parentheses before the key. --sync applies only
the tags added or removed in the file since it was written, so tags set here
in the meantime stay, and it never changes a key the file does not list. It
prints every change; --dry-run prints them and writes nothing. A FILE that
does not exist is written; one that exists but is not a list is refused.
See corpus.annotations for the file's format.
"""
from __future__ import annotations

import argparse
import sys
from collections import Counter
from pathlib import Path

from corpus import annotations as ann
from corpus.io import atomic_write_text
from corpus.keys import validate
from corpus.manifest import load as manifest_load, update as manifest_update
from corpus.status import held_keys, missing_keys


def _fmt(tags: list[str]) -> str:
    return " ".join(f"({t})" for t in tags) or "no tags"


def show(key: str, entry: dict) -> None:
    print(f"{key}: {_fmt(ann.tags(entry))}")
    if n := ann.note(entry):
        print(f"  note: {n}")


def edit(args, key: str) -> int:
    add = ann.clean(args.tags)
    remove = set(ann.clean(args.remove))
    for t in add:
        if why := ann.bad_tag(t):
            print(f"{t!r}: {why}", file=sys.stderr)
            return 2
    result: dict = {}

    def mutate(m: dict) -> None:
        if key not in m:
            return
        e = m[key]
        old = ann.tags(e)
        new = [] if args.clear else [t for t in old if t not in remove]
        new += [t for t in add if t not in new]
        ann.set_tags(e, new)
        if args.note is not None:
            ann.set_note(e, args.note)
        result["entry"] = e

    manifest_update(mutate)
    if "entry" not in result:
        print(f"{key}: not in the manifest", file=sys.stderr)
        return 1
    show(key, result["entry"])
    return 0


def listing(tag: str) -> int:
    m = manifest_load(track=False)
    held = held_keys()
    if not tag:
        count, held_count = Counter(), Counter()
        for k, e in m.items():
            for t in ann.tags(e):
                count[t] += 1
                held_count[t] += k in held
        for t, n in sorted(count.items(), key=lambda x: (-x[1], x[0])):
            print(f"  {n:5d}  ({t})" + (f"   {held_count[t]} now held" if held_count[t] else ""))
        print(f"{sum(1 for e in m.values() if ann.tags(e))} keys tagged")
        return 0
    keys = sorted(k for k, e in m.items() if tag in ann.tags(e))
    for k in keys:
        print(f"  {k:<30} {'held' if k in held else 'missing'}")
    print(f"{len(keys)} keys tagged ({tag})")
    return 0


def sync(path: Path, dry_run: bool) -> int:
    text = path.read_text(encoding="utf-8") if path.exists() else ""
    parsed = ann.parse(text)
    if text.strip() and not parsed.is_list:
        print(f"{path}: has no list lines and no tag record; not a missing list, so it is "
              "left alone", file=sys.stderr)
        return 2
    if dry_run:
        changes, unknown = ann.sync_changes(manifest_load(track=False), parsed)
    else:
        found: dict = {}

        def mutate(m: dict) -> None:
            found["changes"], found["unknown"] = ann.sync_changes(m, parsed)
            for k, (_, new) in found["changes"].items():
                ann.set_tags(m[k], new)

        if parsed.edited:
            manifest_update(mutate)
        changes, unknown = found.get("changes", {}), found.get("unknown", [])
    for k, (old, new) in sorted(changes.items()):
        print(f"  {k}: {_fmt(old)} -> {_fmt(new)}")
    for k in unknown:
        print(f"  {k}: not in the manifest, skipped", file=sys.stderr)
    verb = "would change" if dry_run else "changed"
    print(f"tags {verb} on {len(changes)} keys"
          + ("" if parsed.written is not None or not parsed.edited
             else " (the file has no record of the tags as written, so its tags replace "
                  "the manifest's for every key it lists)"))
    if dry_run:
        return 0
    m = manifest_load(track=False)
    atomic_write_text(path, ann.render(m, missing_keys(m)))
    print(f"wrote {path}")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="corpus annotate", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("key", nargs="?", help="the citation key")
    ap.add_argument("tags", nargs="*", help="tags to add")
    ap.add_argument("--remove", action="append", default=[], metavar="TAG",
                    help="remove this tag (repeatable)")
    ap.add_argument("--clear", action="store_true", help="remove every tag first")
    ap.add_argument("--note", help="set the note; an empty string removes it")
    ap.add_argument("--list", nargs="?", const="", metavar="TAG",
                    help="count every tag, or list the keys carrying TAG")
    ap.add_argument("--sync", type=Path, metavar="FILE",
                    help="save the tags edited in FILE, then write FILE again")
    ap.add_argument("--dry-run", action="store_true", help="with --sync: change nothing")
    args = ap.parse_intermixed_args(argv)

    modes = [args.key is not None, args.list is not None, args.sync is not None]
    if sum(modes) != 1:
        ap.error("give a KEY, --list or --sync")
    if args.dry_run and args.sync is None:
        ap.error("--dry-run goes with --sync")
    if args.list is not None:
        return listing(args.list)
    if args.sync is not None:
        return sync(args.sync, args.dry_run)
    try:
        key = validate(args.key)
    except ValueError as e:
        ap.error(str(e))
    if not (args.tags or args.remove or args.clear or args.note is not None):
        m = manifest_load(track=False)
        if key not in m:
            print(f"{key}: not in the manifest", file=sys.stderr)
            return 1
        show(key, m[key])
        return 0
    return edit(args, key)


if __name__ == "__main__":
    raise SystemExit(main())
