"""A publisher's download stamp carries the reader's name; prose with the same link stays."""
from clean_frontmatter import GSW_STAMP_RE


def test_geoscienceworld_stamp():
    stamp = ("Downloaded from pubs.geoscienceworld.org/gsa/gsabulletin/article-pdf/60/5/923/1/i.pdf"
             " by Example University, A. Reader on 27 December 2026")
    assert GSW_STAMP_RE.sub("", f"Text.\n\n{stamp}\n\nMore.") == "Text.\n\n\n\nMore."
    prose = "The data are at pubs.geoscienceworld.org/gsa and were read by us on 3 May 2020."
    assert GSW_STAMP_RE.sub("", prose) == prose
