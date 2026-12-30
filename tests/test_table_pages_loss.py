"""A read that loses a page's table or most of its text must not replace it."""
import pytest

from repair_table_pages import accepted_pages, neighbour_text_dropped, text_lost

TABLE = "| Bone | Length |\n|---|---|\n" + "| femur of the holotype | 368 |\n" * 20


def test_a_full_read_is_accepted():
    assert text_lost(TABLE, TABLE, "") is None
    assert text_lost(TABLE, "short", "femur of the holotype 368 " * 20) is None
    html = "<table>" + "<tr><td>femur of the holotype</td><td>368</td></tr>" * 20 + "</table>"
    assert text_lost(html, TABLE, "") is None


def test_a_lost_table_or_text_is_refused():
    assert "no table" in text_lost("## Volume I\n\n[ILLEGIBLE]\n" * 9, TABLE, "")
    short = "| Bone | Length |\n|---|---|\n| femur | [ILLEGIBLE] |\n"
    assert "letters and figures" in text_lost(short, TABLE, "")
    assert "letters and figures" in text_lost(short, "", "femur of the holotype 368 " * 20)


STRAY = "The geographical extent of this remarkable bed, here designated the Hopton Wood Clay, is unknown."
OWN = "The whole of the Folkestone Beds in these borings had an unusually high clay content."


def test_text_printed_on_the_page_beside_is_not_deleted():
    old = f"{STRAY} {OWN}\n\n{TABLE}"
    assert neighbour_text_dropped(f"{OWN}\n\n{TABLE}", old, "", OWN, [STRAY]) == [STRAY]
    # kept when it stands on its own page, or in the new read; and the page's own text is the read's to change
    assert neighbour_text_dropped(OWN, old, STRAY, OWN, [STRAY]) == []
    assert neighbour_text_dropped(old, old, "", OWN, [STRAY]) == []
    assert neighbour_text_dropped(TABLE, old, STRAY, OWN, [STRAY]) == []


def test_a_short_chinese_line_of_the_page_before_counts():
    line = "收稿日期:2005-12-02;改回日期:2006-01-20"
    assert neighbour_text_dropped("九台龙属新属", line + "\n\n九台龙属新属", "", "九台龙属新属", [line])


HELD = {"6": {"read": "x", "judge": ["a row is missing"], "at": "2026-12-27"}, "9": {"read": "y", "judge": [], "at": "2026-12-27"}}
WHY = "the row the judge misses is a printed footnote"


def test_accept_takes_a_held_page_and_its_own_reason():
    assert accepted_pages([], {}, True) == {}
    assert accepted_pages([["6", WHY]], HELD, True) == {6: WHY}


@pytest.mark.parametrize("pairs, applying, says", [
    ([["7", WHY]], True, "nothing to accept"),              # never questioned
    ([["6,9", WHY]], True, "one page"),
    ([["6-9", WHY]], True, "one page"),
    ([["6", "ok"]], True, "page image"),
    ([["6", WHY], ["9", WHY]], True, "its own reason"),     # one reason for everything
    ([["6", WHY]], False, "--apply"),
])
def test_accept_is_refused_otherwise(pairs, applying, says):
    with pytest.raises(ValueError, match=says):
        accepted_pages(pairs, HELD, applying)


def test_the_command_holds_refuses_and_records(tmp_path, monkeypatch, capsys):
    """Dry run, blanket and unasked --accept, then one reasoned --accept."""
    import json
    import sys

    import pypdfium2 as pdfium
    import repair_table_pages as tool

    doc = pdfium.PdfDocument.new()
    for _ in range(3):
        doc.new_page(200, 200)
    doc.save(str(tmp_path / "k.pdf"))
    md, entry, read = tmp_path / "k.md", {"k": {"conversion": {}}}, {"text": TABLE}
    before = "<!-- page 1 -->\n\none\n\n<!-- page 2 -->\n\ntwo\n\n<!-- page 3 -->\n\nthree\n"
    md.write_text(before)

    async def ocr(*_args, **_kw):
        return {"markdown": read["text"]}
    monkeypatch.setattr(tool, "MD_DIR", tmp_path)
    monkeypatch.setattr(tool, "VISION_CACHE", tmp_path / "cache")
    monkeypatch.setattr(tool, "pdf_path", lambda key: tmp_path / "k.pdf")
    monkeypatch.setattr(tool, "load_env", lambda: None)
    # No call is made: ocr() above stands in for one, and the package is optional.
    monkeypatch.setitem(sys.modules, "anthropic", __import__("types").SimpleNamespace(AsyncAnthropic=lambda **_kw: None))
    monkeypatch.setenv("ANTHROPIC_API_KEY", "unused")
    monkeypatch.setattr(tool, "ocr_one_page", ocr)
    monkeypatch.setattr(tool.manifest, "load", lambda **_kw: entry)
    monkeypatch.setattr(tool.manifest, "update", lambda change: change(entry))
    monkeypatch.setattr(tool.table_judge, "judge_all", lambda rows, *_a, **_kw: [{**r, "verdict": "damaged", "reason": "a row is missing"} for r in rows])
    monkeypatch.setattr(tool.table_judge, "spent", lambda _rows: 0.0)

    def run(*args):
        monkeypatch.setattr(sys, "argv", ["x", "--key", "k", "--pages", "2", *args])
        return tool.main()
    with pytest.raises(SystemExit, match="nothing to accept"):
        run("--apply", "--accept", "2", WHY)                # no dry run yet
    assert run() == 1 and md.read_text() == before
    read["text"] = TABLE + "| tibia | 1 |\n"                  # not the read the judge faulted
    assert run("--apply", "--accept", "2", WHY) == 1 and md.read_text() == before
    assert "read has changed" in capsys.readouterr().out
    assert run("--apply", "--accept", "2", WHY) == 0 and "tibia" in md.read_text()
    kept = entry["k"]["conversion"]["table_pages_accepted"]["2"]
    assert kept["reason"] == WHY and kept["judge"] == ["a row is missing"]
    assert json.loads((tmp_path / "cache/k/table-pages/held.json").read_text()) == {}


def test_corpus_prints_why_a_script_stopped(tmp_path, monkeypatch, capsys):
    from corpus import cli, config
    (tmp_path / "scripts").mkdir()
    (tmp_path / "scripts" / "stops.py").write_text("import sys\nsys.exit('nothing to accept')\n")
    monkeypatch.setattr(config, "ROOT", tmp_path)
    monkeypatch.setattr("sys.path", list(__import__("sys").path))
    monkeypatch.setattr("sys.argv", ["corpus"])
    assert cli.run_script("stops", []) == 1
    assert "nothing to accept" in capsys.readouterr().err
