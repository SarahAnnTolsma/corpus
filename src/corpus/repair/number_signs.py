#!/usr/bin/env python3
"""Put back signs beside numbers that `corpus repair symbols` could not place.

A PDF can give a minus, ±, °, ′ or an en dash as a control code, which marker
drops: "0.0315 ± 0.00069" becomes "0.0315 0.00069", 257–300 becomes 257300.
`repair symbols` finds the place by the words on both sides, and a table cell or
a reference list gives it none. Here the numbers themselves are the anchor, on
their own page (`corpus.lost_symbols` finds the papers):

  pair    two numbers with the code between them, standing together in the
          markdown (29°06′24″, 45 ± 2, 257–300);
  before  a number with the code in front of it (−27.6, ~10), when every time
          the page prints that number it has the same sign there;
  after   the same for a sign behind the number (110°, 58*).

  around  otherwise, the letters and digits on both sides, markup left out,
          when they stand together in one place on the page (", 18(2), 161").

What a code stands for comes from the font's own glyph names (GLYPHS in
corpus.repair.symbols). A place that is not certain is left and counted:
another occurrence of the number without the sign, two signs for one number, a
glyph nobody has identified. A dash set apart from the number after it is a
table's empty cell ("183 – 470") and is never joined to it.

    corpus repair number-signs --key KEY             # dry run: every edit
    corpus repair number-signs --keys-file F --apply
"""
from __future__ import annotations

import re
from collections import Counter, defaultdict

from corpus.lost_symbols import CODE, NUMBER
from corpus.repair.symbols import GLYPHS, STAR, SYM, occurrences

DASHES = {"–", "−"}
BEHIND = {"°", "′", "″", "*", "†", "‡", "σ", "‰", "®"}               # signs that follow their number
SPACED = {"±", "×", "=", "+", "<", ">", "≤", "≥", "≈", "≪"}  # between two numbers, set with spaces
_PAGE = re.compile(r"<!-- page (\d+) -->")
_CELL = re.compile(r"</t[dhr]>|<t[dhr][^<>]*>|<br ?/?>", re.I)
_MARKUP = re.compile(r"<!--.*?-->|</?[a-zA-Z][^<>\n]*>|\]\([^()\s]*\)|!?\[|[*_\\]", re.S)
_SIGNED = r"(?:[^\w\s.,;:()\]|'\"“”‘’/]|[αβγδλμµρσφχΩ])"   # a Greek letter is a sign here, and a letter to \w
_END = rf"(?<![^\W\d_])(?<![\d.])({NUMBER})"
_WHOLE = r"(?<![\d.]){}(?!\d|[.,]\d)"


def plain(md: str, start: int, end: int) -> tuple[str, list[int]]:
    """md[start:end] without markup, one space for a run of them, "|" at every
    cell edge, and the offset in md of each character."""
    out, at, i = [], [], start
    while i < end:
        cell = _CELL.match(md, i, end)
        mark = None if cell else _MARKUP.match(md, i, end)
        if md.startswith("\\*", i):                        # a printed asterisk
            out.append("*")
            at.append(i)
            i += 2
        elif cell:
            out += [" ", "|", " "]
            at += [i] * 3
            i = cell.end()
        elif mark:
            i = mark.end()
        else:
            c = " " if md[i] in " \t\xa0" else md[i]
            if not (c == " " and out and out[-1] == " "):
                out.append(c)
                at.append(i)
            i += 1
    return "".join(out), at


def _occurrences(doc) -> dict[int, list[dict]]:
    """{page: codes beside numbers}, each with its sign and the numbers it touches."""
    pages = defaultdict(list)
    for o in occurrences(doc, doc.path):
        entry = GLYPHS.get((o["family"], o["name"])) if o["name"] else None
        sign = None if entry is None else "*" if entry[0] == STAR else entry[1] if entry[0] == SYM else None
        left, right = o["left"], o["right"]
        a, b = re.search(rf"{_END}( ?)$", left), re.match(rf"( ?)({NUMBER})", right)
        if not a and not b:
            continue
        if b and not a and re.search(r"[^\W\d_]$", left):            # "yr−1", "TTU P-9216"
            continue
        pages[o["page"]].append({
            "around": (_bare(left)[0][-24:], _bare(right)[0][:16]),
            "sign": sign, "a": a and a[1], "gap_a": bool(a and a[2]), "b": b and b[2], "gap_b": bool(b and b[1]),
            "chained": bool(b and re.match(CODE, right[b.end():]))})
    return pages


def _bare(text: str) -> tuple[str, list[int]]:
    """Letters and digits only, with each one's offset."""
    kept = [(c.lower(), i) for i, c in enumerate(text) if c.isalnum()]
    return "".join(c for c, _ in kept), [i for _, i in kept]


def _around(o: dict, body: str, at: list[int], text: str) -> tuple[int, int, str, str] | None:
    """The edit for one code by the text on both sides, or None."""
    left, right = o["around"]
    for lw, rw in ((24, 16), (16, 10), (12, 6), (8, 4)):
        a, b = left[-lw:], right[:rw]
        if len(a) < min(lw, 6) or len(b) < 2 or len(a) + len(b) < 10:
            continue
        hit = body.find(a + b)
        if hit < 0:
            continue
        if body.find(a + b, hit + 1) >= 0:
            return None
        lo, hi = at[hit + len(a) - 1] + 1, at[hit + len(a)]
        between = text[lo:hi]
        if between.strip(" "):                               # a sign, punctuation or a cell edge: not a bare gap
            return None
        sign, spaced = o["sign"], o["gap_a"] and o["gap_b"]
        new = f" {sign} " if sign in SPACED and (spaced or between) else "\\*" if sign == "*" else sign
        if sign not in SPACED and between and sign not in DASHES:
            new = new + " " if sign in BEHIND else " " + new
        return lo, hi, new, text[max(0, lo - 6):hi + 4]
    return None


def _pairs(found: list[dict]) -> Counter:
    """{(numbers, signs, spaced): times} of runs of numbers joined by codes."""
    runs, i = Counter(), 0
    while i < len(found):
        o = found[i]
        if not (o["a"] and o["b"]) or (o["sign"] in DASHES and (o["gap_a"] or o["gap_b"])):
            i += 1
            continue
        numbers, signs, spaced = [o["a"], o["b"]], [o["sign"]], o["gap_a"] and o["gap_b"]
        while o["chained"] and i + 1 < len(found) and found[i + 1]["a"] == o["b"] and found[i + 1]["b"] and not spaced:
            i += 1
            o = found[i]
            numbers.append(o["b"])
            signs.append(o["sign"])
        runs[tuple(numbers), tuple(signs), spaced] += 1
        i += 1
    return runs


def plan(layer: str, found: list[dict], text: str) -> tuple[list[tuple[int, int, str, str]], int]:
    """([(start, end, new, note)] in `text`, places left uncertain) for one page."""
    edits, left = _by_number(layer, found, text)
    done = {i for a, b, *_ in edits for i in range(a, b + 1)}
    body, at = _bare(text)
    for o in found:
        if left <= 0 or o["sign"] is None or "around" not in o:
            continue
        if o["sign"] in DASHES and (o["gap_a"] or o["gap_b"]):
            continue
        one = _around(o, body, at, text)
        if one and not done & set(range(one[0], one[1] + 1)):
            edits.append(one)
            done.update(range(one[0], one[1] + 1))
            left -= 1
    return edits, left


def _by_number(layer: str, found: list[dict], text: str) -> tuple[list[tuple[int, int, str, str]], int]:
    edits, taken, left = [], set(), 0
    runs = _pairs(found)
    meaning = defaultdict(set)
    for numbers, signs, _ in runs:
        meaning[numbers].add(signs)
    for (numbers, signs, spaced), times in runs.items():
        pattern = r"(?<![\d.])" + " ?".join(f"({re.escape(n)})" for n in numbers) + r"(?!\d|[.,]\d)"
        hits = list(re.finditer(pattern, text))
        if not hits:
            continue
        if None in signs or len(meaning[numbers]) > 1 or len(hits) > times or re.search(pattern, layer):
            left += len(hits)
            continue
        for hit in hits:
            for n, sign in enumerate(signs, 1):
                a, b = hit.end(n), hit.start(n + 1)
                new = f" {sign} " if spaced or (sign in SPACED and a != b) else sign
                edits.append((a, b, new, hit[0]))
            taken.update(range(hit.start(), hit.end()))
    for side in ("b", "a"):
        signs, times = defaultdict(set), Counter()
        for o in found:
            number = o[side]
            if not number or (side == "a") != (o["sign"] in BEHIND) and o["sign"] is not None:
                continue
            if side == "a" and o["gap_a"] or side == "b" and o["sign"] in DASHES and o["gap_b"]:
                continue
            if o["sign"] is None and (o["a"] and o["b"]):
                continue
            joined = o["sign"] in DASHES and o["a"] and not o["gap_a"]    # "1–135": a range, not −135
            signs[number].add(None if joined else o["sign"])
            times[number] += 1
        for number, which in signs.items():
            whole = _WHOLE.format(re.escape(number))
            bare = [h for h in re.finditer(whole, text) if h.start() not in taken and not (
                re.search(rf"{_SIGNED} ?$", text[max(0, h.start() - 2):h.start()]) if side == "b"
                else re.match(rf" ?{_SIGNED}", text[h.end():h.end() + 2]))]
            if not bare:
                continue
            everywhere = len(re.findall(whole, text))            # one too many: "1–33" run together, not 133
            if len(which) > 1 or None in which or not everywhere <= times[number] == len(re.findall(whole, layer)):
                left += min(len(bare), times[number])
                continue
            sign = next(iter(which))
            for h in bare:
                if side == "b" and re.search(rf"\|\s*{re.escape(sign)}\s*\|[\s|]*$", text[:h.start()][-30:]):
                    continue                             # it has a cell of its own: "| × | 4.7 |"
                if side == "a":
                    edits.append((h.end(), h.end(), "\\*" if sign == "*" else sign, h[0]))
                else:
                    after_number = re.search(r"\d ?$", text[max(0, h.start() - 2):h.start()])
                    edits.append((h.start(), h.start(), f"{sign} " if sign == "±" and after_number else sign, h[0]))
                taken.update(range(h.start(), h.end()))
    return edits, left


def repair(doc, md: str, key: str, *, quiet: bool = True) -> tuple[str, dict]:
    """The repaired markdown and {"applied", "left"} from an open PDF."""
    result = {"key": key, "applied": 0, "left": 0, "signs": Counter()}
    found = _occurrences(doc)
    marks = [(int(m[1]), m.end()) for m in _PAGE.finditer(md)]
    raw = []
    for n, (page, start) in enumerate(marks):
        if page not in found:
            continue
        end = md.find("<!-- page", start)
        text, at = plain(md, start, end if end >= 0 else len(md))
        layer = re.sub(r"\s+", " ", doc.text(page - 1))
        edits, left = plan(layer, found[page], text)
        result["left"] += left
        for a, b, new, note in edits:
            here = at[a - 1] + 1 if a else at[0]
            stop = at[b] if b > a else here
            if b > a and md[here:stop].strip(" "):               # markup in the gap: insert, take nothing out
                stop = here
            if a == b and new.strip(" ") not in ("\\*", *BEHIND) and a < len(at) and note[:1] == text[a]:
                here = stop = at[a]                              # in front of the number, inside its emphasis
            raw.append((here, stop, new, page, note))
    for here, stop, new, page, note in sorted(raw, reverse=True):
        if not quiet:
            around = re.sub(r"\s+", " ", md[max(0, here - 30):here]) + "«" + new + "»" + re.sub(r"\s+", " ", md[stop:stop + 18])
            print(f"    {key} p{page}: {around}")
        md = md[:here] + new + md[stop:]
        result["applied"] += 1
        result["signs"][new.strip()] += 1
    return md, result
