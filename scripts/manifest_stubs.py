#!/usr/bin/env python3
# corpus-command: manifest stubs | list held stub keys that a bib key without a PDF now names
"""
Match bib keys that have no PDF against papers already held under stub keys.

A paper taken in before the bib carries it gets a stub key (`{surname}{year}z`,
`in_bib=False`, no citation). When the bib later adds that paper it does so
under its own key (`...a`, `...b`), and `manifest_refresh.py`, which matches by
exact key, adds a blank entry beside the stub: the paper is held and reported
missing at once. This script finds those pairs so the stub can be re-keyed.

It reads only; nothing is renamed. For each pair it prints the bib key, the
stub, the test that matched, and whether the stub has stored extractions or
supplements (both move with the key). Re-key each accepted pair by the
migration steps of the /refresh-bib skill.

Tests, on the opening of the stub's markdown and of its untranslated
original, and on the citation or note its intake recorded (the stub has no
bib citation):

  doi     the bib key's DOI is printed there
  title   the bib title (or, for a bilingual title, either half) is there, and
          the stub key has the same surname and a year within one
  words   same surname and year within one, and at least 80% of the title's
          longer words are there (a title broken up by markup or small caps)
  check   the title is in the stub's first lines but the surname or year
          differs: a compound surname keyed differently, or another paper
          that quotes the title. Read the stub before accepting it.
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

from corpus.cite_match import norm

HEAD = 6000          # characters of markdown searched for an accepted match
TITLE_AREA = 1500    # characters searched when the surname or year differs
_KEY = re.compile(r"^(\D+?)((?:1[5-9]|20)\d\d)[a-z]?$")
_DOI = re.compile(r"10\.\d{4,9}/[^\s\"<>\])]+")


def _surname_year(key: str) -> tuple[str, int | None]:
    m = _KEY.match(key)
    return (norm(m.group(1)), int(m.group(2))) if m else (norm(key), None)


def _title_forms(title: str) -> list[str]:
    """The title, and both halves of an "original [translation]" title."""
    forms = [title] + re.findall(r"\[([^\]]{12,})\]", title)
    pre = title.split("[")[0].strip()
    if pre and pre != title:
        forms.append(pre)
    return forms


def _has_pdf(entry: dict) -> bool:
    return bool((entry.get("acquisition") or {}).get("pdf_path"))


def match(manifest: dict, root: Path) -> list[dict]:
    """[{"key", "stub", "test", "extractions", "supplements"}] for every bib
    key without a PDF that a held stub appears to be, accepted tests first."""
    stubs = {}
    for k, e in manifest.items():
        if e.get("in_bib") is not False or not _has_pdf(e):
            continue
        acq = e.get("acquisition") or {}
        # What the stub was taken in as, when the intake recorded it: a
        # translated stub's headings are in English and a volume's first
        # pages are its masthead, so the markdown alone can miss the title.
        recorded = f"{acq.get('acquired_for') or ''}\n{acq.get('note') or ''}\n"
        heads, tops = [recorded], [recorded]
        for name in (f"{k}.md", f"{k}.original.md"):
            p = root / "markdown" / name
            if p.exists():
                text = p.read_text(encoding="utf-8", errors="replace")
                heads.append(text[:HEAD])
                tops.append(text[:TITLE_AREA])
        if len(heads) > 1:
            head = "\n".join(heads)
            dois = {d.rstrip(".,;").lower() for d in _DOI.findall(head)}
            stubs[k] = (norm(head), norm("\n".join(tops)), dois)
    rows = []
    for k, e in manifest.items():
        if not e.get("in_bib") or _has_pdf(e):
            continue
        c = e.get("citation") or {}
        title = c.get("title") or ""
        doi = (e.get("doi") or c.get("doi") or "").lower().strip()
        forms = [n for n in (norm(f) for f in _title_forms(title)) if n]
        long_words = [norm(w) for w in re.findall(r"\w{5,}", title)]
        sur, year = _surname_year(k)
        for s, (head, top, dois) in stubs.items():
            ssur, syear = _surname_year(s)
            same = (sur == ssur and year is not None and syear is not None
                    and abs(year - syear) <= 1)
            test = None
            if doi and doi in dois:
                test = "doi"
            elif same and any(len(f) >= 12 and f[:60] in head for f in forms):
                test = "title"
            elif (same and len(long_words) >= 4
                  and sum(w in head for w in long_words) >= 0.8 * len(long_words)):
                test = "words"
            elif any(len(f) >= 30 and f[:60] in top for f in forms):
                test = "check"
            if test:
                rows.append({
                    "key": k, "stub": s, "test": test,
                    "extractions": (root / "extractions" / s).is_dir(),
                    "supplements": bool(manifest[s].get("supplementary")),
                })
    # A weaker match adds nothing when a DOI or title has already paired its
    # key or its stub (two papers of one author and year share title words,
    # and a paper quotes the titles it cites).
    strong = [r for r in rows if r["test"] in ("doi", "title")]
    keys, held = {r["key"] for r in strong}, {r["stub"] for r in strong}
    rows = strong + [r for r in rows if r["test"] in ("words", "check")
                     and r["key"] not in keys and r["stub"] not in held]
    order = {"doi": 0, "title": 1, "words": 2, "check": 3}
    rows.sort(key=lambda r: (order[r["test"]], r["key"], r["stub"]))
    return rows


def main() -> int:
    argparse.ArgumentParser(description=__doc__,
                            formatter_class=argparse.RawDescriptionHelpFormatter).parse_args()
    from corpus.config import ROOT
    from corpus.manifest import load
    rows = match(load(track=False), ROOT)
    if not rows:
        print("No held stub matches a bib key without a PDF.")
        return 0
    print(f"{'bib key':30s} {'held as':30s} {'test':6s} moves with the key")
    print("-" * 90)
    for r in rows:
        extra = ", ".join(n for n in ("extractions", "supplements") if r[n]) or "-"
        print(f"{r['key']:30s} {r['stub']:30s} {r['test']:6s} {extra}")
    accepted = sum(r["test"] != "check" for r in rows)
    print(f"\n{accepted} to re-key (doi, title, words); "
          f"{len(rows) - accepted} to read first (check).")
    stubs = [r["stub"] for r in rows if r["test"] != "check"]
    twice = sorted({s for s in stubs if stubs.count(s) > 1})
    if twice:
        print(f"Matched by more than one bib key, read before choosing: {', '.join(twice)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
