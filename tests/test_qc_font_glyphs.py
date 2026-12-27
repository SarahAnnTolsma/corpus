"""The shape check behind `corpus qc font-glyphs`: a glyph is judged by what it
draws, whatever character the text layer gives."""
import pytest

np = pytest.importorskip("numpy")  # the vision extra installs it, CI's does not

import qc_font_glyphs as tool

pytestmark = pytest.mark.skipif(not tool.reference("2"), reason="no reference typeface on this machine")


def drawn(ch):
    """A record holding `ch` as drawn by a reference face."""
    return {"glyphs": [tool.reference(ch)[-1]]}


@pytest.mark.parametrize("claimed, symbol", [("2", "−"), (",", "<"), (".", ">"), ("8", "°"), ("5", "="), ("6", "±"),
                                             ("$", "≥"), ("N", ">"), ("3", "×")])
def test_a_symbol_under_another_character_is_suspect(claimed, symbol):
    verdict, nearest, near, own = tool.judge(drawn(symbol), claimed)
    assert verdict == "SUSPECT"
    assert nearest == symbol
    assert near < own


@pytest.mark.parametrize("ch", list("23568N.,()+%"))
def test_a_character_that_draws_itself_agrees(ch):
    assert tool.judge(drawn(ch), ch)[0] == "agrees"


def test_a_glyph_that_could_not_be_drawn_is_not_passed():
    assert tool.judge({"glyphs": []}, "2")[0] == "not drawn"


def test_trim_finds_the_ink():
    a = np.zeros((10, 10))
    a[2:5, 3:9] = 1
    ink, box = tool.trim(a)
    assert ink.shape == (3, 6) and box == (2, 5, 3, 9)
    assert tool.trim(np.zeros((4, 4))) is None
