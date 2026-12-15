"""The layout model: a fully typeset book, independent of any output format.

The layout engine turns a :class:`~aksharamudra.document.model.Document` into
a :class:`LayoutResult`.  Nothing in the result is left to be decided: every
glyph has a position.  Renderers only translate it (to PDF operators, or to
locked line breaks in IDML); they never make typographic decisions.

The pieces, from small to large:

``ShapedGlyph`` (defined in :mod:`aksharamudra.fonts.shaped`)
    one glyph as HarfBuzz returned it, in font design units.
``Atom``
    the smallest unbreakable unit: one akshara (or one non-Indic character)
    with the glyphs that draw it.  Letter spacing goes *between* atoms.
``PlacedAtom`` / ``Line``
    atoms positioned along one line of a paragraph.
``ComposedBlock``
    one document block broken into lines for a given measure.
``PlacedLine`` / ``PageLayout``
    lines positioned on a page, plus page furniture (folio, running head).
``LayoutResult``
    all pages, the composed blocks, and statistics.

Coordinates are points with a top-left origin and y growing downwards
(see :mod:`aksharamudra.layout.geometry`).
"""

from __future__ import annotations

from dataclasses import dataclass, field

from ..document.model import Block
from ..fonts.face import FontFace
from ..fonts.shaped import ShapedGlyph
from ..styles import CharacterFormat, ParagraphStyle, StyleSheet
from ..text.units import UnitKind
from .geometry import PageGeometry, Rect


@dataclass(frozen=True)
class Atom:
    """The smallest unbreakable piece of typeset text.

    An atom corresponds to one :class:`~aksharamudra.text.units.TextUnit`
    (or to several that the font shaped into one inseparable glyph cluster).
    """

    #: The source characters this atom draws.
    text: str
    kind: UnitKind
    #: Character range ``[start, end)`` in the block's text.
    start: int
    end: int
    #: The glyphs, in visual order, with offsets relative to the atom's origin.
    glyphs: tuple[ShapedGlyph, ...]
    #: Formatting; ``fmt.face`` is the font actually used (after fallback).
    fmt: CharacterFormat
    #: Natural advance width in points (glyph advances only, no letter spacing).
    advance: float
    #: True if the Latin letter spacing applies after this atom instead of
    #: the akshara spacing (see ``TextUnit.latin_spaced``).
    latin: bool = False
    #: True for atoms the engine inserted itself (a line-end hyphen); they
    #: are not part of the source text.
    synthetic: bool = False

    @property
    def face(self) -> FontFace:
        """The font face the atom's glyph ids belong to."""
        return self.fmt.face


@dataclass(frozen=True)
class PlacedAtom:
    """An atom positioned on a line."""

    atom: Atom
    #: Pen position of the atom's origin, measured from the left edge of the
    #: text frame (so it already includes indents, alignment and justification).
    x: float


@dataclass
class Line:
    """One line of a paragraph, with every atom positioned."""

    atoms: list[PlacedAtom]
    #: Character range ``[start, end)`` of the block's text set on this line,
    #: including a trailing space swallowed by the line break.
    start: int
    end: int
    #: Distance from the previous baseline to this line's baseline.
    leading: float
    #: Width available to the line (frame width minus indents).
    measure: float
    #: Offset of the start of the measure from the left edge of the frame.
    indent: float
    #: Width of the content as set (after justification).
    width: float
    #: Adjustment ratio chosen by the line breaker: 0 = natural spacing,
    #: positive = spaces stretched, negative = shrunk; 1 means stretched by
    #: the full allowed amount.
    ratio: float = 0.0
    #: Tallest ascent and deepest descent of the fonts on the line, in points.
    ascent: float = 0.0
    descent: float = 0.0
    #: True if the line ends in a word division made by the engine.
    hyphenated: bool = False
    #: True if the line ends in a forced line break from the source.
    forced: bool = False
    is_first: bool = False
    is_last: bool = False

    @property
    def text(self) -> str:
        """Source text of the line (engine-inserted hyphens excluded)."""
        return "".join(placed.atom.text for placed in self.atoms if not placed.atom.synthetic)

    @property
    def overfull(self) -> bool:
        """True if the content is wider than the measure (it sticks out)."""
        return self.width > self.measure + 0.01


@dataclass
class ComposedBlock:
    """A document block broken into lines for one particular measure."""

    #: Index of the block in ``document.blocks``.
    index: int
    block: Block
    #: The resolved style (with any per-paragraph overrides).
    style: ParagraphStyle
    #: The lines; empty for blocks without text (a RULE).
    lines: list[Line] = field(default_factory=list)

    @property
    def height(self) -> float:
        """Total height of the block's lines, in points."""
        return sum(line.leading for line in self.lines)


@dataclass(frozen=True)
class PlacedLine:
    """A line positioned on a page."""

    line: Line
    #: x coordinate, on the page, of the left edge of the frame the line
    #: belongs to (add ``PlacedAtom.x`` to get an atom's page position).
    x: float
    #: y coordinate of the baseline, from the top of the page.
    baseline: float
    #: Index of the block the line belongs to, or -1 for page furniture.
    block_index: int = -1
    #: Index of the line within its block.
    line_index: int = 0


@dataclass(frozen=True)
class RuleSegment:
    """A straight line drawn on a page (thematic breaks, running-head rules)."""

    x1: float
    y1: float
    x2: float
    y2: float
    #: Stroke thickness in points.
    weight: float = 0.5
    #: Stroke colour as a grey level (0 = black).
    gray: float = 0.0


@dataclass
class PageLayout:
    """One typeset page."""

    #: 0-based position of the page in the book.
    index: int
    #: Printed page number as text (``"7"`` or ``"౭"``); empty if unnumbered.
    label: str
    #: True for a right-hand page.
    is_recto: bool
    width: float
    height: float
    #: The text frame on this page.
    frame: Rect
    #: Body text lines, top to bottom.
    lines: list[PlacedLine] = field(default_factory=list)
    #: Page furniture: folio and running head.
    furniture: list[PlacedLine] = field(default_factory=list)
    #: Rules drawn on the page.
    rules: list[RuleSegment] = field(default_factory=list)


@dataclass
class LayoutStats:
    """Counts and timings reported to the user after a render."""

    pages: int = 0
    lines: int = 0
    words: int = 0
    aksharas: int = 0
    #: Lines wider than the measure.
    overfull_lines: int = 0
    #: Justified lines stretched beyond their allowed maximum.
    loose_lines: int = 0
    #: Lines ending in a word division.
    hyphenated_lines: int = 0
    #: Milliseconds spent per stage, e.g. ``{"shape": 12.5, "break": 30.1}``.
    timings_ms: dict[str, float] = field(default_factory=dict)

    def as_dict(self) -> dict:
        """Return a JSON-friendly copy."""
        return {
            "pages": self.pages,
            "lines": self.lines,
            "words": self.words,
            "aksharas": self.aksharas,
            "overfull_lines": self.overfull_lines,
            "loose_lines": self.loose_lines,
            "hyphenated_lines": self.hyphenated_lines,
            "timings_ms": {name: round(value, 2) for name, value in self.timings_ms.items()},
        }


@dataclass
class LayoutResult:
    """A typeset book."""

    pages: list[PageLayout]
    #: Every document block, composed into lines, in document order.
    blocks: list[ComposedBlock]
    geometry: PageGeometry
    stylesheet: StyleSheet
    stats: LayoutStats = field(default_factory=LayoutStats)
    #: Human-readable notes (missing glyphs, overfull lines ...).
    warnings: list[str] = field(default_factory=list)

    def faces_used(self) -> list[FontFace]:
        """Return the font faces that actually draw something, in first-use order."""
        seen: dict[int, FontFace] = {}
        for page in self.pages:
            for placed_line in (*page.lines, *page.furniture):
                for placed_atom in placed_line.line.atoms:
                    face = placed_atom.atom.face
                    seen.setdefault(id(face), face)
        return list(seen.values())

    def page_of_line(self, block_index: int, line_index: int) -> int | None:
        """Return the 0-based page index holding the given line, or ``None``."""
        for page in self.pages:
            for placed_line in page.lines:
                if placed_line.block_index == block_index and placed_line.line_index == line_index:
                    return page.index
        return None
