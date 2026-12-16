"""corpus annotate and the missing list it keeps (corpus.annotations)."""
import json

import pytest

from corpus import annotations as ann


def test_parse_line_reads_tags_before_the_key_only():
    assert ann.parse_line("- (Closed access) (In book) brown1914a: Iguanodon; (x) Brown") == \
        ("brown1914a", ["Closed access", "In book"])
    assert ann.parse_line("- prieto-márquez2010c: Brown") == ("prieto-márquez2010c", [])
    assert ann.parse_line("- (a) ( ) (a) k1999: t") == ("k1999", ["a"])
    for not_a_line in ("## 2010s (9)", "text - (a) k1999: t", "- (a) no colon here", ""):
        assert ann.parse_line(not_a_line) is None


@pytest.mark.parametrize("written, edited, current, expected", [
    (None, ["a"], ["b"], ["a"]),                    # no record: the file wins
    (["a"], ["a", "b"], ["a"], ["a", "b"]),         # edited in the file only
    (["a"], ["a"], ["a", "c"], ["a", "c"]),         # changed by command only
    (["a", "b"], ["a", "d"], ["a", "b", "c"], ["a", "c", "d"]),   # both
    (["a", "b"], ["b", "a"], ["a", "b"], ["b", "a"]),             # reordered in the file
])
def test_merge(written, edited, current, expected):
    assert ann.merge(written, edited, current) == expected


def _corpus(tmp_path, monkeypatch, manifest):
    """A corpus in tmp_path, with corpus.config's paths pointed at it."""
    import corpus.manifest as cm
    import corpus.status as st
    import annotate
    (tmp_path / "pdfs").mkdir()
    (tmp_path / "markdown").mkdir()
    path = tmp_path / "manifest.json"
    path.write_text(json.dumps(manifest), encoding="utf-8")
    monkeypatch.setattr(st, "PDF_DIR", tmp_path / "pdfs")
    monkeypatch.setattr(st, "MD_DIR", tmp_path / "markdown")
    monkeypatch.setattr(annotate, "manifest_load", lambda track=False: cm.load(path, track=False))
    monkeypatch.setattr(annotate, "manifest_update", lambda f: cm.update(f, path))
    return annotate, path


MANIFEST = {
    "old1900a": {"in_bib": True, "year": 1900, "genera": ["Iguanodon"], "annotations": ["In book"],
                 "citation": {"author": "Old, A.", "title": "A title", "journal": "J"}},
    "new2001a": {"in_bib": True, "year": 2001, "doi": "10.1/x",
                 "citation": {"author": "New, B.", "title": "Another", "journal": "J"}},
    "held1950a": {"in_bib": True, "year": 1950, "annotations": ["Closed access"]},
}


def test_annotate_by_key(tmp_path, monkeypatch, capsys):
    annotate, path = _corpus(tmp_path, monkeypatch, MANIFEST)
    assert annotate.main(["new2001a", "Closed access", "--note", "ask  the\nlibrary"]) == 0
    assert annotate.main(["old1900a", "--remove", "In book", "Monograph"]) == 0
    m = json.loads(path.read_text())
    assert m["new2001a"]["annotations"] == ["Closed access"]
    assert m["new2001a"]["availability"] == {"note": "ask the library"}
    assert m["old1900a"]["annotations"] == ["Monograph"]
    assert annotate.main(["new2001a", "--clear", "--note", ""]) == 0
    m = json.loads(path.read_text())
    assert "annotations" not in m["new2001a"] and "availability" not in m["new2001a"]
    assert annotate.main(["nosuch2000a", "x"]) == 1
    assert annotate.main(["old1900a", "a (b)"]) == 2
    capsys.readouterr()


def test_sync_applies_only_what_the_file_changed(tmp_path, monkeypatch, capsys):
    annotate, path = _corpus(tmp_path, monkeypatch, MANIFEST)
    (tmp_path / "pdfs" / "held1950a.pdf").write_bytes(b"%PDF")
    listing = tmp_path / "MISSING.md"
    assert annotate.main(["--sync", str(listing)]) == 0          # no file yet: written
    text = listing.read_text()
    assert "- (In book) old1900a: Iguanodon; Old, A. (1900). A title." in text
    assert "held1950a" not in text.split("<!--")[0]
    # Edit the file, and meanwhile tag a listed key from the command line.
    listing.write_text(text.replace("- new2001a:", "- (Buy) new2001a:")
                       + "\n- (Nonsense) nosuch2000a: stray line\n")
    assert annotate.main(["old1900a", "UW Libraries"]) == 0
    assert annotate.main(["--sync", str(listing), "--dry-run"]) == 0
    assert "Buy" not in json.dumps(json.loads(path.read_text()))
    assert annotate.main(["--sync", str(listing)]) == 0
    m = json.loads(path.read_text())
    assert m["new2001a"]["annotations"] == ["Buy"]
    assert m["old1900a"]["annotations"] == ["In book", "UW Libraries"]   # kept
    assert m["held1950a"]["annotations"] == ["Closed access"]            # not listed
    assert "nosuch2000a: not in the manifest" in capsys.readouterr().err
    assert "(Buy) new2001a" in listing.read_text()


def test_sync_refuses_a_file_that_is_not_a_list(tmp_path, monkeypatch, capsys):
    annotate, path = _corpus(tmp_path, monkeypatch, MANIFEST)
    other = tmp_path / "notes.md"
    other.write_text("# My notes\n\nNothing here is a list line.\n")
    before = path.read_text()
    assert annotate.main(["--sync", str(other)]) == 2
    assert other.read_text().startswith("# My notes") and path.read_text() == before
    capsys.readouterr()


def test_status_markdown_round_trips(tmp_path, monkeypatch, capsys):
    from corpus import status
    _, path = _corpus(tmp_path, monkeypatch, MANIFEST)
    monkeypatch.setattr(status, "DB", tmp_path / "none.db")
    monkeypatch.setattr(status, "manifest_load", lambda track=False: json.loads(path.read_text()))
    assert status.main(["--missing", "--markdown"]) == 0
    out = capsys.readouterr().out
    assert out.index("## 2000s") < out.index("## 1950s") < out.index("## 1900s")
    parsed = ann.parse(out)
    assert parsed.edited == {"old1900a": ["In book"], "new2001a": [], "held1950a": ["Closed access"]}
    assert parsed.written == {"old1900a": ["In book"], "held1950a": ["Closed access"]}
    assert ann.sync_changes(json.loads(path.read_text()), parsed) == ({}, [])
