"""tables.without_table: captions whose table the converter dropped."""
from corpus.tables import captions, without_table

GRID = "| Age | Unit |\n|---|---|\n| Plioceno | Fm. Mogna |\n"


def page(n, text):
    return f"<!-- page {n} -->\n\n{text}\n\n"


def test_a_caption_without_its_table_is_found():
    text = page(1, "Prose.") + page(2, "**Tabla 3.** Cuadro de correlación de las unidades.\n\nMás prosa.") + page(3, "Prose.")
    assert without_table(text) == [("3", 2)]


def test_a_table_on_the_page_or_beside_it_satisfies_the_caption():
    assert without_table(page(4, "Table 1. Ages of the units.\n\n" + GRID)) == []
    assert without_table(page(4, "## TABLE IV\n\nAges of the units.") + page(5, GRID)) == []
    assert without_table(page(4, "Table 1. Ages of the units.") + page(5, "x") + page(6, GRID)) == [("1", 4)]


def test_an_html_table_counts():
    html = "<table><tr><td>a</td></tr><tr><td>b</td></tr></table>"
    assert without_table(page(1, "Cuadro 2. Edades absolutas.\n\n" + html)) == []


def test_a_continued_table_needs_only_one_of_its_captions():
    text = page(1, "Table 2. Measurements in mm.\n\n" + GRID) + page(2, "x") + page(3, "Table 2. (Continued)")
    assert without_table(text) == []


def test_sentences_that_open_with_a_table_are_not_captions():
    for line in ("Table 3 shows the ages of the units.", "Table 2), which lists them all.", "Tables of the units follow.",
                 "Table 1 and Table 2 give the ages.", "Table 2.", "Tabla 1 muestra las edades."):
        assert captions(page(1, line)) == [], line


def test_text_without_page_markers_gives_nothing():
    assert without_table("Table 1. Ages of the units.") == []


def test_intake_qc_flags_the_paper(tmp_path, monkeypatch):
    import intake_qc
    monkeypatch.setattr(intake_qc, "MD_DIR", tmp_path)
    (tmp_path / "a2001a.md").write_text(page(1, "Table 1. Ages of the units."), encoding="utf-8")
    (tmp_path / "a2001a.original.md").write_text(page(7, "Tabla 1. Edades de las unidades."), encoding="utf-8")
    assert intake_qc.missing_tables_note("a2001a") == "1 table caption(s) with no table: 1 (p. 7)"
