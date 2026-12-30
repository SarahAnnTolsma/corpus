#!/usr/bin/env python3
# corpus-command: convert marker | PDF -> markdown via marker (text layer)
"""
Step 2a: bulk convert PDFs to Markdown via marker (datalab-to/marker).

Uses marker's CLI in folder mode with `--workers N` for true multi-process
parallelism (each worker is a separate Python process with its own model
copy). Keep --workers at 1 on Apple silicon: two or more MPS contexts
contend and marker reads garbage sequence lengths. TORCH_DEVICE defaults to
mps on Apple silicon (PyTorch falls back to CPU per-op for what MPS lacks)
and is left to torch elsewhere.

Default flow:
  - filter manifest for PDFs not yet marker-converted (by `conversion.tool`)
  - symlink them into a temp staging dir
  - run `marker stage_dir --output_dir raw_outputs --workers N --disable_ocr`,
    ordinary papers together, a long or oversized PDF on its own (see "Memory")
  - move per-key outputs into markdown/{key}.md (image extraction is off)
  - update manifest.conversion (locked commit)

Keys flagged for vision OCR (conversion.vision_ocr_needed) are skipped
unless --force: marker would replace their conversion block and the flag.

Memory. marker's memory grows with the document and with the size its pages
are drawn at, and a run that outgrows the machine does not fail: it swaps for
hours. So a PDF over PART_PAGES pages is converted in parts, each in its own
process, and joined; pages stored larger than a printed page (a scan at three
times its size) are drawn at a lower DPI, to the same number of pixels; and
every run is watched (corpus.memguard) and stopped when its footprint passes
--memory-limit or it stalls. A stopped batch keeps its finished papers and
goes on one paper at a time; a stopped paper is tried again in smaller parts,
then reported as an error. Never judge a worker's memory by `ps` RSS.

Run from project root with the venv:
  ./.runtime/venv/bin/python scripts/convert_marker.py [--workers 1] [--ocr]
                                                   [--limit N] [--force]
                                                   [--key K1 --key K2 ...]
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import statistics
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

from corpus import memguard
from corpus.progress import clear_progress, set_progress
from corpus.supplementary import SUPP_PDF_DIR, SUPP_MD_DIR, resolve_parent, supp_record
from corpus.config import PDF_DIR, MD_DIR, RUNTIME
from corpus.manifest import commit as manifest_commit, load as manifest_load
from corpus.keys import key_from_path
from corpus.keys import read_keys_file
from corpus.keys import key_arg
from corpus.io import jsonl_append
from corpus.pages import from_marker_output, is_empty as md_is_empty

# marker prints a tqdm bar like "Processing PDFs:  88%|███| 7/8 [..]" — parse
# the N/M so the status line can show live progress.
_MARKER_PROG_RE = re.compile(rb"Processing PDFs:\s*\d+%\|[^|]*\|\s*(\d+)/(\d+)")


PART_PAGES = 60          # a longer PDF is converted in parts of at most this many pages
MIN_PART_PAGES = 8       # a stopped part is halved down to about this
PAGE_LONG_SIDE = 792.0   # points: a letter page. Larger pages are drawn at a lower DPI
OVERSIZE = 1.5           # ... from this many times that size
LOWRES_DPI, HIGHRES_DPI, HIGHRES_DPI_LOW_MEMORY = 72, 192, 120


def _run_marker_streaming(cmd, env, job_note="", limit=None) -> memguard.Result:
    """Run marker under the memory guard, tee its output through to our stderr
    (so the native tqdm bar still streams to the terminal / background-task
    log) and parse the N/M PDF count to drive the progress sentinel."""
    state = {"buf": b"", "last": -1}

    def on_output(chunk: bytes) -> None:
        sys.stderr.buffer.write(chunk)
        sys.stderr.buffer.flush()
        state["buf"] = (state["buf"] + chunk)[-4096:]  # bounded rolling window
        found = _MARKER_PROG_RE.findall(state["buf"])
        if found and int(found[-1][0]) != state["last"]:
            state["last"] = int(found[-1][0])
            set_progress("marker", state["last"], int(found[-1][1]), note=job_note)

    return memguard.run(cmd, env=env, limit=limit, on_output=on_output)


TMP_DIR = RUNTIME / "tmp"
LOG = RUNTIME / "logs" / "marker.jsonl"


def marker_bin() -> str:
    """The marker CLI installed beside the running Python, else on PATH."""
    here = Path(sys.executable).with_name("marker")
    if here.exists():
        return str(here)
    found = shutil.which("marker")
    if not found:
        raise SystemExit("marker CLI not found: install the 'marker' extra "
                         "(pip install -e '.[marker]') into this environment")
    return found


def default_torch_device() -> str | None:
    """mps on Apple silicon; elsewhere None (torch picks cuda or cpu)."""
    import platform
    if sys.platform == "darwin" and platform.machine() == "arm64":
        return "mps"
    return None


def pdf_shape(path: Path) -> tuple[int, float]:
    """(pages, the median page's long side in points): one fold-out map in an
    ordinary paper must not lower the DPI of its text pages."""
    import pypdfium2 as pdfium
    doc = pdfium.PdfDocument(path)
    try:
        sides = [max(doc.get_page_size(i)) for i in range(len(doc))]
        return len(doc), statistics.median(sides) if sides else 0.0
    finally:
        doc.close()


def dpi_scale(long_side: float) -> float:
    """1 for ordinary pages; below 1 for pages stored larger than a printed page."""
    if long_side <= PAGE_LONG_SIDE * OVERSIZE:
        return 1.0
    return PAGE_LONG_SIDE / long_side


def page_parts(pages: int, size: int) -> list[tuple[int, int]]:
    """0-based inclusive page ranges of near-equal length, none longer than size."""
    n = max(1, -(-pages // size))
    cuts = [pages * i // n for i in range(n + 1)]
    return [(a, b - 1) for a, b in zip(cuts, cuts[1:])]


def marker_command(stage_dir: Path, output_dir: Path, *, workers: int = 1, ocr: bool = False,
                   low_memory: bool = False, scale: float = 1.0,
                   pages: tuple[int, int] | None = None) -> list[str]:
    cmd = [
        marker_bin(), str(stage_dir),
        "--output_dir", str(output_dir),
        "--workers", str(workers),
        "--output_format", "markdown",
        "--paginate_output",                 # page separators, turned into page markers
        "--disable_image_extraction",
        "--disable_ocr_math",
        "--lowres_image_dpi", str(max(1, round(LOWRES_DPI * scale))),
        "--max_tasks_per_worker", "25",
    ]
    if not ocr:
        cmd.append("--disable_ocr")
    if low_memory:
        cmd += [
            "--layout_batch_size", "2",
            "--detection_batch_size", "2",
            "--recognition_batch_size", "8",
            "--table_rec_batch_size", "2",
            "--ocr_error_batch_size", "2",
        ]
    if low_memory or scale != 1:
        dpi = HIGHRES_DPI_LOW_MEMORY if low_memory else HIGHRES_DPI
        cmd += ["--highres_image_dpi", str(max(1, round(dpi * scale)))]
    if pages:
        cmd += ["--page_range", f"{pages[0]}-{pages[1]}"]  # separators keep the PDF's page numbers
    return cmd


def join_parts(parts: list[tuple[str, dict]]) -> tuple[str, dict]:
    """The markdown and metadata of a paper converted in parts, in page order."""
    text = "\n\n".join(md.strip("\n") for md, _ in parts) + "\n"
    stats = [page for _, meta in parts for page in (meta.get("page_stats") or [])]
    return text, {"page_stats": stats}


def convert_in_parts(key: str, pdf: Path, pages: int, scale: float, work: Path, output_dir: Path,
                     run, part_pages: int = PART_PAGES) -> str:
    """Convert one PDF part by part into output_dir/{key}/; returns "" or why it failed.

    `run(cmd, note)` runs marker and returns a memguard.Result. A part the guard
    stopped is halved and tried again; the parts already done are kept."""
    stage = work / key
    stage.mkdir(parents=True, exist_ok=True)
    link = stage / f"{key}.pdf"
    if not link.exists():
        link.symlink_to(pdf.resolve())
    todo, done = page_parts(pages, part_pages), []
    while todo:
        first, last = todo.pop(0)
        out = work / f"{key}_{first}"
        shutil.rmtree(out, ignore_errors=True)
        out.mkdir()
        note = f"{key} pp. {first + 1}-{last + 1} of {pages}"
        print(f"  {note}")
        result = run(marker_command(stage, out, low_memory=True, scale=scale, pages=(first, last)), note)
        md, meta = out / key / f"{key}.md", out / key / f"{key}_meta.json"
        if result.stopped:
            size = last - first + 1
            if size // 2 < MIN_PART_PAGES:
                return f"pp. {first + 1}-{last + 1} stopped ({result.stopped})"
            print(f"  ! {note} stopped ({result.stopped}); trying it in halves")
            half = first + size // 2
            todo[:0] = [(first, half - 1), (half, last)]
            continue
        if not md.exists():
            return f"pp. {first + 1}-{last + 1}: no marker output (exit {result.returncode})"
        done.append((md.read_text(encoding="utf-8"),
                     json.loads(meta.read_text(encoding="utf-8")) if meta.exists() else {}))
    text, meta = join_parts(done)
    (output_dir / key).mkdir(parents=True, exist_ok=True)
    (output_dir / key / f"{key}.md").write_text(text, encoding="utf-8")
    (output_dir / key / f"{key}_meta.json").write_text(json.dumps(meta), encoding="utf-8")
    return ""


def vision_flagged(entry: dict) -> bool:
    return bool((entry.get("conversion") or {}).get("vision_ocr_needed"))


def already_marker_converted(entry: dict, key: str) -> bool:
    conv = entry.get("conversion") or {}
    if conv.get("tool") != "marker":
        return False
    md_path = MD_DIR / f"{key}.md"
    return not md_is_empty(md_path)


def already_marker_converted_supp(manifest: dict, stem: str) -> bool:
    """True if this supplementary stem already has a marker record on its
    parent + a non-empty markdown/supplementary/{stem}.md."""
    parsed = resolve_parent(stem, set(manifest))
    if parsed is None:
        return False
    parent, name = parsed
    rec = ((manifest[parent].get("supplementary") or {}).get(name)) or {}
    if rec.get("tool") != "marker":
        return False
    md_path = SUPP_MD_DIR / f"{stem}.md"
    return not md_is_empty(md_path)


def post_process_outputs(candidates: list[str], output_dir: Path,
                         manifest: dict, ocr_enabled: bool,
                         supplementary: bool = False) -> tuple[int, int]:
    """Move marker outputs into our standard layout. Returns (ok, err).

    In supplementary mode, markdown is written to markdown/supplementary/ and
    the manifest is updated on the PARENT key's `supplementary[name]` sub-record
    rather than the (non-existent) top-level `{stem}` entry."""
    md_out_dir = SUPP_MD_DIR if supplementary else MD_DIR
    md_out_dir.mkdir(exist_ok=True, parents=True)
    known = set(manifest)
    n_ok = n_err = 0
    now = datetime.now(timezone.utc).isoformat()

    for key in candidates:
        sub = output_dir / key
        md_src = sub / f"{key}.md"
        if not md_src.exists():
            n_err += 1
            jsonl_append(LOG, {"ts": now, "key": key, "outcome": "no_output"})
            print(f"  ! {key:30s} no marker output produced")
            continue

        # Move markdown
        md_dst = md_out_dir / f"{key}.md"
        md_src.write_text(from_marker_output(md_src.read_text(encoding="utf-8")),
                          encoding="utf-8")
        shutil.move(str(md_src), str(md_dst))

        # Read meta for page count
        meta_src = sub / f"{key}_meta.json"
        page_count = None
        if meta_src.exists():
            try:
                meta = json.loads(meta_src.read_text(encoding="utf-8"))
                page_count = (meta.get("page_count")
                              or (len(meta.get("page_stats", []))
                                  if isinstance(meta.get("page_stats"), list) else None))
            except Exception:
                pass

        if supplementary:
            parsed = resolve_parent(key, known)
            if parsed is None:
                n_err += 1
                print(f"  ! {key:30s} no parent manifest key; markdown written "
                      f"but not recorded")
                continue
            parent, name = parsed
            rec = supp_record(manifest, parent, name)
            rec.update({
                "tool": "marker",
                "pdf_path": f"supplementary/{key}.pdf",
                "markdown_path": f"markdown/supplementary/{key}.md",
                "page_count": page_count,
                "converted_at": now,
                "notes": f"supplementary of {parent}; ocr={'on' if ocr_enabled else 'off'}",
            })
        else:
            manifest[key]["conversion"] = {
                "tool": "marker",
                "markdown_path": f"markdown/{key}.md",
                "page_count": page_count,
                "converted_at": now,
                "notes": f"ocr={'on' if ocr_enabled else 'off'}",
            }
        n_ok += 1
        jsonl_append(LOG, {
            "ts": now, "key": key, "outcome": "ok",
            "page_count": page_count,
            "md_size": md_dst.stat().st_size, "ocr": ocr_enabled,
        })
    return n_ok, n_err


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--workers", type=int, default=1,
                    help="Parallel marker worker processes (each loads its own models). "
                         "Keep 1 on Apple silicon: 2+ hits an MPS contention bug.")
    ap.add_argument("--limit", type=int, default=None)
    ap.add_argument("--force", action="store_true",
                    help="Re-convert even if marker output already exists, and convert "
                         "keys flagged for vision OCR.")
    ap.add_argument("--ocr", action="store_true",
                    help="Enable surya OCR. Default: disabled (text-layer fast path).")
    ap.add_argument("--key", type=key_arg, action="append",
                    help="Only process these specific citation keys. Repeatable.")
    ap.add_argument("--keys-file",
                    help="Path to a file with one citation key per line (alternative to --key).")
    ap.add_argument("--keep-stage", action="store_true",
                    help="Don't delete the temp staging/output dirs after run.")
    ap.add_argument("--low-memory", action="store_true",
                    help="Small model batch sizes and a lower high-res render DPI for "
                         "the whole run. Long and oversized PDFs get them anyway.")
    ap.add_argument("--memory-limit", type=float, metavar="GB",
                    help="Stop a marker run whose processes' footprint passes this "
                         "(default: the machine's RAM; 0 for no limit).")
    ap.add_argument("--supplementary", action="store_true",
                    help="Convert supplementary/{parent}-{name}.pdf into "
                         "markdown/supplementary/; record on the parent's "
                         "supplementary sub-field. Keys are {parent}-{name} stems.")
    args = ap.parse_args()

    manifest = manifest_load()
    src_dir = SUPP_PDF_DIR if args.supplementary else PDF_DIR

    keys = list(args.key or [])
    if args.keys_file:
        keys.extend(read_keys_file(args.keys_file))

    # Build candidate list
    known = set(manifest)
    if keys:
        candidates = []
        for k in keys:
            if not (src_dir / f"{k}.pdf").exists():
                print(f"  ! no pdf for {k}; skipping")
            elif args.supplementary and resolve_parent(k, known) is None:
                print(f"  ! {k}: no parent manifest key; skipping")
            elif not args.supplementary and k not in manifest:
                print(f"  ! {k} not in manifest; skipping")
            elif not args.supplementary and not args.force and vision_flagged(manifest[k]):
                print(f"  ! {k} is flagged for vision OCR; skipping (--force to convert anyway)")
            else:
                candidates.append(k)
    else:
        candidates = []
        for pdf in sorted(src_dir.glob("*.pdf")):
            key = key_from_path(pdf)
            if args.supplementary:
                if resolve_parent(key, known) is None:
                    continue
                if not args.force and already_marker_converted_supp(manifest, key):
                    continue
            else:
                if key not in manifest:
                    continue
                if not args.force and already_marker_converted(manifest[key], key):
                    continue
                if not args.force and vision_flagged(manifest[key]):
                    continue
            candidates.append(key)

    if args.limit:
        candidates = candidates[: args.limit]

    print(f"Marker conversion candidates: {len(candidates)}")
    print(f"  workers: {args.workers}")
    print(f"  OCR:     {'ENABLED (slow path)' if args.ocr else 'disabled (text-layer fast path)'}")
    print(f"  device:  TORCH_DEVICE={os.environ.get('TORCH_DEVICE') or default_torch_device() or 'auto'}")
    print()
    if not candidates:
        print("Nothing to do.")
        return 0

    # Stage: symlink only the candidates into a temp dir so marker doesn't re-walk pdfs/
    TMP_DIR.mkdir(parents=True, exist_ok=True)
    run_id = int(time.time())
    stage_dir = TMP_DIR / f"marker_stage_{run_id}"
    output_dir = TMP_DIR / f"marker_outputs_{run_id}"
    stage_dir.mkdir(parents=True, exist_ok=True)
    output_dir.mkdir(parents=True, exist_ok=True)

    env = {**os.environ}
    if default_torch_device() and "TORCH_DEVICE" not in env:
        env["TORCH_DEVICE"] = default_torch_device()
    limit = None
    if memguard.supported() and args.memory_limit != 0:
        limit = int(args.memory_limit * memguard.GB) if args.memory_limit else memguard.total_memory()

    # Ordinary papers go through together; a long or oversized one goes alone, in parts.
    shapes = {k: pdf_shape(src_dir / f"{k}.pdf") for k in candidates}
    alone = [k for k in candidates if shapes[k][0] > PART_PAGES or dpi_scale(shapes[k][1]) != 1]
    if args.ocr:
        alone = []  # OCR reads the page images: leave their resolution and the run as asked
    batch = [k for k in candidates if k not in alone]
    for k in batch:
        (stage_dir / f"{k}.pdf").symlink_to((src_dir / f"{k}.pdf").resolve())

    print(f"Stage:   {stage_dir}")
    print(f"Output:  {output_dir}")
    print(f"Memory:  {f'stopped over {limit / memguard.GB:.0f} GB' if limit else 'not limited'}"
          f"{'' if memguard.supported() else ' (cannot be measured on this system)'}")
    for k in alone:
        pages, side = shapes[k]
        print(f"  {k}: {pages} pages, long side {side:.0f} pt -> "
              f"{len(page_parts(pages, PART_PAGES))} part(s), DPI x {dpi_scale(side):.2f}")
    print()
    started = time.time()
    n_ok = n_err = returncode = 0

    def run(cmd: list[str], note: str) -> memguard.Result:
        return _run_marker_streaming(cmd, env, job_note=note, limit=limit)

    def finish(keys: list[str]) -> None:
        """Move finished papers into markdown/ now, so a later failure cannot lose them."""
        nonlocal n_ok, n_err
        ok, err = post_process_outputs(keys, output_dir, manifest, args.ocr,
                                       supplementary=args.supplementary)
        n_ok, n_err = n_ok + ok, n_err + err
        manifest_commit(manifest)

    set_progress("marker", 0, len(candidates), note=f"{len(candidates)} pdfs")
    try:
        if batch:
            cmd = marker_command(stage_dir, output_dir, workers=args.workers, ocr=args.ocr,
                                 low_memory=args.low_memory)
            print(f"Command: {' '.join(cmd)}\n")
            result = run(cmd, f"{len(batch)} pdfs")
            if result.stopped and not args.ocr:
                left = [k for k in batch if not (output_dir / k / f"{k}.md").exists()]
                print(f"\n! batch stopped ({result.stopped}); {len(batch) - len(left)} paper(s) kept, "
                      f"{len(left)} to run one at a time")
                batch, alone = [k for k in batch if k not in left], left + alone
            elif result.returncode != 0:
                returncode = result.returncode
                print(f"\nWARNING: marker exited with code {returncode}"
                      f"{f' ({result.stopped})' if result.stopped else ''} — partial outputs may exist")
            finish(batch)
        for k in alone:
            pages, side = shapes[k]
            why = convert_in_parts(k, src_dir / f"{k}.pdf", pages, dpi_scale(side),
                                   output_dir / "_parts", output_dir, run)
            if why:
                returncode = returncode or 1
                print(f"  ! {k}: {why}")
            finish([k])
    finally:
        clear_progress()
    elapsed = time.time() - started

    print()
    print(f"Done in {elapsed/60:.1f} min  →  ok={n_ok}  err={n_err}")
    if n_ok:
        print(f"  avg per-doc: {elapsed/n_ok:.1f} s  (with {args.workers} workers)")

    if not args.keep_stage:
        shutil.rmtree(stage_dir, ignore_errors=True)
        shutil.rmtree(output_dir, ignore_errors=True)

    return 0 if returncode == 0 else returncode


if __name__ == "__main__":
    sys.exit(main())
