"""Font embedding for the PDF renderer.

The layout holds glyph ids chosen by HarfBuzz, so the PDF must draw *those
glyphs*, not characters.  PDF offers exactly that with a "Type 0" composite
font using the ``Identity-H`` encoding: every two bytes of a text string are
a glyph number.  This is also what makes Telugu conjuncts come out right,
because nothing between the shaper and the page reinterprets the text.

For every font face used, :class:`EmbeddedFont`

* records which glyphs the document actually draws;
* embeds a *subset* of the font file containing only those glyphs (glyph
  ids are kept, so the numbers in the page content stay valid);
* writes the glyph widths, a font descriptor, and
* a ``ToUnicode`` table that tells PDF readers which characters a glyph
  stands for, for copy-and-paste and search.

Only fonts with TrueType outlines are supported (all bundled fonts are of
that kind, including ``.otf`` files that contain TrueType outlines).
"""

from __future__ import annotations

import hashlib
from io import BytesIO

from fontTools import subset
from fontTools.ttLib import TTFont

from ...errors import FontError
from ...fonts.face import FontFace
from .writer import PdfName, PdfRef, PdfWriter

#: Tables that are useless once the text has been shaped.
_DROPPED_TABLES = ("FFTM", "GSUB", "GPOS", "GDEF", "BASE", "JSTF", "DSIG", "kern", "morx", "feat", "meta", "MATH", "SVG ")
#: How many glyph mappings one block of a ToUnicode CMap may hold.
_CMAP_BLOCK = 100


class EmbeddedFont:
    """One font face as embedded in a PDF."""

    def __init__(self, face: FontFace, resource_name: str) -> None:
        """``resource_name`` is the name pages use for the font (``F1`` ...)."""
        if face.is_cff:
            raise FontError(
                f"{face.full_name} has PostScript (CFF) outlines, which the PDF writer cannot embed yet. "
                "Use a font with TrueType outlines."
            )
        self.face = face
        self.resource_name = resource_name
        self._used: set[int] = {0}  # the missing-glyph box is always kept
        self._texts: dict[int, str] = {}
        self._reverse_cmap: dict[int, str] | None = None

    # ------------------------------------------------------------------ recording

    def use(self, glyph_id: int) -> None:
        """Record that the document draws ``glyph_id``."""
        self._used.add(glyph_id)

    def note_text(self, glyph_id: int, text: str) -> None:
        """Record that ``glyph_id`` alone draws ``text`` (a whole akshara)."""
        self._texts.setdefault(glyph_id, text)

    def width(self, glyph_id: int) -> float:
        """Width of a glyph as declared in the PDF, in 1/1000 of the type size."""
        return round(self.face.advance(glyph_id) * 1000.0 / self.face.units_per_em, 3)

    # -------------------------------------------------------------------- writing

    def write(self, writer: PdfWriter, ref: PdfRef) -> None:
        """Write the font's objects; ``ref`` becomes the Type 0 font dictionary."""
        glyphs = sorted(self._used)
        name = PdfName(f"{self._subset_tag(glyphs)}+{self.face.postscript_name}")
        scale = 1000.0 / self.face.units_per_em
        program = self._subset_program(glyphs)
        font_file = writer.add_stream(program, {"Length1": len(program)})
        x_min, y_min, x_max, y_max = self.face.bbox
        descriptor = writer.add(
            {
                "Type": PdfName("FontDescriptor"),
                "FontName": name,
                "Flags": 4,  # "symbolic": the font uses its own encoding
                "FontBBox": [round(x_min * scale), round(y_min * scale), round(x_max * scale), round(y_max * scale)],
                "ItalicAngle": self.face.italic_angle,
                "Ascent": round(self.face.ascender * scale),
                "Descent": round(self.face.descender * scale),
                "CapHeight": round((self.face.cap_height or self.face.ascender) * scale),
                "StemV": 80,
                "FontFile2": font_file,
            }
        )
        descendant = writer.add(
            {
                "Type": PdfName("Font"),
                "Subtype": PdfName("CIDFontType2"),
                "BaseFont": name,
                "CIDSystemInfo": {"Registry": "Adobe", "Ordering": "Identity", "Supplement": 0},
                "FontDescriptor": descriptor,
                "DW": 1000,
                "W": self._widths(glyphs),
                "CIDToGIDMap": PdfName("Identity"),
            }
        )
        to_unicode = writer.add_stream(self._to_unicode(glyphs))
        writer.add(
            {
                "Type": PdfName("Font"),
                "Subtype": PdfName("Type0"),
                "BaseFont": name,
                "Encoding": PdfName("Identity-H"),
                "DescendantFonts": [descendant],
                "ToUnicode": to_unicode,
            },
            ref,
        )

    # ------------------------------------------------------------------ internal

    def _subset_tag(self, glyphs: list[int]) -> str:
        """Six capital letters identifying this subset, derived from its content."""
        digest = hashlib.sha256((self.face.postscript_name + ":" + ",".join(map(str, glyphs))).encode("utf-8")).digest()
        return "".join(chr(ord("A") + byte % 26) for byte in digest[:6])

    def _subset_program(self, glyphs: list[int]) -> bytes:
        """Return a font file holding only ``glyphs`` (ids unchanged)."""
        options = subset.Options()
        options.retain_gids = True  # glyph ids in the page content stay valid
        options.notdef_outline = True
        options.hinting = False
        options.glyph_names = False
        options.layout_features = []
        options.name_IDs = [1, 2, 4, 6]
        options.drop_tables = list(options.drop_tables) + list(_DROPPED_TABLES)
        # recalcTimestamp=False keeps the output identical from run to run.
        font = TTFont(BytesIO(self.face.data), fontNumber=self.face.index, recalcTimestamp=False)
        subsetter = subset.Subsetter(options)
        subsetter.populate(gids=glyphs)
        subsetter.subset(font)
        buffer = BytesIO()
        font.save(buffer)
        return buffer.getvalue()

    def _widths(self, glyphs: list[int]) -> list:
        """Return the ``/W`` array: runs of consecutive glyph ids with their widths."""
        array: list = []
        run: list[float] = []
        previous = None
        for glyph in glyphs:
            if previous is None or glyph != previous + 1:
                run = []
                array.extend([glyph, run])
            run.append(self.width(glyph))
            previous = glyph
        return array

    def _unicode_of(self, glyph_id: int) -> str | None:
        """Return the text a glyph stands for, if it can be known.

        Glyphs the font maps directly to a character get that character;
        ligature glyphs get the akshara they were seen drawing on their own.
        """
        if self._reverse_cmap is None:
            reverse: dict[int, str] = {}
            for codepoint in sorted(self.face.codepoints, reverse=True):
                glyph = self.face.glyph_id(chr(codepoint))
                if glyph is not None:
                    reverse[glyph] = chr(codepoint)  # the lowest code point wins
            self._reverse_cmap = reverse
        return self._reverse_cmap.get(glyph_id) or self._texts.get(glyph_id)

    def _to_unicode(self, glyphs: list[int]) -> bytes:
        """Return the ToUnicode CMap for the used glyphs."""
        mappings = [(glyph, text) for glyph in glyphs if glyph and (text := self._unicode_of(glyph))]
        lines = [
            "/CIDInit /ProcSet findresource begin",
            "12 dict begin",
            "begincmap",
            "/CIDSystemInfo << /Registry (Adobe) /Ordering (UCS) /Supplement 0 >> def",
            "/CMapName /Adobe-Identity-UCS def",
            "/CMapType 2 def",
            "1 begincodespacerange",
            "<0000> <FFFF>",
            "endcodespacerange",
        ]
        for start in range(0, len(mappings), _CMAP_BLOCK):
            block = mappings[start : start + _CMAP_BLOCK]
            lines.append(f"{len(block)} beginbfchar")
            for glyph, text in block:
                lines.append(f"<{glyph:04X}> <{text.encode('utf-16-be').hex().upper()}>")
            lines.append("endbfchar")
        lines += ["endcmap", "CMapName currentdict /CMap defineresource pop", "end", "end"]
        return "\n".join(lines).encode("ascii")
