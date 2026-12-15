"""Script profiles: the character tables the akshara tokenizer works from.

An akshara is built from a handful of character *classes* (consonant,
vowel, dependent vowel sign, virama ...).  The classes are the same for
every Brahmi-derived script; only the code points differ.  A
:class:`ScriptProfile` lists the code points of one script, so the
tokenizer's state machine can stay script-independent and a new script is
added by writing a table, not code.

Telugu is the primary script and its table is complete for Unicode 16.
Kannada and Devanagari are provided on the same model.  Text in a script
without a profile is still handled safely: the tokenizer falls back to one
unit per character with its combining marks, and the layout engine never
splits a glyph cluster the font shaped as one.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Iterable

#: ZERO WIDTH NON-JOINER: after a virama it asks for the visible virama form
#: and so ends the akshara.
ZWNJ = "\u200c"
#: ZERO WIDTH JOINER: after a virama it asks for a joined (half or subjoined)
#: form; the akshara continues.
ZWJ = "\u200d"


class CharClass(Enum):
    """The role a character plays inside an akshara."""

    CONSONANT = "consonant"
    #: A consonant letter that is inherently vowel-less, such as the Telugu
    #: nakaara pollu (U+0C5D).
    DEAD_CONSONANT = "dead_consonant"
    #: An independent vowel.
    VOWEL = "vowel"
    #: A dependent vowel sign or length mark.
    SIGN = "sign"
    VIRAMA = "virama"
    NUKTA = "nukta"
    #: Anusvara, visarga, candrabindu and similar marks that close an akshara.
    MODIFIER = "modifier"
    #: A letter that stands alone as an akshara (avagraha, om).
    OTHER_LETTER = "other_letter"
    DIGIT = "digit"


def _codepoints(*ranges: int | tuple[int, int]) -> frozenset[int]:
    """Expand single code points and inclusive ``(first, last)`` ranges into a set."""
    points: set[int] = set()
    for item in ranges:
        if isinstance(item, tuple):
            points.update(range(item[0], item[1] + 1))
        else:
            points.add(item)
    return frozenset(points)


@dataclass(frozen=True)
class ScriptProfile:
    """The character classes of one Indic script."""

    #: ISO 15924 script code, e.g. ``"Telu"``.
    code: str
    #: Human-readable name.
    name: str
    #: First and last code point of the script's Unicode block.
    block: tuple[int, int]
    consonants: frozenset[int]
    vowels: frozenset[int]
    signs: frozenset[int]
    virama: int
    modifiers: frozenset[int]
    nukta: frozenset[int] = frozenset()
    dead_consonants: frozenset[int] = frozenset()
    other_letters: frozenset[int] = frozenset()
    digits: frozenset[int] = frozenset()
    #: Lookup table built from the sets above.
    _classes: dict[int, CharClass] = field(default_factory=dict, repr=False, compare=False)

    def __post_init__(self) -> None:
        table: dict[int, CharClass] = {}
        groups: Iterable[tuple[frozenset[int], CharClass]] = (
            (self.consonants, CharClass.CONSONANT),
            (self.dead_consonants, CharClass.DEAD_CONSONANT),
            (self.vowels, CharClass.VOWEL),
            (self.signs, CharClass.SIGN),
            (frozenset([self.virama]), CharClass.VIRAMA),
            (self.nukta, CharClass.NUKTA),
            (self.modifiers, CharClass.MODIFIER),
            (self.other_letters, CharClass.OTHER_LETTER),
            (self.digits, CharClass.DIGIT),
        )
        for points, char_class in groups:
            for point in points:
                table[point] = char_class
        # The dataclass is frozen; fill the prepared dict in place.
        self._classes.update(table)

    def contains(self, codepoint: int) -> bool:
        """True if ``codepoint`` lies in this script's Unicode block."""
        return self.block[0] <= codepoint <= self.block[1]

    def classify(self, codepoint: int) -> CharClass | None:
        """Return the class of ``codepoint``, or ``None`` if it has none
        (punctuation, symbols and unassigned code points of the block)."""
        return self._classes.get(codepoint)


#: Telugu (U+0C00..U+0C7F), complete for Unicode 16.
TELUGU = ScriptProfile(
    code="Telu",
    name="Telugu",
    block=(0x0C00, 0x0C7F),
    # క..న, ప..హ (including ఴ U+0C34), and the rare ౘ ౙ ౚ.
    consonants=_codepoints((0x0C15, 0x0C28), (0x0C2A, 0x0C39), (0x0C58, 0x0C5A)),
    # ౝ NAKAARA POLLU: a vowel-less final n written as one letter.
    dead_consonants=_codepoints(0x0C5D),
    # అ..ఌ, ఎ ఏ ఐ, ఒ ఓ ఔ, ౠ ౡ.
    vowels=_codepoints((0x0C05, 0x0C0C), (0x0C0E, 0x0C10), (0x0C12, 0x0C14), 0x0C60, 0x0C61),
    # ా..ౄ, ె ే ై, ొ ో ౌ, the length marks ౕ ౖ, and ౢ ౣ.
    signs=_codepoints((0x0C3E, 0x0C44), (0x0C46, 0x0C48), (0x0C4A, 0x0C4C), 0x0C55, 0x0C56, 0x0C62, 0x0C63),
    virama=0x0C4D,
    # Candrabindu forms, anusvara (సున్న), visarga, combining anusvara above.
    modifiers=_codepoints((0x0C00, 0x0C04)),
    nukta=_codepoints(0x0C3C),
    # ఽ AVAGRAHA.
    other_letters=_codepoints(0x0C3D),
    # ౦..౯ and the fraction digits ౸..౾.
    digits=_codepoints((0x0C66, 0x0C6F), (0x0C78, 0x0C7E)),
)

#: Kannada (U+0C80..U+0CFF).
KANNADA = ScriptProfile(
    code="Knda",
    name="Kannada",
    block=(0x0C80, 0x0CFF),
    consonants=_codepoints((0x0C95, 0x0CA8), (0x0CAA, 0x0CB3), (0x0CB5, 0x0CB9), 0x0CDE),
    dead_consonants=_codepoints(0x0CDD),
    vowels=_codepoints((0x0C85, 0x0C8C), (0x0C8E, 0x0C90), (0x0C92, 0x0C94), 0x0CE0, 0x0CE1),
    signs=_codepoints((0x0CBE, 0x0CC4), (0x0CC6, 0x0CC8), (0x0CCA, 0x0CCC), 0x0CD5, 0x0CD6, 0x0CE2, 0x0CE3),
    virama=0x0CCD,
    modifiers=_codepoints((0x0C81, 0x0C83), 0x0CF3),
    nukta=_codepoints(0x0CBC),
    # Spacing candrabindu, avagraha, jihvamuliya and upadhmaniya.
    other_letters=_codepoints(0x0C80, 0x0CBD, 0x0CF1, 0x0CF2),
    digits=_codepoints((0x0CE6, 0x0CEF)),
)

#: Devanagari (U+0900..U+097F).
DEVANAGARI = ScriptProfile(
    code="Deva",
    name="Devanagari",
    block=(0x0900, 0x097F),
    consonants=_codepoints((0x0915, 0x0939), (0x0958, 0x095F), (0x0978, 0x097F)),
    vowels=_codepoints((0x0904, 0x0914), 0x0960, 0x0961, (0x0972, 0x0977)),
    signs=_codepoints(0x093A, 0x093B, (0x093E, 0x094C), 0x094E, 0x094F, (0x0955, 0x0957), 0x0962, 0x0963),
    virama=0x094D,
    modifiers=_codepoints((0x0900, 0x0903)),
    nukta=_codepoints(0x093C),
    # Avagraha and om.
    other_letters=_codepoints(0x093D, 0x0950),
    digits=_codepoints((0x0966, 0x096F)),
)

#: The profiles the tokenizer uses unless told otherwise.
DEFAULT_PROFILES: tuple[ScriptProfile, ...] = (TELUGU, KANNADA, DEVANAGARI)

#: Script codes that count as Indic for spacing purposes: units in these
#: scripts take the akshara spacing, everything else the Latin letter spacing.
INDIC_SCRIPT_CODES: frozenset[str] = frozenset(
    {"Telu", "Knda", "Deva", "Beng", "Guru", "Gujr", "Orya", "Taml", "Mlym", "Sinh"}
)

#: Unicode blocks of Indic scripts without a profile, so their letters are
#: still labelled with the right script code.
_UNPROFILED_BLOCKS: tuple[tuple[int, int, str], ...] = (
    (0x0980, 0x09FF, "Beng"),
    (0x0A00, 0x0A7F, "Guru"),
    (0x0A80, 0x0AFF, "Gujr"),
    (0x0B00, 0x0B7F, "Orya"),
    (0x0B80, 0x0BFF, "Taml"),
    (0x0D00, 0x0D7F, "Mlym"),
    (0x0D80, 0x0DFF, "Sinh"),
)


def block_script(codepoint: int) -> str | None:
    """Return the script code of an Indic block without a profile, else ``None``."""
    for first, last, code in _UNPROFILED_BLOCKS:
        if first <= codepoint <= last:
            return code
    return None
