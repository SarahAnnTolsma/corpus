#!/usr/bin/env python3
# corpus-command: qc font-glyphs | symbol-font characters whose drawn shape is not the character the text layer gives ("2" drawn as a minus)
"""
Find characters a symbol font draws differently from what its text layer says.

A publisher's symbol font can hand back "2" for a minus sign, "," for < or "8"
for °. The text reads as a clean number and nothing looks lost ("69.1+/20.3
Ma" for 69.1 +/− 0.3 Ma). The names in the PDF agree with the wrong character,
so the only evidence is the shape the page draws. This compares that shape,
with no model: the ink inside the character's own box, and the box's height,
width and place on the line relative to the font size, against the same
measurements of the character claimed and of the symbols such fonts hold.

Only fonts that set no word in the paper are looked at. Each (font, character)
pair of those is one of:

  mapped     in TABLE of corpus.repair.symbol_letters: the repair handles it
  reviewed   in REVIEWED there: looked at, and right as it is or not repairable
  elsewhere  in a font another repair restores (dash, accents)
  agrees     the shape is that of the character claimed
  SUSPECT    the shape is a symbol's, and not the claimed character's

A SUSPECT pair is a question, not an answer: look at the crop (--crops), then
add the pair to TABLE (with the symbol printed) or to REVIEWED. Exit code 1
when a pair is suspect, so an intake cannot pass one unseen.

Needs numpy (the vision extra, or marker, installs it) and at least one of the
typefaces in FACES. In 240 papers macOS's own caught 204 of 206 known wrong
characters; DejaVu alone, as on most Linux systems, 196, with about a third
more false alarms (230 against 168).

Usage:
  corpus qc font-glyphs --key K [--key K2] | --keys-file F | --all
  corpus qc font-glyphs --keys-file F --crops DIR     # one labelled crop per suspect pair
  corpus qc font-glyphs --all --json out.json --jobs 4
"""
from __future__ import annotations

import argparse
import ctypes
import json
import re
import sys
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
from functools import lru_cache
from pathlib import Path

import numpy as np
import pypdfium2 as pdfium
import pypdfium2.raw as raw
from PIL import Image, ImageDraw, ImageFont

from corpus.config import MD_DIR, PDF_DIR
from corpus.keys import key_arg, key_from_path, read_keys_file
from corpus.repair.symbol_letters import REVIEWED, TABLE, family

SYMBOLS = "−=+±×÷°′″<>≤≥≪≫~≈≅≠µ·•†‡§©®%‰√∞∑ΔδΦΘαβγλσπχ→←↑↓♂♀()[]{}.,"
# characters that draw the same thing: one standing for another is no fault
SAME = [set(s) for s in ("-−–—‐‑－", "~∼～˜", "°◦º˚", "·⋅∙•●․", "′'’ʹ´", "″\"”", "‘`", "µμ", "∑Σ", "ΔΔ∆", "×✕", "<〈", ">〉",
                         "|∣", "/／", ".․", "≤⩽", "≥⩾", "(（", ")）", ",，", "φΦ", "ΘθΘ", "=＝")]
SAMPLES = 3           # instances of a pair measured
# A pair is suspect when a symbol is within NEAR of its shape and nearer than the
# claimed character by MARGIN. Set on the 1,209 (paper, font, character) cases of
# TABLE on 2026-12-26: these find 96%, and most of the rest are © signs.
NEAR, MARGIN = 0.55, 0.20
# fonts whose characters another repair restores
ELSEWHERE = {"AdvPS44A44B": "dash", "AdvP4C4E59": "accents", "AdvP4C4E5E": "accents"}
FACES = ("/System/Library/Fonts/Supplemental/STIXGeneral.otf",
         "/System/Library/Fonts/Supplemental/Times New Roman.ttf",
         "/System/Library/Fonts/Supplemental/Arial Unicode.ttf",
         "/usr/share/fonts/truetype/dejavu/DejaVuSerif.ttf",
         "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf")
WORD = re.compile(r"[^\W\d_]{3}")       # letters of any alphabet


def grid(ink: np.ndarray) -> np.ndarray:
    im = Image.fromarray((ink * 255).astype("uint8")).resize((24, 24), Image.BOX)
    return np.asarray(im, dtype=float) / 255


def trim(ink: np.ndarray):
    ys, xs = np.where(ink > 0.5)
    if not len(ys):
        return None
    return ink[ys.min():ys.max() + 1, xs.min():xs.max() + 1], (ys.min(), ys.max() + 1, xs.min(), xs.max() + 1)


@lru_cache(maxsize=None)
def reference(ch: str) -> list:
    """(shape, height, width, bottom) of `ch` in each face that has it, in ems."""
    out = []
    for path in FACES:
        if not Path(path).is_file():
            continue
        font = ImageFont.truetype(path, 200)
        if ch.strip() and font.getmask(ch).getbbox() is None:
            continue
        if ch != "\uffff" and bytes(font.getmask(ch)) == bytes(font.getmask("\uffff")):
            continue                                        # the face has no such glyph
        im = Image.new("L", (700, 600), 0)
        ImageDraw.Draw(im).text((200, 400), ch, fill=255, font=font, anchor="ls")
        t = trim(np.asarray(im) / 255)
        if t:
            ink, (y0, y1, x0, x1) = t
            out.append((grid(ink), (y1 - y0) / 200, (x1 - x0) / 200, (400 - y1) / 200))
    return out


def distance(glyph, ch: str) -> float:
    """0 for the same drawing; about 1 for an unrelated one."""
    shape, h, w, bottom = glyph
    best = 9.0
    for rs, rh, rw, rb in reference(ch):
        ink = float(np.abs(shape - rs).mean() / max(0.15, (shape.mean() + rs.mean()) / 2)) / 2
        size = abs(h - rh) + 0.6 * abs(w - rw) + 0.8 * abs(bottom - rb)
        best = min(best, 0.6 * ink + size)
    return best


def pairs(pdf_path: Path) -> dict:
    """{(family, character): {"count", "glyphs", "context", "page", "box"}} for the
    fonts of the PDF that set no word."""
    doc = pdfium.PdfDocument(str(pdf_path))
    seen, texty, found = {}, set(), defaultdict(lambda: {"count": 0, "at": []})
    try:
        for pno in range(len(doc)):
            page = doc[pno]
            tp = page.get_textpage()
            n = raw.FPDFText_CountChars(tp)
            run, last = "", None
            chars, box = [], None
            for i in range(n):
                code = raw.FPDFText_GetUnicode(tp, i)
                if raw.FPDFText_IsGenerated(tp, i) == 1:
                    chars.append((chr(code) if code else " ", None))
                    run = ""
                    continue
                buf = ctypes.create_string_buffer(256)
                flags = ctypes.c_int()
                raw.FPDFText_GetFontInfo(tp, i, buf, 256, ctypes.byref(flags))
                font = buf.value.decode("utf-8", "replace")
                ch = chr(code) if 32 <= code < 0x110000 and not 0xD800 <= code < 0xE000 else "\x00"
                # the letters of a ligature share one box: a joined fi is not a symbol
                l, rr, b, tt = (ctypes.c_double() for _ in range(4))
                raw.FPDFText_GetCharBox(tp, i, l, rr, b, tt)
                here = (round(l.value, 2), round(rr.value, 2), round(b.value, 2), font)
                if ch.isalpha() and here == box and chars:
                    chars[-1] = (chars[-1][0], None)
                    chars.append((ch, None))
                else:
                    chars.append((ch, font))
                box = here
                run = (run if font == last else "")[-2:] + ch
                last = font
                if WORD.search(run):
                    texty.add(font)
            seen[pno] = chars
            tp.close()
            page.close()
        for pno, chars in seen.items():
            text = "".join(c for c, _ in chars)
            for i, (ch, font) in enumerate(chars):
                if font and font not in texty and ch.strip() and ch != "\x00":
                    rec = found[(family(font), ch)]
                    rec["count"] += 1
                    if len(rec["at"]) < SAMPLES * 4:
                        rec["at"].append((pno, i, re.sub(r"\s+", " ", text[max(0, i - 25):i]) + "«" + ch + "»"
                                          + re.sub(r"\s+", " ", text[i + 1:i + 16])))
        for rec in found.values():
            rec["glyphs"], rec["crops"] = [], []
            for pno, i, ctx in rec["at"]:
                if len(rec["glyphs"]) >= SAMPLES:
                    break
                g = draw(doc, pno, i)
                if g:
                    rec["glyphs"].append(g)
                    rec["crops"].append((pno, i))
    finally:
        doc.close()
    return found


def origin(page) -> tuple[float, float]:
    """Where the shown page begins in the coordinates its characters use: a
    trimmed page (CropBox inside MediaBox) does not begin at 0, 0."""
    left, bottom, _, _ = page.get_bbox()
    return left, bottom


def draw(doc, pno: int, i: int):
    """The ink in character i's own box, with its size and place in ems."""
    page = doc[pno]
    tp = page.get_textpage()
    try:
        l, r, b, t = (ctypes.c_double() for _ in range(4))
        ox, oy = ctypes.c_double(), ctypes.c_double()
        m = raw.FS_MATRIX()
        if not raw.FPDFText_GetCharBox(tp, i, l, r, b, t) or not raw.FPDFText_GetCharOrigin(tp, i, ox, oy):
            return None
        raw.FPDFText_GetMatrix(tp, i, m)
        if abs(m.b) > 0.01 or abs(m.c) > abs(m.d) or m.d <= 0:      # turned or mirrored text
            return None
        size = raw.FPDFText_GetFontSize(tp, i) * abs(m.d)
        w, h = r.value - l.value, t.value - b.value
        if size <= 0 or w <= 0 or h <= 0 or w > 4 * size:
            return None
        scale = min(40.0, 160 / size)
        W, H = page.get_size()
        pad = 0.02 * size
        x, y = origin(page)
        if l.value < x or b.value < y or r.value > x + W or t.value > y + H:      # drawn off the page
            return None
        crop = (max(0, l.value - x - pad), max(0, b.value - y - pad),
                max(0, W + x - r.value - pad), max(0, H + y - t.value - pad))
        im = page.render(scale=scale, crop=crop, grayscale=True).to_numpy().squeeze()
        ink = trim(1 - im / 255.0)
        if ink is None:
            return None
        a, (y0, y1, x0, x1) = ink
        em = scale * size
        return grid(a), (y1 - y0) / em, (x1 - x0) / em, (max(y, b.value - pad) + (im.shape[0] - y1) / scale - oy.value) / size
    finally:
        tp.close()
        page.close()


def judge(rec: dict, ch: str):
    """(verdict, nearest symbol, distance to it, distance to the claimed character)."""
    if not rec["glyphs"]:
        return "not drawn", "", 9.0, 9.0
    own = float(np.median([distance(g, ch) for g in rec["glyphs"]]))
    same = next((s for s in SAME if ch in s), {ch})
    near, sym = min((float(np.median([distance(g, s) for g in rec["glyphs"]])), s) for s in SYMBOLS if s not in same)
    own = min([own] + [float(np.median([distance(g, s) for g in rec["glyphs"]])) for s in same if s != ch and reference(s)])
    suspect = near <= NEAR and own - near >= MARGIN
    return ("SUSPECT" if suspect else "agrees"), sym, near, own


def check(key: str) -> list[dict]:
    pdf = PDF_DIR / f"{key}.pdf"
    if not pdf.is_file():
        return []
    try:
        found = pairs(pdf)
    except Exception as error:                               # noqa: BLE001 - one bad PDF must not end the run
        return [{"key": key, "font": "", "char": "", "status": "error", "context": str(error)[:120], "count": 0}]
    out = []
    for (fam, ch), rec in sorted(found.items()):
        verdict, sym, near, own = judge(rec, ch)
        to = TABLE.get((fam, ch)) or (TABLE.get((fam[:-1], ch)) if fam.endswith("Pi") else None)
        status = "mapped" if to else "reviewed" if (fam, ch) in REVIEWED else "elsewhere" if fam in ELSEWHERE else verdict
        out.append({"key": key, "font": fam, "char": ch, "status": status, "shape": verdict, "looks_like": sym,
                    "near": round(near, 2), "own": round(own, 2), "count": rec["count"], "mapped_to": to,
                    "in_number": sum(in_number(a[2]) for a in rec["at"]), "context": next((a[2] for a in rec["at"] if in_number(a[2])),
                                                                                         rec["at"][0][2]), "at": rec["crops"][:1]})
    return out


def in_number(context: str) -> bool:
    """The character touches a digit: a date, a measurement, a coordinate."""
    return bool(re.search(r"\d\s?«|»\s?\d", context))


def crop_sheet(rows: list[dict], folder: Path) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    for n, row in enumerate(rows):
        if not row["at"]:
            continue
        pno, i = row["at"][0]
        doc = pdfium.PdfDocument(str(PDF_DIR / f"{row['key']}.pdf"))
        page = doc[pno]
        tp = page.get_textpage()
        l, r, b, t = (ctypes.c_double() for _ in range(4))
        raw.FPDFText_GetCharBox(tp, i, l, r, b, t)
        (W, H), (x, y) = page.get_size(), origin(page)
        crop = (max(0, l.value - x - 70), max(0, b.value - y - 8), max(0, W + x - r.value - 70), max(0, H + y - t.value - 8))
        page.render(scale=5, crop=crop).to_pil().save(folder / f"{n:03d}-{row['key']}-p{pno + 1}.png")
        tp.close()
        page.close()
        doc.close()


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--key", type=key_arg, action="append", default=[])
    ap.add_argument("--keys-file")
    ap.add_argument("--all", action="store_true", help="every key with a pdf and markdown")
    ap.add_argument("--json", help="write every pair, whatever its status")
    ap.add_argument("--crops", help="folder for one crop per suspect pair")
    ap.add_argument("--jobs", type=int, default=2)
    args = ap.parse_args()
    keys = list(args.key) + (read_keys_file(args.keys_file) if args.keys_file else [])
    if args.all:
        keys = sorted(key_from_path(p) for p in PDF_DIR.glob("*.pdf") if (MD_DIR / f"{key_from_path(p)}.md").exists())
    if not keys:
        ap.error("give --all, --key or --keys-file")
    if not reference("2"):
        sys.exit("no reference typeface found: add one to FACES")
    if len(keys) == 1 or args.jobs == 1:
        rows = [r for k in keys for r in check(k)]
    else:
        with ProcessPoolExecutor(args.jobs) as pool:
            rows = [r for got in pool.map(check, keys, chunksize=4) for r in got]
    if args.json:
        Path(args.json).write_text(json.dumps(rows, ensure_ascii=False, indent=0), encoding="utf-8")
    suspect = [r for r in rows if r["status"] == "SUSPECT"]
    groups = defaultdict(list)
    for r in suspect:
        groups[(r["font"], r["char"])].append(r)
    for (font, ch), rs in sorted(groups.items(), key=lambda g: -sum(r["count"] for r in g[1])):
        r = rs[0]
        print(f"  {font:<26} {ch!r:<6} looks like {r['looks_like']}  ({r['near']:.2f} against {r['own']:.2f})  "
              f"{sum(x['count'] for x in rs):>5} in {len(rs)} paper(s)  {r['key']}: {r['context']}")
    errors = [r for r in rows if r["status"] == "error"]
    print(f"{len(keys)} paper(s): {len(rows)} symbol-font pairs; "
          + ", ".join(f"{sum(r['status'] == s for r in rows)} {s}" for s in ("mapped", "reviewed", "elsewhere", "agrees", "SUSPECT", "not drawn", "error")))
    for r in errors:
        print(f"  could not read {r['key']}: {r['context']}")
    unseen = defaultdict(int)
    for r in rows:
        if r["status"] == "not drawn":
            unseen[f"{r['font'] or '(no name)'} {r['char']!r}"] += 1
    if unseen:
        print("no shape to compare (turned text, or a font that is not embedded), look by eye: "
              + ", ".join(sorted(unseen, key=lambda k: -unseen[k])[:30]))
    if args.crops:
        crop_sheet([rs[0] for rs in groups.values()], Path(args.crops))
    return 1 if suspect or errors else 0


if __name__ == "__main__":
    sys.exit(main())
