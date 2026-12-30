"""Whole-paper reading: the quote check, the passage index, combining reads
and the stored extractions. No test makes a model call: reader.read is
replaced by a function that returns a prepared answer."""
import json
from pathlib import Path

import pytest

from corpus import quotes


def part(text):
    return quotes.Part("text", "x.md", text=text)


def test_fold_keeps_text_after_a_less_than_sign():
    p = part("<!-- page 3 -->\n\nThe zircon gives **<191.9 Ma** for the [unit](#page-2-0), and > 5 more.\n")
    found = quotes.check([p], "gives <191.9 Ma for the unit, and > 5 more")
    assert found["found"] and found["page"] == 3


def test_fold_ignores_markup_accents_case_hyphens_and_spacing():
    p = part("<!-- page 1 -->\n\n| the *Cañadón* <sup>1</sup>Asfalto For- mation is “Toarcian–Aalenian” |\n")
    assert quotes.check([p], 'The Canadon 1Asfalto Formation is "Toarcian-Aalenian"')["found"]
    assert not quotes.check([p], "The Canadon Asfalto Formation is Bajocian")["found"]


def test_fold_spells_out_letters_without_a_decomposition_but_the_stored_hash_does_not():
    p = part("<!-- page 2 -->\n\nthe vertebræ from Ŕıo Negro, Łódź\n")
    assert quotes.check([p], "the vertebrae from Rio Negro, Lodz")["found"]
    # Extractions store folded_hash: it must not change for a paper that prints an æ.
    assert quotes.folded_hash("vertebræ") != quotes.folded_hash("vertebrae")
    assert quotes.folded_hash("vertebræ") == quotes.folded_hash("Vertebræ")


def test_fold_treats_modifier_letter_apostrophes_and_tilde_signs_as_their_plain_forms():
    p = part("<!-- page 9 -->\n\nthe Amezraï and Aguerd-n ˈTazoult formations, post ∼92 Ma, and ˜10 mm\n")
    assert quotes.check([p], "the Amezraï and Aguerd-n'Tazoult formations, post ~92 Ma, and ~10 mm")["found"]
    assert not quotes.check([p], "Aguerd-n'Tazoult formations, post 92 Ma")["found"]
    # Stored extractions keep the folding they were hashed with.
    assert quotes.folded_hash("n ˈT ∼9") != quotes.folded_hash("n'T ~9")


def test_a_quote_that_leaves_out_a_citation_is_found_with_gaps_and_says_what_it_left_out():
    p = part("<!-- page 4 -->\n\nThe beds (late Albian–early Cenomanian; Gray et al. 2002) yield the "
             "holotype (Fig. 1).\n\nThe beds are not Cenomanian.\n")
    exact = quotes.check([p], "The beds (late Albian-early Cenomanian) yield the holotype")
    assert not exact["found"]
    gaps = quotes.find_with_gaps([p], "The beds (late Albian-early Cenomanian) yield the holotype")
    assert gaps["found_with_gaps"] and not gaps["found"] and gaps["page"] == 4
    assert gaps["skipped"] == [{"after": "Cenomanian", "words": "; Gray et al. 2002)"}]
    # Only punctuation differs: found, nothing skipped.
    assert quotes.find_with_gaps([p], "the holotype, Fig 1")["skipped"] == []
    # A word the paper does not have, or one across a paragraph break, is not found.
    assert quotes.find_with_gaps([p], "The beds (late Albian) yield no holotype") is None
    assert quotes.find_with_gaps([p], "the holotype The beds are not") is None


def test_a_gapped_quote_may_go_on_over_one_page_break_or_figure_but_not_over_prose():
    p = part("<!-- page 1 -->\n\nThe skeleton was described by Lucas as *Stegosaurus*\n\n"
             "<sup>1</sup> A footnote at the foot of the page.\n\n---\n\n<!-- page 2 -->\n\n"
             "JOURNAL OF SOMETHING 293\n\n*marshii*<sup>a</sup> and later referred to *Hoplitosaurus*."
             "<sup>b</sup> Most elements were inclosed in rock. The\n\n[FIGURE: A bone.]\n\n"
             "Fig. 2. A long caption that runs on for many words about the bone and where it was found "
             "and what it shows.\n\nilium is narrow.\n\nA new paragraph of prose that has nothing to do "
             "with any of the sentences above it at all.\n")
    q = "described by Lucas as Stegosaurus marshii and later referred to Hoplitosaurus. Most elements"
    gaps = quotes.find_with_gaps([p], q)
    assert gaps["page"] == 1 and gaps["to_page"] == 2
    assert gaps["across"] == {"after": "Stegosaurus", "page_break": True,
                              "passed_over": ["<sup>1</sup> A footnote at the foot of the page.",
                                              "JOURNAL OF SOMETHING 293"]}
    assert [s["after"] for s in gaps["skipped"]] == ["marshii", "Hoplitosaurus"]
    # A figure set in the middle of a sentence on the same page.
    fig = quotes.find_with_gaps([p], "inclosed in rock. The ilium is narrow")
    assert fig["across"]["page_break"] is False and len(fig["across"]["passed_over"]) == 2
    # Not over a paragraph of prose, nor into the middle of a paragraph after the break.
    assert quotes.find_with_gaps([p], "The ilium is narrow. A new paragraph of prose") is None
    assert quotes.find_with_gaps([p], "described by Lucas as Stegosaurus later referred to Hoplitosaurus") is not None
    # Footnotes set under the broken sentence, marked * and †.
    owen = part("<!-- page 8 -->\n\nI have described this form of tooth†, therefore, as indicative\n\n"
                "* Wonders of Geology, 1839, vol. i. p. 386.\n† Odontography, pl. lxii. A, figs. 9 and 10.\n\n"
                "F 2\n\n---\n\n<!-- page 9 -->\n\n68 REPORT—1841.\n\nof a distinct species, under the name.\n")
    across = quotes.find_with_gaps([owen], "this form of tooth, therefore, as indicative of a distinct species")
    assert across["to_page"] == 9 and across["across"]["page_break"]
    # Words left out at the start of the paragraph after the break are reported.
    late = quotes.find_with_gaps([p], "described by Lucas as Stegosaurus most elements were inclosed")
    assert late["skipped"] == [{"after": "Stegosaurus",
                                "words": "*marshii*<sup>a</sup> and later referred to *Hoplitosaurus*.<sup>b</sup>"}]


def test_a_page_split_quote_is_verbatim_only_if_its_pieces_meet_the_break():
    p = part("<!-- page 1 -->\n\nThis specimen was associated with the fragmentary skeleton, No. 4752, "
             "described by Dr. Lucas as *Stegosaurus*\n\n---\n\n<!-- page 2 -->\n\n"
             "*marshii* and later referred by him to the new genus.\n")
    assert quotes.check([p], "described by Dr. Lucas as Stegosaurus marshii and later referred")["found"]
    # The first piece stops short of the page's end: words left out, not verbatim.
    assert not quotes.check([p], "associated with the fragmentary skeleton and later referred by him")["found"]
    # Whole lines between the pieces are passed: marker lists reference entries
    # without blank lines, and a two-column page puts the other column's
    # entries between an entry and its end on the next page.
    refs = part("<!-- page 11 -->\n\n- McDonald, A.T., 2010. New basal iguanodonts. PLoS ONE\n"
                "- Norman, D.B., 1986. On the anatomy of Iguanodon.\n\n<!-- page 12 -->\n\n5, e14075, doi:10.1371/journal.pone.0014075.\n")
    assert quotes.check([refs], "McDonald, A.T., 2010. New basal iguanodonts. PLoS ONE 5, e14075, doi:10.1371/journal.pone.0014075.")["found"]


def test_pandoc_superscripts_fold_like_sup_and_chinese_gaps_count_characters():
    text = "<!-- page 5 -->\n\n化石是馆头组中常见的分子^[18]^,火山岩同位素年龄为(109.2±1.9)Ma。\n"
    p = part(text)
    assert quotes.check([p], "常见的分子[18]，火山岩同位素年龄为(109.2±1.9)Ma")["found"]
    gaps = quotes.find_with_gaps([p], "馆头组中常见的分子，火山岩同位素年龄为(109.2±1.9)Ma")
    assert gaps["skipped"] == [{"after": "子", "words": "^[18]^,"}]
    # The hash stored extractions compare keeps the "^".
    assert quotes.folded_hash(text) != quotes.folded_hash(text.replace("^", ""))


def test_fold_removes_only_real_tags():
    assert quotes.folded("a <span id='x'>b</span> c") == "abc"
    assert quotes.folded("ages <5 Ma and >2 Ma") == "ages<5maand>2ma"


def test_quote_across_a_page_break_is_found_on_its_first_page():
    p = part("<!-- page 18 -->\n\nThis would be a reasonable age if the sequence only represented\n\n---\n\n"
             "<!-- page 19 -->\n\n# FRUITLAND/KIRTLAND\n\nthe Fruitland and the Kirtland had been removed.\n")
    found = quotes.check([p], "This would be a reasonable age if the sequence only represented the Fruitland "
                              "and the Kirtland had been removed.")
    assert found["found"] and found["page"] == 18 and found["to_page"] == 19


def test_original_wins_for_a_translated_paper():
    parts = [quotes.Part("translation", "k.md", text="<!-- page 2 -->\n\nThe age is Aptian (edad aptiana).\n"),
             quotes.Part("original", "k.original.md", text="<!-- page 2 -->\n\nLa edad aptiana es segura.\n")]
    assert quotes.check(parts, "edad aptiana")["in"] == "original"
    assert quotes.check(parts, "The age is Aptian")["in"] == "translation"


def test_context_gives_the_paragraphs_around_a_quote():
    p = part("<!-- page 1 -->\n\nFirst paragraph.\n\nThe unit is Campanian in age.\n\nThird paragraph.\n")
    span = p.find("unit is Campanian")
    around = quotes.context(p, span)
    assert around == {"before": ["First paragraph."], "paragraph": "The unit is Campanian in age.",
                      "after": ["Third paragraph."]}


@pytest.fixture
def root(tmp_path, monkeypatch):
    """A corpus of two papers, with corpus.config's paths pointed at it."""
    from corpus import config, extract, passages
    md = tmp_path / "markdown"
    md.mkdir()
    (md / "smith2001a.md").write_text(
        "<!-- page 1 -->\n\nThe Kirt- land Formation is late Campanian in age (Jones, 1990).\n\n"
        "<!-- page 2 -->\n\nThe Aptian- Albian Prince Creek beds. Specimen A1 is Campanian, from locality 1.\n\n"
        "Specimen A2 is Campanian, from locality 2.\n", encoding="utf-8")
    (md / "li2010a.md").write_text("<!-- page 1 -->\n\nThe Kirtland Shale is Cretaceous.\n", encoding="utf-8")
    (md / "li2010a.original.md").write_text("<!-- page 1 -->\n\nKirtland 页岩属于白垩纪。\n", encoding="utf-8")
    for module, names in ((config, ("ROOT", "MD_DIR", "SUPP_MD_DIR", "INDEX_DIR")),
                          (quotes, ("MD_DIR", "SUPP_MD_DIR")), (passages, ("MD_DIR", "SUPP_MD_DIR", "INDEX_DIR")),
                          (extract, ("ROOT",))):
        for name in names:
            value = {"ROOT": tmp_path, "MD_DIR": md, "SUPP_MD_DIR": md / "supplementary",
                     "INDEX_DIR": tmp_path / "index"}[name]
            monkeypatch.setattr(module, name, value)
    monkeypatch.setattr(passages, "DB", tmp_path / "index" / "passages.db")
    monkeypatch.setattr(extract, "DIR", tmp_path / "extractions")
    monkeypatch.setattr(extract, "MANIFEST", tmp_path / "manifest.json")
    return tmp_path


def test_passage_index_matches_names_across_line_end_hyphens(root):
    from corpus import passages
    con = passages.connect()
    assert passages.refresh(con)["indexed"] == 3
    hits = passages.search(con, ["Kirtland Formation", "Aptian Albian", "Kirtland"])
    by_key = {}
    for entry in hits.values():
        for page, _, _, names in entry["passages"].values():
            by_key.setdefault((entry["key"], entry["label"]), []).append((page, sorted(names)))
    assert by_key[("smith2001a", "text")] == [(1, ["Kirtland", "Kirtland Formation"]), (2, ["Aptian Albian"])]
    assert ("li2010a", "original") in by_key
    assert passages.refresh(con) == {"indexed": 0, "removed": 0, "unchanged": 3}
    text = ("<!-- page 1 -->\n\nThe Kirtland Shale is Campanian (Smith, 1990).\n\n## **References**\n\n"
            "- Jones, A. B. 1985. The Kirtland Shale. J. Geol. 1: 1-2.\n- Smith, C. 1990. Ages. J. Geol. 2: 3-4.\n\n"
            "**Fig. 2.** Map of the Kirtland Shale.\n")
    spans = [(start, end) for _, start, end, _, _ in passages.rows_of(text)]
    marked = passages.ReferenceFinder(text)
    assert [marked(a, b) for a, b in spans] == [False, False, True, True, False]
    assert text[spans[2][0]:spans[2][1]].startswith("- Jones") and text[spans[3][0]:spans[3][1]].startswith("- Smith")
    (root / "markdown" / "li2010a.md").unlink()
    (root / "markdown" / "li2010a.original.md").unlink()
    assert passages.refresh(con)["removed"] == 2
    assert all(e["key"] == "smith2001a" for e in passages.search(con, ["Kirtland"]).values())



def test_passage_index_finds_cyrillic_and_greek_letters_its_tokenizer_keeps_whole(root):
    from corpus import passages
    (root / "markdown" / "stankevich1976z.md").write_text(
        "<!-- page 1 -->\n\nОтложения нэмэгэтинской свиты у Байшин и ёлки; ὁ λόγος. Cañadón and Canadon.\n",
        encoding="utf-8")
    con = passages.connect()
    passages.refresh(con)
    for name in ("нэмэгэтинской", "Байшин", "ёлки", "λόγος", "Canadon", "Cañadón"):
        assert any(e["key"] == "stankevich1976z" for e in passages.search(con, [name]).values()), name
    assert passages.words_of("Байшин") == ["байшин"]
    assert passages.count_in(passages.pattern_of("Cañadón"), "Cañadón and Canadon") == 2
    assert passages.count_in(passages.pattern_of("Байшин"), "у Байшин") == 1

QUESTION = {
    "name": "ages", "version": 1, "system": "Report what is printed.",
    "prompt": "Unit: {{subject.name}} ({{subject.variants}})\n{{context}}Marker {{page_marker}}\n=====\n{{paper}}",
    "context_intro": "Also report:", "schema": {"type": "object"},
    "quote_fields": ["statements[].quote", "definitions[].quote"], "page_field": "pdf_page",
    "image_field": "read_from_image", "union_fields": ["citations"], "figure_field": "figures",
}
SUBJECT = {"slug": "kirtland", "name": "Kirtland", "variants": []}


def statement(quote, page=1, **more):
    return {"quote": quote, "pdf_page": page, "citations": [], "read_from_image": False, **more}


ANSWERS = [
    {"mentioned": True, "figures": ["Fig. 2"], "definitions": [], "statements": [
        statement("The Kirtland Formation is late Campanian in age (Jones, 1990).", citations=["Jones, 1990"]),
        statement("Specimen A1 is Campanian, from locality 1.", 2),
        statement("Specimen A2 is Campanian, from locality 2.", 2),
        statement("FIGURE: the chart shows the Kirtland in the Campanian", 2, read_from_image=True)]},
    {"mentioned": True, "figures": ["Fig. 2", "Table 1"], "definitions": [], "statements": [
        statement("The Kirtland Formation is late Campanian in age", citations=["Jones 1990"]),
        statement("Specimen A1 is Campanian, from locality 1.", 2),
        statement("Specimen A2 is Campanian, from locality 2.", 2),
        statement("The Kirtland is Maastrichtian.", 2)]},
]


@pytest.fixture
def reads(root, monkeypatch):
    """Replace the model call: each call returns the next prepared answer."""
    from corpus import reader
    calls = []

    def fake(system, prompt, schema, **options):
        calls.append(prompt)
        return {"answer": ANSWERS[(len(calls) - 1) % 2], "model": "test-model", "seconds": 1, "tools": ["StructuredOutput"]}

    monkeypatch.setattr(reader, "read", fake)
    return calls


def test_prompt_tokens_are_filled_and_unknown_ones_refused(root, tmp_path):
    from corpus import extract
    text = extract.render(QUESTION, SUBJECT, ["the lower beds"])
    assert text == "Unit: Kirtland (none recorded)\nAlso report:\n- the lower beds\nMarker <!-- page N -->\n=====\n{{paper}}"
    with pytest.raises(extract.Problem):
        extract.render(QUESTION, {"slug": "kirtland"}, [])
    bad = tmp_path / "q.json"
    bad.write_text(json.dumps({**QUESTION, "prompt": "{{unit}} {{paper}}"}), encoding="utf-8")
    with pytest.raises(extract.Problem):
        extract.load_question(bad)


def test_run_combines_reads_checks_quotes_and_is_not_repeated(root, reads):
    from corpus import extract
    out = extract.run("smith2001a", QUESTION, SUBJECT, [])
    assert out["ran"] == 3                      # two reads shared 3 of 5 statements, so a third was made
    result = json.loads((extract.DIR / "smith2001a" / out["id"] / "result.json").read_text())
    rows = {s["quote"]: s for s in result["statements"]}
    assert len(rows) == 5
    first = rows["The Kirtland Formation is late Campanian in age (Jones, 1990)."]
    assert first["reads"] == [1, 2, 3] and first["citations"] == ["Jones, 1990", "Jones 1990"]
    assert first["quote_check"]["found"] and first["page"] == 1
    assert rows["Specimen A1 is Campanian, from locality 1."]["reads"] == [1, 2, 3]
    assert rows["Specimen A2 is Campanian, from locality 2."]["n"] != rows["Specimen A1 is Campanian, from locality 1."]["n"]
    assert rows["The Kirtland is Maastrichtian."]["quote_check"]["found"] is False
    image = rows["FIGURE: the chart shows the Kirtland in the Campanian"]
    assert image["from_image"] and image["quote_check"]["note"] == "from image"
    assert result["fields"]["figures"] == ["Fig. 2", "Table 1"]
    assert "{{paper}}" in json.loads((extract.DIR / "smith2001a" / out["id"] / "request.json").read_text())["prompt"]
    assert "late Campanian" in reads[0]

    again = extract.run("smith2001a", QUESTION, SUBJECT, [])
    assert again["id"] == out["id"] and again["ran"] == 0 and len(reads) == 3
    other = extract.run("smith2001a", QUESTION, SUBJECT, ["the lower beds"], reads=1)
    assert other["id"] == out["id"] + "b" and "- the lower beds" in reads[-1]


def test_translated_paper_is_sent_as_translation_then_original(root, reads):
    from corpus import extract, reader
    extract.run("li2010a", QUESTION, SUBJECT, [], reads=1)
    assert "Cretaceous." in reads[0] and reader.ORIGINAL_SEPARATOR.strip() in reads[0]
    assert reads[0].index("Cretaceous.") < reads[0].index("白垩纪")


def test_stale_only_when_the_folded_text_changes(root, reads):
    from corpus import extract
    out = extract.run("smith2001a", QUESTION, SUBJECT, [], reads=1)
    folder = extract.DIR / "smith2001a" / out["id"]
    path = root / "markdown" / "smith2001a.md"
    path.write_text(path.read_text(encoding="utf-8").replace("Aptian- Albian", "*Aptian–Albian*"), encoding="utf-8")
    state = extract.status(folder)
    assert state["status"] == "current" and "note" in state
    path.write_text(path.read_text(encoding="utf-8").replace("late Campanian", "late Carnpanian"), encoding="utf-8")
    shown = extract.describe(folder)
    assert shown["status"] == "stale" and shown["quotes"] == 3 and shown["still_verbatim"] == 2
    assert json.loads((folder / "result.json").read_text())["status"] == "stale"
    assert extract.run("smith2001a", QUESTION, SUBJECT, [], reads=1)["id"] == out["id"] + "b"


def test_newer_question_or_changed_subject_makes_an_extraction_stale(root, reads):
    from corpus import extract
    out = extract.run("smith2001a", QUESTION, SUBJECT, [], reads=1)
    folder = extract.DIR / "smith2001a" / out["id"]
    assert extract.status(folder, subject={**SUBJECT, "variants": ["Kirtland Shale"]})["status"] == "stale"
    extract.run("li2010a", {**QUESTION, "version": 2}, SUBJECT, [], reads=1)
    assert "version 2" in extract.status(folder)["reason"]


def test_evicted_and_struck_do_not_come_back(root, reads):
    from corpus import extract
    out = extract.run("smith2001a", QUESTION, SUBJECT, [], reads=1)
    wrong = next(s for s in extract.describe(extract.folder_of("smith2001a", out["id"]), statements=True)["statements"]
                 if s["quote"].startswith("Specimen A2"))
    extract.strike("smith2001a", out["id"], wrong["n"], "a specimen list line, not an age for the unit")
    extract.evict("smith2001a", out["id"], "test")
    shown = extract.describe(extract.folder_of("smith2001a", out["id"]), statements=True)
    assert shown["status"] == "evicted" and "statements" not in shown

    new = extract.run("smith2001a", QUESTION, SUBJECT, [], reads=1)
    assert new["id"] != out["id"] and new["struck"] == 1
    rows = extract.describe(extract.folder_of("smith2001a", new["id"]), statements=True)["statements"]
    struck = [s for s in rows if s["status"] == "struck"]
    assert [s["quote"] for s in struck] == ["Specimen A2 is Campanian, from locality 2."]
    assert struck[0]["reason"].startswith("a specimen list line")
    assert "evicted" in (extract.DIR / "smith2001a" / "index.md").read_text()


def test_failed_read_leaves_an_extraction_that_the_same_request_finishes(root, monkeypatch):
    from corpus import extract, reader
    calls = []

    def flaky(system, prompt, schema, **options):
        calls.append(1)
        if len(calls) == 2:
            raise reader.ReadFailed("the call failed: test", {"tools": ["StructuredOutput"]})
        return {"answer": ANSWERS[0], "model": "test-model"}

    monkeypatch.setattr(reader, "read", flaky)
    monkeypatch.setattr(extract, "ThreadPoolExecutor", SerialPool)
    with pytest.raises(reader.ReadFailed):
        extract.run("smith2001a", QUESTION, SUBJECT, [])
    folder = extract.extraction_folders("smith2001a")[0]
    assert extract.status(folder)["status"] == "incomplete" and (folder / "runs" / "2.failed.json").exists()
    out = extract.run("smith2001a", QUESTION, SUBJECT, [])
    assert out["id"] == folder.name and out["ran"] == 1 and len(calls) == 3
    assert not (folder / "runs" / "2.failed.json").exists()


class SerialPool:
    """ThreadPoolExecutor's interface, one call at a time, so order is fixed."""

    def __init__(self, max_workers=None):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def submit(self, function, *args):
        from concurrent.futures import Future
        future = Future()
        try:
            future.set_result(function(*args))
        except Exception as caught:          # every read is attempted, as in a real pool
            future.set_exception(caught)
        return future


def test_reader_refuses_an_api_key_other_tools_and_hook_output():
    from corpus import reader
    good = {"api_key_source": "none", "tools": ["StructuredOutput"], "mcp_servers": [], "hooks": [],
            "answer": {}, "is_error": False, "permission_denials": []}
    assert reader.verdict(dict(good)) is None
    assert "API" in reader.verdict({**good, "api_key_source": "ANTHROPIC_" + "API_KEY"})
    assert "tools other" in reader.verdict({**good, "tools": ["StructuredOutput", "Read"]})
    assert "hook" in reader.verdict({**good, "hooks": [{"name": "SessionStart", "printed": 12}]})
    assert "denied" in reader.verdict({**good, "permission_denials": [{"tool_name": "Bash"}]})
    limited = {**good, "answer": None, "is_error": True, "api_error_status": 429, "rate_limit": {"status": "rejected"}}
    assert "usage limit" in reader.verdict(limited) and limited["usage_limited"]


def test_reader_environment_drops_every_key_and_provider_variable(monkeypatch):
    from corpus import reader
    for name in ("ANTHROPIC_" + "API_KEY", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_BASE_URL", "CLAUDE_CODE_USE_BEDROCK"):
        monkeypatch.setenv(name, "x")
    env = reader.child_environment()
    assert not [name for name in env if name.startswith("ANTHROPIC_") or name.startswith("CLAUDE_CODE_USE_")]
    assert "PATH" in env
    args = reader.command(Path("/tmp/s.txt"), {}, model="sonnet", effort="high", images=False)
    assert "--bare" not in args and args[args.index("--tools") + 1] == ""
    assert args[args.index("--system-prompt-file") + 1] == "/tmp/s.txt" and "--system-prompt" not in args


def test_a_system_text_too_long_for_a_command_line_goes_in_a_file_that_is_removed(monkeypatch):
    """A paper in the system text can exceed the 1 MB a command's arguments
    may take (jones2026b): the text goes in a file, removed after the call."""
    import subprocess
    from corpus import reader
    seen = {}

    def fake_run(args, stdin, timeout, on_start):
        path = Path(args[args.index("--system-prompt-file") + 1])
        seen.update(path=path, text=path.read_text(encoding="utf-8"), longest=max(map(len, args)))
        return subprocess.CompletedProcess(args, 1, "", "failed")

    monkeypatch.setattr(reader, "run", fake_run)
    system = "Report what is printed.\n<paper>\n" + "Kirtland Formation. " * 100_000 + "\n</paper>"
    with pytest.raises(reader.ReadFailed):
        reader.read(system, "the question", {})
    assert seen["text"] == system and seen["longest"] < 10_000 and not seen["path"].exists()


def test_rename_moves_extractions_with_the_key_and_keeps_them_current(root, reads):
    from corpus import extract
    out = extract.run("smith2001a", QUESTION, SUBJECT, [], reads=1)
    (root / "markdown" / "smith2001a.md").rename(root / "markdown" / "smith2001b.md")
    assert extract.rename("smith2001a", "smith2001b") and not extract.rename("smith2001a", "smith2001c")
    assert extract.status(extract.folder_of("smith2001b", out["id"]))["status"] == "current"
    again = extract.run("smith2001b", QUESTION, SUBJECT, [], reads=1)
    assert again["id"] == out["id"] and again["ran"] == 0 and again["statements"] == 4


def test_rename_takes_supplements_and_our_mentions_of_the_key_and_a_changed_text_stays_stale(root, reads):
    from corpus import extract
    md = root / "markdown"
    (md / "supplementary").mkdir(exist_ok=True)
    paper = md / "smith2001a.md"
    text = paper.read_text(encoding="utf-8")
    paper.write_text(text + "\n[Erratum: see smith2001a-erratum.]\n", encoding="utf-8")
    (md / "supplementary" / "smith2001a-erratum.md").write_text(text, encoding="utf-8")
    out = extract.run("smith2001a", QUESTION, SUBJECT, [], reads=1)
    extra = extract.run("smith2001a-erratum", QUESTION, SUBJECT, [], reads=1)
    paper.rename(md / "smith2001b.md")
    (md / "supplementary" / "smith2001a-erratum.md").rename(md / "supplementary" / "smith2001b-erratum.md")
    assert extract.rename("smith2001a", "smith2001b")
    assert not (extract.DIR / "smith2001a-erratum").exists()
    renamed = (md / "smith2001b.md").read_text(encoding="utf-8")
    assert "see smith2001b-erratum." in renamed and "smith2001a" not in renamed
    assert extract.status(extract.folder_of("smith2001b", out["id"]))["status"] == "current"
    assert extract.status(extract.folder_of("smith2001b-erratum", extra["id"]))["status"] == "current"

    # The paper's text changes, then the key: the rename does not hide it.
    (md / "smith2001b.md").write_text(renamed + "\nA sentence the read never saw.\n", encoding="utf-8")
    (md / "smith2001b.md").rename(md / "smith2001c.md")
    extract.rename("smith2001b", "smith2001c")
    assert "see smith2001c-erratum." in (md / "smith2001c.md").read_text(encoding="utf-8")
    assert extract.status(extract.folder_of("smith2001c", out["id"]))["status"] == "stale"


def test_newest_extraction_is_current_and_eviction_restores_the_one_before(root, reads):
    from corpus import extract
    plain = extract.run("smith2001a", QUESTION, SUBJECT, [], reads=1)
    with_context = extract.run("smith2001a", QUESTION, SUBJECT, ["the lower beds"], reads=1)
    old, new = (extract.folder_of("smith2001a", out["id"]) for out in (plain, with_context))
    assert extract.status(old) == {"status": "superseded", "reason": f"replaced by {new.name}", "by": new.name}
    assert extract.status(new)["status"] == "current"
    assert "superseded" in (extract.DIR / "smith2001a" / "index.md").read_text()
    assert extract.run("smith2001a", QUESTION, SUBJECT, ["the lower beds"], reads=1)["ran"] == 0

    # The earlier read was made without context and the subject now has some:
    # evicting the newest does not make it current.
    extract.evict("smith2001a", new.name, "a bad read")
    back = extract.describe(old)
    assert back["status"] == "stale" and "now has context" in back["reason"]
    assert back["by_list"] == {"statements": 4}

    # Same context again: the newest is current, and evicting it restores the one before.
    third = extract.run("smith2001a", QUESTION, SUBJECT, ["the lower beds"], reads=1)
    fourth = extract.run("smith2001a", QUESTION, SUBJECT, ["the lower beds"], reads=1, again=True)
    assert third["id"] != fourth["id"] != new.name
    assert extract.status(extract.folder_of("smith2001a", third["id"]))["status"] == "superseded"
    extract.evict("smith2001a", fourth["id"], "a bad read")
    assert extract.status(extract.folder_of("smith2001a", third["id"]))["status"] == "current"


def test_figure_read_adds_only_image_statements_to_the_text_extraction(root, monkeypatch):
    from corpus import extract, reader
    import corpus.pdf.render as render
    image = root / "page.jpg"
    image.write_bytes(b"jpeg")
    monkeypatch.setattr(render, "page_image", lambda key, page, **kw: (image, 9))
    calls = []

    def fake(system, prompt, schema, images=None, **options):
        calls.append(images)
        answer = dict(ANSWERS[0])
        if images:
            answer["statements"] = [statement("The Kirtland is Maastrichtian.", 2),
                                    statement("FIGURE: the column puts the Kirtland at 74 Ma", 7, read_from_image=True)]
        else:
            answer["statements"] = ANSWERS[0]["statements"][:3]
        return {"answer": answer, "model": "test-model"}

    monkeypatch.setattr(reader, "read", fake)
    out = extract.run("smith2001a", QUESTION, SUBJECT, [], reads=1, pages=[7])
    assert out["ran"] == 2 and [bool(c) for c in calls] == [False, True]
    assert out["statements"] == 4 and out["from_image"] == 1 and out["figure_reads"] == [[7]]
    assert len(extract.extraction_folders("smith2001a")) == 1
    rows = extract.describe(extract.folder_of("smith2001a", out["id"]), statements=True)["statements"]
    assert [s["n"] for s in rows] == [1, 2, 3, 4]
    assert rows[3]["pages_supplied"] == [7] and rows[3]["from_image"] and rows[3]["figure_read"] == "p7"
    assert not any(s["quote"] == "The Kirtland is Maastrichtian." for s in rows)

    assert extract.run("smith2001a", QUESTION, SUBJECT, [], reads=1, pages=[7])["ran"] == 0
    assert extract.run("smith2001a", QUESTION, SUBJECT, [], reads=1, pages=[7, 9])["figure_reads"] == [[7], [7, 9]]

    newer = extract.run("smith2001a", QUESTION, SUBJECT, ["the lower beds"], reads=1)
    shown = extract.describe(extract.folder_of("smith2001a", newer["id"]))
    assert shown["from_image"] == 0 and shown["figure_reads_on_replaced_extractions"] == [[7], [7, 9]]


def test_any_change_of_context_makes_the_subjects_extractions_stale(root, reads):
    from corpus import extract
    one = extract.run("smith2001a", QUESTION, SUBJECT, ["the lower beds"], reads=1)
    two = extract.run("li2010a", QUESTION, SUBJECT, ["the lower beds"], reads=1)
    folders = [extract.folder_of("smith2001a", one["id"]), extract.folder_of("li2010a", two["id"])]
    assert [extract.status(f)["status"] for f in folders] == ["current", "current"]
    assert extract.status(folders[0], context=["the lower beds", "the upper beds"])["status"] == "stale"
    extract.run("li2010a", QUESTION, SUBJECT, ["the lower beds", "the upper beds"], reads=1)
    state = extract.status(folders[0])
    assert state["status"] == "stale" and "context has changed" in state["reason"]
    assert extract.status(folders[0], context=["the lower beds"])["status"] == "current"


def test_depth_decides_what_answers_a_request(root, reads):
    from corpus import extract
    tail = extract.run("smith2001a", QUESTION, SUBJECT, [], depth="tail")
    assert tail["depth"] == "tail" and tail["ran"] == 1 and tail["reads"] == 1
    assert tail["found_by_every_read"] is None and tail["shared_by_first_two_reads"] is None
    assert extract.run("smith2001a", QUESTION, SUBJECT, [], depth="tail")["ran"] == 0
    full = extract.run("smith2001a", QUESTION, SUBJECT, [], depth="full")
    assert full["id"] != tail["id"] and full["depth"] == "full" and full["ran"] >= 2
    assert extract.status(extract.folder_of("smith2001a", tail["id"]))["status"] == "superseded"
    answered = extract.run("smith2001a", QUESTION, SUBJECT, [], depth="tail")
    assert answered["id"] == full["id"] and answered["ran"] == 0 and answered["depth"] == "full"
    custom = extract.run("smith2001a", QUESTION, SUBJECT, [], depth="tail", model="haiku")
    assert custom["depth"] == "custom" and custom["id"] != full["id"]


def test_tail_does_not_quietly_replace_a_full_extraction_that_went_stale(root, reads):
    from corpus import extract
    extract.run("smith2001a", QUESTION, SUBJECT, ["the lower beds"], depth="full")
    changed = ["the lower beds", "the upper beds"]
    with pytest.raises(extract.Problem, match="read at full depth"):
        extract.run("smith2001a", QUESTION, SUBJECT, changed, depth="tail")
    assert extract.run("smith2001a", QUESTION, SUBJECT, changed, depth="tail", demote=True)["depth"] == "tail"


def test_a_run_without_context_must_say_so_and_changes_nothing_else(root, reads):
    from corpus import extract
    kept = extract.run("smith2001a", QUESTION, SUBJECT, ["the lower beds"], reads=1)
    with pytest.raises(extract.Problem, match="recorded context"):
        extract.run("li2010a", QUESTION, SUBJECT, [], reads=1)
    once = extract.run("smith2001a", QUESTION, SUBJECT, [], reads=1, no_context=True)
    assert once["status"] == "stale" and once["reason"] == extract.NO_CONTEXT and once["ran"] == 1
    assert extract.status(extract.folder_of("smith2001a", kept["id"]))["status"] == "current"
    assert extract.run("smith2001a", QUESTION, SUBJECT, [], reads=1, no_context=True)["ran"] == 0
    assert extract.run("smith2001a", QUESTION, SUBJECT, ["the lower beds"], reads=1)["id"] == kept["id"]


def test_a_book_held_as_chapters_is_not_read_whole(root, reads):
    import json

    from corpus import extract
    (root / "manifest.json").write_text(json.dumps({"smith2001a": {"chapters": [
        {"key": "li2010a", "chapter": 1, "title": "Beds", "pages": "1-9"}]}}), encoding="utf-8")
    with pytest.raises(extract.Problem, match=r"li2010a \(Beds, pp. 1-9\)"):
        extract.run("smith2001a", QUESTION, SUBJECT, [])
    assert extract.run("li2010a", QUESTION, SUBJECT, [], reads=1)["ran"] == 1


def test_cited_by_matches_reference_entries_now_and_keeps_weak_matches_apart(root, monkeypatch):
    from corpus import cited_by, extract, reader
    entry = "Jones, A. B. 1990. The stratigraphy and age of the Kirtland Shale of New Mexico. J. Geol. 1: 1-20."
    (root / "markdown" / "smith2001a.md").write_text(
        "<!-- page 1 -->\n\nThe Kirtland Formation is late Campanian in age (Jones, 1990).\n\n"
        "The upper beds are Maastrichtian (Brown, 1985).\n\n## References\n\n"
        "- Jones, A. B. 1990. The stratigraphy and age of the Kirt-\nland Shale of New Mexico. J. Geol. 1: 1-20.\n",
        encoding="utf-8")
    question = {**QUESTION, "name": "ages4", "union_fields": ["statements[].cited_works"],
                "reference_fields": ["statements[].cited_works[].reference_entry"],
                "citation_fields": ["statements[].cited_works[].citation_as_printed"]}
    first = {"statements": [
        {"quote": "The Kirtland Formation is late Campanian in age (Jones, 1990).", "pdf_page": 1,
         "cited_works": [{"citation_as_printed": "Jones, 1990", "reference_entry": entry.replace("Kirtland", "Kirt-land")}]},
        {"quote": "The upper beds are Maastrichtian (Brown, 1985).", "pdf_page": 1,
         "cited_works": [{"citation_as_printed": "Brown, 1985", "reference_entry": None}]}]}
    second = {"statements": [
        {"quote": "The Kirtland Formation is late Campanian in age (Jones, 1990).", "pdf_page": 1,
         "cited_works": [{"citation_as_printed": "Jones, 1990", "reference_entry": entry}]}]}
    answers = iter([first, second, first])
    monkeypatch.setattr(reader, "read", lambda *a, **k: {"answer": next(answers), "model": "test-model",
                                                         "seconds": 1, "tools": ["StructuredOutput"]})
    made = extract.run("smith2001a", question, SUBJECT, [])
    assert made["reference_entries"] == 1 and made["reference_entries_not_found"] == 0
    result = json.loads((extract.folder_of("smith2001a", made["id"]) / "result.json").read_text(encoding="utf-8"))
    works = result["statements"][0]["cited_works"]
    assert len(works) == 1 and works[0]["entry_check"] == {"found": True, "page": 1}

    manifest = {
        "jones1990a": {"year": "1990", "citation": {"author": "Jones, A. B.", "year": "1990",
                       "title": "The stratigraphy and age of the Kirtland Shale of New Mexico"}},
        "jones1990b": {"year": "1990", "citation": {"author": "Jones, A. B.", "year": "1990",
                       "title": "Fossil turtles of the San Juan Basin and their bearing on correlation"}},
        "brown1985a": {"year": "1985", "citation": {"author": "Brown, C.", "year": "1985",
                       "title": "A wholly different paper about the upper beds of the basin"}}}
    out = cited_by.cited_by(["jones1990a", "jones1990b", "brown1985a", "absent2000a"], manifest)
    by_key = {paper["key"]: paper for paper in out["papers"]}
    assert out["cannot_match"] == [{"key": "absent2000a", "reason": "not in the manifest"}]
    assert out["extractions_searched"] == 1 and out["extractions_without_entries"] == 0
    hit = by_key["jones1990a"]["subjects"]["ages4/kirtland"]["matches"]
    assert [(r["citing"], r["statement"], r["test"], r["entry_verbatim"]) for r in hit] == [("smith2001a", 1, "title", True)]
    near = by_key["jones1990b"]["subjects"]["ages4/kirtland"]
    assert near["matches"] == [] and near["near_misses"][0]["test"].startswith("first author and year")
    weak = by_key["brown1985a"]["subjects"]["ages4/kirtland"]
    assert weak["matches"] == [] and [r["citation_as_printed"] for r in weak["weak"]] == ["Brown, 1985"]


def test_a_quote_that_stops_before_its_sentence_does_is_flagged():
    p = part("<!-- page 1 -->\n\nAs NMMNH P-33902 and the holotype of *Ojoraptorsaurus* are from the same member, "
             "they are the same age.\n\n| Kirtland Shale | Campanian |\n\nThe unit is Campanian\n\nnext paragraph.\n")
    assert quotes.check([p], "As NMMNH P-33902 and the holotype of Ojoraptorsaurus are")["ends_mid_sentence"] is True
    assert quotes.check([p], "holotype of Ojoraptorsaurus are from the same member,")["ends_mid_sentence"] is True
    for whole in ("they are the same age.", "Kirtland Shale", "The unit is Campanian",
                  "As NMMNH P-33902 and the holotype of Ojoraptorsaurus are from the same member"):
        found = quotes.check([p], whole)
        assert found["found"] and ("ends_mid_sentence" in found) == whole.endswith("member")


def test_a_chapter_is_sent_with_the_entries_it_cites_from_its_books_list(root, monkeypatch):
    from corpus import extract, literature, reader
    (root / "markdown" / "book2004a.md").write_text(
        "<!-- page 1 -->\n\nPreface.\n\n<!-- page 9 -->\n\n## Literature Cited\n\n"
        "- Jones, A. B. 1990. The age of the Kirtland Shale. J. Geol. 1: 1-20.\n"
        "- ———. 1991. More on the Kirtland Shale. J. Geol. 2: 1-9.\n"
        "- Brown, C., 1985, Not cited by the chapter. J. Geol. 3: 5.\n\n<!-- page 10 -->\n\nIndex.\n", encoding="utf-8")
    (root / "markdown" / "smith2001a.md").write_text(
        "<!-- page 1 -->\n\nThe Kirtland Formation is late Campanian in age (Jones 1991; White 1970).\n", encoding="utf-8")
    (root / "manifest.json").write_text(json.dumps({"book2004a": {
        "chapters": [{"key": "smith2001a", "chapter": 1, "title": "Beds", "pages": "1-9"}],
        "reference_list": {"from_page": 9, "to_page": 9}}}), encoding="utf-8")
    question = {**QUESTION, "name": "ages4", "prompt": QUESTION["prompt"] + f"\nA block headed {literature.HEADING} may follow.",
                "reference_fields": ["statements[].cited_works[].reference_entry"]}
    assert extract.book_references("smith2001a", QUESTION) is None          # the prompt does not name the block
    sent = extract.paper_text("smith2001a", question)
    assert "- [Jones, A. B.] ———. 1991. More on the Kirtland Shale." in sent
    assert "Not cited by the chapter" not in sent and "1990. The age" not in sent
    assert sent.rstrip().endswith("no entry was found in the book's list: White 1970")
    answer = {"statements": [
        {"quote": "The Kirtland Formation is late Campanian in age (Jones 1991; White 1970).", "pdf_page": 1,
         "cited_works": [{"reference_entry": "———. 1991. More on the Kirtland Shale. J. Geol. 2: 1-9."}]},
        {"quote": "More on the Kirtland Shale.", "pdf_page": None, "cited_works": []}]}
    monkeypatch.setattr(reader, "read", lambda *a, **k: {"answer": answer, "model": "test-model", "seconds": 1,
                                                         "tools": ["StructuredOutput"]})
    made = extract.run("smith2001a", question, SUBJECT, [], depth="tail")
    result = json.loads((extract.folder_of("smith2001a", made["id"]) / "result.json").read_text(encoding="utf-8"))
    assert result["book_references"] == {"book": "book2004a", "entries": 1, "loose": 0, "unmatched": ["White 1970"]}
    assert result["statements"][0]["cited_works"][0]["entry_check"] == {"found": True, "page": None, "in": "book references"}
    assert result["statements"][1]["quote_check"]["found"] is False        # a statement quoted from the block


def test_candidates_reads_every_page_range_and_a_part_title_inside_a_series_title():
    from corpus import cite_match
    manifest = {"bauer1916a": {"year": "1916", "citation": {
        "author": "Bauer, C. M.", "year": "1916", "pages": "271-278",
        "title": "Contributions to the geology and paleontology of San Juan County, New Mexico. 1. Stratigraphy of "
                 "a part of the Chaco River Valley"}}}
    index = cite_match.build_index(manifest)
    entry = ("Bauer, C. M., 1916, Stratigraphy of a part of the Chaco River valley: U.S. Geol. Survey Prof. Paper "
             "98-P, p. 271-278, pis. 64-71, fig. 27.")
    assert cite_match.candidates(entry, index)[0]["test"] == "author, year and pages"
    assert cite_match.candidates(entry.replace("p. 271-278, ", ""), index)[0]["test"] == "title inside the paper's title"
    assert cite_match.candidates(entry.replace("Bauer, C. M.", "Reeside, J. B.").replace("271-278", "1-9"), index) == []


def test_table_signs_name_swallowed_text_and_stacked_rows():
    from corpus import tables
    text = ("<!-- page 3 -->\n\n| Specimen | Length | Width |\n|---|---|---|\n| MP 67.20.29<br>MP 91.18.23 | 12<br>14 | 3<br>4 |\n"
            "| MP 1.2.3 | 5 | 6 |\n\n<!-- page 4 -->\n\n| Unit | Feet |\n|---|---|\n"
            "| Bauer, C. M., 1916, Stratigraphy of a part of the Chaco River valley: U.S. Geol. Survey Prof. Paper 98. | 5 |\n"
            "| 6. Claystone, greenish-gray | 5.0 |\n\n| A | B |\n|---|---|\n| one | two |\n")
    first, second, third = tables.find(text)
    assert (first["page"], second["page"]) == (3, 4)
    assert tables.signs(first) == {"stacked rows": 1} and tables.kind(first) == "locality or specimen"
    assert tables.signs(second) == {"swallowed text": 1} and tables.kind(second) == "measured section"
    assert tables.signs(third) == {}


def test_tables_find_reads_html_tables():
    from corpus import tables
    text = ("<!-- page 5 -->\n\n<table>\n<tr>\n<th rowspan=\"2\">Formation.</th>\n<th>Thickness (feet).</th>\n</tr>\n"
            "<tr>\n<td>Kirtland shale</td>\n<td>836–1,180<br>0–455</td>\n</tr>\n</table>\n")
    (table,) = tables.find(text)
    assert table["page"] == 5 and table["html"]
    assert table["rows"] == [["Formation.", "Thickness (feet)."], ["Kirtland shale", "836–1,180<br>0–455"]]
    assert "uneven rows" not in tables.signs({**table, "rows": table["rows"] + [["a"]]})


def test_an_extraction_names_the_papers_unresolved_table_pages(root, reads):
    from corpus import extract
    (root / "manifest.json").write_text(json.dumps(
        {"smith2001a": {"conversion": {"table_pages_unresolved": [2]}}}), encoding="utf-8")
    out = extract.run("smith2001a", QUESTION, SUBJECT, [])
    shown = extract.describe(extract.folder_of("smith2001a", out["id"]), statements=True)
    assert shown["table_pages_unresolved"] == [2] and shown["table_pages_unresolved_now"] == [2]
    result = json.loads((extract.folder_of("smith2001a", out["id"]) / "result.json").read_text(encoding="utf-8"))
    marked = [s for s in result["statements"] if s.get("on_unresolved_table_page")]
    assert marked and all(s["quote_check"]["page"] == 2 for s in marked)
    assert shown["statements_on_unresolved_table_pages"] == len(marked)
    assert "PDF pages 2 of this paper" in (root / "extractions" / "smith2001a" / "index.md").read_text(encoding="utf-8")


def test_damaged_table_pages_not_yet_repaired_are_named_too(root, reads):
    from corpus import extract
    (root / "manifest.json").write_text(json.dumps({"smith2001a": {"conversion": {
        "table_pages_unresolved": [1], "table_check": {"damaged_table_pages": [1, 2]}}}}), encoding="utf-8")
    assert extract.unresolved_table_pages("smith2001a") == [1, 2]
    with pytest.raises(extract.Problem, match="table errors on PDF page 2 .*--ignore-damaged-tables"):
        extract.run("smith2001a", QUESTION, SUBJECT, [])
    assert not list((root / "extractions").glob("smith2001a/*/request.json"))      # refused before anything is stored
    assert not (root / "extractions" / "latest.json").exists()
    out = extract.run("smith2001a", QUESTION, SUBJECT, [], ignore_damaged_tables=True)
    folder = extract.folder_of("smith2001a", out["id"])
    assert json.loads((folder / "request.json").read_text(encoding="utf-8"))["damaged_tables_ignored"] == [2]
    assert extract.run("smith2001a", QUESTION, SUBJECT, [])["id"] == out["id"]     # a stored one needs no flag
    shown = extract.describe(folder, statements=True)
    assert shown["table_pages_unresolved"] == [1, 2]
    assert shown["table_pages_repair_with"] == "corpus repair table-pages --key smith2001a --pages 2"


def test_a_title_under_another_author_and_year_is_not_accepted_and_stubs_match_by_their_citation():
    from corpus import cite_match
    title = "Magnetic polarity zonation and biostratigraphy of Late Cretaceous and Paleocene continental deposits"
    manifest = {"lucas1982z": {"acquisition": {"pdf_path": "pdfs/lucas1982z.pdf", "acquired_for":
                               f"Lucas, S. G. and Schoch, R. M., 1982, Discussion: {title}: Am. J. Sci., v. 282, p. 920-927."}},
                "fassett1971z": {"acquisition": {"pdf_path": "pdfs/fassett1971z.pdf", "acquired_for":
                                 "Fassett, J. E. and Hinds, J. S., 1971, Geology and fuel resources of the Fruitland "
                                 "Formation and Kirtland Shale of the San Juan Basin: U.S. Geol. Survey Prof. Paper 676, 76 p."}}}
    index = cite_match.build_index(manifest)
    (row,) = cite_match.candidates(f"Lindsay, E. H., Butler, R. F. and Johnson, N. M., 1981, {title}: Am. J. Sci., v. 281, p. 390-435.", index)
    assert (row["key"], row["accepted"]) == ("lucas1982z", False)
    assert cite_match.candidates(f"Lucas, S. G. and Schoch, R. M., 1982, {title}: discussion: Am. J. Sci., v. 282, p. 920-927.", index)[0]["accepted"]
    hit = cite_match.candidates("Fassett, J. E. and Hinds, J. S., 1971, Geology and fuel resources of the Fruitland Formation "
                                "and Kirtland Shale of the San Juan Basin, New Mexico and Colorado: Professional Paper 676", index)[0]
    assert (hit["key"], hit["accepted"]) == ("fassett1971z", True)


def test_a_paper_not_in_the_bib_is_found_by_the_doi_in_its_recorded_citation():
    from corpus import cite_match, manifest
    stub = lambda text, **more: {"acquisition": {"pdf_path": "pdfs/x.pdf", "acquired_for": text}, **more}
    read = lambda text: manifest.cited_doi(stub(text))
    assert read("McIntosh, J. S. 1990. Species determination. pp. 53-69. doi:10.1017/CBO9780511608377.007") == "10.1017/cbo9780511608377.007"
    assert read("Varricchio, D. J. 2010. A distinct dinosaur life history? (doi: 10.1130/2010.2465(17)).") == "10.1130/2010.2465(17)"
    assert read("Bohor 1987. doi:10.1130/0091-7613(1987)15<896:SQGATK>2.3.CO;2.") == "10.1130/0091-7613(1987)15<896:sqgatk>2.3.co;2"
    assert read("Peyer 2006. doi:10.1671/0272-4634(2006)26[879:AROCFT]2.0.CO;2") == "10.1671/0272-4634(2006)26[879:arocft]2.0.co;2"
    assert read("Marsh, O. C. 1872. No DOI.") is None and manifest.cited_doi({}) is None
    # The bib's DOI wins, whichever entry comes first and whatever a citation says.
    entries = {"early1990z": stub("Early 1990. doi:10.1234/ABC"), "early1990a": {"doi": "10.1234/abc"},
               "late2000a": stub("Late 2000. doi:10.1234/wrong", citation={"doi": "10.1234/Right"}),
               "stub2001z": stub("Stub 2001. doi:10.1234/stub.")}
    index = cite_match.build_index(entries)
    assert {doi: key for doi, (key, _) in index["by_doi"].items()} == {
        "10.1234/abc": "early1990a", "10.1234/right": "late2000a", "10.1234/stub": "stub2001z"}
    assert cite_match.holds("Stub, A. 2001.", "10.1234/STUB", index) == ("stub2001z", True, "doi")


def test_quotes_split_with_a_short_tail_table_cells_and_unfinished_endings():
    from corpus import quotes
    text = ("<!-- page 3 -->\n\nThe Bisti Member comprises two brown-capped sandstones and a thin coal (Hunt,\n\n---\n\n"
            "<!-- page 4 -->\n\n# 218\n\nFIGURE 1. Distribution of the Fruitland and Kirtland Formations.\n\n"
            "1984). Where only one sandstone is present it is the Bisti.\n\n"
            "<table>\n<tr><td>Kirtland shale.</td><td>Light-gray shale. Fluviatile.</td><td>0–135</td></tr>\n"
            "<tr><td>Farmington sandstone member; gray sandstone.</td><td>480</td></tr>\n</table>\n\n"
            "The Kirtland shale may be divided into three members, all\n\n⁴¹ Gilmore, C. W., Reptilian faunas.\n")
    part = quotes.Part("text", "x.md", text=text)
    split = quotes.check([part], "The Bisti Member comprises two brown-capped sandstones and a thin coal (Hunt, 1984).")
    assert split["found"] and (split["page"], split["to_page"]) == (3, 4)
    assert not quotes.check([part], "a thin coal (Hunt, 1985).")["found"]
    cells = quotes.check([part], "Kirtland shale. | Light-gray shale. Fluviatile. | Farmington sandstone member; gray sandstone.")
    assert cells["found"] and cells["cells"] == 3 and cells["page"] == 4
    assert not quotes.check([part], "Kirtland shale. | Dark shale.")["found"]
    assert quotes.check([part], "The Kirtland shale may be divided into three members, all")["ends_mid_sentence"]


def test_figure_notes_from_two_reads_are_one_per_figure():
    from corpus import extract
    question = {**QUESTION, "figure_field": "figures"}
    answers = {1: {"statements": [], "figures": ["Plate I, geologic map (page 7): only the explanation is readable.",
                                                  "Figure 2 (page 36): naming of beds."]},
               2: {"statements": [], "figures": ["Plate I, geologic map and explanation (PDF page 7): Kirtland shale with Kkf; boundaries not readable.",
                                                  "Fig. 2, differences in naming of beds near Ojo Alamo (PDF page 36).",
                                                  "Correlation table (page 12)."]}}
    figures = extract.combine(question, answers, [], [])["fields"]["figures"]
    assert len(figures) == 3 and figures[0].startswith("Plate I, geologic map and explanation")


def test_a_quote_split_by_a_page_break_with_footnotes_under_it_is_found():
    from corpus import quotes
    text = ("<!-- page 28 -->\n\nThe Fruitland formation and the Kirtland shale together make up the Laramie formation of the\n\n"
            "⁸ For references to literature see footnote, p. 161.\n\n---\n\n<!-- page 29 -->\n\n"
            "older works dealing with the San Juan Basin. The Ojo Alamo sandstone was also included.\n")
    part = quotes.Part("text", "x.md", text=text)
    hit = quotes.check([part], "the Kirtland shale together make up the Laramie formation of the older works dealing with the San Juan Basin.")
    assert hit["found"] and (hit["page"], hit["to_page"]) == (28, 29)
    assert not quotes.check([part], "the Kirtland shale together make up the Laramie formation of the newer works dealing with the San Juan Basin.")["found"]


def test_a_table_caption_with_no_table_on_its_page_is_reported():
    from corpus import tables
    text = ("<!-- page 1 -->\n\nTABLE 1. Ages.\n\n| a | b |\n| --- | --- |\n| 1 | 2 |\n\n"
            "<!-- page 2 -->\n\nTABLE 13. Stratigraphic distribution of taxa.\n\nRunning text of the page goes on here.\n\n"
            "<!-- page 3 -->\n\nSee Table 2 for the dates. Table 2 is cited again.\n\n**Table 3.** Caption at the foot.\n\n"
            "<!-- page 4 -->\n\n| a | b |\n| --- | --- |\n| 1 | 2 |\n")
    assert tables.captions_without_table(text) == [2]


def test_recheck_updates_a_stored_quote_check_without_a_read(root, reads):
    from corpus import extract
    out = extract.run("smith2001a", QUESTION, SUBJECT, [])
    folder = extract.folder_of("smith2001a", out["id"])
    path = folder / "result.json"
    result = json.loads(path.read_text(encoding="utf-8"))
    was = dict(result["statements"][0]["quote_check"])
    result["statements"][0]["quote_check"] = {"found": False, "in": None, "page": None, "occurrences": 0}
    path.write_text(json.dumps(result), encoding="utf-8")
    calls = len(reads)
    changed = extract.recheck(folder)["changed"]
    assert len(reads) == calls and [c["n"] for c in changed] == [result["statements"][0]["n"]]
    assert json.loads(path.read_text(encoding="utf-8"))["statements"][0]["quote_check"] == was
    assert extract.recheck(folder)["changed"] == []
    (root / "markdown" / "smith2001a.md").write_text("<!-- page 1 -->\n\nOther text entirely.\n", encoding="utf-8")
    with pytest.raises(extract.Problem, match="text has changed"):
        extract.recheck(folder)


def test_a_figure_read_keeps_its_page_notes_even_with_no_statement(root, monkeypatch):
    from corpus import extract, reader
    import corpus.pdf.render as render
    image = root / "page.jpg"
    image.write_bytes(b"jpeg")
    monkeypatch.setattr(render, "page_image", lambda key, page, **kw: (image, 9))
    note = {"pdf_page": 7, "note": "Plate XXII: columnar sections; no formation boundary is labelled."}

    def fake(system, prompt, schema, images=None, **options):
        answer = {"statements": [] if images else ANSWERS[0]["statements"][:2]}
        if images:
            answer["image_notes"] = [note]
        return {"answer": answer, "model": "test-model"}

    monkeypatch.setattr(reader, "read", fake)
    out = extract.run("smith2001a", {**QUESTION, "image_note_field": "image_notes"}, SUBJECT, [], reads=1, pages=[7])
    assert out["from_image"] == 0 and out["figure_notes"] == [{"pages": [7], "notes": [note]}]


def test_recheck_refuses_a_superseded_extraction_whose_paper_changed(root, reads):
    from corpus import extract
    first = extract.run("smith2001a", QUESTION, SUBJECT, [])
    path = root / "markdown" / "smith2001a.md"
    path.write_text(path.read_text(encoding="utf-8") + "\nA new closing paragraph about the Kirtland Formation.\n", encoding="utf-8")
    extract.run("smith2001a", QUESTION, SUBJECT, [])
    with pytest.raises(extract.Problem, match="text has changed"):
        extract.recheck(extract.folder_of("smith2001a", first["id"]))


def test_matrix_rows_are_corrected_from_the_text_layer():
    import importlib.util
    import sys
    from pathlib import Path
    spec = importlib.util.spec_from_file_location("repair_matrix_rows", Path(__file__).parent.parent / "scripts" / "repair_matrix_rows.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules["repair_matrix_rows"] = module
    spec.loader.exec_module(module)
    block = ("| Taxon | 10 | 20 |\n|---|---|---|\n| *Marasuchus* | ?o???????? | ?????????? |\n"
             "| *Anabisetia* | ????????? | ?????????? |\n| BMNH A100 | ??0--1?0?? | 1?01100??1 |\n| *Unknown* | 0000000000 | 1111111111 |")
    layer = "Marasuchus ?0???????? ?????????? \r\nAnabisetia ?????1???? ?????? ????\r\nBMNH A100 ? ? 0 - - 1 ? 0 ? ? 1 ? 0 1 1 0 0 ? ? 1\r\n"
    new, fixed, same, left = module.repair_page(block, layer)
    assert (fixed, same, len(left)) == (2, 1, 1)
    assert "| *Marasuchus* | ?0???????? | ?????????? |" in new and "| *Anabisetia* | ?????1???? | ?????????? |" in new


def test_retranslate_replaces_only_the_named_page():
    import importlib.util
    import sys
    from pathlib import Path
    spec = importlib.util.spec_from_file_location("convert_retranslate", Path(__file__).parent.parent / "scripts" / "convert_retranslate.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules["convert_retranslate"] = module
    spec.loader.exec_module(module)
    text = "<!-- page 1 -->\n\nfirst\n\n<!-- page 2 -->\n\nold table\n\n<!-- page 3 -->\n\nlast\n"
    assert module.splice(text, 2, "new table") == "<!-- page 1 -->\n\nfirst\n\n<!-- page 2 -->\n\nnew table\n\n<!-- page 3 -->\n\nlast\n"
    assert module.splice(text, 3, "end").endswith("<!-- page 3 -->\n\nend\n\n")
    assert module.splice(text, 4, "x") is None
    assert module.pages_of(text, 9000) == {1: ["first"], 2: ["old table"], 3: ["last"]}
    assert module.page_spec("3, 5-7") == [3, 5, 6, 7]


def test_translation_page_checks_find_a_false_start_without_its_wording():
    import importlib.util
    from pathlib import Path
    spec = importlib.util.spec_from_file_location("qc_translations", Path(__file__).parent.parent / "scripts" / "qc_translations.py")
    qc = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(qc)
    german = ("oben verdickt und etwas nach hinten gekrümmt, auf der Oberseite ist er zweiteilig. " * 3).strip()
    english = ("thickened at the top and curved somewhat backward; on its upper surface it is divided in two. " * 3).strip()
    filler = "The vertebra is of the usual form and the centrum is long and low in this specimen of the animal. " * 4
    src = f"<!-- page 1 -->\n\n{german}\n\nDer Wirbel ist lang.\n"
    clean = f"<!-- page 1 -->\n\n{english}\n\n{filler}\n"
    assert qc.page_flags(src, clean, 2.6) == []
    echoed = f"<!-- page 1 -->\n\n{german}\n\n{english}\n\n{filler}\n"
    assert qc.page_flags(src, echoed, 2.6) == ["source-para(p. 1)"]
    doubled = f"<!-- page 1 -->\n\n{english}\n\n{filler}\n\nAgain:\n\n{english}\n\n{filler}\n"
    assert qc.page_flags(src, doubled, 2.6) == ["repeat(p. 1)"]


def test_a_paper_too_long_for_one_read_is_read_in_parts_and_stored_as_one_extraction(root, monkeypatch):
    from corpus import extract, reader
    monkeypatch.setattr(extract, "WHOLE_CHARACTERS", 300)
    monkeypatch.setattr(extract, "PART_CHARACTERS", 330)
    pad = "Nothing of note is printed in this paragraph of the text at all. "
    md = root / "markdown"
    (md / "long2000a.md").write_text(
        f"<!-- page 1 -->\n\nThe Kirtland Formation is late Campanian in age.\n\n{pad}\n\n"
        f"<!-- page 2 -->\n\n{pad * 2}\n\n<!-- page 3 -->\n\nThe Kirtland is Maastrichtian.\n\n{pad}\n", encoding="utf-8")
    from corpus import passages
    assert passages.WHOLE_CHARACTERS == 1_700_000 and passages.whole_read(1_700_001) == "parts"
    parts = extract.paper_parts("long2000a")
    assert [p["pages"] for p in parts] == [[1, 2], [3, 3]] and "part 2 of 2: PDF pages 3-3" in parts[1]["text"]
    assert extract.paper_parts("smith2001a") is None
    calls, fail = [], [True]

    def fake(system, prompt, schema, **options):
        calls.append(prompt)
        second = "part 2 of 2" in prompt
        if second and fail[0]:
            fail[0] = False
            raise reader.ReadFailed("the call failed", {})
        quote = "The Kirtland is Maastrichtian." if second else "The Kirtland Formation is late Campanian in age."
        return {"answer": {"mentioned": True, "figures": ["Fig. 2"] if second else [], "definitions": [],
                           "statements": [statement(quote, 3 if second else 1)]}, "model": "test-model", "seconds": 1}

    monkeypatch.setattr(reader, "read", fake)
    with pytest.raises(reader.ReadFailed):
        extract.run("long2000a", QUESTION, SUBJECT, [], depth="tail")
    done = extract.run("long2000a", QUESTION, SUBJECT, [], depth="tail")       # part 1 is not read again
    assert done["ran"] == 1 and len(calls) == 3 and done["status"] == "current"
    result = json.loads((extract.DIR / "long2000a" / done["id"] / "result.json").read_text())
    assert [s["quote_check"]["page"] for s in result["statements"]] == [1, 3]
    assert [p["pages"] for p in result["read_in_parts"]] == [[1, 2], [3, 3]]
    assert extract.merge_part_answers([{"a": ["x"], "b": False, "c": ""}, {"a": ["x", "y"], "b": True, "c": "z"}]) == {
        "a": ["x", "y"], "b": True, "c": "z"}


def test_page_markers_are_placed_by_each_pages_own_text():
    import importlib.util
    from pathlib import Path
    spec = importlib.util.spec_from_file_location("repair_page_markers", Path(__file__).parent.parent / "scripts" / "repair_page_markers.py")
    tool = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(tool)
    text = ("# A title of the paper\n\nThe first page says a number of things about the beds. The sentence runs over "
            "the page break and ends here on the second page of the paper.\n\nA last paragraph on the third page of it.\n")
    pages = {1: "A title of the paper\nThe first page says a number of things about the beds. The sentence runs over",
             2: "RUNNING HEAD OF THE JOURNAL 1999\nthe page break and ends here on the second page of the paper.",
             3: "", 4: "A last paragraph on the third page of it."}
    starts, used = tool.place(text, pages)
    assert sorted(starts) == [1, 2, 4] and used[2] == 1
    new = tool.insert(text, starts, sorted(pages))
    assert tool.MARKER.sub("", new).split() == text.split()
    assert "runs over \n\n<!-- page 2 -->\n\nthe page break" in new and "<!-- page 3 -->\n\n<!-- page 4 -->\n\nA last" in new


def test_a_reference_entry_opening_with_markup_still_gives_its_first_author():
    from corpus import cite_match
    assert cite_match.first_surname("**Bauer, C.M.** 1916. Contributions") == "bauer"
    assert cite_match.first_surname("- [12] *Gilmore CW. 1922.* Discovery") == "gilmore"
    assert cite_match.first_surname("3. D'Emic, M.D., 2011") == cite_match.first_surname("D'Emic, M.D., 2011")


def test_a_file_that_is_only_a_reference_list_counts_as_references_throughout():
    from corpus import passages
    entries = "\n\n".join(f"{n}.\n\nAlbright LB, Titus AL. Magnetostratigraphy of Upper Cretaceous strata in the Kirtland "
                          f"Formation, part {n}. Cretaceous Research. 2016;63: 77–94." for n in range(1, 13))
    text = "**S1 Text. References for the chart.**\n\n" + entries + "\n"
    finder = passages.ReferenceFinder(text)
    at = text.index("Kirtland Formation, part 7")
    assert finder.list_file and finder(at, at + 20)
    paper = "# A paper\n\n" + "\n\n".join("The Kirtland Formation is discussed here at some length, in prose." for _ in range(30)) + "\n\n" + entries
    assert not passages.ReferenceFinder(paper).list_file


def test_a_quote_that_is_a_whole_list_item_or_table_cell_does_not_end_mid_sentence():
    from corpus import quotes
    text = "- DM107:DM109, fill #CCFFCC: Kirtland Taxon A\n- next\n\n| Unit | Kirtland Taxon A | 75 |\n\nIt lies above a\nthin coal.\n"
    item = text.index("DM107"), text.index(" A\n") + 2
    cell = text.index("Kirtland Taxon A |"), text.index("Kirtland Taxon A |") + 16
    assert quotes.whole_item(text, item) and quotes.whole_item(text, cell)
    assert not quotes.whole_item(text, (text.index("fill"), item[1]))
    assert not quotes.whole_item(text, (text.index("It lies"), text.index("above a") + 7))


def test_supplement_mentions_name_their_files_and_match_held_supplements():
    import importlib.util
    from pathlib import Path
    spec = importlib.util.spec_from_file_location("supplements", Path(__file__).parent.parent / "scripts" / "supplements.py")
    tool = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(tool)
    assert tool.named_in("see [S1](#page-3) [Table](#page-3) and Supplementary Figures S2, Online Resource 3".replace("](#page-3)", "").replace("[", "")) \
        == [("table", "1"), ("figure", "2"), ("online resource", "3")]
    assert not any(p.search("a Supplement to number 3 of the journal, used to supplement the diet") for p in tool.FORMS.values())
    assert tool.FORMS["supplementary"].search("Supplemental Information") and tool.FORMS["data repository"].search("GSA Data Repository item 2016095")
    held = [{"key": "k-supplemental-s3", "name": "supplemental-s3", "opens_with": ["text S1"], "names": ["table S1", "text S1"]},
            {"key": "k-table-s2", "name": "table-s2", "opens_with": [], "names": []}]
    assert tool.match("text", "1", held)["held"] == "k-supplemental-s3" and tool.match("table", "2", held)["held"] == "k-table-s2"
    assert tool.match("table", "1", held) == {"held": None, "named_in": ["k-supplemental-s3"]}
    assert tool.match("figure", "3", held) == {"held": None, "same_number": ["k-supplemental-s3"]}
    assert [s for s in tool.sentences("See Fig. 2 and Table S1. The rest follows.")] == [(0, 24), (25, 42)]


def test_the_adjective_supplementary_counts_only_in_a_reference_position():
    import importlib.util
    from pathlib import Path
    spec = importlib.util.spec_from_file_location("supplements", Path(__file__).parent.parent / "scripts" / "supplements.py")
    tool = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(tool)

    def counted(text, year=2010):
        return tool.counted([n for n, p in tool.FORMS.items() if p.search(text)], text, year)
    assert not counted("a fork or supplementary rib") and not counted("Some of the supplemental fragments are lost")
    assert not counted("Much of this supplemental material was initially catalogued (in 1937) as part of the holotype")
    assert not counted("See the supplementary plates", 1950)
    assert counted("The matrix is given in the supplementary material.") and counted("| View supplementary material |")
    assert counted("all measurements are given (Supplementary Table 3)") and counted("Supplementary data")
    assert tool.of_another_work("The values differ (see his supplemental material table 2)")
    assert tool.of_another_work("Sues and Averianov (2009: fig. 2, electronic supplement 4), though")
    assert not tool.of_another_work("see Supplementary Table S2 for complete U–Pb isotopic data (Smith 2010)")


def test_an_image_only_read_gets_no_paper_text_and_is_stored_apart(root, monkeypatch):
    from corpus import extract, reader
    import corpus.pdf.render as render
    image = root / "page.jpg"
    image.write_bytes(b"jpeg")
    monkeypatch.setattr(render, "page_image", lambda key, page, **kw: (image, 9))
    prompts = []

    def fake(system, prompt, schema, images=None, **options):
        prompts.append((prompt, bool(images)))
        answer = dict(ANSWERS[0])
        answer["statements"] = ([statement("Specimen A1 is Campanian, from locality 1.", 2),
                                 statement("a label the conversion does not have", 2),
                                 statement("FIGURE: the column puts the Kirtland at 74 Ma", 2, read_from_image=True)]
                                if images else ANSWERS[0]["statements"][:3])
        return {"answer": answer, "model": "test-model"}

    monkeypatch.setattr(reader, "read", fake)
    out = extract.run("smith2001a", QUESTION, SUBJECT, [], reads=1, pages=[2], image_only=True)
    text_prompt, image_prompt = prompts[0][0], prompts[1][0]
    assert out["ran"] == 2 and "Specimen A1" in text_prompt
    assert "Specimen A1" not in image_prompt and "text is not supplied" in image_prompt and prompts[1][1]
    assert out["statements"] == 3 and out["from_image"] == 0 and out["figure_reads"] == []
    assert out["image_only_reads"] == [{"pages": [2], "statements": 3}]
    result = extract.read_json(extract.folder_of("smith2001a", out["id"]) / "result.json")
    apart = result["image_only_reads"][0]
    assert apart["name"] == "p2-image-only" and all(s["image_only_read"] == "p2-image-only" for s in apart["statements"])
    found = {s["quote"]: s["quote_check"]["found"] for s in apart["statements"] if not s.get("from_image")}
    assert found == {"Specimen A1 is Campanian, from locality 1.": True, "a label the conversion does not have": False}
    assert extract.run("smith2001a", QUESTION, SUBJECT, [], reads=1, pages=[2], image_only=True)["ran"] == 0
    assert extract.run("smith2001a", QUESTION, SUBJECT, [], reads=1, pages=[2])["figure_reads"] == [[2]]
    with pytest.raises(extract.Problem):
        extract.run("smith2001a", QUESTION, SUBJECT, [], reads=1, image_only=True)


def test_a_title_match_is_refused_when_pages_or_year_say_it_is_another_work():
    from corpus import cite_match
    title = "Magnetic polarity zonation and biostratigraphy of Late Cretaceous and Paleocene continental deposits, San Juan Basin, New Mexico"
    manifest = {
        "lucas1982z": {"in_bib": False, "acquisition": {"pdf_path": "x", "acquired_for":
                       f"Lucas, S. G. and Schoch, R. M., 1982, Discussion: {title}: American Journal of Science, v. 282, p. 920-927."}},
        "fassett2000z": {"in_bib": False, "acquisition": {"pdf_path": "x", "acquired_for":
                         "Fassett, J. E., 2000, Geology and coal resources of the Fruitland Formation, Chapter Q, in Kirschbaum, M. A., "
                         "eds., Geologic Assessment of Coal in the Colorado Plateau: Arizona, Colorado, New Mexico, and Utah: "
                         "U.S. Geological Survey Professional Paper 1625-B, p. Q1-Q132."}}}
    idx = cite_match.build_index(manifest, repo=__import__("pathlib").Path("/nonexistent"))

    def accepted(entry):
        return [r["key"] for r in cite_match.candidates(entry, idx) if r["accepted"]]
    assert accepted(f"——, 1981, {title}: American Journal of Science, v. 281, p. 390–435.") == []
    assert accepted(f"Lucas, S. G. and Schoch, R. M., 1982, Discussion of {title}: Am. Jour. Sci., v. 282, p. 920-927.") == ["lucas1982z"]
    assert accepted(f"——, 1982, Discussion: {title}: Am. Jour. Sci., v. 282, p. 921-927.") == ["lucas1982z"]     # pages overlap
    assert accepted("107. Fassett, J. E. in *Geologic Assessment of Coal in the Colorado Plateau: Arizona, Colorado, New Mexico, "
                    "and Utah* (eds M. A. Kirschbaum) Q1-Q132 (U.S. Geological Survey Professional Paper 1625–B, 2000).") == ["fassett2000z"]
    assert cite_match.first_surname("[Brown, B., 1910. The Cretaceous Ojo Alamo beds](http://x)") == "brown"


def test_an_extraction_whose_reads_are_being_made_is_running_not_incomplete(root, monkeypatch):
    import os
    from corpus import extract, reader
    seen = {}

    def fake(system, prompt, schema, **options):
        folder = extract.extraction_folders("smith2001a")[0]
        seen["during"] = extract.status(folder)["status"]
        with pytest.raises(extract.Problem):
            extract.run("smith2001a", QUESTION, SUBJECT, [], reads=1)
        return {"answer": ANSWERS[0], "model": "test-model"}

    monkeypatch.setattr(reader, "read", fake)
    out = extract.run("smith2001a", QUESTION, SUBJECT, [], reads=1)
    folder = extract.folder_of("smith2001a", out["id"])
    assert seen["during"] == "running" and out["status"] == "current" and not (folder / extract.RUNNING).exists()
    (folder / "result.json").rename(folder / "result.kept")
    extract.store(folder / extract.RUNNING, {"pid": 2 ** 22 + 12345, "started": "then"})       # a run that died
    assert extract.status(folder)["status"] == "incomplete"
    extract.store(folder / extract.RUNNING, {"pid": os.getpid(), "started": "then"})
    assert extract.status(folder)["status"] == "running"


def test_the_printed_page_is_read_from_page_edges_and_counted_across_a_page_that_prints_none(monkeypatch):
    from corpus import printed
    pages = {1: ["A TITLE", "text"], 2: ["372 SULLIVAN AND LUCAS", "text"], 3: ["THE KIRTLANDIAN 373", "text"],
             4: ["374 SULLIVAN AND LUCAS", "text"], 5: ["a plate", "12"], 6: ["04", "text"], 7: ["text", "377"]}
    monkeypatch.setattr(printed, "edge_lines", lambda key: pages)
    printed.offsets.cache_clear()
    assert printed.printed_page("k", 3)["printed"] == "373" and printed.printed_page("k", 3)["how"] == "printed on the page"
    five = printed.printed_page("k", 5)
    assert five["printed"] == "375" and "both sides" in five["how"]
    assert printed.printed_page("k", 6)["printed"] == "376"          # "04" is a misread, not page 4
    assert printed.printed_page("k", 1)["printed"] == "371" and "after it only" in printed.printed_page("k", 1)["how"]
    printed.offsets.cache_clear()


def test_a_text_layer_a_page_behind_its_images_gives_the_page_the_image_shows(monkeypatch, tmp_path):
    # molnar1996a: the image of printed p. 643 (PDF p. 5) carries the text of
    # p. 642; the first layer page belongs to no image, and the sheet BHL adds
    # at the end has its own text.
    import pypdfium2
    from corpus import printed
    layer = ["638\nthe end of another paper", "A TITLE\ntext", "640\ntext", "RUNNING HEAD 641\ntext", "642\ntext",
             "RUNNING HEAD 643\ntext", "This file was generated 15 January 2025"]

    class Doc(list):
        close = staticmethod(lambda: None)

    class Page(str):
        get_textpage = lambda self: self
        get_text_bounded = lambda self: str(self)

    (tmp_path / "k.pdf").touch()
    monkeypatch.setattr(printed, "PDF_DIR", tmp_path)
    monkeypatch.setattr(printed, "paper_paths", lambda key: [])
    monkeypatch.setattr(pypdfium2, "PdfDocument", lambda path: Doc(map(Page, layer)))
    for behind, expected in ((1, ["639", "640", "641", "642", "643"]), (0, ["638", "639", "640", "641", "642"])):
        entry = {"conversion": {"text_layer": {"pages_behind": behind}}}
        monkeypatch.setattr(printed.manifest, "load", lambda *a, **k: {"k": entry})
        for cached in (printed.layer_pages_behind, printed.edge_lines, printed.offsets):
            cached.cache_clear()
        assert [printed.printed_page("k", n)["printed"] for n in range(1, 6)] == expected
        assert printed.edge_lines("k")[7] == ["This file was generated 15 January 2025"] * 2
    for cached in (printed.layer_pages_behind, printed.edge_lines, printed.offsets):
        cached.cache_clear()


def test_an_excerpt_of_two_page_runs_gives_each_run_its_own_numbers_and_counts_nothing_across_the_break(monkeypatch):
    from corpus import printed
    pages = {1: ["268 GEOLOGY", "t"], 2: ["A CHAPTER 269", "t"], 3: ["270 GEOLOGY", "t"], 4: ["A CHAPTER 271", "t"],
             5: ["PLATE"], 6: ["A CHAPTER 275", "t"],
             7: ["LATER SEDIMENTS 353", "t"], 8: ["354 GEOLOGY", "t"], 9: ["LATER SEDIMENTS 355", "t"],
             10: ["356 GEOLOGY", "t"], 11: ["LATER SEDIMENTS 357", "t"]}
    monkeypatch.setattr(printed, "edge_lines", lambda key: pages)
    printed.offsets.cache_clear()
    assert [printed.printed_page("k", n)["printed"] for n in (1, 4, 7, 11)] == ["268", "271", "353", "357"]
    assert printed.printed_page("k", 5)["printed"] is None              # a plate between a run and a lone page
    six = printed.printed_page("k", 6)
    assert six["printed"] is None and six["candidates"] == ["275"]
    printed.offsets.cache_clear()


def test_a_page_number_inside_a_running_head_beats_citation_years(monkeypatch):
    from corpus import printed
    # olshevsky1991a: the page number sits between the two halves of the
    # footer; the list's lines end in author years, and three of those had
    # fitted one run (PDF 129 read as "1970"). printed = PDF - 5.
    pages = {}
    for n in range(120, 140):
        year = f"Colbert & D. A. Russell, {1841 + n}"            # 1969 on PDF 128, 1971 on PDF 130 ...
        foot = (f"Parainfraclass Archosauria Cope, 1869 {n - 5} Theropodomorpha nov." if n % 2 == 0
                else f"Theropodomorpha nov. {n - 5} Mesozoic Meanderings #2")
        pages[n] = [year, "text", foot] if n != 129 else [year, "text", "Mesozoic Meanderings #2"]
    monkeypatch.setattr(printed, "edge_lines", lambda key: pages)
    printed.offsets.cache_clear()
    assert [printed.printed_page("k", n)["printed"] for n in (128, 129, 130, 131)] == ["123", "124", "125", "126"]
    printed.offsets.cache_clear()


@pytest.mark.parametrize("line, numbers", [
    ("Page 15 of 54 O. W. M. Rauhut et al.", ["15"]),                      # the page count is not a page
    ("Copyright # 2006 John Wiley & Sons, Ltd.", []),                      # Wiley's layer writes © as #
    ("© 2004 NRC Canada", []),
    ("3 0 LOWER CRETACEOUS STRATIGRAPHY, SOUTHEASTERN ARIZONA", ["3"]),    # OCR split "30": not the 0
    ("Table 3 Continued.", []),
    ("This file was generated 28 January 2025 at 00:46 UTC", []),
    ("PLoS ONE | www.plosone.org 5 July 2009 | Volume 4 | Issue 7 | e6190", ["5"]),
    (":PROF. SEELEY ON THE MAXILLARY BONE OF A NEW DINOSAUR, 439", ["439"]),  # a page after a comma
    ("Suborder: Deinonychosauria Colbert & D. A. Russell, 1969", []),      # a year after a comma
    ("0 S E S", []),                                                       # no page is numbered 0
])
def test_numbers_on_a_page_edge(line, numbers):
    from corpus import printed
    assert printed.numbers_on([line]) == numbers


def test_footnote_markers_on_an_unnumbered_first_page_are_not_its_page_number(monkeypatch):
    from corpus import printed
    # sprinkel1999z: front matter that happens to end lines in 0 and 1, then
    # the article's first page (PDF 6) with affiliation footnotes "3 ..." and
    # "4 ...", then pages printing 2, 3, 4 ... (printed = PDF - 5).
    pages = {3: ["STATE OF UTAH", "Edition 0"], 4: ["multiply by 1"],
             6: ["REDEFINING THE LOWER CRETACEOUS", "3 U.S. Geological Survey, Denver", "4 1611-C Rancho Santa Fe Road"],
             **{n: [f"{n - 5} Utah Geological Survey" if n % 2 else f"Redefining the Lower Cretaceous {n - 5}", "t"]
                for n in range(7, 15)}}
    monkeypatch.setattr(printed, "edge_lines", lambda key: pages)
    printed.offsets.cache_clear()
    assert printed.printed_page("k", 6)["printed"] != "3"
    assert [printed.printed_page("k", n)["printed"] for n in (7, 8, 14)] == ["2", "3", "9"]
    printed.offsets.cache_clear()


def test_second_read_starts_once_the_first_reads_response_has_begun(root, monkeypatch):
    """Reads of one request share their prompt: started together, each writes
    the paper into the prompt cache. The others wait for the first's response
    to begin (when the cache can be read), and still run beside it."""
    import threading
    import time
    from corpus import extract, reader
    events, lock = [], threading.Lock()

    def note(what):
        with lock:
            events.append((what, time.monotonic()))

    def fake(system, prompt, schema, on_start=None, **options):
        n = "lead" if on_start else "follow"
        note(n + " called")
        if on_start:
            time.sleep(0.05)
            note("lead response began")
            on_start()
        time.sleep(0.3)
        note(n + " done")
        return {"answer": ANSWERS[0], "model": "test-model", "seconds": 1,
                "usage": {"input_tokens": 2, "cache_creation_input_tokens": 0 if not on_start else 900,
                          "cache_read_input_tokens": 900 if not on_start else 0, "output_tokens": 50}}

    monkeypatch.setattr(reader, "read", fake)
    out = extract.run("smith2001a", QUESTION, SUBJECT, [], reads=2)
    at = dict(events)
    assert at["follow called"] >= at["lead response began"]      # waited for the response to begin
    assert at["follow called"] < at["lead done"]                  # but did not wait for the read to end
    assert out["cache_write"] == 900 and out["cache_read"] == 900 and out["output"] == 100 and out["input"] == 4
    result = json.loads((extract.DIR / "smith2001a" / out["id"] / "result.json").read_text())
    assert [r["tokens"]["cache_read"] for r in result["reads"]] == [0, 900]


def test_a_first_read_that_fails_does_not_hold_up_the_others(root, monkeypatch):
    import time
    from corpus import extract, reader
    monkeypatch.setattr(extract, "FOLLOW_WAIT", 60)
    started = time.monotonic()

    def fake(system, prompt, schema, on_start=None, **options):
        if on_start:                     # fails before its response begins and never signals
            raise reader.ReadFailed("the call failed: test", {"tools": ["StructuredOutput"]})
        return {"answer": ANSWERS[0], "model": "test-model", "seconds": 1}

    monkeypatch.setattr(reader, "read", fake)
    with pytest.raises(reader.ReadFailed):
        extract.run("smith2001a", QUESTION, SUBJECT, [], reads=2)
    assert time.monotonic() - started < 10
    folder = extract.extraction_folders("smith2001a")[0]
    assert (folder / "runs" / "2.json").exists() and (folder / "runs" / "1.failed.json").exists()


def test_reader_signals_when_the_response_begins_and_again_at_the_end(monkeypatch, tmp_path):
    import sys
    import time
    from corpus import reader
    monkeypatch.setattr(reader, "empty_folder", lambda: tmp_path)
    script = ("import json,sys,time; sys.stdin.read();"
              "print(json.dumps({'type':'system','subtype':'init'}),flush=True);"
              "print(json.dumps({'type':'stream_event','event':{'type':'message_start'}}),flush=True);"
              "time.sleep(0.5); print(json.dumps({'type':'result'}),flush=True)")
    calls = []
    out = reader.run([sys.executable, "-c", script], "the paper", 30, lambda: calls.append(time.monotonic()))
    ended = time.monotonic()
    assert out.returncode == 0 and out.stdout.count("\n") == 3
    assert len(calls) == 1 and ended - calls[0] >= 0.4            # signalled at message_start, not at the end


SYSTEM_LAYOUT = {**QUESTION, "system": "Report what is printed.\n\n<paper>\n{{paper}}\n</paper>",
                 "prompt": "The paper is in the system prompt.\nUnit: {{subject.name}} ({{subject.variants}})\n"
                           "{{context}}Marker {{page_marker}}"}


def test_the_paper_may_stand_in_the_system_text_ahead_of_the_question(root, monkeypatch, tmp_path):
    from corpus import extract, reader
    calls = []

    def fake(system, prompt, schema, **options):
        calls.append((system, prompt))
        return {"answer": ANSWERS[0], "model": "test-model", "seconds": 1}

    monkeypatch.setattr(reader, "read", fake)
    out = extract.run("smith2001a", SYSTEM_LAYOUT, SUBJECT, [], reads=1)
    system, prompt = calls[0]
    assert system.startswith("Report what is printed.\n\n<paper>\n") and "late Campanian" in system
    assert system.endswith("\n</paper>") and "{{paper}}" not in system
    assert prompt.startswith("The paper is in the system prompt.\nUnit: Kirtland") and "late Campanian" not in prompt
    folder = extract.DIR / "smith2001a" / out["id"]
    assert json.loads((folder / "runs" / "1.json").read_text())["paper_in"] == "system"

    for system_text, prompt_text in (("{{paper}}", "{{paper}}"), ("Report.", "Unit"), ("{{subject.name}} {{paper}}", "Unit")):
        bad = tmp_path / "q.json"
        bad.write_text(json.dumps({**QUESTION, "system": system_text, "prompt": prompt_text}), encoding="utf-8")
        with pytest.raises(extract.Problem):
            extract.load_question(bad)
    good = tmp_path / "q.json"
    good.write_text(json.dumps(SYSTEM_LAYOUT), encoding="utf-8")
    assert extract.paper_in(extract.load_question(good)) == "system"


def test_moving_the_paper_to_the_system_text_leaves_stored_extractions_current(root, reads):
    """The layout is not part of an extraction's identity: a question file
    that moves {{paper}} without a new version answers from what is stored."""
    from corpus import extract
    out = extract.run("smith2001a", QUESTION, SUBJECT, [], reads=1)
    folder = extract.DIR / "smith2001a" / out["id"]
    assert json.loads((folder / "runs" / "1.json").read_text()).get("paper_in") == "prompt"
    again = extract.run("smith2001a", SYSTEM_LAYOUT, SUBJECT, [], reads=1)
    assert again["id"] == out["id"] and again["ran"] == 0 and len(reads) == 1
    assert extract.status(folder)["status"] == "current"


def test_parts_and_image_only_reads_put_their_text_where_the_question_says(root, monkeypatch):
    from corpus import extract, reader
    import corpus.pdf.render as render
    image = root / "page.jpg"
    image.write_bytes(b"jpeg")
    monkeypatch.setattr(render, "page_image", lambda key, page, **kw: (image, 9))
    monkeypatch.setattr(extract, "WHOLE_CHARACTERS", 300)
    monkeypatch.setattr(extract, "PART_CHARACTERS", 330)
    pad = "Nothing of note is printed in this paragraph of the text at all. "
    (root / "markdown" / "long2000a.md").write_text(
        f"<!-- page 1 -->\n\nThe Kirtland Formation is late Campanian in age.\n\n{pad}\n\n"
        f"<!-- page 2 -->\n\n{pad * 2}\n\n<!-- page 3 -->\n\nThe Kirtland is Maastrichtian.\n\n{pad}\n", encoding="utf-8")
    calls = []

    def fake(system, prompt, schema, images=None, **options):
        calls.append((system, prompt, bool(images)))
        return {"answer": {"mentioned": True, "figures": [], "definitions": [],
                           "statements": [statement("The Kirtland is Maastrichtian.", 3)]}, "model": "test-model"}

    monkeypatch.setattr(reader, "read", fake)
    extract.run("long2000a", SYSTEM_LAYOUT, SUBJECT, [], depth="tail", pages=[3], image_only=True)
    text_calls = [c for c in calls if not c[2]]
    assert ["part 1 of 2" in s for s, _, _ in text_calls] == [True, False]
    assert ["part 2 of 2" in s for s, _, _ in text_calls] == [False, True]
    assert all("Kirtland" not in p.split("Unit: ")[0] and "{{paper}}" not in s + p for s, p, _ in calls)
    system, prompt, _ = [c for c in calls if c[2]][0]
    assert "is not supplied for this read" in system and "Maastrichtian" not in system + prompt


def test_a_trial_run_is_stored_apart_and_changes_nothing_about_the_extractions(root, reads, tmp_path):
    """A Haiku tail trial beside a stored tail extraction: the stored one
    stays current and keeps answering; the trial is found, finished and
    listed only as a trial."""
    from corpus import extract
    stored = extract.run("smith2001a", QUESTION, SUBJECT, [], depth="tail")
    folder = extract.folder_of("smith2001a", stored["id"])
    latest_before = (extract.DIR / "latest.json").read_text()
    trial = extract.run("smith2001a", {**QUESTION, "version": 2}, SUBJECT, [], depth="tail", model="haiku",
                        trial="haiku-tail")
    assert trial["trial"] == "haiku-tail" and trial["ran"] == 1 and trial["status"] == "current"
    assert trial["depth"] == "custom" and trial["id"] == stored["id"]          # the same name, in its own folder
    home = extract.folder_of("smith2001a", trial["id"], "haiku-tail")
    assert home.parent == extract.DIR / "smith2001a" / "trials" / "haiku-tail"
    assert extract.extraction_folders("smith2001a") == [folder]
    assert (extract.DIR / "latest.json").read_text() == latest_before        # version 2 recorded nowhere
    assert extract.status(folder)["status"] == "current"
    again = extract.run("smith2001a", QUESTION, SUBJECT, [], depth="tail")
    assert again["id"] == stored["id"] and again["ran"] == 0                  # the stored read still answers
    same = extract.run("smith2001a", {**QUESTION, "version": 2}, SUBJECT, [], depth="tail", model="haiku",
                       trial="haiku-tail")
    assert same["ran"] == 0 and same["id"] == trial["id"]
    with pytest.raises(extract.Problem):
        extract.run("smith2001a", QUESTION, SUBJECT, [], trial="Haiku tail")
    shown = extract.describe(home, statements=True)
    assert shown["trial"] == "haiku-tail" and shown["status"] == "current" and shown["statements"]
    assert "output" in shown and "cache_read" in shown
    assert extract.evict("smith2001a", trial["id"], "test", "haiku-tail")["status"] == "evicted"
    assert extract.status(folder)["status"] == "current"


def test_rename_merges_into_a_key_that_already_has_extractions(root, reads):
    """A duplicate key retired in favour of the bib key: its extractions join
    the bib key's, and stay current; a folder name taken there stops it."""
    import shutil
    from corpus import extract
    md = root / "markdown"
    shutil.copy(md / "smith2001a.md", md / "smith2001z.md")
    kept = extract.run("smith2001a", QUESTION, SUBJECT, [], reads=1, trial="t")
    moved = extract.run("smith2001z", QUESTION, SUBJECT, [], reads=1)
    clash = extract.run("smith2001z", QUESTION, SUBJECT, [], reads=1, trial="t")
    with pytest.raises(extract.Problem, match="already under smith2001a"):
        extract.rename("smith2001z", "smith2001a")
    assert extract.folder_of("smith2001z", moved["id"]).is_dir()                  # nothing moved
    extract.evict("smith2001z", clash["id"], "test", "t")
    shutil.rmtree(extract.folder_of("smith2001z", clash["id"], "t"))
    (md / "smith2001z.md").unlink()
    assert extract.rename("smith2001z", "smith2001a")
    assert not (extract.DIR / "smith2001z").exists()
    folder = extract.folder_of("smith2001a", moved["id"])
    assert extract.status(folder)["status"] == "current"
    assert extract.describe(folder)["key"] == "smith2001a"
    assert extract.folder_of("smith2001a", kept["id"], "t").is_dir()
    assert moved["id"] in (extract.DIR / "smith2001a" / "index.md").read_text()


def test_extract_find_with_replaced_gives_the_statements_of_the_read_before(root, reads, monkeypatch, capsys):
    import importlib.util
    import sys
    from corpus import extract
    plain = extract.run("smith2001a", QUESTION, SUBJECT, [], reads=1)
    again = extract.run("smith2001a", QUESTION, SUBJECT, [], reads=1, again=True)
    spec = importlib.util.spec_from_file_location("extract_find", Path(__file__).resolve().parents[1] / "scripts" / "extract_find.py")
    find = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(find)
    monkeypatch.setattr(sys, "argv", ["extract_find", "--question", QUESTION["name"], "--subject", SUBJECT["slug"],
                                      "--with-replaced"])
    assert find.main() == 0
    out = json.loads(capsys.readouterr().out)
    [row] = out["current"]
    assert row["id"] == again["id"]
    assert row["replaced"]["id"] == plain["id"] and row["replaced"]["status"] == "superseded"
    assert len(row["replaced"]["statements"]) == 4
    # Without the option nothing is added.
    monkeypatch.setattr(sys, "argv", ["extract_find", "--question", QUESTION["name"], "--subject", SUBJECT["slug"]])
    find.main()
    assert "replaced" not in json.loads(capsys.readouterr().out)["current"][0]


# ---------------------------------------------------------------- extract commit

@pytest.fixture
def repo(root, reads, monkeypatch):
    """The corpus of `root` as a git repository with one commit; returns a
    function that runs git in it."""
    import subprocess
    for name in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE", "GIT_PREFIX"):
        monkeypatch.delenv(name, raising=False)     # set when the tests run from a hook

    def run(*args):
        return subprocess.run(["git", *args], cwd=root, check=True, capture_output=True, text=True).stdout

    run("init", "-q")
    for name, value in (("user.name", "Test"), ("user.email", "test@example.org"), ("commit.gpgsign", "false"),
                        ("core.hooksPath", str(root / "hooks"))):
        run("config", name, value)
    (root / ".gitignore").write_text("extractions/.lock\nindex/\nhooks/\n")
    run("add", ".gitignore", "markdown")
    run("commit", "-q", "-m", "papers")
    return run


def in_git(repo, path):
    return repo("show", f"HEAD:extractions/{path}")


ZUNI = {"slug": "zuni", "name": "Zuni", "variants": []}
ABO = {"slug": "abo", "name": "Abo", "variants": []}


def test_commit_takes_the_chosen_extractions_and_only_their_lines(repo, root):
    from corpus import extract, extract_commit
    zuni = extract.run("smith2001a", QUESTION, ZUNI, [], reads=1)["id"]
    out = extract_commit.commit("Zuni", subjects=["zuni"])
    assert out["new"] == 1 and out["commit"] == repo("rev-parse", "HEAD").strip()
    assert repo("status", "--porcelain") == ""

    # Two more subjects of the same paper: only one is committed.
    abo = extract.run("smith2001a", QUESTION, ABO, [], reads=1)["id"]
    kirtland = extract.run("smith2001a", QUESTION, SUBJECT, [], reads=1)["id"]
    dry = extract_commit.commit(None, question="ages", subjects=["ab*"], dry_run=True)
    assert dry["commit"] is None and dry["new"] == 1 and repo("log", "--format=%s").split("\n")[0] == "Zuni"
    out = extract_commit.commit("Abo", question="ages", subjects=["ab*"])
    assert out["extractions"] == {"ages/abo": {"new": 1, "changed": 0, "in_selection": 1, "status": {"current": 1}}}
    index = in_git(repo, "smith2001a/index.md")
    assert kirtland not in index and index.index(abo) < index.index(zuni)       # sorted, though committed later
    assert "ages/kirtland" not in in_git(repo, "latest.json") and "ages/abo" in in_git(repo, "latest.json")
    left = repo("status", "--porcelain", "-uall")
    assert abo not in left and kirtland in left

    # Once everything is in, git and the disk agree without further work.
    extract_commit.commit("the rest", everything=True)
    assert repo("status", "--porcelain") == ""
    assert in_git(repo, "smith2001a/index.md") == (extract.DIR / "smith2001a" / "index.md").read_text()
    assert extract_commit.commit("nothing", everything=True)["commit"] is None


def test_commit_brings_statuses_up_to_date(repo, root):
    from corpus import extract, extract_commit
    out = extract.run("smith2001a", QUESTION, SUBJECT, [], reads=1)
    extract_commit.commit("a read", everything=True)
    path = root / "markdown" / "smith2001a.md"
    path.write_text(path.read_text(encoding="utf-8").replace("late Campanian", "late Santonian"), encoding="utf-8")
    done = extract_commit.commit("marks", subjects=["kirtland"])
    assert (done["new"], done["changed"]) == (0, 1)
    assert json.loads(in_git(repo, f"smith2001a/{out['id']}/result.json"))["status"] == "stale"
    assert "| stale |" in in_git(repo, "smith2001a/index.md")
    assert repo("status", "--porcelain").split() == ["M", "markdown/smith2001a.md"]


def test_commit_takes_only_the_chosen_struck_quotes(repo, root):
    from corpus import extract, extract_commit
    for subject in (SUBJECT, ABO):
        out = extract.run("smith2001a", QUESTION, subject, [], reads=1)
        extract.strike("smith2001a", out["id"], 1, "not an age")
    extract_commit.commit("Abo", subjects=["abo"])
    assert list(json.loads(in_git(repo, "smith2001a/struck.json"))) == ["ages/abo"]


def test_commit_leaves_what_others_have_staged_and_committed(repo, root, monkeypatch):
    from corpus import extract, extract_commit
    extract.run("smith2001a", QUESTION, SUBJECT, [], reads=1)
    (root / "theirs.txt").write_text("staged by another session")
    repo("add", "theirs.txt")
    real, moved = extract_commit.build, []

    def build(*args):
        built = real(*args)
        if not moved:                              # another session commits while this commit is prepared
            moved.append(1)
            (root / "other.txt").write_text("x")
            repo("add", "other.txt")
            repo("commit", "-q", "-m", "other", "--", "other.txt")
        return built

    monkeypatch.setattr(extract_commit, "build", build)
    extract_commit.commit("mine", everything=True)
    assert repo("log", "--format=%s").split() == ["mine", "other", "papers"]
    assert "other.txt" in repo("ls-tree", "-r", "--name-only", "HEAD")
    assert "theirs.txt" not in repo("ls-tree", "-r", "--name-only", "HEAD")
    assert repo("status", "--porcelain") == "A  theirs.txt\n"


def test_commit_refuses_without_a_selection_a_message_or_the_hook(repo, root):
    from corpus import extract, extract_commit
    out = extract.run("smith2001a", QUESTION, SUBJECT, [], reads=1)
    with pytest.raises(extract.Problem):
        extract_commit.commit("m")
    with pytest.raises(extract.Problem):
        extract_commit.commit(" ", everything=True)
    hook = root / "hooks" / "pre-commit"
    hook.parent.mkdir()
    hook.write_text("#!/bin/sh\ngit diff --cached --name-only | grep -q request.json && echo refused >&2 && exit 1\nexit 0\n")
    hook.chmod(0o755)
    with pytest.raises(extract.Problem, match="refused"):
        extract_commit.commit("m", everything=True)
    hook.unlink()
    # A read still being made is named, not committed.
    unfinished = extract.DIR / "smith2001a" / (out["id"] + "b")
    unfinished.mkdir()
    (unfinished / "request.json").write_text((extract.DIR / "smith2001a" / out["id"] / "request.json").read_text())
    done = extract_commit.commit("m", everything=True)
    assert done["unfinished"] == [f"extractions/smith2001a/{unfinished.name}"]
    assert unfinished.name not in repo("ls-tree", "-r", "--name-only", "HEAD") + in_git(repo, "smith2001a/index.md")
    # One that is in git already, its reads never finished, keeps its row.
    repo("add", "extractions")
    repo("commit", "-q", "-m", "by hand")
    extract_commit.commit("m", everything=True)
    assert unfinished.name in in_git(repo, "smith2001a/index.md") and repo("status", "--porcelain") == ""
