"""scripts/manifest_stubs.py: pairing bib keys that have no PDF with held stubs."""
import manifest_stubs


def _stub(note=None):
    return {"in_bib": False, "acquisition": {"pdf_path": "pdfs/x.pdf", "note": note}}


def _bib(title, doi=None):
    return {"in_bib": True, "doi": doi, "citation": {"title": title},
            "acquisition": {"pdf_path": None}}


def _corpus(tmp_path, markdown):
    (tmp_path / "markdown").mkdir()
    for name, text in markdown.items():
        (tmp_path / "markdown" / name).write_text(text, encoding="utf-8")
    return tmp_path


def _pairs(rows):
    return {(r["key"], r["stub"], r["test"]) for r in rows}


def test_doi_title_and_words(tmp_path):
    root = _corpus(tmp_path, {
        "dai2026z.md": "Article in Press <https://doi.org/10.1038/s42003-026-11373-8>\n# Other words",
        "young1958z.md": "# NEW SAUROPODS FROM CHINA\n\nYOUNG CHUNG-CHIEN",
        "jasinski2016z.md": "# Validity of the pachycephalosaurid Stegoceras novomexicanum\n\n"
                            "A Late Cretaceous dinosaur (Dinosauria) is reassessed.",
    })
    (root / "extractions" / "dai2026z").mkdir(parents=True)
    m = {
        "dai2026z": _stub(), "young1958z": _stub(), "jasinski2016z": _stub(),
        "dai2026a": _bib("New metriacanthosaurid theropod", doi="10.1038/S42003-026-11373-8"),
        "young1958b": _bib("New sauropods from China"),
        "young1958a": _bib("The dinosaurian remains of Laiyang, Shantung"),
        "jasinski2016a": _bib("The validity of the Late Cretaceous pachycephalosaurid "
                              "Stegoceras novomexicanum (Dinosauria)"),
    }
    rows = manifest_stubs.match(m, root)
    assert _pairs(rows) == {("dai2026a", "dai2026z", "doi"),
                            ("young1958b", "young1958z", "title"),
                            ("jasinski2016a", "jasinski2016z", "words")}
    assert [r["extractions"] for r in rows if r["key"] == "dai2026a"] == [True]


def test_translated_stub_matches_on_original_and_note(tmp_path):
    root = _corpus(tmp_path, {
        "hennig1937z.md": "# 11. The East African Fault Staircase",
        "hennig1937z.original.md": "# 11. Die ostafrikanische Bruchtreppe",
        "dietrich1933z.md": "# PALAEONTOGRAPHICA\n\nCONTRIBUTIONS",
    })
    m = {
        "hennig1937z": _stub(),
        "dietrich1933z": _stub(note="Dietrich, W. O. 1933. Zur Stratigraphie und Palaeontologie "
                                    "der Tendaguruschichten. Palaeontographica Supplement VII."),
        "hennig1937a": _bib("Die ostafrikanische Bruchtreppe [The East African step-fault system]"),
        "dietrich1933a": _bib("Zur Stratigraphie und Palaeontologie der Tendaguruschichten "
                              "[On the stratigraphy and paleontology of the Tendaguru Beds]"),
    }
    assert _pairs(manifest_stubs.match(m, root)) == {
        ("hennig1937a", "hennig1937z", "title"), ("dietrich1933a", "dietrich1933z", "title")}


def test_quoted_title_is_check_and_yields_to_a_title_match(tmp_path):
    title = "A note on the geology of the country around Tendaguru, Lindi District"
    root = _corpus(tmp_path, {
        "schuchert1934z.md": f"# The Upper Jurassic age of the beds\n\nParkinson's paper, {title}, says",
        "parkinson1930z.md": f"# {title}",
    })
    m = {"schuchert1934z": _stub(), "parkinson1930a": _bib(title)}
    assert _pairs(manifest_stubs.match(m, root)) == {("parkinson1930a", "schuchert1934z", "check")}
    m["parkinson1930z"] = _stub()
    assert _pairs(manifest_stubs.match(m, root)) == {("parkinson1930a", "parkinson1930z", "title")}


def test_held_bib_keys_and_short_titles_of_other_authors_are_left_alone(tmp_path):
    root = _corpus(tmp_path, {"insole1994z.md": "# The Isle of Wight\n\nA field guide"})
    m = {"insole1994z": _stub(), "gale2019a": _bib("The Isle of Wight"),
         "held2000a": {"in_bib": True, "citation": {"title": "The Isle of Wight field guide to everything"},
                       "acquisition": {"pdf_path": "pdfs/held2000a.pdf"}}}
    assert manifest_stubs.match(m, root) == []
