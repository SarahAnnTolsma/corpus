"""corpus qc ligatures: letters lost with a ligature, found by glyph width."""
import subprocess
import sys

import qc_ligatures as tool
from test_qc_tools import run

FREQUENCY = {"The": 4000, "flat": 2500, "fat": 80, "first": 4000, "Table": 2800, "Tithonian": 300,
             "fossil": 3000, "infection": 60, "inflection": 200, "Hoffmann": 70, "Hofmann": 50}.get


def frequency(word):
    return FREQUENCY(word, 0)


def hit(at=0, count=1, wider=1.36):
    return {"at": at, "count": count, "page": 1, "wider": wider}


def test_a_wide_f_is_measured_against_the_same_fonts_plain_f():
    plain = tool.plain_width([0.5] * 10, "f")
    assert tool.times_wider(0.68, plain, "f") == 1.36
    assert tool.times_wider(0.51, plain, "f") is None
    assert tool.times_wider(1.7, plain, "f") is None                   # a broken box, no ligature
    assert tool.plain_width([0.4, 0.5, 0.7, 0.9, 0.5], "f") is None    # a scan: its plain f varies
    assert tool.times_wider(0.68, tool.plain_width([], "f"), "f") is None


def test_a_wide_t_needs_a_narrow_one_beside_it():
    plain = tool.plain_width([0.84, 0.84, 0.84, 1.44], "T")
    assert tool.times_wider(1.44, plain, "T") == 1.71
    assert tool.times_wider(0.84, plain, "T") is None
    # every T is wide: undecided, the words must tell
    assert tool.times_wider(1.26, tool.plain_width([1.26] * 3, "T"), "T") == 0.0


def test_a_font_that_loses_letters_is_told_by_its_words():
    fonts = [{"fat": hit(count=2), "frst": hit(count=3), "infection": hit(at=2), "Hofmann": hit(at=2),
              "Efmova": hit(at=1)}]
    text = "The fat, frst infection of Hofmann and Efmova; fat fossil"
    found = {r["word"]: (r["reading"], r["count"]) for r in tool.losses(fonts, text, frequency)}
    assert found == {"fat": ("flat", 2), "frst": ("first", 1), "infection": ("inflection", 1),
                     "Hofmann": ("Hoffmann", 1), "Efmova": ("?", 1)}


def test_a_wide_font_is_not_a_loss():
    # an ordinary word with the wide glyph shows the font is only wide
    assert tool.losses([{"Table": hit(count=9), "Tis": hit()}], "Table Tis", frequency) == []
    # and a word with no reading is no evidence by itself
    assert tool.losses([{"Tithonian": hit(count=9)}], "Tithonian", frequency) == []


def test_words_already_repaired_are_not_reported():
    assert tool.losses([{"Te": hit(count=5)}], "The skull", lambda w: 4000 if w == "The" else 500) == []


def test_replace_takes_whole_words_only():
    text, done = tool.replace("Te fat Tethys, fattened (Te)", {"Te": "The", "fat": "flat"})
    assert text == "The flat Tethys, fattened (The)"
    assert done == {"Te": 2, "fat": 1}


def test_only_insertions_are_accepted():
    assert tool.only_inserts("frst", "first") and tool.only_inserts("Te", "The")
    assert not tool.only_inserts("fat", "tall") and not tool.only_inserts("fat", "fat")


def test_apply_writes_reviewed_rows_and_refuses_rewrites(tmp_path):
    (tmp_path / "markdown").mkdir()
    (tmp_path / "manifest.json").write_text("{}")
    paper = tmp_path / "markdown" / "a2001a.md"
    paper.write_text("Te fat bone of Efmova", encoding="utf-8")
    listing = tmp_path / "words.tsv"
    listing.write_text("# key\tword\treading\na2001a\tTe\tThe\t1\t1\na2001a\tfat\tflat\t1\t1\n"
                       "a2001a\tEfmova\t?\t1\t1\n", encoding="utf-8")
    run("qc_ligatures.py", tmp_path, "--apply", str(listing))
    assert paper.read_text(encoding="utf-8") == "The flat bone of Efmova"
    listing.write_text("a2001a\tbone\ttooth\n", encoding="utf-8")
    refused = run("qc_ligatures.py", tmp_path, "--apply", str(listing), check=False)
    assert refused.returncode == 2 and "more than insert" in refused.stderr
    assert paper.read_text(encoding="utf-8") == "The flat bone of Efmova"


def pdf(path, lines):
    """A one-page Helvetica PDF. Each line is a list of (text, width in percent)."""
    body = ["BT /F1 12 Tf 72 740 Td 16 TL"]
    for line in lines:
        body += [f"{width} Tz ({text}) Tj" for text, width in line] + ["100 Tz T*"]
    stream = "\n".join(body + ["ET"])
    objects = ["<< /Type /Catalog /Pages 2 0 R >>", "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
               "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R "
               "/Resources << /Font << /F1 5 0 R >> >> >>",
               f"<< /Length {len(stream)} >>\nstream\n{stream}\nendstream",
               "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    out, starts = "%PDF-1.4\n", []
    for n, content in enumerate(objects, 1):
        starts.append(len(out))
        out += f"{n} 0 obj\n{content}\nendobj\n"
    table = "".join(f"{s:010d} 00000 n \n" for s in starts)
    path.write_bytes((f"{out}xref\n0 {len(objects) + 1}\n0000000000 65535 f \n{table}"
                      f"trailer << /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{len(out)}\n%%EOF").encode())


def test_scan_finds_the_words_with_a_wide_glyph(tmp_path):
    # a letter stretched to 150% stands for a ligature read as its first letter
    plain = [[("The fossil of Table five was found for Turonian forms", 100)]] * 5
    pdf(tmp_path / "plain.pdf", plain)
    pdf(tmp_path / "lost.pdf", plain + [[("a ", 100), ("f", 150), ("at bone. ", 100), ("T", 150), ("e skull", 100)]])
    assert tool.scan(tmp_path / "plain.pdf") == []
    found = {word: hit["count"] for font in tool.scan(tmp_path / "lost.pdf") for word, hit in font.items()}
    assert found == {"fat": 1, "Te": 1}
    rows = tool.losses(tool.scan(tmp_path / "lost.pdf"), "a fat bone. Te skull", frequency)
    assert {(r["word"], r["reading"]) for r in rows} == {("fat", "flat"), ("Te", "The")}


def test_a_word_also_printed_whole_is_listed_for_a_hand_edit(tmp_path):
    root = tmp_path
    for folder in ("markdown", "pdfs"):
        (root / folder).mkdir()
    (root / "manifest.json").write_text("{}")
    pdf(root / "pdfs" / "a2001a.pdf", [[("The fossil of Table five was found for Turonian forms", 100)]] * 5
        + [[("Tree analysis. ", 100), ("T", 150), ("ree bones. ", 100), ("T", 150), ("e skull", 100)]])
    (root / "markdown" / "a2001a.md").write_text("Tree analysis. Tree bones. Te skull", encoding="utf-8")
    listing = root / "words.tsv"
    out = run("qc_ligatures.py", root, "--key", "a2001a", "--list", str(listing)).stdout
    assert "correct by hand" in out
    rows = listing.read_text(encoding="utf-8").splitlines()[1:]
    assert rows == ["# also whole: a2001a\tTree\tThree\t2\t1", "a2001a\tTe\tThe\t1\t1"]
    # once the lost one is corrected, the whole one is no longer reported
    (root / "markdown" / "a2001a.md").write_text("Tree analysis. Three bones. The skull", encoding="utf-8")
    assert "0 words" in run("qc_ligatures.py", root, "--key", "a2001a").stdout


def test_help_runs():
    assert subprocess.run([sys.executable, tool.__file__, "--help"], capture_output=True).returncode == 0
