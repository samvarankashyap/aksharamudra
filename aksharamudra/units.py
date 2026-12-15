"""Length units used throughout the typesetter.

Every length inside the engine is a ``float`` measured in PostScript points
(1 pt = 1/72 inch).  Points are the native unit of both output formats: PDF
user space and InDesign's IDML coordinates.  Millimetres and inches only
appear at the edges (page-size presets, the user interface), and are
converted with the helpers below.

Letter spacing is the one exception: following InDesign's *Tracking* field it
is expressed in thousandths of an em, so that the same setting scales with
the font size.  :func:`em_thousandths_to_pt` converts it for a given size.
"""

from __future__ import annotations

#: Points per inch (the definition of the PostScript point).
PT_PER_INCH: float = 72.0

#: Millimetres per inch (exact, by international definition).
MM_PER_INCH: float = 25.4

#: Points per millimetre.
PT_PER_MM: float = PT_PER_INCH / MM_PER_INCH


def mm_to_pt(millimetres: float) -> float:
    """Convert millimetres to points."""
    return millimetres * PT_PER_MM


def inch_to_pt(inches: float) -> float:
    """Convert inches to points."""
    return inches * PT_PER_INCH


def pt_to_mm(points: float) -> float:
    """Convert points to millimetres."""
    return points / PT_PER_MM


def pt_to_inch(points: float) -> float:
    """Convert points to inches."""
    return points / PT_PER_INCH


def em_thousandths_to_pt(value: float, font_size: float) -> float:
    """Convert a tracking value in 1/1000 em to points at ``font_size``.

    ``value`` uses InDesign's Tracking unit, so 50 at 12 pt is 0.6 pt.
    """
    return value * font_size / 1000.0


def font_units_to_pt(value: float, font_size: float, units_per_em: int) -> float:
    """Convert a distance in font design units to points at ``font_size``."""
    return value * font_size / units_per_em
