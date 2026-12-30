#!/usr/bin/env python3
# corpus-command: intake qc | flag stubs, image-only and dropped pages in a converted batch, by text per page
"""
Bytes-per-page sanity check on a batch of just-converted keys, plus
flagging of likely image-only stubs and T&F cover-stub patterns. Run
after marker (or vision OCR) has produced markdown to triage which keys
need an OCR escalation.

Triage rules (from docs/notes/conversion.md, "Stub markdown"):

  - 0 KB or <200 B/page over >10 pages → image-only scan
    (set conversion.vision_ocr_needed=True and run convert_vision.py)
  - <1000 B/page but page count plausibly real for a short paper →
    eyeball the markdown body. Could be a genuinely-short 1900s paper,
    a T&F cover-boilerplate stub, or marker CID-garbage. Searches for
    T&F-stub markers ("PLEASE SCROLL DOWN FOR ARTICLE", "Informa Ltd",
    "Mortimer Street") and reports any hits.
  - >=1000 B/page → looks healthy, no flag.
  - any unreadable character (U+FFFD, �) outside links and e-mail addresses →
    `unreadable`: a symbol the page prints and the text layer could not name,
    often the asterisk that marks an autapomorphy. One is enough.
    Restore them with `corpus repair unreadable --key KEY`.
  - a number beside which the PDF's text layer has a control code (\\x03 for a
    minus) and the markdown has no sign → `lost_symbols`: −27.6 converted to
    27.6, 29°06′ to 2906. `corpus repair symbols --key KEY` restores what it can
    place, which leaves out most tables; when the numbers matter, or many are
    lost, read the paper by vision (convert_vision.py --key KEY --force).
  - a table on a page printed sideways that was not read upright →
    `sideways_tables`: reads of a sideways page slip rows of numbers, and the
    table judge used to agree with them. Vision conversions turn such pages by
    themselves; for marker's, `corpus repair table-pages --key KEY --pages N`
    reads them upright.
  - a table caption with no table on its page or the pages beside it →
    `missing_tables`: marker can keep the caption and drop the table, which
    `qc tables` cannot see, since it judges only the tables that are there.
    Look at the page: a table kept as a plain list is flagged too, and is fine.
  - in a vision conversion, a page that opens with a heading while the page
    before stops in the middle of a sentence → `skipped_top`: the read may have
    started at a title halfway down the page and left out what stands above it
    (zan2005a p. 10). Look at the page: most are a figure, a table or a new
    chapter set between the two halves of the sentence, and are fine.
  - in a marker conversion, a paragraph, caption or table the PDF prints and
    the markdown lacks → `dropped_text`, with the page and how each gap begins
    (`corpus qc dropped-text` lists them all). Look at the page: a neighbouring
    article or a figure's lettering is no loss. Otherwise
    `corpus repair table-pages --key KEY --pages N`.

Examples:

  scripts/intake_qc.py KEY [KEY ...]
  scripts/intake_qc.py --keys-file /tmp/intake_keys.txt
  scripts/intake_qc.py --json    # machine-readable
"""
from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass, asdict
from corpus import dropped_text, lost_symbols, page_joins, unreadable
from corpus.config import MD_DIR
from corpus.manifest import load as manifest_load
from corpus.keys import read_keys_file
from corpus.keys import key_arg
from corpus.pages import text_size as md_text_size

TF_STUB_MARKERS = [
    "PLEASE SCROLL DOWN FOR ARTICLE",
    "Informa Ltd",
    "Mortimer Street",
    "This article was downloaded by",
]


@dataclass
class QcRow:
    key: str
    pages: int
    md_kb: float
    bpp: float
    tool: str | None
    flag: str           # "ok" | "image_only" | "likely_stub" | "tf_cover_stub" | "dropped_pages" | "unreadable" | "lost_symbols" | "sideways_tables" | "missing_tables" | "skipped_top" | "dropped_text"
    note: str


def load_keys(args) -> list[str]:
    keys: list[str] = list(args.keys or [])
    if args.keys_file:
        keys.extend(read_keys_file(args.keys_file))
    if not keys:
        print("error: no keys given (positional or --keys-file)", file=sys.stderr)
        sys.exit(2)
    seen: set[str] = set()
    out: list[str] = []
    for k in keys:
        if k not in seen:
            seen.add(k)
            out.append(k)
    return out


def dropped_pages(key: str, *, layer_min: int = 1500, share: float = 0.10) -> list[int]:
    """PDF pages whose text layer holds layer_min or more characters while the
    markdown filed under that page holds under `share` of that: pages marker
    dropped (reeside1924a lost fifteen text pages this way, with a normal
    bytes-per-page figure overall). A figure page has a short layer of labels
    and stays under layer_min."""
    import pypdfium2 as pdfium

    from corpus.config import PDF_DIR
    from corpus.pages import MARKER
    pdf, md = PDF_DIR / f"{key}.pdf", MD_DIR / f"{key}.md"
    if not pdf.is_file() or not md.is_file():
        return []
    text = md.read_text(encoding="utf-8", errors="replace")
    marks = [(m.end(), int(m.group(1))) for m in MARKER.finditer(text)]
    if not marks:
        return []
    held = {page: len(text[a:(marks[i + 1][0] if i + 1 < len(marks) else len(text))].strip())
            for i, (a, page) in enumerate(marks)}
    doc = pdfium.PdfDocument(str(pdf))
    try:
        out = []
        for index in range(len(doc)):
            layer = len(doc[index].get_textpage().get_text_bounded().strip())
            if layer >= layer_min and held.get(index + 1, 0) < share * layer:
                out.append(index + 1)
        return out
    finally:
        doc.close()


def unreadable_note(text: str, *, shown: int = 3) -> str:
    """How many unreadable characters the text has, on which pages, and the
    first few in context; "" for none."""
    runs = unreadable.in_text(text)
    if not runs:
        return ""
    pages = list(dict.fromkeys(unreadable.page_at(text, r.start()) for r in runs))
    where = ", ".join(str(p) for p in pages[:12] if p) + (" ..." if len(pages) > 12 else "")
    examples = " | ".join(unreadable.around(text, *r.span()) for r in runs[:shown])
    return f"{len(runs)} unreadable character(s) (�)" + (f" on p. {where}" if where else "") + f": {examples}"


def lost_note(key: str, *, shown: int = 4) -> str:
    """How many numbers lost the sign the PDF has beside them, on which pages,
    and the first few ("?" where the sign was); "" when none."""
    from corpus.config import PDF_DIR
    pdf, md = PDF_DIR / f"{key}.pdf", MD_DIR / f"{key}.md"
    if not pdf.is_file() or not md.is_file():
        return ""
    original = MD_DIR / f"{key}.original.md"           # a translation: what was read from the page
    text = (original if original.is_file() else md).read_text(encoding="utf-8", errors="replace")
    lost = lost_symbols.lost(pdf, text)
    if not lost:
        return ""
    where = ", ".join(map(str, list(lost)[:12])) + (" ..." if len(lost) > 12 else "")
    examples = ", ".join([n for numbers in lost.values() for n in numbers][:shown])
    return f"{sum(map(len, lost.values()))} number(s) lost a sign the PDF prints, on p. {where}: {examples}"


def sideways_tables(key: str, turned: set[int]) -> list[int]:
    """Pages printed sideways that hold a table and are not in `turned`, the
    pages known to have been read upright."""
    import pypdfium2 as pdfium

    from corpus import tables
    from corpus.config import PDF_DIR
    from corpus.pdf.render import page_turn
    pdf, md = PDF_DIR / f"{key}.pdf", MD_DIR / f"{key}.md"
    if not pdf.is_file() or not md.is_file():
        return []
    original = MD_DIR / f"{key}.original.md"           # a translation: what was read from the page
    text = (original if original.is_file() else md).read_text(encoding="utf-8", errors="replace")
    pages = sorted({t["page"] for t in tables.find(text) if t["page"]} - turned)
    if not pages:
        return []
    doc = pdfium.PdfDocument(str(pdf))
    try:
        return [n for n in pages if n <= len(doc) and page_turn(doc, n - 1)]
    finally:
        doc.close()


def missing_tables_note(key: str) -> str:
    """The table captions with no table near them, with their pages; "" for none."""
    from corpus import tables
    original, md = MD_DIR / f"{key}.original.md", MD_DIR / f"{key}.md"
    text = (original if original.is_file() else md).read_text(encoding="utf-8", errors="replace")
    missing = tables.without_table(text)
    if not missing:
        return ""
    return (f"{len(missing)} table caption(s) with no table: "
            + ", ".join(f"{number} (p. {page})" for number, page in missing[:12]) + (" ..." if len(missing) > 12 else ""))


def skipped_tops(key: str) -> list[int]:
    """Pages whose vision read may have left out the top (corpus.page_joins)."""
    from corpus.config import PDF_DIR
    original, md = MD_DIR / f"{key}.original.md", MD_DIR / f"{key}.md"
    text = (original if original.is_file() else md).read_text(encoding="utf-8", errors="replace")
    return page_joins.skipped_tops(text, PDF_DIR / f"{key}.pdf")


def dropped_text_note(key: str, *, shown: int = 6) -> str:
    """The pages where a paragraph, caption or table the PDF prints is not in
    the markdown (corpus.dropped_text), and how each gap begins; "" for none."""
    from corpus.config import PDF_DIR
    pdf, original, md = PDF_DIR / f"{key}.pdf", MD_DIR / f"{key}.original.md", MD_DIR / f"{key}.md"
    if not pdf.is_file():
        return ""
    text = (original if original.is_file() else md).read_text(encoding="utf-8", errors="replace")
    gaps = [g for g in dropped_text.in_paper(pdf, text) if g.kind in ("text", "caption")]
    if not gaps:
        return ""
    return (f"{len(gaps)} passage(s) the PDF prints and the markdown lacks: "
            + "; ".join(f"p. {g.page}, {g.words} words: \"{g.text[:50]}...\"" for g in gaps[:shown])
            + (" ..." if len(gaps) > shown else ""))


def qc_one(key: str, manifest: dict) -> QcRow:
    entry = manifest.get(key, {}) or {}
    conv = entry.get("conversion") or {}
    tool = conv.get("tool")
    pages = conv.get("page_count") or 0
    md = MD_DIR / f"{key}.md"
    sz = md_text_size(md)          # page markers are not text
    bpp = (sz / pages) if pages else 0.0

    flag = "ok"
    notes: list[str] = []

    if not md.exists():
        flag = "image_only"
        notes.append("no markdown")
    elif sz == 0:
        flag = "image_only"
        notes.append("0-byte markdown — image-only scan likely")
    elif pages > 10 and bpp < 200:
        flag = "image_only"
        notes.append(f"{bpp:.0f} B/page over {pages} pages — image-only scan likely")
    elif bpp < 1000 and pages > 1:
        # Inspect the body for T&F cover-stub markers
        try:
            sample = md.read_text(errors="replace", encoding="utf-8")[:6000]
        except OSError:
            sample = ""
        hits = [m for m in TF_STUB_MARKERS if m in sample]
        if hits:
            flag = "tf_cover_stub"
            notes.append(f"T&F cover-stub markers present: {', '.join(hits)}")
        else:
            flag = "likely_stub"
            notes.append(f"low B/page ({bpp:.0f}) — eyeball the body before declaring ok")

    if flag == "ok" and tool == "marker":
        lost = dropped_pages(key)
        if lost:
            flag = "dropped_pages"
            notes.append(f"{len(lost)} page(s) with text in the PDF and almost none in the markdown: "
                         + ", ".join(map(str, lost[:20])) + " — vision OCR the paper (or those pages)")

    if md.exists() and (note := unreadable_note(md.read_text(encoding="utf-8", errors="replace"))):
        notes.append(note)
        if flag == "ok":
            flag = "unreadable"

    if md.exists() and (note := lost_note(key)):
        notes.append(note)
        if flag == "ok":
            flag = "lost_symbols"
    if md.exists() and (across := sideways_tables(key, set(conv.get("turned_pages") or []))):
        notes.append(f"{len(across)} table page(s) printed sideways and not read upright: "
                     + ", ".join(map(str, across[:30])))
        if flag == "ok":
            flag = "sideways_tables"
    if md.exists() and (note := missing_tables_note(key)):
        notes.append(note)
        if flag == "ok":
            flag = "missing_tables"
    if md.exists() and tool == "claude-vision" and (tops := skipped_tops(key)):
        notes.append(f"{len(tops)} page(s) open with a heading while the page before stops mid-sentence: "
                     + ", ".join(map(str, tops[:20])) + (" ..." if len(tops) > 20 else ""))
        if flag == "ok":
            flag = "skipped_top"

    if md.exists() and str(tool).startswith("marker") and flag != "image_only" and (note := dropped_text_note(key)):
        notes.append(note)
        if flag == "ok":
            flag = "dropped_text"

    return QcRow(
        key=key, pages=pages, md_kb=sz / 1024.0, bpp=bpp,
        tool=tool, flag=flag, note="; ".join(notes),
    )


def print_table(rows: list[QcRow]) -> int:
    print(f"{'key':28s} {'tool':14s} {'pages':>5s} {'KB':>7s} {'B/p':>5s}  {'flag':15s}  {'note'}")
    print("-" * 90)
    nonok = 0
    for r in rows:
        if r.flag != "ok":
            nonok += 1
        print(f"{r.key:28s} {str(r.tool or '-'):14s} {r.pages:5d} {r.md_kb:7.1f} {r.bpp:5.0f}  {r.flag:15s}  {r.note}")
    if nonok:
        print()
        print(f"=== {nonok} key(s) flagged for follow-up ===")
        print("Recommended next step:")
        print("  for image_only / tf_cover_stub: rerun via /intake §7")
        print("  (set conversion.vision_ocr_needed=True; run convert_vision.py)")
        print("  or pass `--vision-ocr REASON` to scripts/intake_acquire.py upfront")
        if any("unreadable character" in r.note for r in rows):
            print("  for unreadable characters: corpus repair unreadable --key KEY")
        if any("lost a sign" in r.note for r in rows):
            print("  for lost signs: corpus repair symbols --key KEY; if this flag stays, corpus convert vision --key KEY --force")
        if any("printed sideways" in r.note for r in rows):
            print("  for tables printed sideways: corpus repair table-pages --key KEY --pages N,N")
        if any("caption(s) with no table" in r.note for r in rows):
            print("  for captions with no table: look at the page (corpus page image --key KEY --page N); if the table "
                  "is gone, corpus repair table-pages --key KEY --pages N,N")
        if any("the markdown lacks" in r.note for r in rows):
            print("  for a passage the markdown lacks: look at the page (corpus page image --key KEY --page N); if it is "
                  "not another article or a figure's lettering, corpus repair table-pages --key KEY --pages N,N")
        if any("stops mid-sentence" in r.note for r in rows):
            print("  for a page that may lack its top: look at it (corpus page image --key KEY --page N); if text above the "
                  "heading is missing, write it in from the image, in the page's cached read too")
    return nonok


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("keys", type=key_arg, nargs="*", help="citation keys to QC")
    ap.add_argument("--keys-file", help="file with one key per line (#-comments OK)")
    ap.add_argument("--json", action="store_true",
                    help="emit JSON to stdout instead of a table")
    args = ap.parse_args()
    keys = load_keys(args)
    manifest = manifest_load()

    rows = [qc_one(k, manifest) for k in keys]

    if args.json:
        json.dump([asdict(r) for r in rows], sys.stdout, indent=2)
        sys.stdout.write("\n")
        return 1 if any(r.flag != "ok" for r in rows) else 0
    return 1 if print_table(rows) else 0


if __name__ == "__main__":
    sys.exit(main())
