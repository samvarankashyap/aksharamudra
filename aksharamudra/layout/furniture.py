"""Page furniture: page numbers and running heads.

*Furniture* is what a page carries besides the text itself.  A *folio* is
the page number; a *running head* is the line repeated at the top of the
pages (traditionally the book's title on left-hand pages and the author or
chapter on right-hand pages).

The :class:`FurnitureBuilder` runs after pagination.  It gives every page
its printed number (``PageLayout.label``) and adds the furniture lines to
``PageLayout.furniture``.  The lines are composed with the same paragraph
composer as body text, so page numbers in Telugu numerals are shaped like
any other Telugu text.

Positions are measured from the page's *full* text frame (the area inside
the margins), also on a chapter-opening page whose text starts lower.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Protocol, Sequence

from ..styles import Alignment, ParagraphStyle, StyleSheet
from .geometry import PageGeometry
from .model import Line, PageLayout, PlacedLine

if TYPE_CHECKING:  # for type hints only
    from ..settings import Settings

#: Telugu digits 0-9, indexed by value.
TELUGU_DIGITS = "౦౧౨౩౪౫౬౭౮౯"


class TextComposer(Protocol):
    """What the furniture builder needs from the paragraph composer."""

    def compose_text(self, text: str, style: ParagraphStyle, measure: float) -> list[Line]:
        """Set ``text`` in ``style`` on a frame ``measure`` wide."""


@dataclass(frozen=True)
class FurnitureOptions:
    """The settings that control page numbers and running heads."""

    folio_show: bool = True
    #: ``bottom-center``, ``bottom-outside``, ``top-center`` or ``top-outside``.
    folio_position: str = "bottom-center"
    #: ``latin`` (1 2 3) or ``telugu``.
    folio_numerals: str = "latin"
    #: Distance from the text frame to the folio's baseline, in points.
    folio_gap: float = 24.0
    folio_start_number: int = 1
    folio_show_on_first_page: bool = True
    head_show: bool = False
    #: Text templates; ``{title}``, ``{author}`` and ``{page}`` are replaced.
    head_verso_text: str = "{title}"
    head_recto_text: str = "{author}"
    #: Distance from the running head's baseline down to the text frame.
    head_gap: float = 18.0
    #: ``center``, ``outside`` or ``inside``.
    head_alignment: str = "center"
    head_skip_first_page: bool = True

    @classmethod
    def from_settings(cls, settings: "Settings") -> "FurnitureOptions":
        """Pick the relevant values out of the full settings."""
        folio, head = settings.folio, settings.running_head
        return cls(
            folio_show=folio.show,
            folio_position=folio.position,
            folio_numerals=folio.numerals,
            folio_gap=folio.gap,
            folio_start_number=folio.start_number,
            folio_show_on_first_page=folio.show_on_first_page,
            head_show=head.show,
            head_verso_text=head.verso_text,
            head_recto_text=head.recto_text,
            head_gap=head.gap,
            head_alignment=head.alignment,
            head_skip_first_page=head.skip_first_page,
        )


def format_page_number(number: int, numerals: str = "latin") -> str:
    """Return ``number`` in ASCII digits, or Telugu digits for ``"telugu"``."""
    text = str(number)
    if numerals == "telugu":
        return "".join(TELUGU_DIGITS[int(digit)] if digit.isdigit() else digit for digit in text)
    return text


class FurnitureBuilder:
    """Adds page numbers and running heads to paginated pages."""

    def __init__(
        self,
        composer: TextComposer,
        stylesheet: StyleSheet,
        geometry: PageGeometry,
        options: FurnitureOptions,
        title: str = "",
        author: str = "",
    ) -> None:
        """``title`` and ``author`` fill the running-head placeholders."""
        self.composer = composer
        self.stylesheet = stylesheet
        self.geometry = geometry
        self.options = options
        self.title = title
        self.author = author

    def decorate(self, pages: Sequence[PageLayout]) -> None:
        """Set every page's label and (re)build its furniture lines."""
        for page in pages:
            page.label = format_page_number(self.options.folio_start_number + page.index, self.options.folio_numerals)
            page.furniture = []
            self._add_running_head(page)
            self._add_folio(page)

    # ------------------------------------------------------------------ internal

    def _add_folio(self, page: PageLayout) -> None:
        """Place the page number, if this page shows one."""
        options = self.options
        if not options.folio_show or (page.index == 0 and not options.folio_show_on_first_page):
            return
        frame = self.geometry.frame(page.is_recto)
        vertical, _, horizontal = options.folio_position.partition("-")
        baseline = frame.y - options.folio_gap if vertical == "top" else frame.bottom + options.folio_gap
        alignment = self._edge_alignment(horizontal, page.is_recto)
        self._place(page, page.label, self.stylesheet.folio, alignment, baseline)

    def _add_running_head(self, page: PageLayout) -> None:
        """Place the running head, if this page shows one."""
        options = self.options
        frame = self.geometry.frame(page.is_recto)
        opens_chapter = page.frame.y > frame.y + 0.01  # the frame was sunk
        if not options.head_show or opens_chapter or (page.index == 0 and options.head_skip_first_page):
            return
        template = options.head_recto_text if page.is_recto else options.head_verso_text
        text = (
            template.replace("{title}", self.title).replace("{author}", self.author).replace("{page}", page.label)
        ).strip()
        if not text:
            return
        alignment = self._edge_alignment(options.head_alignment, page.is_recto)
        self._place(page, text, self.stylesheet.running_head, alignment, frame.y - options.head_gap)

    @staticmethod
    def _edge_alignment(position: str, is_recto: bool) -> Alignment:
        """Translate ``center`` / ``outside`` / ``inside`` into an alignment.

        The outside edge is the right edge of a right-hand page and the left
        edge of a left-hand page; the inside edge is the one at the spine.
        """
        if position == "outside":
            return Alignment.RIGHT if is_recto else Alignment.LEFT
        if position == "inside":
            return Alignment.LEFT if is_recto else Alignment.RIGHT
        return Alignment.CENTER

    def _place(self, page: PageLayout, text: str, style: ParagraphStyle, alignment: Alignment, baseline: float) -> None:
        """Compose one furniture line and put it on the page."""
        frame = self.geometry.frame(page.is_recto)
        if style.alignment is not alignment:
            style = style.override(alignment=alignment)
        lines = self.composer.compose_text(text, style, frame.width)
        if lines:
            page.furniture.append(PlacedLine(line=lines[0], x=frame.x, baseline=baseline, block_index=-1))
