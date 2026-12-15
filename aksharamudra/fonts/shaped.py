"""The glyph record produced by shaping.

Kept in its own small module so that both the shaper (which creates glyphs)
and the layout model (which stores them) can import it without depending on
each other.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class ShapedGlyph:
    """One glyph produced by the shaper, in font design units.

    A single akshara usually needs several glyphs (a base consonant, a
    subjoined consonant, a vowel sign ...).  ``dx``/``dy`` displace the
    glyph's drawing position without moving the pen; ``advance`` moves the
    pen afterwards.
    """

    #: Glyph id in the font.
    gid: int
    #: Index, in the shaped string, of the first character of the glyph's cluster.
    cluster: int
    #: Horizontal pen advance after the glyph.
    advance: int
    #: Horizontal offset of the glyph from the pen position.
    dx: int = 0
    #: Vertical offset of the glyph from the baseline (positive is up).
    dy: int = 0
