"""corpus books: the list of physical books held (corpus.books)."""
import json
import subprocess
import sys
from pathlib import Path

import pytest

from corpus import annotations as ann
from corpus import books as B

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize("raw, expected", [
    ("0520242092", "9780520242098"),             # The Dinosauria, 2nd ed., as ISBN-10
    ("0-520-24209-2", "9780520242098"),
    ("978-0-520-24209-8", "9780520242098"),
    ("ISBN 978-0-253-05158-5", "9780253051585"),
    ("043942089X", "9780439420891"),             # check digit X
])
def test_isbn13_normalises(raw, expected):
    assert B.isbn13(raw) == expected


@pytest.mark.parametrize("raw", ["0520242093", "9780520242099", "12345", "978052024209"])
def test_isbn13_refuses_bad_check_digits_and_lengths(raw):
    with pytest.raises(ValueError):
        B.isbn13(raw)


def test_isbns_in_text():
    assert B.isbns_in("Univ. California Press, ISBN 0-520-24209-2, 861 pp.") == {"9780520242098"}
    assert B.isbns_in("pp. 517-606, 2004") == set()


def test_new_id_is_short_and_unique():
    taken = {"dinosauria-second-edition-2004"}
    assert B.new_id("The Dinosauria, Second Edition", 2004, set()) == "dinosauria-second-edition-2004"
    assert B.new_id("The Dinosauria, Second Edition", 2004, taken) == "dinosauria-second-edition-2004-2"


def test_update_and_load_round_trip(tmp_path):
    path = tmp_path / "books.json"
    assert B.load(path) == {}
    B.update(lambda b: b.update({"x-2000": {"title": "Ostéologie", "contains": []}}), path)
    assert B.load(path) == {"x-2000": {"title": "Ostéologie", "contains": []}}
    assert "Ostéologie" in path.read_text(encoding="utf-8")    # written as UTF-8, not escaped


SHELF = {
    "dinosauria-2004": {"title": "The Dinosauria, Second Edition", "year": 2004,
                        "isbn": ["9780520242098"], "contains": [{"key": "weishampel2004b", "pages": "517-606"}]},
    "bulletin-36": {"title": "Paleontology and Geology of the Upper Jurassic Morrison Formation",
                    "series": "New Mexico Museum of Natural History and Science Bulletin", "volume": "36",
                    "contains": []},
    "jurassic-west": {"title": "Jurassic West: The Dinosaurs of the Morrison Formation and Their World",
                      "key": "foster2020a", "contains": []},
}
CHAPTER = {"citation": {"entry_type": "incollection", "title": "Dinosaur distribution",
                        "booktitle": "The Dinosauria, Second Edition (Weishampel, D. B.; Dodson, P.; Osmólska, H., eds.)"}}
BULLETIN_PAPER = {"citation": {"entry_type": "article", "title": "The large theropod fauna",
                               "journal": "New Mexico Museum of Natural History and Science Bulletin", "volume": "36"}}
OTHER_VOLUME = {"citation": {"entry_type": "article", "title": "Something else",
                             "journal": "New Mexico Museum of Natural History and Science Bulletin", "volume": "35"}}


def test_held_is_only_what_was_recorded():
    assert B.held(SHELF, "weishampel2004b") == [("dinosauria-2004", "contains, pp. 517-606")]
    assert B.held(SHELF, "foster2020a") == [("jurassic-west", "is the book")]
    assert B.held(SHELF, "mateus2006z") == []


def test_possible_from_the_citation():
    assert B.possible(SHELF, "holtz2004a", CHAPTER) == [("dinosauria-2004", "its title is the citation's book title")]
    assert B.possible(SHELF, "mateus2006z", BULLETIN_PAPER) == [("bulletin-36", "same series and volume")]
    assert B.possible(SHELF, "x2005", OTHER_VOLUME) == []         # another volume of the series
    # a linked work is held, so it is never also "possible"
    assert B.possible(SHELF, "weishampel2004b", CHAPTER) == []
    assert B.possible(SHELF, "y2004", {"citation": {"isbn": "0-520-24209-2"}}) == [("dinosauria-2004", "same ISBN")]


def test_for_reference():
    ref = ("Mateus, O., Walen, A., and Antunes, M.T., 2006, The large theropod fauna of the Lourinhã "
           "Formation: New Mexico Museum of Natural History and Science Bulletin 36, p. 123-129.")
    assert B.for_reference(SHELF, ref) == [("bulletin-36", "the book's series and volume are in the entry")]
    # the volume number elsewhere in the entry (a page) does not count
    assert B.for_reference(SHELF, "Smith 2010, New Mexico Museum of Natural History and Science Bulletin 49, p. 36") == []
    assert B.for_reference(SHELF, "In: Weishampel et al. (eds.), The Dinosauria, Second Edition. Berkeley.") \
        == [("dinosauria-2004", "the book's title is in the entry")]
    assert B.for_reference(SHELF, "Some book, ISBN 0520242092") == [("dinosauria-2004", "ISBN printed in the entry")]


def test_shelf_note_on_the_missing_list_keeps_tags_parseable():
    note = B.shelf_note(SHELF, "holtz2004a", CHAPTER)
    assert note == "possibly in print: The Dinosauria, Second Edition (2004)"
    line = ann.line("holtz2004a", {**CHAPTER, "annotations": ["In book"]}, note)
    assert line.endswith(" — possibly in print: The Dinosauria, Second Edition (2004)")
    assert ann.parse_line(line) == ("holtz2004a", ["In book"])


def _run(root, *args):
    return subprocess.run([sys.executable, str(ROOT / "scripts" / "books.py"), *args],
                          capture_output=True, text=True, env={"CORPUS_ROOT": str(root), "PATH": ""},
                          cwd=root)


def test_command_add_link_find(tmp_path):
    (tmp_path / "manifest.json").write_text(json.dumps({
        "holtz2004a": CHAPTER, "weishampel2004b": CHAPTER,
    }), encoding="utf-8")
    r = _run(tmp_path, "add", "--title", "The Dinosauria, Second Edition", "--year", "2004",
             "--isbn", "0-520-24209-2")
    assert r.returncode == 0, r.stderr
    assert "dinosauria-second-edition-2004" in r.stdout and "may hold" in r.stdout
    assert _run(tmp_path, "add", "--title", "Bad", "--isbn", "0520242093").returncode != 0
    r = _run(tmp_path, "link", "dinosauria-second-edition-2004", "weishampel2004b", "--pages", "517-606")
    assert r.returncode == 0, r.stderr
    assert _run(tmp_path, "link", "dinosauria-second-edition-2004", "nokey").returncode != 0
    r = _run(tmp_path, "find", "--key", "weishampel2004b", "--key", "holtz2004a", "--json")
    held, maybe = json.loads(r.stdout)
    assert [h["how"] for h in held["held"]] == ["contains, pp. 517-606"] and held["possible"] == []
    assert maybe["held"] == [] and [m["id"] for m in maybe["possible"]] == ["dinosauria-second-edition-2004"]
    r = _run(tmp_path, "find", "9780520242098", "--json")
    assert [b["id"] for b in json.loads(r.stdout)["books"]] == ["dinosauria-second-edition-2004"]
    stored = json.loads((tmp_path / "books.json").read_text(encoding="utf-8"))
    assert stored["dinosauria-second-edition-2004"]["isbn"] == ["9780520242098"]


def test_a_digital_copy_is_named_as_one():
    shelf = {"pal-55": {"title": "Palaeontographica 55", "series": "Palaeontographica", "volume": "55",
                        "format": "file", "file": "~/Books/p55.pdf", "contains": [{"key": "huene1908z"}]},
             **SHELF}
    assert B.where(shelf["pal-55"]) == "held as a file" and B.where(SHELF["dinosauria-2004"]) == "in print"
    assert B.shelf_note(shelf, "huene1908z", {"citation": {}}) == "held as a file: Palaeontographica 55 (Palaeontographica 55)"
    entry = {"citation": {"title": "x", "journal": "Palaeontographica", "volume": "55"}}
    assert B.shelf_note(shelf, "k1908", entry) == "possibly held as a file: Palaeontographica 55 (Palaeontographica 55)"


def test_command_records_a_file(tmp_path):
    (tmp_path / "manifest.json").write_text("{}", encoding="utf-8")
    copy = tmp_path / "vol.pdf"
    copy.write_bytes(b"%PDF-1.4")
    assert _run(tmp_path, "add", "--title", "A volume", "--format", "file").returncode != 0   # no --file
    r = _run(tmp_path, "add", "--title", "A volume", "--file", str(copy))
    assert r.returncode == 0, r.stderr
    stored = json.loads((tmp_path / "books.json").read_text(encoding="utf-8"))
    assert stored["volume"]["format"] == "file" and stored["volume"]["file"] == str(copy)
    copy.unlink()
    assert "NOT FOUND" in _run(tmp_path, "list").stdout


def test_a_series_that_restarts_its_volumes_needs_the_year():
    shelf = {"ajs-29": {"title": "American Journal of Science, series 4, volume 29", "series": "American Journal of Science",
                        "volume": "29", "year": 1910, "contains": []}}
    old = {"citation": {"title": "x", "journal": "American Journal of Science", "volume": "29", "year": "1885"}}
    new = {"citation": {"title": "y", "journal": "American Journal of Science", "volume": "29", "year": "1910"}}
    assert B.possible(shelf, "marsh1885a", old) == []
    assert B.possible(shelf, "lull1910a", new) == [("ajs-29", "same series and volume")]
    assert B.for_reference(shelf, "Marsh, O. C., 1885. Names of extinct reptiles. American Journal of Science 29, 169.") == []
