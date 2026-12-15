"""End-to-end tests of the :class:`~aksharamudra.pipeline.Typesetter` facade:
Markdown in, PDF / IDML / package bytes out."""

from __future__ import annotations

import io
import shutil
import subprocess
import zipfile

import pikepdf
import pytest

from aksharamudra.document.model import BlockRole
from aksharamudra.pipeline import Typesetter
from aksharamudra.presets import default_catalog
from aksharamudra.settings import Settings


@pytest.fixture(scope="module")
def typesetter() -> Typesetter:
    """One typesetter for the module (it loads the fonts once)."""
    return Typesetter()


def words_of(text: str) -> list[str]:
    """Split text into its whitespace-separated words."""
    return text.split()


def extract_text(pdf: bytes, tmp_path) -> str:
    """Return the text ``pdftotext`` extracts from ``pdf``."""
    path = tmp_path / "book.pdf"
    path.write_bytes(pdf)
    result = subprocess.run(
        ["pdftotext", "-enc", "UTF-8", str(path), "-"], capture_output=True, check=True, timeout=60
    )
    return result.stdout.decode("utf-8")


# ---------------------------------------------------------------------------- PDF


def expected_words(document) -> list[str]:
    """The words a PDF text extractor should find, block by block.

    pdftotext finds words by the gaps between glyphs, not by space
    characters.  The narrow spaces inside a scene-break ornament ("✦ ✦ ✦")
    are below its threshold, so an ornament line counts as one word.
    """
    words: list[str] = []
    for block in document.blocks:
        found = words_of(block.text)
        words.extend(["".join(found)] if block.role is BlockRole.SCENE_BREAK and found else found)
    return words



def test_pdf_has_the_laid_out_pages(typesetter: Typesetter, story_text: str) -> None:
    settings = Settings()
    job = typesetter.typeset(story_text, settings)
    data = typesetter.render_pdf(story_text, settings)
    assert data.startswith(b"%PDF-")
    with pikepdf.open(io.BytesIO(data)) as pdf:
        assert len(pdf.pages) == len(job.layout.pages)
        box = [float(value) for value in pdf.pages[0].MediaBox]
        assert box == pytest.approx([0, 0, job.layout.geometry.width, job.layout.geometry.height])
        assert pdf.check_pdf_syntax() == []


def test_pdf_is_deterministic(typesetter: Typesetter, story_text: str) -> None:
    settings = Settings()
    assert typesetter.render_pdf(story_text, settings) == typesetter.render_pdf(story_text, settings)
    assert Typesetter().render_pdf(story_text, settings) == typesetter.render_pdf(story_text, settings)


@pytest.mark.skipif(shutil.which("pdftotext") is None, reason="poppler's pdftotext is not installed")
def test_pdf_text_extraction_gives_the_manuscript_words(typesetter: Typesetter, story_text: str, tmp_path) -> None:
    """The reference PDF made by a browser fails this: its words come out split."""
    settings = Settings()
    settings.folio.show = False  # page numbers are not part of the manuscript
    job = typesetter.typeset(story_text, settings)
    extracted = extract_text(typesetter.render_pdf(story_text, settings), tmp_path)
    assert words_of(extracted) == expected_words(job.document)


@pytest.mark.skipif(shutil.which("pdftotext") is None, reason="poppler's pdftotext is not installed")
def test_akshara_spacing_does_not_break_words_in_extraction(typesetter: Typesetter, story_text: str, tmp_path) -> None:
    settings = Settings()
    settings.folio.show = False
    settings.spacing.akshara_spacing = 80.0
    job = typesetter.typeset(story_text, settings)
    extracted = extract_text(typesetter.render_pdf(story_text, settings), tmp_path)
    assert words_of(extracted) == expected_words(job.document)


@pytest.mark.parametrize("preset", list(default_catalog()), ids=lambda preset: preset.id)
def test_pdf_for_every_publication_size(typesetter: Typesetter, story_text: str, preset) -> None:
    settings = Settings()
    settings.apply_page_preset(preset, margins=True, type_size=True)
    data = typesetter.render_pdf(story_text, settings)
    with pikepdf.open(io.BytesIO(data)) as pdf:
        box = [float(value) for value in pdf.pages[0].MediaBox]
        assert box == pytest.approx([0, 0, preset.width_pt, preset.height_pt], abs=0.01)


# -------------------------------------------------------------------------- cache


def test_jobs_are_cached_per_manuscript_and_settings(typesetter: Typesetter, story_text: str) -> None:
    settings = Settings()
    first = typesetter.typeset(story_text, settings)
    assert typesetter.typeset(story_text, Settings()) is first
    changed = Settings()
    changed.body.size = 12.5
    assert typesetter.typeset(story_text, changed) is not first


def test_job_info_is_json_friendly(typesetter: Typesetter, story_text: str) -> None:
    import json

    info = typesetter.typeset(story_text, Settings()).info()
    assert info["title"] == "చివరి అడుగు"
    assert info["author"] == "డాక్టర్ రాళ్ళబండి కవితా ప్రసాద్"
    assert info["pages"] >= 4
    json.dumps(info)


def test_basename_keeps_telugu(typesetter: Typesetter, story_text: str) -> None:
    job = typesetter.typeset(story_text, Settings())
    assert typesetter.suggest_basename(job.document) == "చివరి_అడుగు"


# ------------------------------------------------------------------ IDML, package


def test_idml_is_a_valid_package(typesetter: Typesetter, story_text: str) -> None:
    data = typesetter.render_idml(story_text, Settings())
    with zipfile.ZipFile(io.BytesIO(data)) as package:
        names = package.namelist()
        assert names[0] == "mimetype"
        assert package.getinfo("mimetype").compress_type == zipfile.ZIP_STORED
        assert package.read("mimetype") == b"application/vnd.adobe.indesign-idml-package"
        assert "designmap.xml" in names


def test_package_contents(typesetter: Typesetter, story_text: str) -> None:
    data = typesetter.render_package(story_text, Settings(), basename="book")
    with zipfile.ZipFile(io.BytesIO(data)) as package:
        names = set(package.namelist())
        assert {"book/book.pdf", "book/book.idml", "book/book.md", "book/book.settings.json", "book/README.txt"} <= names
        fonts = {name for name in names if name.startswith("book/Document fonts/")}
        # Openly licensed fonts travel with the package, with their licence ...
        assert "book/Document fonts/Ramabhadra-Regular.ttf" in fonts
        assert any(name.endswith("OFL.txt") for name in fonts)
        # ... fonts without a redistribution licence never do.
        assert not any("JIMS" in name for name in fonts)
        assert package.read("book/book.md").decode("utf-8") == story_text
