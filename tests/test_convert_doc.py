"""scripts/convert_doc.py: Word supplements with headings and section pages."""
import importlib.util
from pathlib import Path

import pytest

pytest.importorskip("markdownify")
spec = importlib.util.spec_from_file_location("convert_doc", Path(__file__).parents[1] / "scripts" / "convert_doc.py")
convert_doc = importlib.util.module_from_spec(spec)
spec.loader.exec_module(convert_doc)

HTML = """<html><head><title>Characters for Proc</title><style type="text/css">
p.p1 {margin: 0.0px; font: 16.0px 'Times New Roman'}
p.p2 {margin: 0.0px; font: 12.0px 'Times New Roman'}
p.p3 {margin: 0.0px; font: 14.0px Arial}
p.p4 {margin: 0.0px; font: 12.0px 'Courier New'}
</style></head><body>
<p class="p2">Supplementary information to a paper about a dinosaur, long enough to be the body text of it.</p>
<p class="p3">Methods</p>
<p class="p2">The matrix follows, one row per taxon, in the body family once more with a good many words.</p>
<p class="p2"><i>Marasuchus lilloensis</i></p>
<p class="p4">???000????  0-0?0-0???</p>
</body></html>"""


def test_a_monospace_matrix_is_code_not_a_heading_and_the_title_property_is_not_text():
    text, pages, counts = convert_doc.html_sections(HTML)
    assert "Characters for Proc" not in text
    assert counts == {1: 1} and pages == 2 and "# Methods" in text
    assert "```\n???000????  0-0?0-0???\n```" in text
    assert "# ???" not in text


def test_bold_runs_split_around_spans_are_joined():
    html = ('<html><head></head><body><p class="p7"><b>Phylogenetic </b><span class="s1"><b>a</b></span>'
            '<b>nalysi</b><span class="s1"><b>s</b></span></p>'
            '<p class="p7">Holotype of <b><i>Taurovenator violantei</i></b><b>.</b> Plain <i>M</i>. <i>intrepidus</i></p>'
            '</body></html>')
    text, _, _ = convert_doc.html_sections(html)
    assert "**Phylogenetic analysis**" in text
    assert "****" not in text and "***Taurovenator violantei*.**" in text
    assert "*M*. *intrepidus*" in text      # a space between runs is text, not a seam to join


def test_bold_holding_only_a_space_keeps_the_space():
    html = '<html><head></head><body><p class="p4"><b>Figure 5: </b>Examples of<b> </b>convex</p></body></html>'
    text, _, _ = convert_doc.html_sections(html)
    assert "Examples of convex" in text


def test_a_literal_asterisk_in_a_heading_is_kept():
    html = ('<html><head><style type="text/css">p.p1 {margin: 0.0px; font: 14.0px Arial}\n'
            "p.p2 {margin: 0.0px; font: 12.0px 'Times New Roman'}</style></head><body>"
            '<p class="p2">Body text of the supplement, long enough to be its main family by a good margin.</p>'
            '<p class="p1">A. Author1*, <b>B. Author</b>2</p>'
            '<p class="p2">More body text of the supplement, so that the larger type is the heading.</p></body></html>')
    text, _, _ = convert_doc.html_sections(html)
    assert "# A. Author1\\*, B. Author2" in text


C = "\x07"
PLAIN = ("Table 1 Ages\n"
         + C + "Age" + C + "1σ" + C + "" + C + C                       # header row, an empty third column
         + "CX2 sandstone\n1" + C + "228" + C + "2" + C + "" + C + C  # label line, then a row
         + "2" + C + "231" + C + "2" + C + "" + C + C
         + "Discordant\n3" + C + "186" + C + "5" + C + "" + C + C + "\n"
         + "Notes after the table.\n")


def test_rows_rebuilt_from_cell_marks():
    runs = convert_doc.cell_runs(PLAIN)
    assert len(runs) == 1
    first, last = runs[0]
    tokens = "\n".join(PLAIN.split("\n")[first:last + 1]).split(C)
    assert 5 in convert_doc.row_widths(tokens)
    body, rows = convert_doc.cell_markdown(PLAIN, 5)
    assert rows == 3
    assert "| 1 | 228 | 2 |" in body and "| 3 | 186 | 5 |" in body
    assert "**CX2 sandstone**" in body and "**Discordant**" in body
    assert body.count("|  | Age | 1σ |") == 3       # header repeated after each label; empty column dropped
    assert body.index("Table 1 Ages") < body.index("| 1 |") < body.index("Notes after the table.")


def test_a_width_that_does_not_end_rows_on_an_empty_mark_is_refused():
    with pytest.raises(ValueError, match="widths that do"):
        convert_doc.cell_markdown(PLAIN, 4)
