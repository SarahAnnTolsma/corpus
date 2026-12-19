#!/usr/bin/env python3
# corpus-command: convert doc | .doc/.docx -> markdown
"""
Convert .doc / .docx files (typically translator-supplied versions of
older papers) directly to Markdown via textutil + markdownify. macOS only:
textutil is a program of the system, run as a separate process.

Word for Macintosh 3-5 files (no OLE container; they begin with bytes
FE 32 to FE 37) go through libmwaw's mwaw2html instead (`brew install
libmwaw`). textutil reads their raw text stream, so a fast-saved file comes
out with its edits out of order (inserted words strung together, deleted
text kept) and ends in a dump of the formatting tables; libmwaw follows the
file's piece list.

These are text-only documents — no embedded images that need OCR — so
we skip the PDF + marker pipeline entirely and treat the .doc as the
canonical source.

Output:
  markdown/{key}.md          (the converted text)
  manifest.json updated with:
    acquisition: source=manual, pdf_path=pdfs/{key}.doc (note .doc ext)
    conversion: tool=textutil-markdownify, or libmwaw-markdownify for
    Word for Macintosh files

A Word SUPPLEMENT (`--stem {parent}-{name}`, the file in supplementary/)
is converted with its heading levels and given page markers. textutil's HTML
has no headings, but a heading style keeps its own font: paragraph classes in
a font family other than the body's are headings, their sizes largest first
being levels 1 to 3. A monospace family (Courier New and the like) is never
a heading: it holds a matrix or code, kept as a code block with its spacing
(butler2007a's character matrix). A Word file has no fixed pages, so a page marker goes at
each level 1 and level 2 heading and "page N" is the Nth such section; a note
at the top of the markdown says so. Dry run unless --apply.

Bold and italic runs that textutil splits around formatting spans are joined
before markdownify, which otherwise writes "**a****nalysi****s**"; emphasis
holding only white space is unwrapped, which markdownify would drop with its
space.

A table textutil does not recognise loses its cell boundaries in the HTML
(each block of rows becomes one paragraph), while its plain text keeps
Word's cell marks (\\x07). The supplement path reports such blocks with the
row widths that fit and refuses --apply; read the rows and pass
--cell-width W to rebuild the tables from the cell marks (W marks a row, the
row-end mark included). A row end and an empty cell are the same mark, so
every multiple of the true width fits as well, and a smaller width can fit
when a column is empty throughout (luo2014a Table 1: 9 and 18 fit; 18 is right).

Usage:
  ./.runtime/venv/bin/python scripts/convert_doc.py [--key K]... [--force]
  ./.runtime/venv/bin/python scripts/convert_doc.py --stem PARENT-NAME [--apply] [--cell-width W]
"""

from __future__ import annotations
import argparse
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

from markdownify import markdownify as md
from corpus.io import atomic_write_text
from corpus.config import PDF_DIR, MD_DIR
from corpus.manifest import commit as manifest_commit, load as manifest_load
from corpus.keys import key_from_path
from corpus.keys import key_arg

def find_doc_files() -> list[Path]:
    return sorted(list(PDF_DIR.glob("*.doc")) + list(PDF_DIR.glob("*.docx")))


def is_word_mac(doc_path: Path) -> bool:
    """Word for Macintosh 3.0-5.x: a bare file whose first byte is FE and
    second 32-37 (5.0 writes FE 37), not an OLE container (D0 CF) or a zip."""
    head = doc_path.read_bytes()[:2]
    return len(head) == 2 and head[0] == 0xFE and 0x32 <= head[1] <= 0x37


def converter(doc_path: Path) -> str:
    return "libmwaw" if is_word_mac(doc_path) else "textutil"


def program(name: str) -> str:
    """The converter program, or a plain refusal where it is not installed:
    textutil ships with macOS only; mwaw2html comes with libmwaw."""
    import shutil
    if not shutil.which(name):
        raise SystemExit(f"{name} is not installed: " + ("textutil is part of macOS; on another system convert the Word file "
                                                         "to PDF first and use `corpus convert marker`"
                                                         if name == "textutil" else "install libmwaw (`brew install libmwaw`)"))
    return name


RUN_SPLIT = re.compile(r"</(b|i|strong|em)>((?:\s*</span>|<span[^>]*>\s*)*)<\1>")
BLANK_RUN = re.compile(r"<(b|i|strong|em)>((?:\s|&nbsp;|<span[^>]*>|</span>)*)</\1>")


def join_runs(html: str) -> str:
    """Join a bold or italic element to the next one of the same kind when
    only formatting spans stand between them. textutil closes and reopens
    <b> around every run that changes another property, even inside a word
    (`<b>Phylogenetic </b><span class="s1"><b>a</b></span><b>nalysi</b>`), and
    markdownify then writes "**a****nalysi****s**", which the index reads as
    word fragments; a bold-italic name followed by bold punctuation becomes
    "***Taurovenator*****.**". Bold or italic holding only white space is
    unwrapped first: markdownify drops it, space and all ("Examples of<b> </b>
    convex" came out "Examples ofconvex")."""
    html = BLANK_RUN.sub(r"\2", html)
    while True:
        joined = RUN_SPLIT.sub(r"\2", html)
        if joined == html:
            return html
        html = joined


def doc_to_markdown(doc_path: Path) -> str:
    """textutil (or libmwaw for Word for Mac) → HTML (preserves italics +
    structure) → markdownify."""
    if is_word_mac(doc_path):
        cmd = [program("mwaw2html"), str(doc_path)]
    else:
        cmd = [program("textutil"), "-convert", "html", "-stdout", str(doc_path)]
    result = subprocess.run(cmd, capture_output=True, check=True, text=True)
    html = result.stdout
    if is_word_mac(doc_path):
        # mwaw2html puts each formatting run on its own source line; that
        # line break is markup whitespace, not text ("vol. </span>\n<span>63").
        html = re.sub(r">[ \t]*\n\s*<", "><", html)
    text = md(join_runs(HEAD.sub("", html)), heading_style="ATX", strip=["span", "div"])
    # textutil tends to insert lots of single-line breaks within paragraphs;
    # collapse blank-line runs and strip trailing whitespace per line.
    text = "\n".join(line.rstrip() for line in text.splitlines())
    text = re.sub(r"\n{3,}", "\n\n", text)
    # Strip leading binary/OLE cruft that textutil sometimes emits for old
    # .doc files. Find the first paragraph that looks like real prose: at
    # least 5 ASCII letters in a row, and >50% of chars in the line are
    # plain ASCII letters/digits/spaces/punctuation.
    lines = text.split("\n")
    keep_from = 0
    for i, line in enumerate(lines):
        if not line.strip():
            continue
        printable = sum(1 for c in line if ord(c) < 128 and (c.isalnum() or c in " .,;:'\"-()[]"))
        if (re.search(r"[A-Za-z]{5,}", line)
                and len(line) > 0
                and printable / len(line) > 0.5):
            keep_from = i
            break
    text = "\n".join(lines[keep_from:])
    return text.strip() + "\n"


CLASS = re.compile(r"p\.(p\d+) \{([^}]*)\}")
FONT = re.compile(r"font: ([\d.]+)px (?:'([^']+)'|([^;}]+))")
PARAGRAPH = re.compile(r'<p class="(p\d+)">(.*?)</p>', re.S)
HEAD = re.compile(r"<head>.*?</head>", re.S | re.I)    # its <title> is the file's title property, not text
MONOSPACE = re.compile(r"courier|mono|consolas|menlo|monaco|lucida console", re.I)


def class_fonts(html: str) -> dict[str, tuple[float, str]]:
    """textutil paragraph class -> (size in px, font family)."""
    fonts = {}
    for cls, css in CLASS.findall(html):
        m = FONT.search(css)
        if m:
            fonts[cls] = (float(m.group(1)), (m.group(2) or m.group(3)).strip())
    return fonts


def heading_classes(html: str) -> dict[str, int]:
    """textutil paragraph class -> heading level (1-3). The body family is
    the one holding most of the text; classes in another family are headings,
    except a monospace family."""
    fonts = {cls: font for cls, font in class_fonts(html).items() if not MONOSPACE.search(font[1])}
    weight: dict[str, int] = {}
    for cls, body in PARAGRAPH.findall(html):
        if cls in fonts:
            weight[fonts[cls][1]] = weight.get(fonts[cls][1], 0) + len(re.sub(r"<[^>]+>", "", body))
    if not weight:
        return {}
    body_family = max(weight, key=weight.get)
    sizes = sorted({size for size, family in fonts.values() if family != body_family}, reverse=True)[:3]
    return {cls: sizes.index(size) + 1 for cls, (size, family) in fonts.items()
            if family != body_family and size in sizes}


def sectioned_markdown(doc_path: Path) -> tuple[str, int, dict[int, int]]:
    """(markdown with headings and a page marker per level 1-2 heading,
    number of pages, headings found per level). textutil files only."""
    html = subprocess.run([program("textutil"), "-convert", "html", "-stdout", str(doc_path)],
                          capture_output=True, check=True, text=True).stdout
    return html_sections(html)


def html_sections(html: str) -> tuple[str, int, dict[int, int]]:
    """sectioned_markdown from textutil's HTML."""
    from corpus.pages import marker
    level = heading_classes(html)
    mono = {cls for cls, (_, family) in class_fonts(html).items() if MONOSPACE.search(family)}

    def heading(m: re.Match) -> str:
        if m.group(1) in mono:
            return f"<pre>{m.group(2)}</pre>"
        n = level.get(m.group(1))
        return f"<h{n}>{m.group(2)}</h{n}>" if n and re.sub(r"<[^>]+>|\s|&nbsp;", "", m.group(2)) else m.group(0)

    text = md(PARAGRAPH.sub(heading, join_runs(HEAD.sub("", html))), heading_style="ATX", strip=["span", "div"])
    lines = [line.rstrip() for line in text.splitlines()]
    counts: dict[int, int] = {}
    out, page = [marker(1), ""], 1
    for line in lines:
        m = re.match(r"(#{1,3}) (.*)", line)
        if m:
            # drop emphasis markup but keep a literal asterisk, which markdownify
            # escapes ("Yao1\*": the corresponding author); removing every *
            # left a bare backslash (yao2026z-supplemental, 2026-12-18)
            line = m.group(1) + " " + " ".join(re.sub(r"(?<!\\)\*", "", m.group(2)).split())
            counts[len(m.group(1))] = counts.get(len(m.group(1)), 0) + 1
            if len(m.group(1)) <= 2 and any(l.strip() for l in out[2:]):
                page += 1
                out += ["", marker(page), ""]
            out += [line, ""]
            continue
        out.append(line)
    note = ("[Converted from the Word file with its heading levels kept. The file has no fixed pages: a page "
            "marker is placed at each level 1 and level 2 heading, so \"page N\" here is the Nth such section, "
            f"{page} in all.]")
    body = re.sub(r"\n{3,}", "\n\n", "\n".join(out[:2] + [note, ""] + out[2:])).strip() + "\n"
    return body, page, counts


CELL = "\x07"   # Word's cell mark; the mark that ends a row is the same character


def plain_text(doc_path: Path) -> str:
    return subprocess.run([program("textutil"), "-convert", "txt", "-stdout", str(doc_path)],
                          capture_output=True, check=True, text=True).stdout


def cell_runs(plain: str) -> list[tuple[int, int]]:
    """(first, last) line numbers of each run of consecutive lines holding
    Word cell marks. Where textutil recognises a table its plain text has tabs
    and no cell marks, so cell marks mean a table it did not recognise: its
    HTML then runs each block of rows into one paragraph with the cell
    boundaries gone (luo2014a Table 1: 473 rows in ten cells)."""
    runs, start = [], None
    lines = plain.split("\n")
    for i, line in enumerate(lines + [""]):
        if CELL in line and start is None:
            start = i
        elif CELL not in line and start is not None:
            runs.append((start, i - 1))
            start = None
    return runs


def row_widths(tokens: list[str], limit: int = 60) -> list[int]:
    """Row widths W (cells per row, the row-end mark counted) at which every
    W-th mark closes an empty cell and nothing but blanks is left over. A row
    end and an empty cell are the same mark, so every multiple of the true
    width fits too, and so can a smaller width when a column is empty
    throughout: read the rows before choosing."""
    fits = []
    for w in range(2, min(limit, len(tokens)) + 1):
        rows = len(tokens) // w
        if rows >= 2 and all(not tokens[r * w + w - 1].strip() for r in range(rows)) \
                and not "".join(tokens[rows * w:]).strip():
            fits.append(w)
    return fits


def cell_markdown(plain: str, width: int) -> tuple[str, int]:
    """The plain text with each run of cell marks rebuilt as tables of
    `width` marks a row (markdown, rows rebuilt). The run's first row is the
    header, repeated after each label. A line break inside a row's first cell
    separates a label printed above the row (a sample heading, "Discordance
    large than 10%") from the cell; a line break inside another cell is a
    paragraph within it and becomes a space. Columns empty in every row,
    header included, are left out. Raises ValueError if a row does not end on
    an empty mark."""
    lines = plain.split("\n")
    runs = cell_runs(plain)
    out: list[str] = []
    n_rows = 0
    pos = 0
    esc = lambda c: " ".join(c.split()).replace("|", "\\|")
    for first, last in runs + [(len(lines), len(lines))]:
        para = [l.strip() for l in lines[pos:first]]
        out += [p for line in para for p in ([line, ""] if line else [])]
        if first >= len(lines):
            break
        tokens = "\n".join(lines[first:last + 1]).split(CELL)
        rows = len(tokens) // width
        bad = [r for r in range(rows) if tokens[r * width + width - 1].strip()]
        if bad or "".join(tokens[rows * width:]).strip() or rows < 1:
            raise ValueError(f"lines {first + 1}-{last + 1}: width {width} does not end every row on an empty mark "
                             f"(widths that do: {row_widths(tokens) or 'none'})")
        table: list[tuple[str | None, list[str]]] = []
        for r in range(rows):
            cells = tokens[r * width: r * width + width - 1]
            label = None
            if "\n" in cells[0]:
                label, cells[0] = cells[0].rsplit("\n", 1)
            table.append((label.strip() if label else None, [esc(c) for c in cells]))
        keep = [j for j in range(width - 1) if any(cells[j] for _, cells in table)]
        line = lambda cells: "| " + " | ".join(cells[j] for j in keep) + " |"
        rule = "|" + "---|" * len(keep)
        if table[0][0]:
            out += [f"**{esc(table[0][0])}**", ""]
        out += [line(table[0][1]), rule]
        for label, cells in table[1:]:
            if label:
                out += ["", f"**{esc(label)}**", "", line(table[0][1]), rule]
            out.append(line(cells))
            n_rows += 1
        out.append("")
        pos = last + 1
    return re.sub(r"\n{3,}", "\n\n", "\n".join(out)).strip() + "\n", n_rows


def convert_supplement(stem: str, apply: bool, cell_width: int | None = None) -> int:
    from corpus.manifest import update as manifest_update
    from corpus.supplementary import SUPP_MD_DIR, SUPP_PDF_DIR as SUPP_DIR, resolve_parent
    doc_path = next((SUPP_DIR / f"{stem}{ext}" for ext in (".doc", ".docx") if (SUPP_DIR / f"{stem}{ext}").is_file()), None)
    if doc_path is None:
        print(f"no supplementary/{stem}.doc or .docx")
        return 1
    parent = resolve_parent(stem, manifest_load(track=False).keys())
    if not parent:
        print(f"{stem}: no manifest key is a prefix of this name")
        return 1
    text, pages, counts = sectioned_markdown(doc_path)
    plain = doc_to_markdown(doc_path)
    letters = lambda t: len(re.sub(r"<!--.*?-->|\[Converted from the Word file[^\]]*\]|[#*\s]", "", t))
    print(f"{stem}: {len(text)} characters, {pages} sections as pages; headings by level {dict(sorted(counts.items()))}; "
          f"text apart from markup {letters(text)} (plain conversion {letters(plain)})")
    tool = "textutil-markdownify"
    notes = ("Word file converted with textutil -> markdownify, heading levels restored from the paragraph "
             "styles; a page marker at each level 1 and 2 heading (a page is a section, not a printed page).")
    raw = "" if is_word_mac(doc_path) else plain_text(doc_path)
    runs = cell_runs(raw)
    if runs and not cell_width:
        print(f"⚠  {raw.count(CELL)} Word table cells in {len(runs)} block(s) that textutil did not recognise as a "
              "table: the HTML runs their rows together with the cell boundaries gone.")
        for first, last in runs:
            tokens = "\n".join(raw.split("\n")[first:last + 1]).split(CELL)
            print(f"   lines {first + 1}-{last + 1}: {len(tokens) - 1} marks; row widths that fit: "
                  f"{row_widths(tokens) or 'none'}")
        print("   Read the rows (`textutil -convert txt -stdout FILE`, cells end in \\x07) and pass --cell-width W "
              "to rebuild the tables from the cell marks. A width that fits is not proof: every multiple of the "
              "true width fits, and so can a smaller one when a column is empty throughout.")
        if apply:
            print("not written: give --cell-width")
            return 1
    if cell_width:
        if not runs:
            print("--cell-width: no Word cell marks in the plain text; textutil read every table")
            return 1
        try:
            body, n_rows = cell_markdown(raw, cell_width)
        except ValueError as e:
            print(f"--cell-width {cell_width}: {e}")
            return 1
        text = ("<!-- page 1 -->\n\n[Converted from the Word file's plain text (textutil). Its tables were rebuilt "
                f"from the Word cell marks, {cell_width - 1} cells a row, because textutil's HTML ran their rows "
                "together; the first row of each table is its header, repeated after each label line. Columns "
                "empty throughout are left out. Italics and headings are not kept.]\n\n" + body)
        pages, tool = 1, "textutil-cells"
        notes = (f"Word file converted from textutil's plain text; tables rebuilt from the Word cell marks "
                 f"({cell_width - 1} cells a row, {n_rows} rows), because textutil's HTML ran their rows together.")
        print(f"rebuilt from the cell marks: {n_rows} rows of {cell_width - 1} cells")
    if not apply:
        print("dry run: --apply writes the markdown and the manifest record")
        return 0
    atomic_write_text(SUPP_MD_DIR / f"{stem}.md", text)

    def record(m):
        m[parent[0]].setdefault("supplementary", {})[parent[1]] = {
            "pdf_path": f"supplementary/{doc_path.name}",
            "markdown_path": f"markdown/supplementary/{stem}.md",
            "tool": tool,
            "page_count": pages,
            "converted_at": datetime.now(timezone.utc).isoformat(),
            "notes": notes,
        }
    manifest_update(record)
    print(f"wrote markdown/supplementary/{stem}.md")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--key", type=key_arg, action="append", default=[])
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--stem", help="a supplement, supplementary/{parent}-{name}.doc: headings and section page markers")
    ap.add_argument("--apply", action="store_true", help="with --stem: write (dry run otherwise)")
    ap.add_argument("--cell-width", type=int, metavar="W",
                    help="with --stem: rebuild tables textutil did not recognise from the Word cell marks, "
                         "W marks a row (the row-end mark included)")
    args = ap.parse_args()
    if args.stem:
        return convert_supplement(args.stem, args.apply, args.cell_width)

    docs = find_doc_files()
    if args.key:
        wanted = set(args.key)
        docs = [d for d in docs if key_from_path(d) in wanted]

    print(f"Found {len(docs)} .doc/.docx file(s)")
    if not docs:
        return 0

    manifest = manifest_load()
    now = datetime.now(timezone.utc).isoformat()
    n_ok = n_err = n_skip = 0

    for doc_path in docs:
        key = key_from_path(doc_path)
        md_path = MD_DIR / f"{key}.md"
        if not args.force and md_path.exists() and md_path.stat().st_size > 0:
            n_skip += 1
            print(f"  [skip] {key} (already converted)")
            continue
        if key not in manifest:
            print(f"  [skip] {key} not in manifest")
            n_skip += 1
            continue
        tool = converter(doc_path)
        try:
            text = doc_to_markdown(doc_path)
        except FileNotFoundError:
            print(f"  [err]  {key}: Word for Macintosh file; needs mwaw2html (brew install libmwaw)")
            n_err += 1
            continue
        except subprocess.CalledProcessError as e:
            print(f"  [err]  {key}: {tool} failed: {e.stderr or e}")
            n_err += 1
            continue
        atomic_write_text(md_path, text)
        # Keep what an earlier acquisition recorded (source, url, notes).
        acq = dict(manifest[key].get("acquisition") or {})
        acq.setdefault("source", "manual")
        acq.setdefault("url", None)
        acq["pdf_path"] = f"pdfs/{doc_path.name}"
        acq.setdefault("fetched_at", now)
        manifest[key]["acquisition"] = acq
        manifest[key]["conversion"] = {
            "tool": f"{tool}-markdownify",
            "markdown_path": f"markdown/{key}.md",
            "page_count": None,
            "converted_at": now,
            "notes": f"converted from {doc_path.suffix} via {tool} → HTML → markdownify",
        }
        n_ok += 1
        print(f"  [ok]   {key}: {len(text)} chars")

    manifest_commit(manifest)
    print(f"\nDone — ok={n_ok}, skip={n_skip}, err={n_err}")
    return 0 if n_err == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
