"""The PDF renderer: a finished layout in, PDF bytes out.

The renderer makes no typographic decisions.  Every glyph in the
:class:`~aksharamudra.layout.model.LayoutResult` already has a position; this
module only translates positions into PDF operators.

Coordinates
    The layout measures from the top-left corner with y growing downwards;
    PDF measures from the bottom-left with y growing upwards.  An atom's pen
    origin is at ``x = PlacedLine.x + PlacedAtom.x``, ``y = baseline``.
    Inside an atom each glyph is drawn at the pen plus its ``(dx, dy)``
    offset and then moves the pen by its advance; these three values are in
    font design units.

Searchable text
    A PDF stores glyphs, not characters.  A Telugu akshara is often drawn by
    several glyphs, or by one glyph that stands for several characters, so a
    reader cannot guess the text from the glyphs.  Each word is therefore
    wrapped in a marked-content span carrying its real text (``ActualText``),
    which is what readers use for search and copy-and-paste.  Spaces between
    words are drawn as real space glyphs so that readers see word
    boundaries.  (A browser-made PDF of the same story splits words in the
    middle when its text is extracted; this is the cure.)

Synthetic styles
    Telugu fonts rarely come with a bold or italic.  Bold is imitated by
    filling *and* stroking the glyph outlines, italic by shearing the text
    matrix.
"""

from __future__ import annotations

from dataclasses import dataclass
from math import radians, tan
from typing import TYPE_CHECKING, Iterable, Sequence

from ... import __version__
from ...fonts.face import FontFace
from ...layout.model import LayoutResult, PageLayout, PlacedAtom, PlacedLine
from ...styles import CharacterFormat
from ...text.units import UnitKind
from .fonts import EmbeddedFont
from .writer import PdfName, PdfRef, PdfWriter, format_number, utf16_hex

if TYPE_CHECKING:  # for type hints only
    from ...document.model import Document
    from ...settings import Settings

#: Extra page margin that holds the crop marks, in points.
CROP_MARK_MARGIN = 24.0
#: Length of a crop mark and its distance from the bleed edge, in points.
CROP_MARK_LENGTH = 12.0
CROP_MARK_GAP = 6.0
#: Soft hyphen: the text behind a hyphen the engine added at a line end.
SOFT_HYPHEN = chr(0x00AD)
#: Atom kinds drawn as space glyphs outside the word spans.
_SPACE_KINDS = frozenset({UnitKind.SPACE, UnitKind.NBSP})
#: Colours (red, green, blue) of the diagnostic overlays.
_FRAME_COLOUR = (0.15, 0.55, 0.95)
_BASELINE_COLOUR = (0.95, 0.45, 0.65)
_AKSHARA_COLOUR = (0.1, 0.65, 0.3)
_OTHER_ATOM_COLOUR = (0.95, 0.6, 0.1)


@dataclass(frozen=True)
class PdfOptions:
    """Everything the renderer needs besides the layout."""

    title: str = ""
    author: str = ""
    #: BCP 47 language of the document, written to the catalog.
    language: str = "te"
    #: Diagnostic overlays.
    show_frames: bool = False
    show_baselines: bool = False
    show_aksharas: bool = False
    crop_marks: bool = False
    #: Bleed beyond the trim edge, in points.
    bleed: float = 0.0
    #: Deflate the streams (switch off to read the page content).
    compress: bool = True

    @classmethod
    def from_settings(cls, settings: "Settings", document: "Document | None" = None) -> "PdfOptions":
        """Build the options from the settings; empty metadata falls back to the document's."""
        pdf = settings.pdf
        return cls(
            title=pdf.title or (document.title if document and document.title else ""),
            author=pdf.author or (document.author if document and document.author else ""),
            language=settings.shaping.language or "te",
            show_frames=pdf.show_frames,
            show_baselines=pdf.show_baselines,
            show_aksharas=pdf.show_aksharas,
            crop_marks=pdf.crop_marks,
            bleed=settings.page.bleed,
        )


class FontBook:
    """The fonts of one PDF: one :class:`EmbeddedFont` per face, in order of first use."""

    def __init__(self) -> None:
        """Start with no fonts."""
        self._fonts: dict[int, EmbeddedFont] = {}

    def font_for(self, face: FontFace) -> EmbeddedFont:
        """Return the embedded font of ``face``, creating it on first use."""
        font = self._fonts.get(id(face))
        if font is None:
            font = self._fonts[id(face)] = EmbeddedFont(face, f"F{len(self._fonts) + 1}")
        return font

    def write(self, writer: PdfWriter) -> dict[str, PdfRef]:
        """Write all fonts and return the page resource dictionary entries."""
        resources: dict[str, PdfRef] = {}
        for font in self._fonts.values():
            ref = writer.reserve()
            font.write(writer, ref)
            resources[font.resource_name] = ref
        return resources


class ContentStream:
    """Builds the operator stream of one page.

    It remembers the text state it has set (font, colour, bold) and only
    writes an operator when a value changes, which keeps the stream small.
    """

    def __init__(self, page_height: float, fonts: FontBook) -> None:
        """``page_height`` is needed to flip the y axis."""
        self._height = page_height
        self._fonts = fonts
        self._parts: list[str] = []
        self._font: tuple[str, float] | None = None
        self._gray: float | None = None
        self._bold: float | None = None

    # -------------------------------------------------------------------- output

    def data(self) -> bytes:
        """Return the finished stream."""
        return "\n".join(self._parts).encode("ascii")

    def raw(self, operators: str) -> None:
        """Append operators verbatim."""
        self._parts.append(operators)

    def y(self, top_down: float) -> float:
        """Convert a layout y coordinate to a PDF y coordinate."""
        return self._height - top_down

    # ---------------------------------------------------------------------- text

    def line(self, placed: PlacedLine) -> None:
        """Draw one line of text."""
        visible = [atom for atom in placed.line.atoms if atom.atom.glyphs]
        if not visible:
            return
        self._parts.append("BT")
        for word in self._words(visible):
            is_space = word[0].atom.kind in _SPACE_KINDS
            if not is_space:
                self._parts.append(f"/Span <</ActualText {utf16_hex(self._actual_text(word)).decode('ascii')}>> BDC")
            for segment in self._segments(word):
                self._segment(segment, placed)
            if not is_space:
                self._parts.append("EMC")
        self._parts.append("ET")

    @staticmethod
    def _words(atoms: Sequence[PlacedAtom]) -> Iterable[list[PlacedAtom]]:
        """Group atoms into words; every space atom is a group of its own."""
        word: list[PlacedAtom] = []
        for placed in atoms:
            if placed.atom.kind in _SPACE_KINDS:
                if word:
                    yield word
                    word = []
                yield [placed]
            else:
                word.append(placed)
        if word:
            yield word

    @staticmethod
    def _actual_text(word: Sequence[PlacedAtom]) -> str:
        """The source text of a word (an engine-made hyphen reads as a soft hyphen)."""
        return "".join(SOFT_HYPHEN if placed.atom.synthetic and placed.atom.text == "-" else placed.atom.text for placed in word)

    @staticmethod
    def _segments(word: Sequence[PlacedAtom]) -> Iterable[list[PlacedAtom]]:
        """Split a word where the character format changes (a fallback font, bold)."""
        segment: list[PlacedAtom] = []
        for placed in word:
            if segment and placed.atom.fmt != segment[-1].atom.fmt:
                yield segment
                segment = []
            segment.append(placed)
        if segment:
            yield segment

    def _state(self, fmt: CharacterFormat) -> EmbeddedFont:
        """Set font, colour and bold for ``fmt``; return its embedded font."""
        font = self._fonts.font_for(fmt.face)
        if self._font != (font.resource_name, fmt.size):
            self._parts.append(f"/{font.resource_name} {format_number(fmt.size)} Tf")
            self._font = (font.resource_name, fmt.size)
        if self._gray != fmt.gray:
            gray = format_number(fmt.gray)
            self._parts.append(f"{gray} g {gray} G")
            self._gray = fmt.gray
        if self._bold != fmt.faux_bold:
            if fmt.faux_bold > 0:
                # Fill and stroke: the stroke thickens every stem.
                self._parts.append(f"2 Tr {format_number(fmt.faux_bold * fmt.size / 1000.0)} w")
            else:
                self._parts.append("0 Tr")
            self._bold = fmt.faux_bold
        return font

    def _segment(self, atoms: Sequence[PlacedAtom], placed: PlacedLine) -> None:
        """Draw atoms that share one format with a single text-showing operator.

        The text matrix is set to the first atom's origin; every glyph is
        then steered to its exact place with the numeric adjustments of the
        ``TJ`` operator, which are in 1/1000 of the type size.
        """
        fmt = atoms[0].atom.fmt
        font = self._state(fmt)
        origin = placed.x + atoms[0].x
        shear = format_number(tan(radians(fmt.skew))) if fmt.skew else "0"
        self._parts.append(
            f"1 0 {shear} 1 {format_number(origin)} {format_number(self.y(placed.baseline))} Tm"
        )
        to_text = 1000.0 / fmt.size  # points -> TJ units
        to_units = 1000.0 / fmt.face.units_per_em  # font units -> TJ units
        position = 0.0  # where the PDF's own pen is, in TJ units from the origin
        rise = 0.0
        pieces: list[str] = []

        def flush() -> None:
            """Write the glyphs gathered so far."""
            if pieces:
                self._parts.append("[" + "".join(pieces) + "] TJ")
                pieces.clear()

        for atom in atoms:
            pen = (placed.x + atom.x - origin) * to_text
            for glyph in atom.atom.glyphs:
                font.use(glyph.gid)
                glyph_rise = glyph.dy * fmt.size / fmt.face.units_per_em
                if glyph_rise != rise:
                    flush()
                    self._parts.append(f"{format_number(glyph_rise)} Ts")
                    rise = glyph_rise
                target = pen + glyph.dx * to_units
                adjustment = round(position - target, 2)
                if adjustment:
                    pieces.append(format_number(adjustment))
                    position -= adjustment
                pieces.append(f"<{glyph.gid:04X}>")
                position += font.width(glyph.gid)
                pen += glyph.advance * to_units
            if len(atom.atom.glyphs) == 1 and not atom.atom.synthetic:
                font.note_text(atom.atom.glyphs[0].gid, atom.atom.text)
        flush()
        if rise:
            self._parts.append("0 Ts")

    # ------------------------------------------------------------------ graphics

    def stroke_line(self, x1: float, y1: float, x2: float, y2: float, weight: float, colour: str) -> None:
        """Stroke a straight line; ``colour`` is a ready colour operator."""
        self._parts.append(
            f"q {colour} {format_number(weight)} w {format_number(x1)} {format_number(self.y(y1))} m "
            f"{format_number(x2)} {format_number(self.y(y2))} l S Q"
        )

    def stroke_rect(self, x: float, top: float, width: float, height: float, weight: float, colour: str) -> None:
        """Stroke a rectangle given by its top-left corner."""
        self._parts.append(
            f"q {colour} {format_number(weight)} w {format_number(x)} {format_number(self.y(top + height))} "
            f"{format_number(width)} {format_number(height)} re S Q"
        )


def _rgb(colour: tuple[float, float, float]) -> str:
    """Return the stroke-colour operator for an RGB triple."""
    return " ".join(format_number(value) for value in colour) + " RG"


class PdfRenderer:
    """Renders a layout to PDF."""

    def __init__(self, options: PdfOptions | None = None) -> None:
        """Create a renderer with the given options (defaults if omitted)."""
        self.options = options or PdfOptions()

    def render(self, layout: LayoutResult) -> bytes:
        """Return the PDF file for ``layout``."""
        options = self.options
        writer = PdfWriter(compress=options.compress)
        fonts = FontBook()
        margin = max(options.bleed, 0.0) + (CROP_MARK_MARGIN if options.crop_marks else 0.0)

        # Page content first: drawing tells the fonts which glyphs are used.
        contents = [self._page_content(page, fonts, margin) for page in layout.pages]
        font_resources = fonts.write(writer)
        resources = writer.add({"Font": font_resources} if font_resources else {})

        pages_ref = writer.reserve()
        kids: list[PdfRef] = []
        for page, content in zip(layout.pages, contents):
            width, height = page.width + 2 * margin, page.height + 2 * margin
            entry: dict = {
                "Type": PdfName("Page"),
                "Parent": pages_ref,
                "MediaBox": [0, 0, width, height],
                "Resources": resources,
                "Contents": writer.add_stream(content),
            }
            if margin:
                trim = [margin, margin, margin + page.width, margin + page.height]
                bleed = max(options.bleed, 0.0)
                entry["TrimBox"] = trim
                entry["BleedBox"] = [trim[0] - bleed, trim[1] - bleed, trim[2] + bleed, trim[3] + bleed]
            kids.append(writer.add(entry))
        writer.add({"Type": PdfName("Pages"), "Kids": kids, "Count": len(kids)}, pages_ref)

        catalog: dict = {"Type": PdfName("Catalog"), "Pages": pages_ref}
        if options.language:
            catalog["Lang"] = options.language
        labels = self._page_labels(layout.pages)
        if labels:
            catalog["PageLabels"] = {"Nums": labels}
        root = writer.add(catalog)
        info = writer.add(self._info())
        return writer.write(root, info)

    # ------------------------------------------------------------------ internal

    def _info(self) -> dict:
        """Return the document information dictionary (no dates: output is reproducible)."""
        producer = f"Akshara Mudra {__version__}"
        info: dict = {"Creator": producer, "Producer": producer}
        if self.options.title:
            info["Title"] = self.options.title
        if self.options.author:
            info["Author"] = self.options.author
        return info

    @staticmethod
    def _page_labels(pages: Sequence[PageLayout]) -> list:
        """Return the number tree that tells readers the printed page numbers."""
        labels = [page.label for page in pages]
        if not labels or not any(labels):
            return []
        if all(label.isascii() and label.isdigit() for label in labels):
            first = int(labels[0])
            if [int(label) for label in labels] == list(range(first, first + len(labels))):
                return [0, {"S": PdfName("D"), "St": first}]
        # Anything else (Telugu numerals, gaps): spell every label out.
        tree: list = []
        for index, label in enumerate(labels):
            tree.extend([index, {"P": label}])
        return tree

    def _page_content(self, page: PageLayout, fonts: FontBook, margin: float) -> bytes:
        """Return the content stream of one page."""
        options = self.options
        stream = ContentStream(page.height, fonts)
        if margin:
            stream.raw(f"1 0 0 1 {format_number(margin)} {format_number(margin)} cm")
        if options.show_frames:
            frame = page.frame
            stream.stroke_rect(frame.x, frame.y, frame.width, frame.height, 0.3, _rgb(_FRAME_COLOUR))
        if options.show_baselines:
            for placed in page.lines:
                stream.stroke_line(
                    page.frame.x, placed.baseline, page.frame.right, placed.baseline, 0.2, _rgb(_BASELINE_COLOUR)
                )
        if options.show_aksharas:
            self._akshara_boxes(page, stream)
        for rule in page.rules:
            gray = format_number(rule.gray)
            stream.stroke_line(rule.x1, rule.y1, rule.x2, rule.y2, rule.weight, f"{gray} G")
        for placed in (*page.lines, *page.furniture):
            stream.line(placed)
        if options.crop_marks:
            self._crop_marks(page, stream)
        return stream.data()

    @staticmethod
    def _akshara_boxes(page: PageLayout, stream: ContentStream) -> None:
        """Outline every atom: aksharas in one colour, other visible atoms in another."""
        for placed in page.lines:
            line = placed.line
            for atom in line.atoms:
                if not atom.atom.glyphs or atom.atom.kind in _SPACE_KINDS:
                    continue
                colour = _AKSHARA_COLOUR if atom.atom.kind is UnitKind.AKSHARA else _OTHER_ATOM_COLOUR
                stream.stroke_rect(
                    placed.x + atom.x,
                    placed.baseline - line.ascent,
                    atom.atom.advance,
                    line.ascent + line.descent,
                    0.2,
                    _rgb(colour),
                )

    def _crop_marks(self, page: PageLayout, stream: ContentStream) -> None:
        """Draw hairlines outside the four corners of the trimmed page."""
        gap = max(self.options.bleed, 0.0) + CROP_MARK_GAP
        reach = gap + CROP_MARK_LENGTH
        black = "0 G"
        for x, x_sign in ((0.0, -1.0), (page.width, 1.0)):
            for y, y_sign in ((0.0, -1.0), (page.height, 1.0)):
                stream.stroke_line(x + x_sign * gap, y, x + x_sign * reach, y, 0.25, black)
                stream.stroke_line(x, y + y_sign * gap, x, y + y_sign * reach, 0.25, black)
