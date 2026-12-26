#!/usr/bin/env python3
# corpus-command: repair unreadable | restore symbols the text layer could not name (�): asterisks of a diagnosis, °, accents
"""
Restore the characters a PDF's text layer could not name, U+FFFD (�).

`corpus intake qc` flags a paper that has any. The page still draws each one,
and the PDF gives its font and box, so the few distinct glyphs of a paper can
be looked at once and filled in everywhere. Nothing is guessed: a wrong symbol
in a diagnosis is worse than a visible gap.

1. corpus repair unreadable --key K
   Groups the characters by font and box size, prints each group with its count
   and an example, and draws one of each, boxed in red, on a contact sheet.
   Writes .runtime/unreadable/K.png and K.json, the list to fill in.

2. Read the sheet and fill in "groups" in K.json:
     "*", "°", "~", "ft" ...   what the glyph is
     "accent"                  an accent drawn apart from its letter
     ""                        nothing: an icon, a stray mark
     "?"                       leave it as it is
   Several groups can be one glyph (it was printed at several sizes).

3. corpus repair unreadable --key K --readings .runtime/unreadable/K.json
   A dry run: what each character becomes. Accents are settled by the word, not
   by the glyph (acute, grave and caron look alike at that size), so the run
   lists every word that needs one. Fill those in under "words", as printed on
   the page, {"Neuquen": "Neuquén"}, and run it again.

4. The same with --apply. Then re-index: corpus index

The PDF's characters are matched to the markdown's page by page, by the text on
both sides; one that could be either of two readings is left and listed. In
links and e-mail addresses the character is an optional line break and is
deleted (also by step 4 alone, with no readings, for a paper with no others).
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import unicodedata
from collections import Counter, defaultdict
from pathlib import Path

import pypdfium2 as pdfium

from corpus import unreadable
from corpus.config import MD_DIR, PDF_DIR, RUNTIME, SUPP_MD_DIR, SUPP_PDF_DIR
from corpus.io import atomic_write_text
from corpus.keys import key_arg
from corpus.pages import write_markdown

OUT = RUNTIME / "unreadable"
ACCENT, SKIP = "accent", "?"
REACH = 8          # letters compared on each side
ENOUGH = 3         # letters that must agree for a match by context
LETTER = "A-Za-zÀ-ÖØ-öø-ɏ"
LINK_TARGET = re.compile(r"\]\((?:[^()\s]|\([^()\s]*\))*\)")


def paths(key: str) -> tuple[Path, Path]:
    if (MD_DIR / f"{key}.md").exists() or not (SUPP_MD_DIR / f"{key}.md").exists():
        return PDF_DIR / f"{key}.pdf", MD_DIR / f"{key}.md"
    return SUPP_PDF_DIR / f"{key}.pdf", SUPP_MD_DIR / f"{key}.md"


# ---- the PDF's side ---------------------------------------------------------

def scan(path: Path) -> list[dict]:
    """Every unreadable character of the text layer, in page order: its page
    (1-based), font, size, box and the text on both sides."""
    import ctypes
    raw, doc, out = pdfium.raw, pdfium.PdfDocument(path), []
    for number in range(len(doc)):
        page = doc[number].get_textpage()
        codes = [raw.FPDFText_GetUnicode(page, i) for i in range(page.count_chars())]
        text = "".join(chr(c) if 31 < c < 0x110000 else " " for c in codes)
        for i, code in enumerate(codes):
            if code != 0xFFFD:
                continue
            name, flags = ctypes.create_string_buffer(200), ctypes.c_int()
            raw.FPDFText_GetFontInfo(page, i, name, 200, flags)
            left, bottom, right, top = page.get_charbox(i)
            size = raw.FPDFText_GetFontSize(page, i) or 1
            out.append({"page": number + 1, "box": (left, bottom, right, top),
                        "font": re.sub(r"^[A-Z]{6}\+", "", name.value.decode("utf-8", "replace")),
                        "shape": (round((right - left) / size, 1), round((top - bottom) / size, 1)),
                        "before": text[max(0, i - 60):i], "after": text[i + 1:i + 61]})
    return out


def group(found: list[dict]) -> dict[str, list[dict]]:
    """The characters by font and box size, the largest group first: "1", "2"..."""
    by_glyph = defaultdict(list)
    for hit in found:
        by_glyph[hit["font"], hit["shape"]].append(hit)
    ranked = sorted(by_glyph.items(), key=lambda item: (-len(item[1]), item[0]))
    return {str(n): hits for n, (_, hits) in enumerate(ranked, 1)}


def sheet(pdf: Path, groups: dict[str, list[dict]], out: Path) -> None:
    """One example of each group, boxed in red on a crop of its page."""
    from PIL import Image, ImageDraw
    doc, cells, scale = pdfium.PdfDocument(pdf), [], 4
    for name, hits in groups.items():
        hit = max(hits, key=lambda h: h["box"][2] - h["box"][0])
        page = doc[hit["page"] - 1]
        width, height = page.get_size()
        x0, y0 = page.get_cropbox()[:2]
        left, bottom, right, top = (hit["box"][0] - x0, hit["box"][1] - y0, hit["box"][2] - x0, hit["box"][3] - y0)
        area = (max(0, left - 45), max(0, height - top - 9), min(width, right + 45), min(height, height - bottom + 9))
        if area[2] - area[0] < 1 or area[3] - area[1] < 1:
            continue
        crop = page.render(scale=scale).to_pil().convert("RGB").crop([int(v * scale) for v in area])
        ImageDraw.Draw(crop).rectangle(
            [(left - area[0]) * scale - 3, (height - top - area[1]) * scale - 3,
             (right - area[0]) * scale + 3, (height - bottom - area[1]) * scale + 3], outline="red", width=2)
        crop.thumbnail((380, 120))
        cells.append((f"{name}: {len(hits)} times, p. {hit['page']}", crop))
    columns, wide, high = 3, 400, 145
    image = Image.new("RGB", (columns * wide, high * ((len(cells) + columns - 1) // columns) or 1), "white")
    draw = ImageDraw.Draw(image)
    for n, (label, crop) in enumerate(cells):
        x, y = wide * (n % columns) + 5, high * (n // columns)
        draw.text((x, y + 2), label, fill="blue")
        image.paste(crop, (x, y + 18))
    out.parent.mkdir(parents=True, exist_ok=True)
    image.save(out)


# ---- matching the two -------------------------------------------------------

def _plain(text: str) -> str:
    """Letters, digits and unreadable characters only (two marks side by side
    are told apart by each other), without accents or markup."""
    text = LINK_TARGET.sub("]", text)
    text = re.sub(r"<[^<>]*>", "", text)
    return "".join(c for c in unicodedata.normalize("NFD", text).lower() if c.isalnum() or c == unreadable.CHAR)


def _agree(a: str, b: str) -> int:
    n = 0
    for x, y in zip(a, b):
        if x != y:
            break
        n += 1
    return min(n, REACH)


def _likeness(md: tuple[str, str], hit: dict) -> int:
    before, after = _plain(hit["before"]), _plain(hit["after"])
    return _agree(md[0][::-1], before[::-1]) + _agree(md[1], after)


def match(text: str, groups: dict[str, list[dict]], readings: dict[str, str]) -> list[tuple[re.Match, str]]:
    """Each unreadable run of the markdown with its reading, or SKIP when the
    PDF's characters on that page leave it open."""
    pages = defaultdict(list)
    for name, hits in groups.items():
        for hit in hits:
            pages[hit["page"]].append((readings.get(name, SKIP), hit))
    out = []
    for run in unreadable.in_text(text):
        candidates = pages.get(unreadable.page_at(text, run.start()), [])
        choices = {reading for reading, _ in candidates}
        if len(choices) == 1:
            out.append((run, choices.pop()))
            continue
        sides = _plain(text[max(0, run.start() - 300):run.start()]), _plain(text[run.end():run.end() + 300])
        score: dict[str, int] = defaultdict(int)
        for reading, hit in candidates:
            score[reading] = max(score[reading], _likeness(sides, hit))
        ranked = sorted(score.items(), key=lambda item: -item[1])
        clear = ranked and ranked[0][1] >= ENOUGH and (len(ranked) == 1 or ranked[0][1] > ranked[1][1])
        out.append((run, ranked[0][0] if clear else SKIP))
    return out


# ---- accents ----------------------------------------------------------------

def _bare(word: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", word.replace("ı", "i")) if not unicodedata.combining(c))


def accent(text: str, start: int, end: int, words: dict[str, str]) -> tuple[int, int, str] | None:
    """(start, end, replacement) for one lost accent, or None when no word
    beside it is in `words`. The mark stands inside its word ("Neuqu�en",
    "Marq � uez", "**Neuqu**�**en**") or, in reference lists, behind it
    ("Gonzalez � Riga", "Kundrat, � M.", "[Perez](...) �")."""
    before, after = text[max(0, start - 200):start], text[end:end + 80]
    left = re.search(rf"([{LETTER}]+)(\*{{0,2}} ?)$", before)
    right = re.match(rf"( ?\[?\*{{0,2}})([{LETTER}]+)", after)
    if left and right:
        whole = words.get(_bare(left[1] + right[2]))
        if whole and not (_bare(left[1]) in words and " " in right[1]):
            return start - len(left[0]), end + right.end(), ("[" if "[" in right[1] else "") + whole
    behind = re.search(rf"([{LETTER}]+(?:-[{LETTER}]+)*)([\]*,.:;)]*(?:\((?:[^()\s]|\([^()\s]*\))*\))?[)*,.:;]*)( ?)$", before)
    if behind and "-" in behind[1] and _bare(behind[1]) not in words:       # the last part alone
        behind = re.search(re.escape(behind[1].rsplit("-", 1)[1]).join(["(", ")"]) + r"(\S*?)( ?)$", before)
    if behind and _bare(behind[1]) in words:
        whole, tail = words[_bare(behind[1])], behind[2]
        reopened = re.match(r"(\*{1,2})?( )(\*{1,2})", after)
        if tail in ("*", "**") and reopened and reopened[3] == tail:      # *Rincon*� *de
            return start - len(behind[0]), end + reopened.end(), whole + " "
        space = behind[3] if after[:1] not in (" ", ",", ".", "") else ""
        if re.match(r" [,.;)]", after):       # "Baldor � , F."
            end += 1
        return start - len(behind[0]), end, whole + tail + space
    if right and _bare(right[2]) in words:
        return start, end + right.end(), right[1].lstrip() + words[_bare(right[2])]
    return None


def accented_word(text: str, start: int, end: int) -> str:
    """The bare spelling most likely meant, for the list to fill in."""
    before, after = text[max(0, start - 200):start], text[end:end + 60]
    left = re.search(rf"([{LETTER}]+)\*{{0,2}}$", before)
    right = re.match(rf"\*{{0,2}}([{LETTER}]+)", after)
    if left and right:
        return _bare(left[1] + right[1])
    last = re.findall(rf"[{LETTER}]+(?:-[{LETTER}]+)*", LINK_TARGET.sub("]", before))
    return _bare(last[-1]) if last else "?"


# ---- applying ---------------------------------------------------------------

def restore(text: str, groups: dict[str, list[dict]], readings: dict[str, str],
            words: dict[str, str]) -> tuple[str, list[tuple[str, str]], list[str], Counter]:
    """(new text, [(context, what was put there)], contexts left open, words
    that need a spelling)."""
    words = {_bare(k): v for k, v in words.items() if v and v != SKIP}
    done, left, wanted = [], [], Counter()
    for run, reading in reversed(match(text, groups, readings)):      # from the end: positions stay good
        start, end = run.span()
        context = unreadable.around(text, start, end)
        if reading == SKIP:
            left.append(context)
            continue
        if reading == ACCENT:
            change = accent(text, start, end, words)
            if change is None:
                wanted[accented_word(text, start, end)] += 1
                left.append(context)
                continue
            start, end, new = change
        else:
            new = reading.replace("*", "\\*") * (end - start)
        done.append((context, new))
        text = text[:start] + new + text[end:]
    return text, done[::-1], left[::-1], wanted


def survey(key: str, pdf: Path, text: str) -> int:
    runs = unreadable.in_text(text)
    links = unreadable.clean_addresses(text)[1]
    if not runs:
        print(f"{key}: none in the text" + (f"; {links} in addresses (--apply deletes them)" if links else ""))
        return 0
    groups = group(scan(pdf))
    print(f"{key}: {len(runs)} in the text" + (f", {links} more in addresses" if links else ""))
    for name, hits in groups.items():
        hit = hits[0]
        print(f"  group {name}: {len(hits)} times, {hit['font'] or 'no font name'}, p. {hit['page']}: "
              f"{' '.join((hit['before'][-25:] + unreadable.CHAR + hit['after'][:25]).split())}")
    here = Counter(unreadable.page_at(text, r.start()) for r in runs)
    more = {page: n - here[page] for page, n in Counter(h["page"] for hits in groups.values() for h in hits).items()
            if n > here[page]}
    if more:
        print("  the PDF has more of them than the markdown on p. "
              + ", ".join(f"{page} ({n})" for page, n in sorted(more.items()))
              + ": lost in conversion, or repaired already; compare those pages")
    if not groups:
        print("  the PDF's text layer has none: they come from the converter; look at the pages")
        return 1
    sheet(pdf, groups, OUT / f"{key}.png")
    form = OUT / f"{key}.json"
    if form.exists():
        print(f"  kept {form} as it is")
    else:
        atomic_write_text(form, json.dumps({"groups": {name: SKIP for name in groups}, "words": {}},
                                           ensure_ascii=False, indent=1) + "\n")
    print(f"  look at {OUT / f'{key}.png'}\n  fill in {form}")
    return 1


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--key", type=key_arg, required=True, help="citation key, or a supplement's {key}-{name}")
    ap.add_argument("--readings", metavar="FILE", help="the filled-in list")
    ap.add_argument("--apply", action="store_true", help="write the markdown")
    args = ap.parse_args()
    pdf, md = paths(args.key)
    if not md.exists() or not pdf.exists():
        ap.error(f"{args.key}: no {'markdown' if not md.exists() else 'PDF'}")
    old = md.read_text(encoding="utf-8")
    if not args.readings and not args.apply:
        return survey(args.key, pdf, old)

    text, left, wanted = old, [], Counter()
    if args.readings:
        form = json.loads(Path(args.readings).read_text(encoding="utf-8"))
        groups = group(scan(pdf))
        if unknown := set(form.get("groups", {})) - set(groups):
            ap.error(f"{args.readings}: no group {', '.join(sorted(unknown))} in this PDF")
        text, done, left, wanted = restore(old, groups, form.get("groups", {}), form.get("words", {}))
        for context, new in done:
            print(f"  {context}   ->   {new or '(deleted)'}")
        for context in left:
            print(f"  LEFT: {context}")
        if wanted:
            print("  words that need their accent, as printed: "
                  + json.dumps({word: SKIP for word in sorted(wanted)}, ensure_ascii=False))
        print(f"{args.key}: {len(done)} restored, {len(left)} left")
    text, links = unreadable.clean_addresses(text)
    if links:
        print(f"{args.key}: {links} deleted from addresses")
    if args.apply and text != old:
        if not write_markdown(md, text, old):
            return 2
        print("written. Re-index: corpus index")
    elif text != old:
        print("dry run: --apply writes the markdown")
    return 1 if left else 0


if __name__ == "__main__":
    sys.exit(main())
