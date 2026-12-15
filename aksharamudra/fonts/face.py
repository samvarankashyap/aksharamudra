"""A single font file, with the facts every other stage needs from it.

:class:`FontFace` wraps one font *face* (one style of one family, one file)
and exposes three views of it:

* **identity and metrics** read with fontTools (family and style names for
  the IDML export, ascender/descender and glyph widths for layout and for the
  PDF font dictionaries);
* **character coverage** (which characters the font can draw), used for
  font fallback;
* a **HarfBuzz font** for shaping, created lazily and scaled so that every
  number HarfBuzz returns is in the font's own design units.

All metric values are in font design units (``units_per_em`` units per em);
convert with :func:`aksharamudra.units.font_units_to_pt`.

Instances are immutable from the outside and compare by identity, so they can
be used as dictionary keys (the shaping cache and the PDF writer rely on it).
"""

from __future__ import annotations

import re
from functools import cached_property
from pathlib import Path

import uharfbuzz as hb
from fontTools.ttLib import TTFont

from ..errors import FontError

#: Characters that never need a glyph of their own: joiners, bidi and other
#: format controls, the forced line break and ordinary control characters.
#: A font "covers" a text even when it has no glyph for these.
_DEFAULT_IGNORABLE = frozenset(
    [0x00AD, 0x034F, 0x061C, 0x180E, 0xFEFF, 0x2028, 0x2029, 0x0009, 0x000A, 0x000D]
    + list(range(0x200B, 0x2010))  # ZWSP, ZWNJ, ZWJ, LRM, RLM
    + list(range(0x202A, 0x202F))  # bidi embedding controls
    + list(range(0x2060, 0x2070))  # word joiner and invisible operators
)

#: OS/2 fsType bit 1: "Restricted License embedding" (font may not be embedded).
_FSTYPE_RESTRICTED = 0x0002
#: OS/2 fsType bit 9: "Bitmap embedding only" (outlines may not be embedded).
_FSTYPE_BITMAP_ONLY = 0x0200
#: OS/2 fsSelection bit 7: USE_TYPO_METRICS.
_FSSELECTION_USE_TYPO_METRICS = 0x0080


def _slugify(text: str) -> str:
    """Reduce ``text`` to a compact identifier (letters, digits and hyphens)."""
    return re.sub(r"[^A-Za-z0-9]+", "-", text).strip("-") or "font"


class FontFace:
    """One font face loaded from a ``.ttf`` or ``.otf`` file."""

    def __init__(self, path: str | Path, index: int = 0) -> None:
        """Open the font at ``path`` (``index`` selects a face in a collection).

        Raises :class:`~aksharamudra.errors.FontError` if the file cannot be
        parsed as an OpenType/TrueType font.
        """
        self.path = Path(path)
        self.index = index
        try:
            # lazy=True parses each table only when it is first touched, which
            # keeps scanning a folder of fonts fast.
            self._tt = TTFont(str(self.path), lazy=True, fontNumber=index)
            self._read_identity()
            self._read_metrics()
        except FontError:
            raise
        except Exception as exc:  # fontTools raises many different types
            raise FontError(f"Cannot read font file {self.path}: {exc}") from exc

    # ------------------------------------------------------------------ identity

    def _read_identity(self) -> None:
        """Read the family, style, full and PostScript names from the name table."""
        names = self._tt["name"]
        #: Family name as applications list it, e.g. ``"Ramabhadra"``.
        self.family: str = (names.getBestFamilyName() or self.path.stem).strip()
        #: Style name within the family, e.g. ``"Regular"`` or ``"Bold"``.
        self.style: str = (names.getBestSubFamilyName() or "Regular").strip()
        #: Full human-readable name, e.g. ``"Ramabhadra Regular"``.
        self.full_name: str = (names.getBestFullName() or f"{self.family} {self.style}").strip()
        postscript = names.getDebugName(6)
        #: PostScript name, e.g. ``"Ramabhadra"``; used as the PDF BaseFont name.
        self.postscript_name: str = _slugify(postscript or f"{self.family}-{self.style}")
        #: Stable identifier used in settings files and the web API.
        self.id: str = self.postscript_name

    # ------------------------------------------------------------------- metrics

    def _read_metrics(self) -> None:
        """Read the global metrics (all in font design units)."""
        tt = self._tt
        head, hhea = tt["head"], tt["hhea"]
        os2 = tt["OS/2"] if "OS/2" in tt else None

        #: Design units per em (commonly 1000 or 2048).
        self.units_per_em: int = int(head.unitsPerEm)
        #: Number of glyphs in the font.
        self.glyph_count: int = int(tt["maxp"].numGlyphs)
        #: True when outlines are PostScript (CFF) rather than TrueType (glyf).
        self.is_cff: bool = "CFF " in tt or "CFF2" in tt
        #: True for variable fonts (not supported for embedding; use static instances).
        self.is_variable: bool = "fvar" in tt
        #: Font bounding box ``(x_min, y_min, x_max, y_max)``.
        self.bbox: tuple[int, int, int, int] = (head.xMin, head.yMin, head.xMax, head.yMax)
        #: Italic angle in degrees, counter-clockwise from vertical (0 for upright).
        self.italic_angle: float = float(tt["post"].italicAngle) if "post" in tt else 0.0

        # Vertical metrics.  Fonts carry three sets (hhea, OS/2 typo, OS/2 win).
        # We follow the OpenType recommendation: the typo values when the font
        # sets USE_TYPO_METRICS, otherwise hhea, which is what most renderers use.
        use_typo = bool(os2 is not None and os2.fsSelection & _FSSELECTION_USE_TYPO_METRICS)
        if use_typo:
            ascender, descender, line_gap = os2.sTypoAscender, os2.sTypoDescender, os2.sTypoLineGap
        else:
            ascender, descender, line_gap = hhea.ascent, hhea.descent, hhea.lineGap
        #: Height of the tallest ordinary glyphs above the baseline (positive).
        self.ascender: int = int(ascender)
        #: Depth of the deepest ordinary glyphs below the baseline (negative).
        self.descender: int = int(descender)
        #: Extra recommended space between lines.
        self.line_gap: int = int(line_gap)

        cap_height = getattr(os2, "sCapHeight", 0) if os2 is not None else 0
        x_height = getattr(os2, "sxHeight", 0) if os2 is not None else 0
        #: Height of Latin capitals; estimated when the font does not say.
        self.cap_height: int = int(cap_height or round(self.ascender * 0.7))
        #: Height of Latin lower-case x; estimated when the font does not say.
        self.x_height: int = int(x_height or round(self.ascender * 0.5))
        #: OS/2 weight class (400 regular, 700 bold).
        self.weight: int = int(getattr(os2, "usWeightClass", 400)) if os2 is not None else 400

        fs_type = int(getattr(os2, "fsType", 0)) if os2 is not None else 0
        #: False when the font's licence bits forbid embedding it in a PDF.
        self.embeddable: bool = not (fs_type & (_FSTYPE_RESTRICTED | _FSTYPE_BITMAP_ONLY))

    # ------------------------------------------------------------------ coverage

    @cached_property
    def _cmap(self) -> dict[int, int]:
        """Map of Unicode code point to glyph id, from the font's best cmap."""
        best = self._tt.getBestCmap() or {}
        glyph_id = self._tt.getGlyphID
        return {codepoint: glyph_id(name) for codepoint, name in best.items()}

    def glyph_id(self, char: str) -> int | None:
        """Return the glyph id the font maps ``char`` to, or ``None``."""
        return self._cmap.get(ord(char))

    def has_char(self, char: str) -> bool:
        """True if the font has a glyph for the single character ``char``."""
        return ord(char) in self._cmap

    def covers(self, text: str) -> bool:
        """True if the font can draw every visible character of ``text``.

        Invisible format characters (ZWJ, ZWNJ, the forced line break ...)
        do not need a glyph and are ignored.
        """
        cmap = self._cmap
        return all(ord(ch) in cmap or ord(ch) in _DEFAULT_IGNORABLE for ch in text)

    def missing_chars(self, text: str) -> list[str]:
        """Return the distinct visible characters of ``text`` the font cannot draw."""
        cmap = self._cmap
        missing = {ch for ch in text if ord(ch) not in cmap and ord(ch) not in _DEFAULT_IGNORABLE}
        return sorted(missing)

    @cached_property
    def codepoints(self) -> frozenset[int]:
        """All Unicode code points the font maps to a glyph."""
        return frozenset(self._cmap)

    # -------------------------------------------------------------------- glyphs

    @cached_property
    def _advances(self) -> list[int]:
        """Horizontal advance of every glyph, indexed by glyph id."""
        metrics = self._tt["hmtx"].metrics
        return [metrics[name][0] for name in self._tt.getGlyphOrder()]

    def advance(self, glyph_id: int) -> int:
        """Return the horizontal advance width of ``glyph_id`` in font units."""
        advances = self._advances
        return advances[glyph_id] if 0 <= glyph_id < len(advances) else 0

    def glyph_name(self, glyph_id: int) -> str:
        """Return the glyph's name (useful in tests and debug output)."""
        return self._tt.getGlyphName(glyph_id)

    @cached_property
    def space_advance(self) -> int:
        """Advance width of the space character (a quarter em if the font has none)."""
        glyph = self.glyph_id(" ")
        return self.advance(glyph) if glyph is not None else self.units_per_em // 4

    @cached_property
    def hyphen_advance(self) -> int:
        """Advance width of the hyphen-minus (a third of an em if the font has none)."""
        glyph = self.glyph_id("-")
        return self.advance(glyph) if glyph is not None else self.units_per_em // 3

    # ------------------------------------------------------------------- engines

    @property
    def tt(self) -> TTFont:
        """The underlying fontTools ``TTFont`` (for subsetting and inspection)."""
        return self._tt

    @cached_property
    def data(self) -> bytes:
        """The raw bytes of the font file."""
        return self.path.read_bytes()

    @cached_property
    def hb_font(self) -> "hb.Font":
        """A HarfBuzz font for shaping.

        Its scale is left at the default (``units_per_em``), so advances and
        offsets come back in font design units regardless of the type size.
        """
        face = hb.Face(hb.Blob(self.data), self.index)
        return hb.Font(face)

    # ------------------------------------------------------------- introspection

    @cached_property
    def layout_scripts(self) -> frozenset[str]:
        """OpenType script tags present in GSUB/GPOS, e.g. ``{"telu", "tel2"}``."""
        tags: set[str] = set()
        for table_tag in ("GSUB", "GPOS"):
            if table_tag not in self._tt:
                continue
            script_list = getattr(self._tt[table_tag].table, "ScriptList", None)
            if script_list is not None:
                tags.update(record.ScriptTag for record in script_list.ScriptRecord)
        return frozenset(tags)

    @property
    def supports_telugu(self) -> bool:
        """True if the font has Telugu letters *and* Telugu shaping rules."""
        return self.has_char("క") and bool({"telu", "tel2"} & self.layout_scripts)

    def describe(self) -> dict:
        """Return a JSON-friendly description, used by the web API's font list."""
        return {
            "id": self.id,
            "family": self.family,
            "style": self.style,
            "full_name": self.full_name,
            "postscript_name": self.postscript_name,
            "file": self.path.name,
            "telugu": self.supports_telugu,
            "embeddable": self.embeddable,
            "outlines": "cff" if self.is_cff else "truetype",
            "variable": self.is_variable,
            "glyphs": self.glyph_count,
        }

    def __repr__(self) -> str:
        return f"FontFace({self.family!r}, {self.style!r}, id={self.id!r})"
