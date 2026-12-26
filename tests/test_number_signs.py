"""Signs lost beside numbers are put back only where the numbers settle the place."""
from corpus.repair.number_signs import plain, plan


def code(sign, a=None, b=None, gap_a=False, gap_b=False, chained=False):
    return {"sign": sign, "a": a, "gap_a": gap_a, "b": b, "gap_b": gap_b, "chained": chained}


def fixed(layer, found, md):
    text, _ = plain(md, 0, len(md))
    edits, left = plan(layer, found, text)
    for a, b, new, _ in sorted(edits, reverse=True):
        text = text[:a] + new + text[b:]
    return " ".join(text.split()), left


def test_pairs_in_cells_and_lists():
    layer = "1 0.0315 \x03 0.00069 200.0 \x03 4.3"
    found = [code("±", "0.0315", "0.00069", True, True), code("±", "200.0", "4.3", True, True)]
    assert fixed(layer, found, "| 1 | 0.0315 0.00069 | 200.0 4.3 |") == ("| 1 | 0.0315 ± 0.00069 | 200.0 ± 4.3 |", 0)
    assert fixed("35, 257\x01300", [code("–", "257", "300")], "35, 257300.") == ("35, 257–300.", 0)
    # placed already: nothing to do
    assert fixed("35, 257\x01300", [code("–", "257", "300")], "35, 257–300.") == ("35, 257–300.", 0)


def test_a_run_of_numbers():
    found = [code("°", "29", "06", chained=True), code("′", "06", "24")]
    assert fixed("(29\x0106\x0224 S)", found, "(290624 S)")[0] == "(29°06′24 S)"


def test_signs_before_and_after():
    assert fixed("from \x0327.6 to 110\x01", [code("–", None, "27.6"), code("°", "110")], "from 27.6 to 110")[0] == "from –27.6 to 110°"
    assert fixed("300\x02 500\x02", [code("*", "300"), code("*", "500")], "| 300 | 500\\* |")[0] == "| 300\\* | 500* |"


def test_what_the_numbers_do_not_settle_is_left():
    # the page prints 27.6 without a sign as well
    assert fixed("\x0327.6 and 27.6", [code("–", None, "27.6")], "27.6 and 27.6") == ("27.6 and 27.6", 1)
    # "1–33" run together is not the 133 of "123–133"
    text, _ = fixed("123\x01133 and 1\x0133", [code("–", "123", "133")], "123–133 and 133")
    assert text == "123–133 and 133"
    # a dash set apart is an empty cell, not a minus
    assert fixed("183 \x01 470", [code("–", "183", "470", True, True)], "| 183 | | 470 |") == ("| 183 | | 470 |", 0)
    # a glyph nobody has identified
    assert fixed("5\x059", [code(None, "5", "9")], "59 m") == ("59 m", 1)


def test_a_greek_letter_in_place_is_seen():
    assert fixed("(\x0113C) 2\x02", [code("δ", None, "13"), code("σ", "2")], "(δ13C) 2σ")[0] == "(δ13C) 2σ"


def test_a_sign_in_the_cell_before():
    found = [code("×", None, "4.7")]
    assert fixed("\x034.7", found, "| × | 4.7 |")[0] == "| × | 4.7 |"
    assert fixed("\x034.7", found, "| 3 | 4.7 |")[0] == "| 3 | ×4.7 |"


def test_the_text_around_decides_when_the_number_does_not():
    o = dict(code("–", "1", "61"), around=("arizonabulletin531", "61coombswp"))
    layer = "Arizona Bulletin, 53, 1\x0161. Coombs, W. P. 161"
    assert fixed(layer, [o], "Arizona Bulletin, 53, 161. - Coombs, W. P. 161")[0] == "Arizona Bulletin, 53, 1–61. - Coombs, W. P. 161"
