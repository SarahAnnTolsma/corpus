"""Annotations: free-form tags on manifest entries, and the Markdown list that sets them.

A key's tags are `entry["annotations"]`, a list of short strings kept in the
order given ("Closed access", "In book", "UW Libraries"); the vocabulary is
open. Where to find a copy, in words, is `entry["availability"]["note"]`.
`corpus annotate` writes both; nothing else does.

The missing list (`corpus status --missing --markdown`, and the file
`corpus annotate --sync FILE` keeps) has one line per key, its tags first:

    - (Closed access) (In book) brown1914a: Iguanodon; Brown, B. (1914). Title. doi:… — note

Each `(...)` group before the key is a tag, and editing them is how the file
sets tags. The rest of the line is written from the manifest and never read
back, so the note is set with `corpus annotate KEY --note` only.

At its end the file records, in an HTML comment, the tags every listed key
had when the list was written. `--sync` compares the edited file with that
record, so only the tags someone added or removed in the file are applied:
a tag set from the command line after the file was written stays. A file
without the record (an older list) is read as the whole truth for the keys
it lists. Either way a key the file does not list is never changed, so an
empty or truncated file cannot clear anything.
"""
from __future__ import annotations

import html
import json
import re
from collections import defaultdict
from dataclasses import dataclass

from corpus.bib import citation_venue, is_thesis
from corpus.keys import nfc

# A bullet line: "- ", then "(tag) " groups (no nested parentheses), then "key:".
_BULLET = re.compile(r"^-\s+")
_TAG = re.compile(r"\(([^()]*)\)\s+")
_KEY = re.compile(r"([^\s():]+):")
_RECORD = re.compile(r"^<!-- corpus annotate: tags as written (\{.*\}) -->$", re.MULTILINE)

NO_VENUE = "(no journal: book or monograph)"
THESIS = "(thesis)"


def tags(entry: dict) -> list[str]:
    return list(entry.get("annotations") or [])


def note(entry: dict) -> str:
    return ((entry.get("availability") or {}).get("note") or "").strip()


def set_tags(entry: dict, new: list[str]) -> None:
    if new:
        entry["annotations"] = list(new)
    else:
        entry.pop("annotations", None)


def set_note(entry: dict, text: str) -> None:
    avail = dict(entry.get("availability") or {})
    text = " ".join(text.split())     # one line in the list
    if text:
        avail["note"] = text
    else:
        avail.pop("note", None)
    if avail:
        entry["availability"] = avail
    else:
        entry.pop("availability", None)


def clean(raw: list[str]) -> list[str]:
    """Tags stripped, empty ones dropped, duplicates removed (first kept)."""
    out: list[str] = []
    for t in raw:
        t = t.strip()
        if t and t not in out:
            out.append(t)
    return out


def bad_tag(tag: str) -> str | None:
    """Why `tag` cannot be written into the list and read back, or None."""
    if "(" in tag or ")" in tag:
        return "a tag cannot contain parentheses"
    if "\n" in tag:
        return "a tag cannot contain a line break"
    if "-->" in tag:
        return "a tag cannot contain -->"
    return None


# ---- reading the list -------------------------------------------------------

def parse_line(line: str) -> tuple[str, list[str]] | None:
    """(key, tags) for a list line, or None for any other line, so a stray
    line cannot pass for a key and clear its tags."""
    m = _BULLET.match(line)
    if not m:
        return None
    rest = line[m.end():]
    found: list[str] = []
    while (tm := _TAG.match(rest)) is not None:
        found.append(tm.group(1))
        rest = rest[tm.end():]
    km = _KEY.match(rest)
    if not km:
        return None
    return nfc(km.group(1)), clean(found)


@dataclass
class Listing:
    """What a list file says: each listed key's tags, and the record of the
    tags as written (None when the file has no record)."""
    edited: dict[str, list[str]]
    written: dict[str, list[str]] | None

    @property
    def is_list(self) -> bool:
        return bool(self.edited) or self.written is not None


def parse(text: str) -> Listing:
    edited: dict[str, list[str]] = {}
    for line in text.splitlines():
        parsed = parse_line(line)
        if parsed:
            key, found = parsed
            edited[key] = clean(edited.get(key, []) + found)
    written = None
    if m := _RECORD.search(text):
        try:
            record = json.loads(m.group(1))
        except json.JSONDecodeError:
            record = None
        if isinstance(record, dict):
            written = {nfc(k): clean(v) for k, v in record.items() if isinstance(v, list)}
    return Listing(edited, written)


def merge(written: list[str] | None, edited: list[str], current: list[str]) -> list[str]:
    """A key's tags after a sync. `written`: its tags when the file was
    written (None: the file has no record, so the file's tags win);
    `edited`: its tags in the file now; `current`: its tags in the manifest."""
    if written is None or current == written:
        return list(edited)
    if edited == written:
        return list(current)
    added = [t for t in edited if t not in written]
    removed = {t for t in written if t not in edited}
    return [t for t in current if t not in removed] + [t for t in added if t not in current]


def sync_changes(manifest: dict, listing: Listing) -> tuple[dict[str, tuple[list, list]], list[str]]:
    """({key: (old tags, new tags)} for every listed key whose tags change,
    sorted list of listed keys the manifest does not have)."""
    changes, unknown = {}, []
    for key, edited in listing.edited.items():
        if key not in manifest:
            unknown.append(key)
            continue
        current = tags(manifest[key])
        written = None if listing.written is None else listing.written.get(key, [])
        new = merge(written, edited, current)
        if new != current:
            changes[key] = (current, new)
    return changes, sorted(unknown)


# ---- writing the list -------------------------------------------------------

def _venue(entry: dict) -> str:
    cit = entry.get("citation") or {}
    if is_thesis(cit):
        return THESIS
    if cit.get("journal") or cit.get("booktitle"):
        return html.unescape(citation_venue(cit))
    return NO_VENUE


def line(key: str, entry: dict, shelf: str = "") -> str:
    cit = entry.get("citation") or {}
    prefix = "".join(f"({t}) " for t in tags(entry))
    cited = ", ".join(entry.get("genera") or [])
    if not cited and entry.get("clades"):
        cited = "clade: " + ", ".join(entry["clades"])
    author = (cit.get("author") or "").split(";")[0].strip() or "?"
    year = entry.get("year") or cit.get("year") or "n.d."
    title = html.unescape((cit.get("title") or "(no title)").strip()).rstrip(".")
    if is_thesis(cit) and (cit.get("school") or cit.get("howpublished")):
        title += f" ({cit.get('school') or cit.get('howpublished')})"
    doi = entry.get("doi")
    out = (f"- {prefix}{key}: " + (f"{cited}; " if cited else "")
           + f"{author} ({year}). {title}. "
           + (f"[doi:{doi}](https://doi.org/{doi})" if doi else "(no DOI)"))
    if n := note(entry):
        out += f" — {n}"
    if shelf:                       # corpus.books.shelf_note(); after the citation, so tags round-trip
        out += f" — {shelf}"
    return out


def _shelf(books: dict | None, key: str, entry: dict) -> str:
    if not books:
        return ""
    from corpus.books import shelf_note
    return shelf_note(books, key, entry)


def render(manifest: dict, keys: list[str], *, scope: str = "", books: dict | None = None) -> str:
    """The missing list for `keys`: by decade, newest first, then by venue,
    largest first, with the record of each key's tags at the end."""
    with_doi = sum(1 for k in keys if manifest[k].get("doi"))
    out = ["# Missing papers", "",
           f"{len(keys)} papers in the bib{' (' + scope + ')' if scope else ''} with neither a PDF "
           f"nor a converted markdown here; {with_doi} have a DOI "
           "(`corpus fetch unpaywall` and `corpus fetch oa-direct` try those).", "",
           "To tag a paper, put tags in parentheses before its key, as in "
           "`- (Closed access) (In book) key: …`, or remove them, then run "
           "`corpus annotate --sync` on this file: it saves the tags to the manifest "
           "and writes the list again. `corpus annotate KEY --note TEXT` sets the note "
           "shown after the dash.", ""]
    by_decade: dict[int | None, list[str]] = defaultdict(list)
    for k in keys:
        y = manifest[k].get("year")
        by_decade[(y // 10) * 10 if isinstance(y, int) else None].append(k)
    order = sorted((d for d in by_decade if d is not None), reverse=True)
    for decade in order + ([None] if None in by_decade else []):
        group = by_decade[decade]
        out += [f"## {f'{decade}s' if decade is not None else 'Unknown year'} ({len(group)})", ""]
        by_venue: dict[str, list[str]] = defaultdict(list)
        for k in group:
            by_venue[_venue(manifest[k])].append(k)
        unnamed = [v for v in (THESIS, NO_VENUE) if v in by_venue]
        named = sorted((v for v in by_venue if v not in unnamed),
                       key=lambda v: (-len(by_venue[v]), v.lower(), v))
        for venue in named + unnamed:
            ks = sorted(by_venue[venue], key=lambda k: (-(manifest[k].get("year") or 0), k))
            out += [f"### {venue} ({len(ks)})", ""] + [line(k, manifest[k], _shelf(books, k, manifest[k]))
                                                    for k in ks] + [""]
    record = {k: tags(manifest[k]) for k in sorted(keys) if tags(manifest[k])}
    out.append("<!-- corpus annotate: tags as written "
               + json.dumps(record, ensure_ascii=False, sort_keys=True) + " -->")
    return "\n".join(out) + "\n"
