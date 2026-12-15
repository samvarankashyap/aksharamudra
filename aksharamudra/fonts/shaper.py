"""Text shaping with HarfBuzz.

*Shaping* turns a string of characters into positioned glyphs.  For Telugu
this is where the writing system actually happens: the font's OpenType rules
fuse consonants into conjuncts, move vowel signs to where they attach and
swap in pre-composed forms.  ``క + ్ + ష`` (three characters) becomes the one
glyph ``క్ష``; ``స + ్ + త + ్ + ర + ీ`` becomes a base glyph with two
subjoined pieces.  No amount of per-character arithmetic can reproduce this,
which is why the engine never measures text by adding character widths: it
always asks the shaper.

:class:`Shaper` is a thin, cached wrapper around ``uharfbuzz``.  It knows
nothing about lines, pages or styles.  Results are returned in *font design
units* (see :class:`~aksharamudra.fonts.shaped.ShapedGlyph`), so one shaping
result serves every type size; callers scale by ``size / units_per_em``.

Clusters
--------
Every glyph carries a ``cluster`` value: the index, in the shaped string, of
the first character of the group of characters the glyph belongs to.  For
Telugu a cluster is exactly one akshara.  The layout engine uses clusters to
cut a shaped run back into atoms; it never splits a cluster.

Limitations (deliberate): text is always shaped left to right, and one call
shapes with one script.  Callers split mixed text into runs of one script
and one font before calling :meth:`Shaper.shape`.
"""

from __future__ import annotations

import threading
from collections import OrderedDict
from typing import Iterable, Sequence

import uharfbuzz as hb

from .face import FontFace
from .shaped import ShapedGlyph

#: Glyph id that fonts use for "no glyph for this character" (``.notdef``).
NOTDEF_GID = 0

#: Scripts that are "no script in particular"; HarfBuzz is left to guess.
_NEUTRAL_SCRIPTS = frozenset({"", "Zyyy", "Zinh", "Zzzz"})


def contains_notdef(glyphs: Iterable[ShapedGlyph]) -> bool:
    """Return True if any glyph is the font's missing-glyph box."""
    return any(glyph.gid == NOTDEF_GID for glyph in glyphs)


def total_advance(glyphs: Iterable[ShapedGlyph]) -> int:
    """Return the summed pen advance of ``glyphs`` in font design units."""
    return sum(glyph.advance for glyph in glyphs)


class Shaper:
    """Shapes runs of text and remembers the results.

    A book repeats the same words constantly and the live preview re-typesets
    the same text after every settings change, so results are kept in a
    least-recently-used cache keyed by everything that influences shaping
    (the type size does not: results are in design units).

    The object is safe to share between threads.
    """

    def __init__(self, cache_size: int = 60_000) -> None:
        """Create a shaper keeping at most ``cache_size`` shaped runs."""
        self._cache_size = max(0, int(cache_size))
        self._cache: OrderedDict[tuple, tuple[ShapedGlyph, ...]] = OrderedDict()
        self._lock = threading.Lock()
        self._hits = 0
        self._misses = 0

    # -------------------------------------------------------------------- public

    def shape(
        self,
        text: str,
        face: FontFace,
        *,
        features: Sequence[tuple[str, bool]] = (),
        language: str = "te",
        script: str | None = None,
    ) -> tuple[ShapedGlyph, ...]:
        """Shape ``text`` with ``face`` and return its glyphs in visual order.

        ``features``
            OpenType feature switches, e.g. ``(("liga", False),)``.  The
            script's required features are always applied by HarfBuzz.
        ``language``
            BCP 47 language tag (``"te"`` for Telugu); selects
            language-specific forms if the font has any.
        ``script``
            ISO 15924 code of the run (``"Telu"``, ``"Latn"`` ...).  ``None``
            or a neutral code lets HarfBuzz guess from the text.

        ``cluster`` values of the returned glyphs are indices into ``text``
        as a Python string (code points, not bytes).  An empty string gives
        an empty tuple.  Characters the font lacks come back as glyph 0;
        test with :func:`contains_notdef` and re-shape with a fallback font.
        """
        if not text:
            return ()
        feature_key = tuple(sorted((str(tag), bool(on)) for tag, on in features))
        script_key = "" if script in _NEUTRAL_SCRIPTS or script is None else script
        key = (face, text, feature_key, language or "", script_key)

        with self._lock:
            cached = self._cache.get(key)
            if cached is not None:
                self._cache.move_to_end(key)
                self._hits += 1
                return cached
            self._misses += 1
            glyphs = self._shape_uncached(text, face, feature_key, language or "", script_key)
            if self._cache_size:
                self._cache[key] = glyphs
                while len(self._cache) > self._cache_size:
                    self._cache.popitem(last=False)
            return glyphs

    def clear_cache(self) -> None:
        """Forget every cached result (call after fonts were reloaded)."""
        with self._lock:
            self._cache.clear()
            self._hits = 0
            self._misses = 0

    def cache_info(self) -> dict:
        """Return cache statistics for diagnostics."""
        with self._lock:
            return {
                "entries": len(self._cache),
                "capacity": self._cache_size,
                "hits": self._hits,
                "misses": self._misses,
            }

    # ------------------------------------------------------------------ internal

    @staticmethod
    def _shape_uncached(
        text: str,
        face: FontFace,
        features: tuple[tuple[str, bool], ...],
        language: str,
        script: str,
    ) -> tuple[ShapedGlyph, ...]:
        """Run HarfBuzz once.  The caller holds the lock."""
        buffer = hb.Buffer()
        # add_str stores cluster values as indices into the Python string.
        buffer.add_str(text)
        # Let HarfBuzz fill in whatever we do not set explicitly ...
        buffer.guess_segment_properties()
        # ... then pin what we know.  Direction is always left to right: the
        # engine has no bidirectional layout.
        buffer.direction = "ltr"
        if script:
            buffer.script = script
        if language:
            buffer.language = language
        hb.shape(face.hb_font, buffer, dict(features) if features else None)
        return tuple(
            ShapedGlyph(
                gid=info.codepoint,
                cluster=info.cluster,
                advance=position.x_advance,
                dx=position.x_offset,
                dy=position.y_offset,
            )
            for info, position in zip(buffer.glyph_infos, buffer.glyph_positions)
        )
