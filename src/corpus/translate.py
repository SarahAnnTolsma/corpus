"""Chunking for translation: how a paper is cut into pieces for the model, and put back.

Shared by scripts/convert_translate.py, which translates, and
scripts/qc_translations.py, which re-chunks a source exactly as
the translator did to measure each cached translation against its own text.
Nothing here needs the translation dependencies.
"""
from __future__ import annotations

import hashlib
import re

from corpus.config import RUNTIME
from corpus.pages import segments

CACHE_DIR = RUNTIME / "cache" / "translation"
MAX_CHARS_PER_CHUNK = 18000  # ~4.5k input tokens
# CJK sources tokenize densely and expand ~1.3x in characters on the way to
# English, so an 18k-char Korean/Chinese chunk can exceed the output cap and
# be cut short. They get a smaller chunk.
MAX_CHARS_PER_CHUNK_CJK = 9000
CJK_LANGS = {"zh", "zh-cn", "zh-tw", "ja", "ko"}


def chunk_markdown(text: str, max_chars: int = MAX_CHARS_PER_CHUNK) -> list[str]:
    """Split markdown into chunks at paragraph boundaries, never exceeding max_chars."""
    if len(text) <= max_chars:
        return [text]
    paras = text.split("\n\n")
    chunks = []
    cur = []
    cur_len = 0
    for p in paras:
        plen = len(p) + 2
        if cur and cur_len + plen > max_chars:
            chunks.append("\n\n".join(cur))
            cur = [p]
            cur_len = plen
        else:
            cur.append(p)
            cur_len += plen
    if cur:
        chunks.append("\n\n".join(cur))
    return chunks


def chunk_plan(body: str, max_chars: int) -> tuple[list[str], list[tuple[str, str | int]]]:
    """The chunks to translate, and the order to reassemble them with the page markers.

    Page markers never go to the model, which could drop or alter them: the
    body is cut at its markers, each piece chunked, and the plan lists
    ("marker", line) and ("chunk", index) in document order. Without markers
    the chunks are exactly chunk_markdown's, so existing chunk caches stay valid.
    """
    if segments(body) == [("", body.strip("\n"))]:
        chunks = chunk_markdown(body, max_chars)
        return chunks, [("chunk", i) for i in range(len(chunks))]
    chunks, plan = [], []
    for opener, seg in segments(body):
        if opener:
            plan.append(("marker", opener))
        for c in (chunk_markdown(seg, max_chars) if seg.strip() else []):
            plan.append(("chunk", len(chunks)))
            chunks.append(c)
    return chunks, plan


def assemble(plan: list[tuple[str, str | int]], pieces: dict[int, str]) -> str:
    return "\n\n".join(v if kind == "marker" else pieces[v] for kind, v in plan).strip() + "\n"


def chunk_cache_key(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


# --- the model's working notes ----------------------------------------------
#
# A page that opens mid-sentence invites the model to think on the page: it
# copies the opening fragment, adds a remark, and then translates. The wording
# varies without end ("→ need to translate to English", "— translate
# everything", "I'll keep the fragment"), so the first test needs none: source
# text, then an arrow the source does not print. The rest are bare labels,
# remarks about the text or the task, and stray tool-call markup.
_LABEL = re.compile(r"[\W_]*(?:actually,? |correction,? )?(?:here is the )?(?:full |clean |proper )?"
                    r"(?:translat(?:ion|ed|ing|e)(?: now| follows| only)?|begins? translation)[\W_]*", re.I)
_REMARK = re.compile(
    r"^thinking (?:the|this|i|we|it)\b|</?(?:antml:)?(?:invoke|function_calls|parameter)\b|<!-- translation -->"
    r"|\b(?:I'll|I will|let me|I need to|I should|I must|so I) (?:just |now )?"
    r"(?:(?:translate|render|transcribe|output)\b|(?:write|keep|produce|provide|give|continue)\b"
    r"[^\n]{0,60}\b(?:translat|English|fragment|output|final|verbatim|exactly as given))"
    r"|\b(?:text|source|fragment|excerpt|passage|page|translation)\b[^\n]{0,60}\b(?:begins?|starts?|opens?) mid-?\s?(?:sentence|word)"
    r"|\b(?:begin translating|translat(?:e|ing) (?:everything|as is|properly|fully|the text|now)|fully translate|need(?:s)? (?:to translate|(?:an? )?(?:English )?translation))\b"
    r"|\bhere is the (?:\w+ )?(?:translation|transcription)\b|\boutput (?:only|follows|the body)\b|\bnow write the final\b"
    r"|^\W*note(?: on the first line|: the (?:text|source|opening|final|first)\b[^\n]{0,60}(?:fragment|begins|reads))"
    r"|^\[translation of the \w+|the text you've provided|^\W*continuing the text\W*$|^must translate\b", re.I | re.M)


def echoed_arrow(para: str, src: str) -> str | None:
    """What follows the arrow in `source words → ...`, or None if `para` is
    not of that form. The source must not print arrows itself."""
    from corpus.quotes import folded
    if "→" not in para or "→" in src:
        return None
    before, _, rest = para.partition("→")
    before = folded(re.sub(r"[.…\s]+$", "", before))
    if before and (len(before) < 2 or before[-20:] not in folded(src)):
        return None
    return rest.strip()


def is_working_note(para: str, src: str) -> bool:
    """Whether a paragraph of a translation is the model talking about the
    task and not the paper. `src` is the source it was translated from: what
    the source itself prints is never a note."""
    p = para.strip()
    if not p or p in src or p.startswith(("|", "[FIGURE", "<table", "<tr")):
        return False
    if _LABEL.fullmatch(p):
        return True
    if echoed_arrow(p, src) is not None:
        return True
    m = _REMARK.search(p)
    return bool(m) and m.group().strip().lower() not in src.lower()


def working_notes(text: str, src: str) -> list[int]:
    """The indices of the paragraphs of `text` that are working notes."""
    return [j for j, p in enumerate(text.split("\n\n")) if is_working_note(p, src)]


# words no other language of the archive prints ("a", "as", "in", "was" are also Portuguese or German)
_ENGLISH = {"the", "of", "and", "is", "to", "with", "that", "are", "by", "from", "it", "which", "this", "were", "for"}


def drop_working_notes(text: str, src: str) -> tuple[str, list[str]]:
    """`text` without its working notes and the discarded attempt around each.

    Dropped with a note: other notes up to four paragraphs on (what lies
    between them is part of the same aside), `---` and markup debris, and
    before it the paragraphs that are the source's own words left in its
    language, or that recur after it. Returns (cleaned, what was dropped).
    The text comes back unchanged when what is left would be under three
    quarters of the source's length: the note then holds the only
    translation, and the page has to be read or translated again."""
    from corpus.quotes import folded
    paras = text.strip("\n").split("\n\n")
    notes = [j for j, p in enumerate(paras) if is_working_note(p, src)]
    if not notes:
        return text, []
    if re.fullmatch(r"\s*(?:---\s*)?\[empty page \d+\]\s*(?:---\s*)?", src):
        return src.strip("\n"), [text.strip()]         # a blank page: nothing to translate
    source = folded(src)

    def debris(p: str) -> bool:
        return not re.search(r"\w", p) or p.strip() == "---"

    def left_in_source(p: str, nearest: bool) -> bool:
        if p.lstrip().startswith(("|", "<", "[", "#")) or (not nearest and re.search(r"(?<!\d)(1[5-9]|20)\d\d(?!\d)", p)):
            return False                            # tables, figures; a reference list passes through untranslated
        words = re.findall(r"[^\W\d_]+", p.lower())
        f = folded(re.sub(r"\.\.\.\s*$|…\s*$", "", p.strip()))
        return bool(f) and f[:20] in source and (len(words) < 4 or sum(w in _ENGLISH for w in words) / len(words) < 0.12)

    # "source words → their translation, and the rest of the paragraph": the
    # words before the arrow go, the translation stays, unless what follows is
    # a remark, a quoted gloss, or is said again in the next paragraph
    trimmed: list[str] = []
    for j in list(notes):
        labelled = re.match(r"\s*\[(?:Translation|Note)\b[^\]\n]*\]:?\s*(?=[^\n]{40})", paras[j])
        if labelled:                                # "[Translation of the above:] the only translation there is"
            trimmed.append(labelled.group().strip())
            paras[j] = paras[j][labelled.end():]
            if j and left_in_source(paras[j - 1], True):
                trimmed.append(paras[j - 1].strip())
                paras[j - 1] = ""
            notes.remove(j)
            continue
        rest = echoed_arrow(paras[j], src)
        if (not rest or rest[0] in "\"“'" or _LABEL.fullmatch(rest) or _REMARK.search(rest) or len(folded(rest)) < 12
                or re.match(r"(?:need|translat|continuing)", rest, re.I)):
            continue
        following = folded(" ".join(paras[j + 1:j + 3]))
        if folded(rest)[:15] not in following:
            trimmed.append(paras[j].partition("→")[0].strip() + " →")
            paras[j] = rest
            notes.remove(j)

    drop: set[int] = {j for j, p in enumerate(paras) if not p.strip() and trimmed}
    groups: list[list[int]] = []
    for j in notes:
        if groups and j - groups[-1][-1] <= 5:
            groups[-1].append(j)
        else:
            groups.append([j])
    for g in groups:
        first, last = g[0], g[-1]
        while last + 1 < len(paras) and debris(paras[last + 1]) and last + 2 < len(paras):
            last += 1
        after = folded(" ".join(paras[last + 1:]))
        nearest = True
        while first > 0 and first - 1 not in drop:
            p = paras[first - 1]
            if debris(p) and first - 1 > 0 and not left_in_source(paras[first - 2], nearest):
                break
            if debris(p) or left_in_source(p, nearest) or (len(folded(p)) >= 40 and folded(p)[-40:] in after):
                nearest = nearest and debris(p)
                first -= 1
            else:
                break
        drop.update(range(first, last + 1))
    kept = [p for j, p in enumerate(paras) if j not in drop]
    while len(kept) > 1 and debris(kept[0]) and not src.lstrip().startswith("---"):
        kept.pop(0)
    dropped = trimmed + [paras[j].strip() for j in sorted(drop)]
    cjk = len(re.findall(r"[一-鿿぀-ヿ가-힯]", src))
    if len("\n\n".join(kept)) < 0.75 * (len(src) - cjk + 1.5 * cjk):
        return text, []
    return "\n\n".join(kept).lstrip("\n"), dropped
