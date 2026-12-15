"""Text units: the output type of the akshara tokenizer.

The tokenizer cuts a string into :class:`TextUnit` objects.  A unit is the
smallest piece of text the layout engine will ever move as a whole: letter
spacing is inserted *between* units and a line may only be broken *between*
units, never inside one.  For Telugu (and other Indic scripts) a unit is an
akshara, the orthographic syllable; for everything else it is a single
user-perceived character.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum


class UnitKind(str, Enum):
    """Coarse classification of a text unit, used for spacing and line breaking."""

    AKSHARA = "akshara"  #: an Indic orthographic syllable, e.g. స్త్రీ
    LETTER = "letter"  #: a letter of a non-Indic script (with its combining marks)
    DIGIT = "digit"  #: a decimal digit of any script
    PUNCT = "punct"  #: punctuation, including quotation marks and dandas
    SYMBOL = "symbol"  #: any other visible symbol, e.g. the ornament ✦
    SPACE = "space"  #: a breaking space: stretchable, and a line-break opportunity
    NBSP = "nbsp"  #: a non-breaking space: stretchable, never a break opportunity
    TAB = "tab"  #: a tab: moves the pen to the paragraph's next tab stop
    LINEBREAK = "linebreak"  #: a forced line break (U+2028 or a newline)
    OTHER = "other"  #: invisible or unclassified characters (ZWSP, stray joiners)

    @property
    def is_space(self) -> bool:
        """True for both kinds of inter-word space."""
        return self in (UnitKind.SPACE, UnitKind.NBSP)

    @property
    def is_wordlike(self) -> bool:
        """True for units that make up words (aksharas, letters and digits)."""
        return self in (UnitKind.AKSHARA, UnitKind.LETTER, UnitKind.DIGIT)


@dataclass(frozen=True)
class TextUnit:
    """One unbreakable unit of text.

    ``start`` and ``end`` are Python string indices into the tokenized
    string (``end`` exclusive), so ``source[unit.start:unit.end] == unit.text``.
    Consecutive units tile the string exactly: no gaps and no overlaps.
    """

    text: str
    start: int
    end: int
    kind: UnitKind
    #: ISO 15924 script code of the unit: ``"Telu"``, ``"Latn"`` ... or
    #: ``"Zyyy"`` (common) for spaces, punctuation and symbols.
    script: str = "Zyyy"

    def __len__(self) -> int:
        return self.end - self.start

    @property
    def latin_spaced(self) -> bool:
        """True if the unit takes the *Latin* letter spacing rather than the
        akshara spacing: letters and digits of non-Indic scripts."""
        from .scripts import INDIC_SCRIPT_CODES  # local import: scripts imports nothing from here

        return self.kind in (UnitKind.LETTER, UnitKind.DIGIT) and self.script not in INDIC_SCRIPT_CODES
