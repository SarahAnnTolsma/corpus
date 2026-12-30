"""Text the PDF prints that the conversion left out."""
from corpus.dropped_text import gaps

ONE = ("The anticline described in the earlier paper extends along the valley of the creek and is the controlling "
       "structural feature in this region, so that the lignite field is located on the northeast limb of the fold.")
TWO = ("There are eleven beds in the field that were considered sufficiently important to be individually mapped, "
       "and these are all in the lower member of the formation as shown on the sections with the maps.")
THREE = ("The proportion of coal present to the total thickness of the rocks is remarkable when compared with the "
         "standards of the great fields in the eastern part of the country and with those of the older basins.")


def pages(*bodies):
    return "\n\n".join(f"<!-- page {n} -->\n\n{b}" for n, b in enumerate(bodies, start=1))


def test_a_dropped_paragraph_is_found_on_its_page():
    found = gaps([ONE, f"{TWO}\r\n{THREE}"], pages(ONE, THREE))
    assert [(g.page, g.kind) for g in found] == [(2, "text")] and found[0].text.startswith("there are eleven beds")


def test_nothing_is_reported_when_all_is_there():
    assert gaps([ONE, TWO], pages(ONE, TWO)) == []
    assert gaps([ONE, TWO], pages(f"{ONE}\n\n{TWO}", "")) == []          # filed under the page before


def test_text_filed_further_off_is_not_lost():
    assert gaps([ONE, "", "", THREE, TWO], pages(TWO, ONE, "", THREE, "")) == []


def test_a_less_than_sign_is_not_a_tag():
    body = ONE.replace("in this region", "in this region (<190 Ma)") + " " + TWO + " The age is >20 Ma."
    assert gaps([body], pages(body)) == []


def test_other_spacing_is_not_a_gap():
    assert gaps([ONE.replace("of the", "ofthe").replace("in this", "inthis").replace("is the", "isthe")
                 .replace("field is", "fieldis").replace("on the", "onthe").replace("and is", "andis")], pages(ONE)) == []


def test_words_cut_at_a_line_end_and_links():
    layer = ONE.replace("controlling", "control-\r\nling")
    assert gaps([layer], pages(ONE.replace("earlier paper", "[earlier paper](http://x.org/a(1)b)"))) == []


def test_links_with_brackets_in_the_address():
    linked = " ".join(f"[{w}](http://refhub.elsevier.com/S0753-3969(13)00089-X/sbref0130)" for w in TWO.split())
    assert gaps([TWO], pages(linked)) == []


def test_captions_labels_and_notices_are_told_apart():
    caption = "Figure 5. " + TWO
    labels = "Unit A sandstone Unit B mudstone Unit C coal bed ripple marks trough cross bedding " * 3
    notice = "This article is protected by copyright. " + THREE
    kinds = [g.kind for g in gaps([caption, labels, notice], pages("x", "x", "x"))]
    assert kinds == ["caption", "labels", "boilerplate"]


def test_chinese():
    text = "山东诸城晚白垩世恐龙化石产地位于胶莱盆地中部地区该地区出露的地层主要为王氏群红色碎屑岩沉积厚度较大化石十分丰富并且保存完好"
    assert [g.kind for g in gaps([text], pages("恐龙"))] == ["text"]
    assert gaps([text], pages(text)) == []
