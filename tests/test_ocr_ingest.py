# tests/test_ocr_ingest.py
from pathlib import Path
import io
import os
import pytest

import scripts.ocr_ingest as ing

def test_check_poppler_with_provided_path(tmp_path):
    # create a fake pdftoppm file
    binfile = tmp_path / "pdftoppm"
    binfile.write_text("stub")
    assert ing.check_poppler(str(binfile)) is True

def test_check_poppler_on_path(monkeypatch):
    monkeypatch.setattr("shutil.which", lambda name: "/usr/bin/pdftoppm")
    assert ing.check_poppler(None) is True

def test_ocr_pdf_monkeypatched(monkeypatch, tmp_path):
    # Prepare dummy images
    class DummyImage: pass
    dummy_images = [DummyImage(), DummyImage()]

    # Replace convert_from_path and pytesseract.image_to_string
    monkeypatch.setattr(ing, "convert_from_path", lambda *a, **k: dummy_images)
    monkeypatch.setattr(ing.pytesseract, "image_to_string", lambda img: f"TEXT_{id(img)}")

    text = ing.ocr_pdf(Path("fake.pdf"))
    assert "--- Page 1 ---" in text
    assert text.count("--- Page") == 2

def test_main_creates_files(tmp_path, monkeypatch):
    # Create fake source PDFs
    src = tmp_path / "src"
    dest = tmp_path / "dest"
    src.mkdir()
    for i in range(3):
        (src / f"file_{i}.pdf").write_text("")  # placeholder

    # Always say poppler is available and return consistent OCR
    monkeypatch.setattr(ing, "check_poppler", lambda p: True)
    monkeypatch.setattr(ing, "ocr_pdf", lambda p, poppler_path=None: "RESULT")

    ing.main(src, dest, limit=None, poppler_path=None, dry_run=False)

    out_files = sorted(dest.glob("*.txt"))
    assert len(out_files) == 3
    assert (dest / "file_0.txt").read_text() == "RESULT"

def test_main_dry_run(tmp_path, monkeypatch):
    src = tmp_path / "src"
    dest = tmp_path / "dest"
    src.mkdir()
    (src / "a.pdf").write_text("")
    monkeypatch.setattr(ing, "check_poppler", lambda p: True)
    # If dry-run, no files should be written
    ing.main(src, dest, limit=None, poppler_path=None, dry_run=True)
    assert not dest.exists() or not any(dest.iterdir())