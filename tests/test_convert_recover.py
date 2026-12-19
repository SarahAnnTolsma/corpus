"""convert_recover.apply: the page's markers survive, and a refused write leaves the cache alone."""

import pytest

pytest.importorskip("numpy")  # the vision extra installs it, CI's does not
import convert_recover as cr  # noqa: E402
from corpus import pages  # noqa: E402


@pytest.fixture
def dirs(tmp_path, monkeypatch):
    monkeypatch.setattr(cr, "MD_DIR", tmp_path / "markdown")
    monkeypatch.setattr(cr, "CACHE_DIR", tmp_path / "cache")
    (tmp_path / "markdown").mkdir()
    written = []
    monkeypatch.setattr(cr.vision_cache, "write", lambda d, i, entry: written.append((i, entry)))
    return tmp_path, written


def test_an_old_read_starting_with_blank_lines_keeps_the_marker_on_its_line(dirs):
    tmp, written = dirs
    old = "\n\nedges of water bodies, garbled o\nsh"
    md = "end of page one\n\n---\n\n<!-- page 2 -->" + old + "\n\n---\n\n<!-- page 3 -->\n\nthird"
    (tmp / "markdown" / "k.md").write_text(md, encoding="utf-8")
    assert cr.apply("k", 2, old, "edges of water bodies, clean.")
    out = (tmp / "markdown" / "k.md").read_text(encoding="utf-8")
    assert pages.numbers(out) == [2, 3]
    assert "<!-- page 2 -->\n\nedges of water bodies, clean.\n\n---" in out
    assert written and written[0][0] == 1


def test_a_refused_write_leaves_markdown_and_cache_alone(dirs):
    tmp, written = dirs
    md = "<!-- page 1 -->\n\nold text\n\n---\n\n<!-- page 2 -->\n\nnext"
    (tmp / "markdown" / "k.md").write_text(md, encoding="utf-8")
    assert not cr.apply("k", 1, "old text", "new text\n<!-- page 9 -->\n")
    assert (tmp / "markdown" / "k.md").read_text(encoding="utf-8") == md
    assert written == []
