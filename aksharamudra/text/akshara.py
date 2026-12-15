"""The akshara tokenizer.

Telugu is not written letter by letter but akshara by akshara.  An akshara
(అక్షరం) is an orthographic syllable: one or more consonants fused into a
conjunct, an optional vowel sign, and optional closing marks.  The word
``స్త్రీత్వం`` has eight code points but only two aksharas, ``స్త్రీ`` and
``త్వం``.  Inside an akshara the glyphs interlock: subjoined consonants hang
below the base and vowel signs attach above or beside it.  Putting extra
space *inside* an akshara pulls those pieces apart, which is what ordinary
per-character letter spacing does to Telugu.

:class:`AksharaTokenizer` cuts a string into :class:`TextUnit` objects so
that the layout engine can add space, and divide words, only between whole
aksharas.  It is a deterministic state machine driven by the character tables
in :mod:`aksharamudra.text.scripts`; it involves no dictionary, no font and
no statistics.

Grammar of an akshara (per script profile)::

    akshara   := conjunct signs*          a consonant cluster with its vowel sign
               | conjunct VIRAMA joiner?  a vowel-less ("dead") cluster, the pollu
               | VOWEL signs*             an independent vowel
               | OTHER_LETTER signs*      avagraha, om
               | DEAD_CONSONANT signs*    e.g. Telugu nakaara pollu
    conjunct  := CONSONANT NUKTA? ( VIRAMA ZWJ? CONSONANT NUKTA? )*
    signs     := SIGN | MODIFIER | NUKTA | VIRAMA | ZWJ | ZWNJ | any combining mark

Notes on the edge cases:

* ``VIRAMA ZWNJ`` asks the font for a visible virama instead of a conjunct,
  so it ends the akshara: ``క్\u200cష`` is two units, ``క్\u200c`` and ``ష``.
* ``VIRAMA ZWJ CONSONANT`` still joins: the akshara continues.
* A dependent sign with no base before it (malformed text) becomes a unit of
  its own together with the marks that follow it; nothing is ever dropped.
* Characters outside the profiled scripts are cut into single characters,
  each with its combining marks.

The tokenizer always returns units that tile the input exactly, so
``"".join(u.text for u in units) == text`` holds for any string.
"""

from __future__ import annotations

import unicodedata
from dataclasses import dataclass
from typing import Sequence

from .scripts import DEFAULT_PROFILES, ZWJ, ZWNJ, CharClass, ScriptProfile, block_script
from .units import TextUnit, UnitKind

#: ``final_virama`` value: a vowel-less consonant is an akshara of its own.
FINAL_VIRAMA_SEPARATE = "separate"
#: ``final_virama`` value: a vowel-less consonant joins the akshara before it.
FINAL_VIRAMA_ATTACH = "attach"

#: Spaces that never allow a line break.
_NON_BREAKING_SPACES = frozenset("\u00a0\u2007\u202f")
#: Characters that force a line break.
_LINE_BREAKS = frozenset("\n\r\u000b\u000c\u0085\u2028\u2029")
#: Danda and double danda live in the Devanagari block but are punctuation
#: shared by all Indic scripts.
_DANDAS = frozenset("।॥")
#: Classes that can only continue an akshara, never start a well-formed one.
_DEPENDENT_CLASSES = frozenset({CharClass.SIGN, CharClass.MODIFIER, CharClass.NUKTA, CharClass.VIRAMA})
#: General categories of combining marks.
_MARK_CATEGORIES = frozenset({"Mn", "Mc", "Me"})


@dataclass(frozen=True)
class TokenizerOptions:
    """Policy choices of the tokenizer."""

    #: What to do with a vowel-less consonant such as the final ``న్`` of
    #: ``రామన్``.  ``"separate"`` keeps it as its own akshara (it is a
    #: separate shape on the page); ``"attach"`` joins it to the akshara
    #: before it (it belongs to that syllable when spoken), so no space or
    #: line break can come between them.
    final_virama: str = FINAL_VIRAMA_SEPARATE


class AksharaTokenizer:
    """Cuts text into aksharas and other unbreakable units."""

    def __init__(
        self,
        options: TokenizerOptions | None = None,
        profiles: Sequence[ScriptProfile] = DEFAULT_PROFILES,
    ) -> None:
        """Create a tokenizer with the given policy and script tables."""
        self.options = options or TokenizerOptions()
        self.profiles = tuple(profiles)

    # -------------------------------------------------------------------- public

    def tokenize(self, text: str) -> list[TextUnit]:
        """Return the units of ``text`` in order.

        The units cover the string exactly, without gaps or overlaps.
        """
        units: list[TextUnit] = []
        dead_flags: list[bool] = []  # parallel to units: is the unit a vowel-less consonant?
        position, length = 0, len(text)
        while position < length:
            char = text[position]
            profile = self._profile_of(char)
            char_class = profile.classify(ord(char)) if profile is not None else None
            if profile is not None and char_class is not None and char_class is not CharClass.DIGIT:
                end, dead = self._scan_akshara(text, position, profile, char_class)
                kind, script = UnitKind.AKSHARA, profile.code
            else:
                end, kind, script = self._scan_other(text, position, profile)
                dead = False
            units.append(TextUnit(text[position:end], position, end, kind, script))
            dead_flags.append(dead)
            position = end

        if self.options.final_virama == FINAL_VIRAMA_ATTACH:
            units = self._attach_dead_consonants(units, dead_flags)
        return units

    def split(self, text: str) -> list[str]:
        """Return just the text of each unit (handy for tests and the inspector)."""
        return [unit.text for unit in self.tokenize(text)]

    def count_aksharas(self, text: str) -> int:
        """Return the number of aksharas in ``text``."""
        return sum(1 for unit in self.tokenize(text) if unit.kind is UnitKind.AKSHARA)

    # --------------------------------------------------------------- Indic units

    def _profile_of(self, char: str) -> ScriptProfile | None:
        """Return the script profile whose block contains ``char``, if any."""
        if char in _DANDAS:
            return None
        codepoint = ord(char)
        for profile in self.profiles:
            if profile.contains(codepoint):
                return profile
        return None

    def _scan_akshara(
        self, text: str, start: int, profile: ScriptProfile, first: CharClass
    ) -> tuple[int, bool]:
        """Scan one akshara beginning at ``start``.

        Returns the index just past it and whether it is vowel-less (it ends
        in a virama that joins nothing, or is a dead-consonant letter).
        """
        length = len(text)
        position = start + 1
        dead = first is CharClass.DEAD_CONSONANT

        if first is CharClass.CONSONANT:
            position = self._skip_nukta(text, position, profile)
            # Follow the conjunct: consonant, virama, consonant, virama ...
            while position < length and profile.classify(ord(text[position])) is CharClass.VIRAMA:
                after_virama = position + 1
                joiner = text[after_virama] if after_virama < length and text[after_virama] in (ZWJ, ZWNJ) else ""
                next_index = after_virama + len(joiner)
                joins_consonant = (
                    joiner != ZWNJ
                    and next_index < length
                    and profile.classify(ord(text[next_index])) is CharClass.CONSONANT
                )
                if joins_consonant:
                    position = self._skip_nukta(text, next_index + 1, profile)
                    continue
                # The virama has nothing to join: the cluster ends vowel-less.
                # A joiner typed after it stays with this akshara.
                position = next_index
                dead = True
                break

        # Whatever the akshara started with, dependent signs and marks that
        # follow belong to it (this also keeps malformed sequences together).
        return self._skip_dependents(text, position, profile), dead

    @staticmethod
    def _skip_nukta(text: str, position: int, profile: ScriptProfile) -> int:
        """Skip a nukta at ``position`` (it belongs to the consonant before it)."""
        while position < len(text) and profile.classify(ord(text[position])) is CharClass.NUKTA:
            position += 1
        return position

    @staticmethod
    def _skip_dependents(text: str, position: int, profile: ScriptProfile) -> int:
        """Skip vowel signs, modifiers, joiners and any other combining marks."""
        length = len(text)
        while position < length:
            char = text[position]
            if (
                profile.classify(ord(char)) in _DEPENDENT_CLASSES
                or char in (ZWJ, ZWNJ)
                or unicodedata.category(char) in _MARK_CATEGORIES
            ):
                position += 1
            else:
                break
        return position

    @staticmethod
    def _attach_dead_consonants(units: list[TextUnit], dead_flags: list[bool]) -> list[TextUnit]:
        """Join every vowel-less consonant unit to the akshara before it."""
        merged: list[TextUnit] = []
        for unit, dead in zip(units, dead_flags):
            previous = merged[-1] if merged else None
            if (
                dead
                and previous is not None
                and previous.kind is UnitKind.AKSHARA
                and previous.script == unit.script
            ):
                merged[-1] = TextUnit(
                    previous.text + unit.text, previous.start, unit.end, UnitKind.AKSHARA, previous.script
                )
            else:
                merged.append(unit)
        return merged

    # --------------------------------------------------------------- other units

    def _scan_other(self, text: str, start: int, profile: ScriptProfile | None) -> tuple[int, UnitKind, str]:
        """Scan one non-akshara unit: a space, a line break, or a single
        character with its combining marks."""
        char = text[start]
        if char == "\r" and text[start + 1 : start + 2] == "\n":
            return start + 2, UnitKind.LINEBREAK, "Zyyy"
        if char in _LINE_BREAKS:
            return start + 1, UnitKind.LINEBREAK, "Zyyy"
        if char == "\t":
            return start + 1, UnitKind.TAB, "Zyyy"

        category = unicodedata.category(char)
        if char in _NON_BREAKING_SPACES:
            kind = UnitKind.NBSP
        elif category == "Zs":
            kind = UnitKind.SPACE
        elif category[0] == "L":
            kind = UnitKind.LETTER
        elif category[0] == "N":
            kind = UnitKind.DIGIT
        elif category[0] == "P":
            kind = UnitKind.PUNCT
        elif category[0] == "S":
            kind = UnitKind.SYMBOL
        else:
            kind = UnitKind.OTHER  # controls, format characters, stray marks

        end = start + 1
        if kind in (UnitKind.LETTER, UnitKind.DIGIT, UnitKind.PUNCT, UnitKind.SYMBOL):
            end = self._skip_marks(text, end)
        return end, kind, self._script_of(char, kind, profile)

    @staticmethod
    def _skip_marks(text: str, position: int) -> int:
        """Skip combining marks, variation selectors and joined sequences
        (a ZWJ glues the next character on, as in emoji sequences)."""
        length = len(text)
        while position < length:
            char = text[position]
            if unicodedata.category(char) in _MARK_CATEGORIES or char == ZWNJ:
                position += 1
            elif char == ZWJ and position + 1 < length:
                position += 2
            else:
                break
        return position

    @staticmethod
    def _script_of(char: str, kind: UnitKind, profile: ScriptProfile | None) -> str:
        """Return the ISO 15924 script code for a non-akshara unit."""
        if profile is not None:
            return profile.code
        unprofiled = block_script(ord(char))
        if unprofiled is not None:
            return unprofiled
        if kind is UnitKind.LETTER:
            return "Latn" if "LATIN" in unicodedata.name(char, "") else "Zzzz"
        return "Zyyy"
