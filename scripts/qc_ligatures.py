#!/usr/bin/env python3
# corpus-command: qc ligatures | letters lost with a ligature, by the width of its glyph ("fat" for flat, "Te" for The)
"""
Find words that lost a letter with a ligature, from the PDF rather than from a
word list.

Some PDFs hand back only the first letter of a ligature: "fl" as "f", "Th" as
"T". `corpus clean ligatures` repairs the results that are not words ("frst"),
but a lost letter often leaves another word, or a name it does not know: "fat"
(flat), "infection" (inflection), "Hofmann" (Hoffmann), "Teropoda". The PDF
still draws the whole ligature, so the box of its one character is wider than
the plain letter's in the same font: about 1.35 times a plain f for fl and fi,
1.5 for ft, 1.75 for ff, and more than 1.5 times a plain T for Th.

A word is reported when its f or T is that wide, the letter after it is not
one the ligature would have ended in, and the word as written is still in the
markdown. The reading is the commonest word with the missing letters put back
(corpus document frequency, or the wordfreq package in a small corpus); "?"
means none is known, usually a name: look at the page.

A wide letter alone proves nothing: some fonts have a wide T ("Tithonian"),
and a scan's boxes vary. So each font of a paper is judged by its words. One
that loses letters yields words that are hardly ever written so ("Te", "frst",
"refect") and never an ordinary word ("Table", "fossil") with the wide glyph.

It says nothing about a paper without a text layer. A paper that lost one or
two letters, in ordinary words only, can be missed.

Usage:
  corpus qc ligatures --key K [--key K2] | --keys-file F | --all
  corpus qc ligatures --keys-file F --list words.tsv    # key, word, reading, count, page
  corpus qc ligatures --apply words.tsv                 # after reading and editing the list

--apply replaces each whole word by its reading, in the markdown of its key
(and of nothing else). It refuses a reading that does more than insert
letters. Read the rows first, and look at the page for "?" and doubtful ones.
A word that the PDF also prints whole ("Tree analysis" beside "Tree vertebrae",
which is Three) is listed as a comment: correct those places by hand.
"""
from __future__ import annotations

import argparse
import ctypes
import re
import statistics
import sys
import unicodedata
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import pypdfium2 as pdfium

import clean_ligatures
from corpus.config import MD_DIR, PDF_DIR, SUPP_MD_DIR, SUPP_PDF_DIR
from corpus.io import atomic_write_text
from corpus.keys import add_key_args, keys_in, resolve_keys

LETTERS = "A-Za-zÀ-ÖØ-öø-ɏ"
WORD = re.compile(rf"[{LETTERS}]+")
PLAIN_F = {"of", "for", "from", "before", "if"}   # an f no ligature can start here
F_TAILS = ("l", "i", "f", "t", "fi", "fl", "ft")
F_WIDER = 1.2        # times the font's plain f
T_WIDER = 1.3        # times the font's narrowest T
WIDEST = 2.25        # wider than any ligature (ffi is about 2.1): a broken box
T_JOINED = 1.1       # width over height: a T this wide is a Th, or a wide font
SCATTER = 0.2        # spread of a font's plain letters above which it is a scan's
MANY = 20            # keys from which worker processes are worth starting

# Frequencies are in papers of the corpus, or scaled to about that (frequency_of).
ORDINARY = 20        # a word this common, with no reading, is whole as written
KNOWN = 3            # a reading this common is a word
NOT_WORDS = {"Te", "Tis", "Tey"}     # so common a loss that undamaged-looking papers have it
TELLING = 0.05       # written so this rarely, against its reading: a letter is lost
CONTRADICTED = 0.1   # share of ordinary words above which a font is only wide


def _font(page, index: int) -> str:
    name, flags = ctypes.create_string_buffer(200), ctypes.c_int()
    pdfium.raw.FPDFText_GetFontInfo(page, index, name, 200, flags)
    return name.value.decode("utf-8", "replace")


def _width(page, index: int) -> float | None:
    """Width over height of a character's box; None for a degenerate one."""
    left, bottom, right, top = page.get_charbox(index)
    ratio = (right - left) / (top - bottom) if top > bottom else None
    return ratio if ratio and ratio < 2.5 else None


def _steady(widths: list[float]) -> bool:
    """Do a font's plain letters have one width, as a born-digital font's do?"""
    if len(widths) < 3:
        return False
    cut = statistics.quantiles(widths, n=10)
    return cut[-1] - cut[0] <= SCATTER * statistics.median(widths)


def plain_width(widths: list[float], kind: str) -> float | None:
    """The width of a font's plain letter, from its f in PLAIN_F words or from
    every T. None when it has none that can be trusted; 0.0 for a font whose
    every T is wide, where only the words can tell."""
    if not widths:
        return None
    if kind == "f":
        return statistics.median(widths) if _steady(widths) else None
    if min(widths) >= T_JOINED:
        return 0.0
    return min(widths) if _steady([w for w in widths if w < T_JOINED]) else None


def times_wider(width: float, plain: float | None, kind: str) -> float | None:
    """How many times wider than the plain letter, or None if it is plain."""
    if plain is None or (kind == "T" and width < T_JOINED):
        return None
    if plain == 0.0:
        return 0.0
    ratio = width / plain
    return round(ratio, 2) if (F_WIDER if kind == "f" else T_WIDER) <= ratio <= WIDEST else None


def scan(path: Path) -> list[dict]:
    """The words of a PDF's text layer whose f or T is wide, one dict per font
    and letter: {word: {"at": index of the letter, "count", "page", "wider", "plain": how often
    the same word has the plain letter}}."""
    doc = pdfium.PdfDocument(path)
    plain, seen = defaultdict(list), defaultdict(list)
    for number in range(len(doc)):
        page = doc[number].get_textpage()
        size = page.count_chars()
        text = page.get_text_range(0, size) if size else ""
        if len(text) != size:     # a character outside the basic plane shifts the indexes
            text = "".join(chr(pdfium.raw.FPDFText_GetUnicode(page, i) or 32) for i in range(size))
        for match in WORD.finditer(text):
            word, start = match[0], match.start()
            if len(word) < 2 or ("f" not in word and word[0] != "T"):
                continue
            if word in PLAIN_F:
                i = start + word.index("f")
                font = _font(page, i)
                if len(plain["f", font]) < 40 and (w := _width(page, i)):
                    plain["f", font].append(w)
                continue
            for at, letter in enumerate(word):
                after = word[at + 1:at + 2]
                if letter == "T" and at == 0 and after != "h":
                    if w := _width(page, start):
                        font = _font(page, start)
                        plain["T", font].append(w)
                        if after.islower():
                            seen["T", font, word, at].append((w, number + 1))
                elif letter == "f" and after not in ("l", "i", "f", "t", "j", "ı") and word[at - 1:at] != "f":
                    if w := _width(page, start + at):
                        seen["f", _font(page, start + at), word, at].append((w, number + 1))
    fonts: dict[tuple, dict] = defaultdict(dict)
    base = {key: plain_width(widths, key[0]) for key, widths in plain.items()}
    narrow: Counter = Counter()
    for (kind, font, word, at), found in seen.items():
        own = base.get((kind, font))
        if own is None:      # nothing to compare with: neither wide nor plain
            continue
        wide = [(x, page) for w, page in found if (x := times_wider(w, own, kind)) is not None]
        narrow[word] += sum(own > 0 and w < 1.1 * own for w, _ in found)
        if wide:
            fonts[kind, font][word] = {"at": at, "count": len(wide), "page": wide[0][1], "wider": wide[0][0]}
    for words in fonts.values():
        for word, hit in words.items():
            hit["plain"] = narrow[word]
    return list(fonts.values())


def reading(word: str, at: int, frequency) -> tuple[str, float]:
    """The commonest word with a ligature's missing letters put back after the
    letter at `at`, and its frequency (0: none is known)."""
    tails = ("h",) if word[at] == "T" else F_TAILS
    whole = [word[:at + 1] + tail + word[at + 1:] for tail in tails]
    best = max(whole, key=frequency)
    known = frequency(best)
    return best, known if known >= KNOWN and known >= TELLING * frequency(word) else 0


def frequency_of(lexicon):
    """word -> how common it is, on the scale of papers in a large corpus."""
    if isinstance(lexicon, dict):
        return lambda word: max(lexicon.get(word, 0), lexicon.get(word.lower(), 0))
    return lambda word: ORDINARY * 10 ** (lexicon.z(word) - 3)     # Zipf 3 is one in a million


def losses(fonts: list[dict], text: str, frequency) -> list[dict]:
    """The scanned words still in the markdown, with their readings, from the
    fonts that lose letters."""
    here = Counter(WORD.findall(unicodedata.normalize("NFC", text)))
    rows: dict[str, dict] = {}
    for words in fonts:
        telling = whole = total = 0
        listed = []
        for word, hit in words.items():
            best, known = reading(word, hit["at"], frequency)
            total += hit["count"]
            if known and (word in NOT_WORDS or frequency(word) <= TELLING * known):
                telling += hit["count"]
            elif not known and frequency(word) >= ORDINARY:
                whole += hit["count"]
                continue
            if here[word] > hit.get("plain", 0):      # else only the whole ones are left
                listed.append({"word": word, "reading": best if known else "?", "count": here[word],
                               "page": hit["page"], "wider": hit["wider"], "plain": hit.get("plain", 0)})
        if telling and whole <= CONTRADICTED * total:
            rows.update((r["word"], r) for r in listed)
    return sorted(rows.values(), key=lambda r: (-r["count"], r["word"]))


def paths(key: str) -> tuple[Path, Path]:
    """The key's PDF and markdown; a supplement's stem works too."""
    if (MD_DIR / f"{key}.md").exists() or not (SUPP_MD_DIR / f"{key}.md").exists():
        return PDF_DIR / f"{key}.pdf", MD_DIR / f"{key}.md"
    return SUPP_PDF_DIR / f"{key}.pdf", SUPP_MD_DIR / f"{key}.md"


def _scan_key(key: str) -> tuple[str, list, str | None]:
    try:
        return key, scan(paths(key)[0]), None
    except Exception as error:      # one unreadable PDF must not end a run over the corpus
        return key, [], f"{type(error).__name__}: {error}"


def replace(text: str, words: dict[str, str]) -> tuple[str, Counter]:
    """`text` with each whole word of `words` replaced by its reading."""
    done: Counter = Counter()

    def one(match):
        if match[0] in words:
            done[match[0]] += 1
            return words[match[0]]
        return match[0]
    return WORD.sub(one, text), done


def only_inserts(word: str, whole: str) -> bool:
    letters = iter(whole)
    return len(whole) > len(word) and all(c in letters for c in word)


def apply(listing: Path) -> int:
    wanted: dict[str, dict[str, str]] = defaultdict(dict)
    for n, line in enumerate(listing.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip() or line.startswith("#"):
            continue
        key, word, whole = unicodedata.normalize("NFC", line).split("\t")[:3]
        if whole == "?":
            continue
        if not only_inserts(word, whole):
            print(f"error: line {n}: {word} -> {whole} does more than insert letters", file=sys.stderr)
            return 2
        wanted[key][word] = whole
    if missing := [key for key in wanted if not paths(key)[1].exists()]:
        print("error: no markdown for " + ", ".join(missing), file=sys.stderr)
        return 2
    total = 0
    for key, words in wanted.items():
        path = paths(key)[1]
        text, done = replace(path.read_text(encoding="utf-8"), words)
        if done:
            atomic_write_text(path, text)
        total += sum(done.values())
        print(f"{key}: {sum(done.values())} replaced"
              + (f"; not found: {', '.join(sorted(set(words) - set(done)))}" if set(words) - set(done) else ""))
    print(f"{total} words in {len(wanted)} papers. Re-index: corpus index")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    add_key_args(ap, all_=True, all_help="every converted paper and supplement with a PDF")
    ap.add_argument("--list", metavar="FILE", help="also write key, word, reading, count and page, tab-separated")
    ap.add_argument("--apply", metavar="FILE", help="replace the words of a reviewed list; scans nothing")
    ap.add_argument("--workers", type=int, default=6, help=f"processes, from {MANY} keys up (default 6)")
    args = ap.parse_args()
    if args.apply:
        return apply(Path(args.apply))
    keys = keys_in(MD_DIR, ".md") + keys_in(SUPP_MD_DIR, ".md") if args.all else resolve_keys(args)
    if not keys:
        ap.error("give --key, --keys-file, --all or --apply")
    keys = [k for k in keys if not k.endswith(".original")]
    ready = [k for k in keys if all(p.exists() for p in paths(k))]
    if not args.all:
        for key in sorted(set(keys) - set(ready)):
            print(f"{key}: no PDF or no markdown, not checked", file=sys.stderr)

    if len(ready) >= MANY and args.workers > 1:
        with ProcessPoolExecutor(args.workers) as pool:
            scanned = list(pool.map(_scan_key, ready, chunksize=4))
    else:
        scanned = [_scan_key(key) for key in ready]
    frequency = None
    lines, papers, words, failed = [], 0, 0, 0
    for key, found, error in scanned:
        if error:
            failed += 1
            print(f"{key}: not checked, {error}", file=sys.stderr)
        if not found:
            continue
        if frequency is None:
            frequency = frequency_of(clean_ligatures.choose_lexicon(MD_DIR))
        rows = losses(found, paths(key)[1].read_text(encoding="utf-8", errors="replace"), frequency)
        if not rows:
            continue
        papers += 1
        words += sum(r["count"] for r in rows)
        print(f"{key}: {sum(r['count'] for r in rows)} words")
        for r in rows:
            print(f"    {r['count']:4} {r['word']} -> {r['reading']}   p. {r['page']}"
                  + (f"   {r['wider']}x" if r["wider"] else "")
                  + (f"   (also whole, {r['plain']} times: correct by hand)" if r["plain"] else ""))
            lines.append(f"{'# also whole: ' if r['plain'] else ''}{key}\t{r['word']}\t{r['reading']}\t{r['count']}\t{r['page']}")
    print(f"{len(ready) - failed} papers checked: {words} words with lost letters in {papers}")
    if args.list:
        atomic_write_text(Path(args.list), "# key\tword\treading\tcount\tpage\n" + "\n".join(lines) + "\n")
        print(f"list: {args.list}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
