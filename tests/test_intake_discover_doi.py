"""scripts/intake_discover.py: a pending PDF printing another manifest key's DOI is flagged."""
import importlib.util
import sys
from pathlib import Path

import pytest

pytest.importorskip("pypdfium2")
spec = importlib.util.spec_from_file_location("intake_discover",
                                              Path(__file__).parents[1] / "scripts" / "intake_discover.py")
discover = importlib.util.module_from_spec(spec)
sys.modules["intake_discover"] = discover    # @dataclass looks its module up there
spec.loader.exec_module(discover)


class _Page:
    def __init__(self, text):
        self.text = text

    def get_textpage(self):
        return self

    def get_text_bounded(self):
        return self.text


MANIFEST = {
    "smith2026a": {"citation": {"doi": "10.1080/02724634.2026.2728669"}},
    "jones2001a": {"citation": {"doi": "10.1016/j.cretres.2001.0001"}},
    "doe1999a": {"citation": {}},
}


@pytest.fixture
def pdf_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(discover, "PDF_DIR", tmp_path)
    (tmp_path / "smith2026a.pdf").write_bytes(b"%PDF")
    return tmp_path


def warn(key, pages):
    return discover.detect_doi_match(key, [_Page(t) for t in pages], MANIFEST,
                                     discover.doi_index(MANIFEST))


def test_publisher_named_copy_of_a_held_paper_is_flagged(pdf_dir):
    w = warn("A new albertosaurine", ["Journal homepage\r\nDOI: 10.1080/02724634.2026.2728669\r\n"])
    assert "smith2026a" in w and "held" in w


def test_doi_broken_over_two_lines_still_matches(pdf_dir):
    w = warn("download", ["https://doi.org/10.1080/02724634.\r\n2026.2728669\r\n"])
    assert w and "smith2026a" in w


def test_bib_key_without_pdf_says_so(pdf_dir):
    w = warn("download", ["Cretaceous Research. doi:10.1016/j.cretres.2001.0001."])
    assert "jones2001a (no PDF yet)" in w


def test_cover_sheet_then_doi_on_page_2(pdf_dir):
    assert "smith2026a" in warn("x", ["Cover sheet, no identifier", "DOI 10.1080/02724634.2026.2728669"])


def test_own_doi_on_the_page_is_silent_even_with_cited_dois(pdf_dir):
    assert warn("smith2026a", ["10.1080/02724634.2026.2728669 cites 10.1016/j.cretres.2001.0001"]) is None


def test_in_bib_key_holding_another_paper_is_flagged(pdf_dir):
    assert "smith2026a" in warn("doe1999a", ["DOI: 10.1080/02724634.2026.2728669"])


def test_no_doi_no_warning(pdf_dir):
    assert warn("download", ["A scanned 1925 bulletin with no identifier"]) is None
