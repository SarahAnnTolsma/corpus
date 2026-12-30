"""The `corpus` command: one entry point for the pipeline.

    corpus                          list the commands, by task
    corpus help --markdown          the same list as Markdown (the README's command tables)
    corpus status [--missing]       what the corpus holds, and what is missing
    corpus repair all [--apply]     every text-layer repair, one pass per paper
    corpus repair dash --key K      one repair (dash, symbols, symbol_letters, accents, diaeresis,
                                    ref_links, fused_calls, control_glyphs)
    corpus intake acquire K ...     and the other commands the scripts declare
    corpus run SCRIPT [args]        any script in scripts/, by file name

Everything after the command name is passed to it unchanged, so
`corpus convert marker --help` shows that script's own options.

A script becomes a command by declaring it in a comment line near its top:

    # corpus-command: convert marker | PDF -> markdown via marker (text layer)

(one or two words, then "|" and a one-line summary). The command list is read
from the scripts present in ROOT/scripts/, without importing them, so a
checkout lists exactly what it can run, and a private repository built on this
one adds commands by adding scripts, without editing this file. `status`,
`repair` and `run` are built in.
"""
from __future__ import annotations

import re
import runpy
import sys
from pathlib import Path

DECLARATION = re.compile(r"^# corpus-command:\s*([a-z][a-z0-9-]*(?: [a-z][a-z0-9-]*)?)"
                         r"\s*\|\s*(.+?)\s*$", re.MULTILINE)
BUILT_IN = {"status", "repair", "run", "help", "list"}


def commands(scripts: Path | None = None) -> dict[tuple[str, ...], tuple[str, str]]:
    """{(group, name) or (name,): (script stem, summary)} declared by the
    scripts in `scripts` (default ROOT/scripts). Two scripts declaring the
    same command, or one shadowing a built-in, is an error."""
    if scripts is None:
        from corpus.config import ROOT
        scripts = ROOT / "scripts"
    found: dict[tuple[str, ...], tuple[str, str]] = {}
    for path in sorted(Path(scripts).glob("*.py")):
        with open(path, encoding="utf-8", errors="replace") as fh:
            head = fh.read(4096)
        m = DECLARATION.search(head)
        if not m:
            continue
        words = tuple(m.group(1).split())
        # `repair` takes script commands beside its modules (repairs that read
        # the PDF's text layer but are not corpus.repair modules), as long as
        # the name is not one of the modules or `all`.
        shares_repair = (len(words) == 2 and words[0] == "repair"
                         and words[1] not in ("all", *REPAIR_NAMES))
        if words[0] in BUILT_IN and not shares_repair:
            raise SystemExit(f"corpus: {path.name} declares built-in command {' '.join(words)!r}")
        if words in found:
            raise SystemExit(f"corpus: {' '.join(words)!r} declared by both "
                             f"{found[words][0]}.py and {path.name}")
        found[words] = (path.stem, m.group(2))
    return found


# The corpus.repair modules, in the order `repair all` runs them, with the
# first line of each one's docstring.
REPAIRS = {
    "dash": "en and em dashes that Elsevier's dash subset decodes as letters",
    "symbols": "glyphs a PDF's text layer drops as control characters",
    "symbol_letters": "symbols a font's text layer extracts as an ordinary character",
    "accents": "accents Elsevier's companion font separates from their letter",
    "diaeresis": "umlauts a PDF font extracts as \"€\" (the diaeresis glyph)",
    "ref_links": "letters marker's reference links took off the preceding word",
    "fused_calls": "reference-call digits marker fused onto the preceding word",
    "control_glyphs": "glyphs a broken ToUnicode map turned into control characters (needs a map per paper)",
}
REPAIR_NAMES = list(REPAIRS)

BUILT_IN_ROWS = {
    ("status",): "held / converted / indexed / missing counts (--missing lists, --markdown as a file)",
    ("repair", "all"): "the repairs dash to fused_calls below, in one pass per paper",
    **{("repair", n): s for n, s in REPAIRS.items()},
    ("run",): "any script in scripts/ by file name (.py optional): `corpus run SCRIPT [args]`",
}

# Sections of the command list, in pipeline order, by a command's first word.
# A command whose first word is in none of them is listed under "Other".
SECTIONS = [
    ("Manifest and status", ("manifest", "status", "annotate", "books")),
    ("Fetch papers", ("fetch", "bhl")),
    ("Intake", ("intake",)),
    ("Prepare PDFs", ("pdf",)),
    ("Convert to Markdown", ("convert",)),
    ("Repair from the PDF's text layer", ("repair",)),
    ("Clean the Markdown", ("clean",)),
    ("Check quality", ("qc", "report")),
    ("Search and read", ("index", "search", "web", "find", "lookup", "page", "quote", "supplements")),
    ("Whole-paper reading", ("extract",)),
    ("Other", ()),
]


def sections(table: dict | None = None) -> list[tuple[str, list[tuple[str, str]]]]:
    """[(section title, [(command, summary), ...]), ...] for the built-in
    commands and those `table` (default: commands()) declares; empty
    sections left out."""
    table = commands() if table is None else table
    rows = dict(BUILT_IN_ROWS)
    rows.update({words: summary for words, (_, summary) in table.items()})
    by_word = {w: title for title, words in SECTIONS for w in words}
    place = {w: i for _, words in SECTIONS for i, w in enumerate(words)}
    grouped: dict[str, list[tuple[str, str]]] = {title: [] for title, _ in SECTIONS}
    built_in = list(BUILT_IN_ROWS)
    # In a section: by its first words' order, then built-ins as listed, then by name.
    order = sorted(rows, key=lambda w: (place.get(w[0], 0),
                                        built_in.index(w) if w in BUILT_IN_ROWS else len(built_in),
                                        w))
    for words in order:
        if words == ("run",):
            continue
        grouped[by_word.get(words[0], "Other")].append((" ".join(words), rows[words]))
    grouped["Other"].append(("run SCRIPT", rows[("run",)]))
    return [(title, grouped[title]) for title, _ in SECTIONS if grouped[title]]


def usage() -> str:
    groups = sections()
    width = max(len(name) for _, rows in groups for name, _ in rows)
    out = [__doc__.split("\n\n")[0], "", "Every command takes --help. Commands:"]
    for title, rows in groups:
        out += ["", f"{title}:"] + [f"  {name:<{width}}  {summary}" for name, summary in rows]
    return "\n".join(out)


def markdown(table: dict | None = None) -> str:
    """The command list as Markdown tables, one per section."""
    out: list[str] = []
    for title, rows in sections(table):
        out += [f"### {title}", "", "| Command | What it does |", "|---|---|"]
        out += ["| `corpus " + name + "` | " + summary.replace("|", "\\|") + " |"
                for name, summary in rows]
        out.append("")
    return "\n".join(out).rstrip("\n") + "\n"


def run_script(name: str, args: list[str]) -> int:
    """Run scripts/{name}.py as __main__ with args, as if from the shell."""
    from corpus.config import ROOT
    scripts = ROOT / "scripts"
    path = scripts / (name if name.endswith(".py") else f"{name}.py")
    if not path.is_file():
        print(f"corpus: no script {path}", file=sys.stderr)
        return 2
    # Scripts import their neighbours (scripts/ is sys.path[0] when run
    # directly), so give them the same path.
    sys.path.insert(0, str(scripts))
    sys.argv = [str(path), *args]
    try:
        runpy.run_path(str(path), run_name="__main__")
    except SystemExit as e:
        code = e.code
        if code is None or isinstance(code, int):
            return code or 0
        print(code, file=sys.stderr)        # sys.exit("why"): Python prints it only when nothing catches it
        return 1
    return 0


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] in ("-h", "--help", "help", "list"):
        if argv[1:2] == ["--markdown"]:
            sys.stdout.write(markdown())
        else:
            print(usage())
        return 0
    if argv[0] == "status":
        from corpus.status import main as status_main
        return status_main(argv[1:])
    if argv[0] == "repair":
        if len(argv) < 2 or argv[1] in ("-h", "--help"):
            print(usage())
            return 0
        name, rest = argv[1], argv[2:]
        if name == "all":
            from corpus.repair import run_all
            return run_all(rest)
        if name not in REPAIR_NAMES:
            scripted = commands()
            if ("repair", name) in scripted:
                return run_script(scripted[("repair", name)][0], rest)
            names = ["all", *REPAIR_NAMES, *(w[1] for w in scripted if w[0] == "repair")]
            print(f"corpus: unknown repair {name!r} (one of: {', '.join(names)})", file=sys.stderr)
            return 2
        import importlib
        module = importlib.import_module(f"corpus.repair.{name}")
        sys.argv = [f"corpus repair {name}", *rest]
        return module.main() or 0
    if argv[0] == "run":
        if len(argv) < 2:
            print("usage: corpus run SCRIPT [args]", file=sys.stderr)
            return 2
        return run_script(argv[1], argv[2:])
    table = commands()
    for n in (2, 1):
        words = tuple(argv[:n])
        if words in table:
            return run_script(table[words][0], argv[n:])
    print(f"corpus: unknown command {' '.join(argv[:2])!r}\n\n{usage()}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
