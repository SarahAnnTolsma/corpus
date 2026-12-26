"""The unreadable character (U+FFFD): intake qc reports it, repair unreadable restores it."""
import json

import intake_qc
import repair_unreadable as tool
from corpus import unreadable
from test_qc_tools import run

X = unreadable.CHAR


def hit(page, before, after, shape=(3.0, 3.0), font="Sym"):
    return {"page": page, "font": font, "shape": shape, "box": (0, 0, 1, 1), "before": before, "after": after}


def test_links_and_addresses_do_not_count():
    text = f"[mail](mailto:a.{X}b@{X}c.org) at x{X}y@z.org, http://a.org/{X}b and a foramen{X}; end"
    assert [text[m.start() - 7:m.start()] for m in unreadable.in_text(text)] == ["foramen"]
    clean, gone = unreadable.clean_addresses(text)
    assert gone == 4 and clean.count(X) == 1 and "mailto:a.b@c.org" in clean


def test_intake_qc_reports_a_single_one_with_its_page():
    note = intake_qc.unreadable_note(f"<!-- page 1 -->\n\ntext\n\n<!-- page 7 -->\n\nenlarged foramen{X}; curved")
    assert note.startswith("1 unreadable character") and "p. 7" in note and f"foramen{X}; curved" in note
    assert intake_qc.unreadable_note(f"[a](mailto:b@{X}c.org)") == ""


def test_intake_qc_flags_the_paper(tmp_path):
    (tmp_path / "markdown").mkdir()
    (tmp_path / "manifest.json").write_text(json.dumps({"a2001a": {"conversion": {"page_count": 1}}}))
    (tmp_path / "markdown" / "a2001a.md").write_text("<!-- page 1 -->\n\n" + "word " * 400 + f"nasal{X}", encoding="utf-8")
    out = run("intake_qc.py", tmp_path, "a2001a", check=False)
    assert out.returncode == 1 and "unreadable" in out.stdout and "corpus repair unreadable" in out.stdout


def test_glyphs_are_told_apart_by_the_text_beside_them():
    groups = {"1": [hit(1, "a rotation of 360", " rotation"), hit(1, "at an angle of 90", ", then")],
              "2": [hit(1, "end of the nasal", "; absence of")]}
    text = f"<!-- page 1 -->\n\na rotation of 360{X} rotation, the end of the nasal{X}; absence of"
    new, done, left, _ = tool.restore(text, groups, {"1": "°", "2": "*"}, {})
    assert "360° rotation" in new and "nasal\\*; absence" in new and len(done) == 2 and not left


def test_one_that_could_be_either_is_left():
    groups = {"1": [hit(1, "xx", "yy")], "2": [hit(1, "xx", "yy")]}
    text = f"<!-- page 1 -->\n\nqq{X}zz"
    new, done, left, _ = tool.restore(text, groups, {"1": "°", "2": "*"}, {})
    assert new == text and not done and len(left) == 1
    # an unread group blocks a page only where it could be meant
    assert tool.restore(text, groups, {"1": "°", "2": "°"}, {})[0] == "<!-- page 1 -->\n\nqq°zz"


def test_marks_side_by_side():
    groups = {"1": [hit(1, "breakage. B) Le", f" {X}bia and")], "2": [hit(1, f"breakage. B) Le{X} ", "bia and"),
              hit(1, "and par", f"{X}oning"), hit(1, f"and par{X}", "oning")]}
    text = f"<!-- page 1 -->\n\nto the breakage. B) Le{X} {X}bia and par{X}{X}oning"
    assert tool.restore(text, groups, {"1": "ft", "2": "ti"}, {})[0].endswith("B) Left tibia and partitioning")


def test_accents_follow_the_word_list():
    words = {"Neuquen": "Neuquén", "Gonzalez": "González", "Marquez": "Márquez", "Rincon": "Rincón",
             "Fernandez-Baldor": "Fernández-Baldor"}
    cases = {f"Neuqu{X}en Basin": "Neuquén Basin", f"*Neuqu*{X}*en, Argentina*": "*Neuquén, Argentina*",
             f"Neuquen{X} Basin": "Neuquén Basin", f"Gonzalez {X} Riga": "González Riga",
             f"[Gonzalez](#page-1) {X} Riga": "[González](#page-1) Riga", f"Marq {X} uez, A.": "Márquez, A.",
             f"*Rincon*{X} *de los*": "*Rincón de los*", f"Fernandez-Baldor {X} , F.": "Fernández-Baldor, F."}
    for old, new in cases.items():
        got, _, left, _ = tool.restore(f"<!-- page 1 -->\n\n{old}", {"1": [hit(1, "", "")]}, {"1": "accent"}, words)
        assert got.endswith(new) and not left, (old, got)


def test_a_word_without_a_spelling_is_asked_for():
    text = f"<!-- page 1 -->\n\nin Tucaman, {X} Argentina"
    new, _, left, wanted = tool.restore(text, {"1": [hit(1, "", "")]}, {"1": "accent"}, {})
    assert new == text and left and list(wanted) == ["Tucaman"]


def test_unread_groups_are_left():
    text = f"<!-- page 1 -->\n\na{X}b"
    assert tool.restore(text, {"1": [hit(1, "a", "b")]}, {"1": "?"}, {})[0] == text
    assert tool.restore(text, {"1": [hit(1, "a", "b")]}, {"1": ""}, {})[0].endswith("ab")
