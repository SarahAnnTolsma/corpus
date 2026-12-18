"""scripts/intake_discover.py: supplements of every file type are listed."""
import importlib.util
import sys
from pathlib import Path

import pytest

pytest.importorskip("pypdfium2")
spec = importlib.util.spec_from_file_location("intake_discover",
                                              Path(__file__).parents[1] / "scripts" / "intake_discover.py")
discover = importlib.util.module_from_spec(spec)
sys.modules["intake_discover"] = discover    # @dataclass looks its module up there
spec.loader.exec_module(discover)


def test_word_sheet_and_text_supplements_are_listed_and_misnamed_ones_flagged(tmp_path, monkeypatch):
    supp, md = tmp_path / "supplementary", tmp_path / "markdown" / "supplementary"
    supp.mkdir(parents=True)
    md.mkdir(parents=True)
    for name in ("smith2001a-table-s1.xlsx", "smith2001a-supplemental.doc", "smith2001a-tree.txt",
                 "531_2014_1032_MOESM1_ESM.doc", "smith2001a-map.pdf", "smith2001a-done.docx", ".DS_Store"):
        (supp / name).write_bytes(b"x")
    (md / "smith2001a-done.md").write_text("<!-- page 1 -->\n\nconverted text\n")
    monkeypatch.setattr(discover, "SUPP_PDF_DIR", supp)
    monkeypatch.setattr(discover, "SUPP_MD_DIR", md)
    monkeypatch.setattr(discover, "ARCHIVE", tmp_path)
    manifest = {"smith2001a": {"supplementary": {"map": {"pdf_path": "supplementary/smith2001a-map.pdf",
                                                         "skipped": True}}}}
    pending = {p["file"]: p for p in discover.gather_supplementary_pending(manifest)}
    assert set(pending) == {"smith2001a-table-s1.xlsx", "smith2001a-supplemental.doc", "smith2001a-tree.txt",
                            "531_2014_1032_MOESM1_ESM.doc"}
    assert pending["smith2001a-table-s1.xlsx"]["kind"] == "sheet"
    assert pending["smith2001a-tree.txt"]["kind"] == "text"
    assert pending["smith2001a-supplemental.doc"]["parent"] == "smith2001a"
    assert not pending["531_2014_1032_MOESM1_ESM.doc"]["parent_ok"]
