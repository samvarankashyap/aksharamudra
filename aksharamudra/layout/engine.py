"""The layout engine: a document and settings in, typeset pages out.

This module is the conductor of the layout stage.  It owns no typography of
its own; it connects the specialists in the right order:

1. :class:`~aksharamudra.style_builder.StyleSheetBuilder` resolves the
   user's settings into concrete styles (real fonts, sizes in points).
2. :class:`~aksharamudra.layout.composer.ParagraphComposer` breaks every
   block of the document into lines for the page's measure (the width of the
   text frame).  This is where aksharas, shaping, letter spacing and line
   breaking happen.
3. :class:`~aksharamudra.layout.paginator.Paginator` distributes the lines
   over pages, honouring widows, orphans, keeps and chapter sinks.
4. :class:`~aksharamudra.layout.furniture.FurnitureBuilder` adds page
   numbers and running heads.

The result, a :class:`~aksharamudra.layout.model.LayoutResult`, is complete:
every glyph has a position.  The PDF renderer draws it as is and the IDML
exporter uses it to lock line and page breaks.

The engine keeps the paragraph composers it has built (they cache composed
paragraphs), because the live preview lays the same manuscript out again
after every settings change and most paragraphs are unaffected by most
changes.
"""

from __future__ import annotations

import time
from collections import OrderedDict
from contextlib import contextmanager
from typing import Iterator, Sequence

from ..document.model import Block, BlockRole, Document
from ..errors import LayoutError
from ..fonts.registry import FontRegistry
from ..fonts.shaper import Shaper
from ..presets import PageSizeCatalog, default_catalog
from ..settings import Settings
from ..style_builder import StyleSheetBuilder
from ..styles import StyleSheet
from ..text.akshara import AksharaTokenizer, TokenizerOptions
from ..text.units import UnitKind
from .composer import ParagraphComposer
from .furniture import FurnitureBuilder, FurnitureOptions
from .geometry import PageGeometry
from .model import ComposedBlock, LayoutResult, LayoutStats, PageLayout
from .paginator import Paginator

#: Narrowest text frame the engine accepts, in points (half an inch).
MIN_TEXT_WIDTH = 36.0
#: How many composers (one per combination of text-analysis options) are kept.
COMPOSER_CACHE_SIZE = 6
#: A justified line stretched beyond this adjustment ratio counts as "loose"
#: (1.0 is the widest word spacing the settings allow).
LOOSE_RATIO = 1.0
#: Longest excerpt of a line quoted in a note, in characters.
_EXCERPT_LENGTH = 28


class StageTimer:
    """Measures how long each named stage of a job takes."""

    def __init__(self) -> None:
        """Start with no timings."""
        self.timings_ms: dict[str, float] = {}

    @contextmanager
    def stage(self, name: str) -> Iterator[None]:
        """Time the enclosed block and add it to ``timings_ms[name]``."""
        started = time.perf_counter()
        try:
            yield
        finally:
            elapsed = (time.perf_counter() - started) * 1000.0
            self.timings_ms[name] = self.timings_ms.get(name, 0.0) + elapsed


class StatsCollector:
    """Counts what a finished layout contains."""

    def collect(self, pages: Sequence[PageLayout], blocks: Sequence[ComposedBlock]) -> LayoutStats:
        """Return the statistics of a layout (timings are filled in by the caller)."""
        stats = LayoutStats(pages=len(pages))
        for composed in blocks:
            if composed.block.role is not BlockRole.RULE:
                stats.words += len(composed.block.text.split())
            for line in composed.lines:
                stats.lines += 1
                stats.overfull_lines += 1 if line.overfull else 0
                stats.loose_lines += 1 if line.ratio > LOOSE_RATIO + 1e-9 else 0
                stats.hyphenated_lines += 1 if line.hyphenated else 0
                stats.aksharas += sum(
                    1
                    for placed in line.atoms
                    if placed.atom.kind is UnitKind.AKSHARA and not placed.atom.synthetic
                )
        return stats


class LayoutEngine:
    """Lays a document out into pages according to the settings."""

    def __init__(
        self,
        registry: FontRegistry,
        shaper: Shaper | None = None,
        catalog: PageSizeCatalog | None = None,
    ) -> None:
        """Create an engine.

        ``registry`` supplies the fonts, ``shaper`` the (shared, cached)
        HarfBuzz wrapper and ``catalog`` the page-size presets.
        """
        self.registry = registry
        self.shaper = shaper or Shaper()
        self.catalog = catalog or default_catalog()
        self._style_builder = StyleSheetBuilder(registry)
        self._composers: OrderedDict[tuple, ParagraphComposer] = OrderedDict()

    # -------------------------------------------------------------------- public

    def layout(self, document: Document, settings: Settings, problems: list[str] | None = None) -> LayoutResult:
        """Typeset ``document`` and return the finished pages.

        Notes about corrected settings (a font that is not installed, for
        instance) are appended to ``problems``; notes about the layout itself
        (missing glyphs, lines that do not fit) are returned in
        ``LayoutResult.warnings``.

        Raises :class:`~aksharamudra.errors.LayoutError` if the page and
        margins leave no usable room for text.
        """
        notes = problems if problems is not None else []
        timer = StageTimer()

        with timer.stage("styles"):
            stylesheet = self._style_builder.build(settings, notes)
            geometry = settings.page_geometry(self.catalog)
            self._check_geometry(geometry, stylesheet)
            composer = self._composer_for(settings, stylesheet)

        with timer.stage("compose"):
            blocks = self._compose_blocks(document.blocks, stylesheet, composer, geometry.text_width)

        with timer.stage("paginate"):
            pages = Paginator(geometry, stylesheet).paginate(blocks)

        with timer.stage("furniture"):
            FurnitureBuilder(
                composer,
                stylesheet,
                geometry,
                FurnitureOptions.from_settings(settings),
                title=document.title or "",
                author=document.author or "",
            ).decorate(pages)

        warnings = list(composer.take_warnings())
        warnings.extend(self._fit_notes(pages, blocks))
        stats = StatsCollector().collect(pages, blocks)
        stats.timings_ms = dict(timer.timings_ms)
        return LayoutResult(
            pages=pages, blocks=blocks, geometry=geometry, stylesheet=stylesheet, stats=stats, warnings=warnings
        )

    def clear_caches(self) -> None:
        """Forget every cached composer (call after the fonts were reloaded)."""
        self._composers.clear()

    # ------------------------------------------------------------------ internal

    @staticmethod
    def _check_geometry(geometry: PageGeometry, stylesheet: StyleSheet) -> None:
        """Refuse page settings that leave no room for a line of text."""
        if geometry.text_width < MIN_TEXT_WIDTH:
            raise LayoutError(
                f"The side margins leave a text width of only {geometry.text_width:.1f} pt "
                f"on a page {geometry.width:.1f} pt wide. Reduce the inside or outside margin."
            )
        tallest = max(style.leading for style in stylesheet.paragraph_styles.values())
        if geometry.text_height < tallest:
            raise LayoutError(
                f"The top and bottom margins leave a text height of only {geometry.text_height:.1f} pt, "
                f"less than one line ({tallest:.1f} pt). Reduce the top or bottom margin."
            )

    def _composer_for(self, settings: Settings, stylesheet: StyleSheet) -> ParagraphComposer:
        """Return the composer for these text-analysis options, reusing a
        cached one so that its paragraph cache stays warm."""
        key = (
            settings.shaping.final_virama,
            settings.line_breaking.algorithm,
            tuple(id(face) for face in stylesheet.fallbacks),
        )
        composer = self._composers.get(key)
        if composer is None:
            tokenizer = AksharaTokenizer(TokenizerOptions(final_virama=settings.shaping.final_virama))
            composer = ParagraphComposer(
                tokenizer,
                self.shaper,
                fallbacks=stylesheet.fallbacks,
                algorithm=settings.line_breaking.algorithm,
            )
            self._composers[key] = composer
            while len(self._composers) > COMPOSER_CACHE_SIZE:
                self._composers.popitem(last=False)
        else:
            self._composers.move_to_end(key)
            composer.take_warnings()  # drop anything left over from an aborted job
        return composer

    @staticmethod
    def _compose_blocks(
        blocks: Sequence[Block], stylesheet: StyleSheet, composer: ParagraphComposer, measure: float
    ) -> list[ComposedBlock]:
        """Break every block into lines for the given measure."""
        composed: list[ComposedBlock] = []
        for index, block in enumerate(blocks):
            style = stylesheet.style_for(blocks, index)
            # A thematic rule has no text; the paginator reserves its line.
            lines = [] if block.role is BlockRole.RULE else composer.compose(block, style, measure)
            composed.append(ComposedBlock(index=index, block=block, style=style, lines=lines))
        return composed

    @staticmethod
    def _fit_notes(pages: Sequence[PageLayout], blocks: Sequence[ComposedBlock]) -> list[str]:
        """Return a note about lines that are wider than the measure, if any."""
        overfull: list[tuple[int, str]] = []
        for page in pages:
            for placed in page.lines:
                if placed.line.overfull:
                    overfull.append((page.index + 1, placed.line.text.strip()))
        if not overfull:
            return []
        page_number, text = overfull[0]
        excerpt = text if len(text) <= _EXCERPT_LENGTH else text[:_EXCERPT_LENGTH] + "..."
        count = len(overfull)
        lines = "1 line is" if count == 1 else f"{count} lines are"
        return [
            f"{lines} wider than the text area (first on page {page_number}: \"{excerpt}\"). "
            "Allow word division between aksharas, reduce the type size or widen the text area."
        ]
