"""convert_marker.py: page parts, the DPI of oversized pages, and what a stopped run does."""
import importlib.util
import json
from pathlib import Path

import pytest

from corpus.memguard import Result
from corpus.pages import from_marker_output, numbers

spec = importlib.util.spec_from_file_location(
    "convert_marker", Path(__file__).parents[1] / "scripts" / "convert_marker.py")
cm = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cm)


@pytest.fixture(autouse=True)
def fake_bin(monkeypatch):
    monkeypatch.setattr(cm, "marker_bin", lambda: "marker")


def option(cmd, name):
    return cmd[cmd.index(name) + 1] if name in cmd else None


@pytest.mark.parametrize("pages,size", [(1, 60), (60, 60), (61, 60), (237, 60), (830, 60), (7, 3)])
def test_parts_cover_every_page_once(pages, size):
    parts = cm.page_parts(pages, size)
    assert [p for a, b in parts for p in range(a, b + 1)] == list(range(pages))
    assert max(b - a + 1 for a, b in parts) <= size


def test_dpi_only_drops_for_oversized_pages():
    assert cm.dpi_scale(792) == cm.dpi_scale(842) == cm.dpi_scale(1100) == 1
    assert round(3523 * cm.dpi_scale(3523)) == 792  # bodenbender1911z: drawn like a letter page


def test_one_foldout_does_not_count_as_oversized(tmp_path):
    import pypdfium2 as pdfium
    doc = pdfium.PdfDocument.new()
    for size in [(612, 792)] * 4 + [(5000, 3000)]:
        doc.new_page(*size)
    doc.save(tmp_path / "a.pdf")
    assert cm.pdf_shape(tmp_path / "a.pdf") == (5, 792)


def test_command_leaves_marker_defaults_for_ordinary_papers():
    plain = cm.marker_command(Path("s"), Path("o"))
    assert option(plain, "--highres_image_dpi") is None and option(plain, "--page_range") is None
    assert option(plain, "--lowres_image_dpi") == "72" and "--disable_ocr" in plain
    big = cm.marker_command(Path("s"), Path("o"), low_memory=True, scale=0.25, pages=(60, 119))
    assert option(big, "--highres_image_dpi") == "30" and option(big, "--page_range") == "60-119"


def fake_marker(too_big):
    """Writes the pages asked for, unless there are more than too_big: then the guard stops it."""
    calls = []

    def run(cmd, note):
        first, last = map(int, option(cmd, "--page_range").split("-"))
        calls.append((first, last))
        if last - first + 1 > too_big:
            return Result(-9, "memory: footprint 20.0 GB, limit 16.0 GB")
        out = Path(option(cmd, "--output_dir")) / "k2020a"
        out.mkdir(parents=True)
        (out / "k2020a.md").write_text(
            "\n\n".join(f"{{{p}}}{'-' * 48}\n\ntext of page {p + 1}" for p in range(first, last + 1)))
        (out / "k2020a_meta.json").write_text(
            json.dumps({"page_stats": [{"page_id": p} for p in range(first, last + 1)]}))
        return Result(0)

    return run, calls


def convert(tmp_path, pages, too_big):
    run, calls = fake_marker(too_big)
    (tmp_path / "k2020a.pdf").write_bytes(b"%PDF")
    why = cm.convert_in_parts("k2020a", tmp_path / "k2020a.pdf", pages, 1.0,
                              tmp_path / "work", tmp_path / "out", run)
    return why, calls, tmp_path / "out" / "k2020a"


def test_parts_are_joined_with_the_pdf_page_numbers(tmp_path):
    why, calls, out = convert(tmp_path, 130, 60)
    assert why == "" and len(calls) == 3
    text = from_marker_output((out / "k2020a.md").read_text())
    assert numbers(text) == list(range(1, 131))
    assert "<!-- page 100 -->\n\ntext of page 100" in text
    assert len(json.loads((out / "k2020a_meta.json").read_text())["page_stats"]) == 130


def test_a_stopped_part_is_halved(tmp_path):
    why, calls, out = convert(tmp_path, 60, 20)
    assert why == "" and calls[0] == (0, 59)
    assert numbers(from_marker_output((out / "k2020a.md").read_text())) == list(range(1, 61))


def test_a_part_that_never_fits_is_reported_and_writes_nothing(tmp_path):
    why, _, out = convert(tmp_path, 60, 0)
    assert "stopped (memory" in why and not out.exists()
