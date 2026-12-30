"""Pages whose vision read may have started below their top."""
import json

from test_qc_tools import run

from corpus import page_joins

PROSE = "The jugal boss of the new species is large and rough, and lies near the ventral margin of the orbit. " * 3
CHINESE = "长春龙与异齿龙类相比,它们具有眶前部较短、存在颧骨突等相似特征。但它们在前上颌骨、眼睑骨等的形态上都有着明显的差异。" * 4


def paper(*pages):
    return "".join(f"<!-- page {i} -->\n\n{body}\n\n---\n\n" for i, body in enumerate(pages, 1))


def test_a_heading_after_a_broken_sentence_is_reported():
    chinese = paper(CHINESE + "虽然长春龙与", "## A PRIMITIVE ORNITHOPOD FROM CHINA\n\nA new ornithopod is named.")
    assert page_joins.candidates(chinese) == [2]
    english = paper(PROSE + "It differs from the", "# References\n\nOwen, R. 1842. Report.")
    assert page_joins.candidates(english) == [2]


def test_ordinary_page_breaks_are_not():
    broken = PROSE + "It differs from the"
    for before, after in (
            (PROSE, "# Discussion\n\nThe new species is odd."),                     # the sentence was finished
            (broken, "# A NEW DINOSAUR 93\n\nholotype in its size."),               # a running head: the text goes on
            (broken, "# 138\n\nHolotype and paratype."),                            # a page number
            (broken, "# Table IV\n\nMeasurements of the holotype."),
            (broken, "Holotype and paratype differ."),                               # no heading
            ("[FIGURE: a skull]\n\nFig. 2. Skull of the", "# Discussion\n\nThe new species is odd.")):
        assert page_joins.candidates(paper(before, after)) == [], after
    repeated = paper(broken, "# Fauna of Gosau\n\nThe jaw. " + broken, "# Fauna of Gosau\n\nThe tooth.")
    assert page_joins.candidates(repeated) == []


def test_both_halves_of_a_spread_are_read():
    spread = (f"<!-- page 1 -->\n\n{PROSE}It differs from the\n\n<!-- page 2 -->\n\nholotype in its size.\n\n"
              "<!-- page 2 -->\n\n# References\n\nOwen, R. 1842. Report.")
    assert page_joins.candidates(spread) == []
    assert "holotype" in page_joins.pages_of(spread)[2] and "Owen" in page_joins.pages_of(spread)[2]


def test_the_text_layer_clears_a_page_whose_top_is_there():
    held = " ".join(f"word{chr(97 + i % 26)}{chr(97 + i // 26)}" for i in range(200))
    text = paper(PROSE + "It differs from the", "# Discussion\n\n" + held)
    assert page_joins.in_layer(held, text, 2) is True
    assert page_joins.in_layer("other " + " ".join(w[::-1] + "zz" for w in held.split()), text, 2) is False
    assert page_joins.in_layer("too little text", text, 2) is None


def test_intake_qc_flags_a_vision_conversion_only(tmp_path):
    (tmp_path / "markdown").mkdir()
    (tmp_path / "markdown" / "a2001a.md").write_text(
        paper(PROSE * 5 + "It differs from the", "# References\n\nOwen, R. 1842. Report. " + PROSE * 5), encoding="utf-8")

    def out(tool):
        (tmp_path / "manifest.json").write_text(json.dumps({"a2001a": {"conversion": {"page_count": 2, "tool": tool}}}))
        return run("intake_qc.py", tmp_path, "a2001a", check=False).stdout
    assert "skipped_top" in out("claude-vision") and "stops mid-sentence: 2" in out("claude-vision")
    assert "skipped_top" not in out("marker")
