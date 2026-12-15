"""End-to-end tests of the layout engine on the guinea-pig story.

These tests run the real chain: Markdown parser, analyzer, composer,
paginator and furniture, with the real fonts.  They check properties that
must hold for any settings rather than exact positions.
"""

from __future__ import annotations

import pytest

from aksharamudra.document.analyzer import AnalyzerOptions, DocumentAnalyzer
from aksharamudra.document.markdown_parser import MarkdownParser
from aksharamudra.document.model import BlockRole, Document
from aksharamudra.errors import LayoutError
from aksharamudra.layout.engine import LayoutEngine
from aksharamudra.layout.model import LayoutResult
from aksharamudra.presets import default_catalog
from aksharamudra.settings import Settings
from aksharamudra.text.units import UnitKind


@pytest.fixture(scope="module")
def engine(registry, shaper) -> LayoutEngine:
    """One engine for the module, so that its caches are exercised."""
    return LayoutEngine(registry, shaper=shaper)


@pytest.fixture(scope="module")
def parsed(story_text: str) -> Document:
    """The story as the parser sees it (settings-independent)."""
    return MarkdownParser().parse(story_text)


def analysed(parsed: Document, settings: Settings) -> Document:
    """Apply the settings-dependent document analysis."""
    return DocumentAnalyzer(AnalyzerOptions.from_settings(settings)).analyze(parsed)


def lay_out(engine: LayoutEngine, parsed: Document, settings: Settings) -> LayoutResult:
    """Analyse and lay out the story with ``settings``."""
    return engine.layout(analysed(parsed, settings), settings)


def assert_complete(layout: LayoutResult) -> None:
    """Every line of every block sits on exactly one page, in reading order."""
    placed = [(line.block_index, line.line_index) for page in layout.pages for line in page.lines]
    expected = [(block.index, index) for block in layout.blocks for index in range(len(block.lines))]
    assert placed == expected


def assert_inside_frames(layout: LayoutResult) -> None:
    """No baseline lies outside its page's text frame; baselines only go down."""
    for page in layout.pages:
        previous = page.frame.y
        for line in page.lines:
            assert line.baseline > previous - 1e-6
            assert line.baseline <= page.frame.bottom + 0.011
            previous = line.baseline


# ---------------------------------------------------------------- default layout


def test_story_with_default_settings(engine: LayoutEngine, parsed: Document) -> None:
    layout = lay_out(engine, parsed, Settings())
    assert len(layout.pages) >= 4
    assert_complete(layout)
    assert_inside_frames(layout)
    assert layout.stats.pages == len(layout.pages)
    assert layout.stats.lines == sum(len(block.lines) for block in layout.blocks)
    assert layout.stats.aksharas == 2950
    assert layout.stats.overfull_lines == 0
    # The ornament falls back to the symbols font, so nothing is missing.
    assert layout.warnings == []


def test_text_is_preserved(engine: LayoutEngine, parsed: Document) -> None:
    """The words on the pages are the words of the document, in order."""
    settings = Settings()
    document = analysed(parsed, settings)
    layout = engine.layout(document, settings)
    for block, composed in zip(document.blocks, layout.blocks):
        set_text = " ".join("".join(line.text.split()) for line in composed.lines)
        assert "".join(set_text.split()) == "".join(block.text.split())


def test_every_page_has_a_folio(engine: LayoutEngine, parsed: Document) -> None:
    layout = lay_out(engine, parsed, Settings())
    labels = [page.label for page in layout.pages]
    assert labels == [str(number) for number in range(1, len(layout.pages) + 1)]
    assert all(len(page.furniture) == 1 for page in layout.pages)


def test_first_page_opens_with_the_title(engine: LayoutEngine, parsed: Document) -> None:
    layout = lay_out(engine, parsed, Settings())
    first = layout.pages[0].lines[0]
    assert layout.blocks[first.block_index].block.role is BlockRole.TITLE
    # The title is sunk: the first page's frame starts lower than the others'.
    assert layout.pages[0].frame.y > layout.pages[1].frame.y


def test_layout_is_deterministic(registry, shaper, parsed: Document) -> None:
    settings = Settings()
    results = []
    for _ in range(2):
        layout = lay_out(LayoutEngine(registry, shaper=shaper), parsed, settings)
        results.append(
            [
                (line.block_index, line.line_index, round(line.baseline, 6), [round(atom.x, 6) for atom in line.line.atoms])
                for page in layout.pages
                for line in page.lines
            ]
        )
    assert results[0] == results[1]


# ------------------------------------------------------------------- page sizes


@pytest.mark.parametrize("preset", list(default_catalog()), ids=lambda preset: preset.id)
def test_every_publication_size(engine: LayoutEngine, parsed: Document, preset) -> None:
    """The story sets cleanly at every preset, with the preset's own margins and type size."""
    settings = Settings()
    settings.apply_page_preset(preset, margins=True, type_size=True)
    layout = lay_out(engine, parsed, settings)
    assert layout.geometry.width == pytest.approx(preset.width_pt)
    assert layout.geometry.height == pytest.approx(preset.height_pt)
    assert_complete(layout)
    assert_inside_frames(layout)
    assert layout.stats.overfull_lines == 0
    assert layout.stats.aksharas == 2950


def test_smaller_pages_need_more_pages(engine: LayoutEngine, parsed: Document) -> None:
    catalog = default_catalog()
    counts = {}
    for name in ("crown-1-8", "demy-1-8"):
        settings = Settings()
        settings.apply_page_preset(catalog.get(name), margins=True, type_size=False)
        counts[name] = len(lay_out(engine, parsed, settings).pages)
    assert counts["crown-1-8"] >= counts["demy-1-8"]


# --------------------------------------------------------------------- settings


def test_akshara_spacing_widens_words(engine: LayoutEngine, parsed: Document) -> None:
    """With extra akshara spacing the text takes at least as many lines."""
    tight, loose = Settings(), Settings()
    loose.spacing.akshara_spacing = 60.0
    lines_tight = lay_out(engine, parsed, tight).stats.lines
    lines_loose = lay_out(engine, parsed, loose).stats.lines
    assert lines_loose > lines_tight


def test_akshara_spacing_is_applied_between_aksharas_only(engine: LayoutEngine, parsed: Document) -> None:
    """Inside a word, consecutive aksharas are exactly advance + tracking apart."""
    settings = Settings()
    settings.spacing.akshara_spacing = 40.0
    settings.body.alignment = "left"
    layout = lay_out(engine, parsed, settings)
    tracking = 40.0 * settings.body.size / 1000.0
    checked = 0
    for composed in layout.blocks:
        if composed.block.role is not BlockRole.BODY:
            continue
        for line in composed.lines:
            for left, right in zip(line.atoms, line.atoms[1:]):
                if left.atom.kind is UnitKind.AKSHARA and right.atom.kind is UnitKind.AKSHARA:
                    assert right.x - left.x == pytest.approx(left.atom.advance + tracking, abs=1e-6)
                    checked += 1
    assert checked > 1000


def test_word_division_between_aksharas(engine: LayoutEngine, parsed: Document) -> None:
    settings = Settings()
    settings.line_breaking.akshara_break = "hyphen"
    settings.page.margin_inside = 90.0
    settings.page.margin_outside = 90.0  # a narrow column forces divisions
    layout = lay_out(engine, parsed, settings)
    assert layout.stats.hyphenated_lines > 0
    assert layout.stats.overfull_lines == 0
    assert_complete(layout)


def test_greedy_and_optimal_both_work(engine: LayoutEngine, parsed: Document) -> None:
    for algorithm in ("greedy", "optimal"):
        settings = Settings()
        settings.line_breaking.algorithm = algorithm
        layout = lay_out(engine, parsed, settings)
        assert_complete(layout)
        assert layout.stats.overfull_lines == 0


def test_running_heads_and_telugu_folios(engine: LayoutEngine, parsed: Document) -> None:
    settings = Settings()
    settings.running_head.show = True
    settings.folio.numerals = "telugu"
    layout = lay_out(engine, parsed, settings)
    assert layout.pages[1].label == "౨"
    # Page 2 carries a folio and a running head; the opening page only a folio.
    assert len(layout.pages[0].furniture) == 1
    assert len(layout.pages[1].furniture) == 2


def test_unusable_margins_are_refused(engine: LayoutEngine, parsed: Document) -> None:
    settings = Settings()
    settings.page.margin_inside = 190.0
    settings.page.margin_outside = 190.0
    with pytest.raises(LayoutError):
        lay_out(engine, parsed, settings)


def test_missing_font_is_reported_not_fatal(engine: LayoutEngine, parsed: Document) -> None:
    settings = Settings()
    settings.body.font = "no-such-font"
    problems: list[str] = []
    layout = engine.layout(analysed(parsed, settings), settings, problems)
    assert layout.pages
    assert any("no-such-font" in note for note in problems)


def test_empty_document(engine: LayoutEngine) -> None:
    layout = engine.layout(Document(), Settings())
    assert len(layout.pages) == 1
    assert layout.pages[0].lines == []
