"""Page geometry: the trim size, the margins and the text frame they define.

Coordinates in the layout model use a top-left origin with *y growing
downwards*, in points, the way one reads a page.  (PDF's native origin is the
bottom-left corner; the PDF renderer flips the axis when it writes.)

Books are printed with *facing pages*.  A right-hand page is a **recto**
(odd page numbers) and a left-hand page a **verso**.  With facing pages the
margins mirror: the *inside* margin is next to the spine (left on a recto,
right on a verso) and the *outside* margin is at the fore-edge.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Rect:
    """An axis-aligned rectangle: top-left corner plus size, in points."""

    x: float
    y: float
    width: float
    height: float

    @property
    def right(self) -> float:
        """x coordinate of the right edge."""
        return self.x + self.width

    @property
    def bottom(self) -> float:
        """y coordinate of the bottom edge."""
        return self.y + self.height


@dataclass(frozen=True)
class PageGeometry:
    """Trim size and margins of the book's pages, in points."""

    width: float
    height: float
    margin_top: float
    margin_bottom: float
    margin_inside: float
    margin_outside: float
    #: True for a book with mirrored left/right pages; False makes every page
    #: use ``margin_inside`` on the left and ``margin_outside`` on the right.
    facing_pages: bool = True
    #: Bleed beyond the trim on every outer edge (0 for text-only books).
    bleed: float = 0.0

    def is_recto(self, page_index: int) -> bool:
        """True if the page at 0-based ``page_index`` is a right-hand page.

        The first page of a book is always a recto.  Without facing pages
        every page is treated as a recto.
        """
        return (page_index % 2 == 0) if self.facing_pages else True

    def margin_left(self, is_recto: bool) -> float:
        """Left margin of a page: the inside margin on a recto, outside on a verso."""
        return self.margin_inside if is_recto else self.margin_outside

    def margin_right(self, is_recto: bool) -> float:
        """Right margin of a page: the outside margin on a recto, inside on a verso."""
        return self.margin_outside if is_recto else self.margin_inside

    def frame(self, is_recto: bool) -> Rect:
        """Return the text frame (the area inside the margins) of a page."""
        return Rect(
            x=self.margin_left(is_recto),
            y=self.margin_top,
            width=self.text_width,
            height=self.text_height,
        )

    @property
    def text_width(self) -> float:
        """Width of the text frame (the *measure*); the same on both page sides."""
        return self.width - self.margin_inside - self.margin_outside

    @property
    def text_height(self) -> float:
        """Height of the text frame."""
        return self.height - self.margin_top - self.margin_bottom
