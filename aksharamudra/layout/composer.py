"""The paragraph composer: one paragraph in, positioned lines out.

This is where the typography of running text is decided.  For one block of
the document, its style and the width of the text frame (the *measure*), the
composer

1. asks the :class:`~aksharamudra.layout.itemizer.Itemizer` for the
   paragraph's atoms (aksharas with their glyphs);
2. describes the paragraph to the line breaker as boxes, glue and penalties
   (:class:`ItemBuilder`);
3. lets the line breaker choose the line ends;
4. positions every atom on its line (:class:`LineSetter`).

Akshara spacing
---------------
Letter spacing ("tracking", in 1/1000 em) is added *between atoms*, never
inside one, so a conjunct such as ``స్త్రీ`` is never pulled apart.  The model
is InDesign's, so that the exported IDML file sets the same way: tracking
follows every atom, spaces included, except the last atom on a line.

Word division
-------------
A Telugu word may only be divided between two aksharas.  When the style
allows it, such places become penalties for the line breaker, subject to a
minimum number of aksharas before and after the division.  A line never
starts with a *pollu* (a vowel-less consonant such as ``న్``): it belongs to
the syllable before it.

Justification
-------------
In justified paragraphs the spaces between words may stretch and shrink
within the limits of the style (and, if the user allows it, the gaps between
aksharas too).  The last line of a paragraph and lines ending in a forced
break are set at their natural spacing.
"""

from __future__ import annotations

from collections import OrderedDict
from dataclasses import dataclass, field
from math import isinf
from typing import Sequence

from ..document.model import Block, BlockRole, InlineRun
from ..fonts.face import FontFace
from ..fonts.shaper import Shaper
from ..styles import Alignment, BreakMode, CharacterFormat, ParagraphStyle
from ..text.akshara import AksharaTokenizer
from ..text.scripts import DEFAULT_PROFILES, ZWJ, ZWNJ, CharClass
from ..text.sentences import SentenceOpener, SentenceScanner
from ..text.units import UnitKind
from .itemizer import Itemizer
from .linebreak import FORCED, Box, BrokenLine, Glue, Item, Penalty, is_forced, make_line_breaker
from .model import Atom, Line, PlacedAtom

#: Characters after which a line may break even without a space.
BREAK_AFTER = frozenset("-/\N{EN DASH}\N{EM DASH}")
#: Cost of breaking after one of :data:`BREAK_AFTER` (0 = free, 10000 = never).
BREAK_AFTER_COST = 30.0
#: Atom kinds that are inter-word space.
_SPACE_KINDS = frozenset({UnitKind.SPACE, UnitKind.NBSP})


def is_pollu(text: str) -> bool:
    """True if ``text`` is a vowel-less consonant: it ends in a virama
    (ignoring a trailing joiner) or is a dead-consonant letter."""
    stripped = text.rstrip(ZWJ + ZWNJ)
    if not stripped:
        return False
    codepoint = ord(stripped[-1])
    for profile in DEFAULT_PROFILES:
        if profile.contains(codepoint):
            return profile.classify(codepoint) in (CharClass.VIRAMA, CharClass.DEAD_CONSONANT)
    return False


@dataclass
class ParagraphItems:
    """A paragraph described for the line breaker, with the notes needed to
    turn the breaker's answer back into positioned atoms."""

    atoms: list[Atom]
    items: list[Item] = field(default_factory=list)
    #: For a word-space glue (by item index): the space atoms it stands for.
    spaces: dict[int, list[int]] = field(default_factory=dict)
    #: For a word-space glue: the tracking after the atom before the spaces.
    lead: dict[int, float] = field(default_factory=dict)
    #: For a forced-break penalty (by item index): its line-break atom.
    breaks: dict[int, int] = field(default_factory=dict)
    #: For a hyphenating penalty (by item index): the hyphen atom to append.
    hyphens: dict[int, Atom] = field(default_factory=dict)


class ItemBuilder:
    """Translates atoms into boxes, glue and penalties."""

    def __init__(self, style: ParagraphStyle, itemizer: Itemizer, first_line_start: float) -> None:
        """``first_line_start`` is the x position where the first line begins
        (needed to resolve tab stops)."""
        self.style = style
        self.itemizer = itemizer
        self.justified = style.alignment is Alignment.JUSTIFY
        self._first_line_start = first_line_start
        self._hyphens: dict[CharacterFormat, Atom] = {}
        #: Sentence-opening words of the paragraph being built, and the
        #: positions of the spaces after them (see text/sentences.py).
        self._openers: list[SentenceOpener] = []
        self._kept_spaces: frozenset[int] = frozenset()

    def build(self, atoms: list[Atom], text: str = "") -> ParagraphItems:
        """Return the item list for ``atoms``.

        ``text`` is the paragraph's text (the atoms' ``start`` and ``end``
        index into it).  It is needed for the rule that keeps the first word
        of a sentence off the end of a line; without it the rule is skipped.
        """
        result = ParagraphItems(atoms=atoms)
        self._openers = SentenceScanner().openers(text) if text and self.style.keep_sentence_start else []
        self._kept_spaces = frozenset(opener.end for opener in self._openers)
        items = result.items
        word_positions = self._word_positions(atoms)
        pending_spaces: list[int] = []  # space atoms seen since the last content atom
        last: int | None = None  # index of the previous content atom on this stretch
        run_length = 0  # content atoms since the last space
        pen = self._first_line_start  # natural x position, valid until the first breakable glue
        tabs_active = True

        for index, atom in enumerate(atoms):
            if atom.kind is UnitKind.LINEBREAK:
                # Spaces before a forced break are swallowed by the line end.
                result.breaks[len(items)] = index
                items.append(Penalty(FORCED))
                pending_spaces, last, run_length, tabs_active = [], None, 0, False
                continue
            leading_tab = atom.kind is UnitKind.TAB and tabs_active and not pending_spaces
            if atom.kind in _SPACE_KINDS or (atom.kind is UnitKind.TAB and not leading_tab):
                pending_spaces.append(index)
                continue

            # A content atom (or a tab that moves to a tab stop).
            if last is not None:
                if pending_spaces:
                    glue = self._space_glue(atoms, last, pending_spaces)
                    result.spaces[len(items)] = pending_spaces
                    result.lead[len(items)] = self._tracking(atoms[last])
                    items.append(glue)
                    pen += glue.width
                    tabs_active = False
                    run_length = 0
                else:
                    penalty = self._break_between(atoms, last, index, word_positions, run_length, result, len(items))
                    if penalty is not None:
                        items.append(penalty)
                    glue = self._letter_glue(atoms[last])
                    if glue is not None:
                        items.append(glue)
                        pen += glue.width
            pending_spaces = []

            width = self._tab_width(pen, atom) if leading_tab else atom.advance
            items.append(Box(width, atom=index))
            pen += width
            last = index
            run_length += 1

        items.append(Penalty(FORCED))
        return result

    # ------------------------------------------------------------------- pieces

    @staticmethod
    def _tracking(atom: Atom) -> float:
        """Spacing added after ``atom`` in points (none after a tab)."""
        if atom.kind is UnitKind.TAB:
            return 0.0
        return atom.fmt.tracking_after(atom.latin)

    def _space_width(self, atom: Atom) -> float:
        """Natural width of a space atom (a stray tab counts as a space)."""
        return atom.fmt.space_width if atom.kind is UnitKind.TAB else atom.advance

    def _space_glue(self, atoms: Sequence[Atom], last: int, spaces: Sequence[int]) -> Glue:
        """The glue for a sequence of spaces between two content atoms."""
        style = self.style
        natural = sum(self._space_width(atoms[i]) for i in spaces)
        tracking = self._tracking(atoms[last]) + sum(self._tracking(atoms[i]) for i in spaces)
        stretch = natural * (style.word_space_max - style.word_space_opt) if self.justified else 0.0
        shrink = natural * (style.word_space_opt - style.word_space_min) if self.justified else 0.0
        if self.justified:
            # The gaps counted in the tracking may flex like any akshara gap.
            gaps = 1 + len(spaces)
            size = atoms[last].fmt.size
            stretch += gaps * style.letter_stretch * size / 1000.0
            shrink += gaps * style.letter_shrink * size / 1000.0
        breakable = any(atoms[i].kind is not UnitKind.NBSP for i in spaces)
        if atoms[spaces[0]].start in self._kept_spaces and not atoms[spaces[0]].synthetic:
            # The space after the first word of a sentence: ending the line
            # here would strand that word, so the two words stay together.
            breakable = False
        return Glue(
            width=natural * style.word_space_opt + tracking,
            stretch=max(stretch, 0.0),
            shrink=max(shrink, 0.0),
            breakable=breakable,
            atom=spaces[0],
        )

    def _letter_glue(self, atom: Atom) -> Glue | None:
        """The unbreakable gap after ``atom`` inside a word, if it has any size."""
        width = self._tracking(atom)
        stretch = self.style.letter_stretch * atom.fmt.size / 1000.0 if self.justified else 0.0
        shrink = self.style.letter_shrink * atom.fmt.size / 1000.0 if self.justified else 0.0
        if atom.kind is UnitKind.TAB or (width == 0.0 and stretch == 0.0 and shrink == 0.0):
            return None
        return Glue(width=width, stretch=stretch, shrink=shrink, breakable=False)

    def _tab_width(self, pen: float, atom: Atom) -> float:
        """Width that takes the pen from ``pen`` to the next tab stop."""
        for stop in self.style.tab_stops:
            if stop > pen + 0.01:
                return stop - pen
        return atom.fmt.space_width

    @staticmethod
    def _word_positions(atoms: Sequence[Atom]) -> list[tuple[int, int]]:
        """For every atom: (its 1-based position in its akshara word, the
        word's length); (0, 0) for atoms that are not aksharas."""
        positions = [(0, 0)] * len(atoms)
        index = 0
        while index < len(atoms):
            if atoms[index].kind is not UnitKind.AKSHARA or atoms[index].synthetic:
                index += 1
                continue
            end = index
            while end < len(atoms) and atoms[end].kind is UnitKind.AKSHARA and not atoms[end].synthetic:
                end += 1
            for offset in range(index, end):
                positions[offset] = (offset - index + 1, end - index)
            index = end
        return positions

    def _break_between(
        self,
        atoms: Sequence[Atom],
        left: int,
        right: int,
        word_positions: Sequence[tuple[int, int]],
        run_length: int,
        result: ParagraphItems,
        item_index: int,
    ) -> Penalty | None:
        """Return the penalty for a possible line end between two adjacent
        content atoms, or ``None`` if the line may not break there."""
        style = self.style
        before, after = atoms[left], atoms[right]
        if before.synthetic or after.synthetic:
            return None
        if any(opener.start < after.start < opener.end for opener in self._openers):
            # Dividing the first word of a sentence would strand half of it.
            return None
        if before.text in BREAK_AFTER and run_length >= 2:
            return Penalty(BREAK_AFTER_COST)
        if style.break_mode is BreakMode.OFF:
            return None
        position, length = word_positions[left]
        if not position or word_positions[right][0] != position + 1:
            return None  # not two aksharas of the same word
        if position < style.break_min_before or length - position < style.break_min_after:
            return None
        if is_pollu(after.text):
            return None
        if style.break_mode is BreakMode.BARE:
            return Penalty(style.break_penalty, 0.0, flagged=True)
        hyphen = self._hyphens.get(before.fmt)
        if hyphen is None:
            hyphen = self._hyphens[before.fmt] = self.itemizer.hyphen_atom(before.fmt, 0)
        result.hyphens[item_index] = hyphen
        return Penalty(style.break_penalty, hyphen.advance, flagged=True)


class LineSetter:
    """Positions the atoms of the lines the breaker chose."""

    def __init__(self, style: ParagraphStyle, measure: float, text_length: int) -> None:
        """``measure`` is the frame width; ``text_length`` the length of the block's text."""
        self.style = style
        self.measure = measure
        self.text_length = text_length
        self.justified = style.alignment is Alignment.JUSTIFY

    def line_width(self, number: int) -> float:
        """Width available to line ``number`` (0-based)."""
        style = self.style
        width = self.measure - style.left_indent - style.right_indent
        return width - style.first_line_indent if number == 0 else width

    def line_start(self, number: int) -> float:
        """x position, from the frame's left edge, where line ``number`` begins."""
        return self.style.left_indent + (self.style.first_line_indent if number == 0 else 0.0)

    def set_lines(self, paragraph: ParagraphItems, broken: Sequence[BrokenLine]) -> list[Line]:
        """Return the positioned lines for the breaker's result."""
        lines: list[Line] = []
        for number, chosen in enumerate(broken):
            lines.append(self._set_line(paragraph, chosen, number, len(broken)))
        # Character ranges: each line runs up to where the next one starts.
        starts = [self._text_position(paragraph, chosen.start) for chosen in broken]
        for number, line in enumerate(lines):
            line.start = 0 if number == 0 else starts[number]
            line.end = starts[number + 1] if number + 1 < len(lines) else self.text_length
        return lines

    # ------------------------------------------------------------------ internal

    def _ratio(self, chosen: BrokenLine, forced: bool) -> float:
        """The adjustment ratio actually applied to a line."""
        if not self.justified:
            return 0.0
        ratio = chosen.ratio
        if isinf(ratio):
            return -1.0 if ratio < 0 else 0.0
        if forced and ratio > 0:
            return 0.0
        return max(ratio, -1.0)

    def _set_line(self, paragraph: ParagraphItems, chosen: BrokenLine, number: int, count: int) -> Line:
        """Position the atoms of one line."""
        items, atoms = paragraph.items, paragraph.atoms
        end_item = items[chosen.end]
        forced = is_forced(end_item)
        ratio = self._ratio(chosen, forced)
        origin = self.line_start(number)
        x = right = origin
        placed: list[PlacedAtom] = []

        for index in range(chosen.start, chosen.end):
            item = items[index]
            if isinstance(item, Box):
                placed.append(PlacedAtom(atoms[item.atom], x))
                x += item.width
                right = x
            elif isinstance(item, Glue):
                flex = item.stretch if ratio > 0 else item.shrink
                width = item.width + ratio * flex
                spaces = paragraph.spaces.get(index)
                if spaces:
                    # Put the space atoms inside the glue, after the tracking
                    # that belongs to the atom before them.
                    lead = paragraph.lead.get(index, 0.0)
                    share = (width - lead) / len(spaces)
                    for offset, atom_index in enumerate(spaces):
                        placed.append(PlacedAtom(atoms[atom_index], x + lead + offset * share))
                x += width

        hyphenated = False
        if isinstance(end_item, Penalty) and not forced and end_item.flagged:
            hyphenated = True
            hyphen = paragraph.hyphens.get(chosen.end)
            if hyphen is not None:
                last_text = next((p.atom for p in reversed(placed) if not p.atom.synthetic), None)
                position = last_text.end if last_text is not None else 0
                placed.append(PlacedAtom(_at_position(hyphen, position), x))
                x += hyphen.advance
                right = x

        available = self.line_width(number)
        shift = self._alignment_shift(available, right - origin)
        if shift:
            placed = [PlacedAtom(p.atom, p.x + shift) for p in placed]
        formats = [p.atom.fmt for p in placed] or [self.style.char]
        return Line(
            atoms=placed,
            start=0,
            end=0,
            leading=self.style.leading,
            measure=available,
            indent=origin,
            width=right - origin,
            ratio=ratio,
            ascent=max(fmt.ascent for fmt in formats),
            descent=max(fmt.descent for fmt in formats),
            hyphenated=hyphenated,
            forced=forced,
            is_first=number == 0,
            is_last=number == count - 1,
        )

    def _alignment_shift(self, available: float, content: float) -> float:
        """How far a ragged line moves right to be centred or flush right."""
        if self.style.alignment is Alignment.CENTER:
            return (available - content) / 2.0
        if self.style.alignment is Alignment.RIGHT:
            return available - content
        return 0.0

    def _text_position(self, paragraph: ParagraphItems, item_index: int) -> int:
        """Return the text index at which the line starting at ``item_index`` begins."""
        items, atoms = paragraph.items, paragraph.atoms
        for index in range(item_index, len(items)):
            item = items[index]
            if isinstance(item, Box) and not atoms[item.atom].synthetic:
                return atoms[item.atom].start
            if index in paragraph.breaks:
                return atoms[paragraph.breaks[index]].start
        return self.text_length


def _at_position(hyphen: Atom, position: int) -> Atom:
    """Return a copy of the synthetic ``hyphen`` anchored at a text position."""
    return Atom(
        text=hyphen.text,
        kind=hyphen.kind,
        start=position,
        end=position,
        glyphs=hyphen.glyphs,
        fmt=hyphen.fmt,
        advance=hyphen.advance,
        latin=hyphen.latin,
        synthetic=True,
    )


class ParagraphComposer:
    """Breaks paragraphs into positioned lines, with a cache."""

    def __init__(
        self,
        tokenizer: AksharaTokenizer,
        shaper: Shaper,
        fallbacks: Sequence[FontFace] = (),
        algorithm: str = "optimal",
        cache_size: int = 4096,
    ) -> None:
        """Create a composer.

        ``algorithm`` is ``"optimal"`` (whole-paragraph, Knuth-Plass) or
        ``"greedy"`` (line by line).  Up to ``cache_size`` composed
        paragraphs are remembered: the live preview composes the same
        paragraphs again after every settings change.
        """
        self.itemizer = Itemizer(tokenizer, shaper, fallbacks)
        self.algorithm = algorithm
        self._cache_size = max(0, cache_size)
        self._cache: OrderedDict[tuple, tuple[list[Line], tuple[str, ...]]] = OrderedDict()
        self._warnings: dict[str, None] = {}

    # -------------------------------------------------------------------- public

    def compose(self, block: Block, style: ParagraphStyle, measure: float) -> list[Line]:
        """Return the lines of ``block`` set in ``style`` for a frame ``measure`` wide.

        The returned ``Line`` objects are shared with the cache: treat them
        as read-only.
        """
        key = (tuple(block.runs), block.marker, style, round(measure, 4))
        cached = self._cache.get(key)
        if cached is None:
            self.itemizer.warnings.clear()
            lines = self._compose(block, style, measure)
            cached = (lines, tuple(self.itemizer.warnings))
            if self._cache_size:
                self._cache[key] = cached
                while len(self._cache) > self._cache_size:
                    self._cache.popitem(last=False)
        else:
            self._cache.move_to_end(key)
        for note in cached[1]:
            self._warnings.setdefault(note)
        return list(cached[0])

    def compose_text(self, text: str, style: ParagraphStyle, measure: float) -> list[Line]:
        """Compose a plain string (page numbers, running heads)."""
        return self.compose(Block(role=BlockRole.BODY, runs=[InlineRun(text)]), style, measure)

    def take_warnings(self) -> list[str]:
        """Return the notes gathered since the last call, and forget them."""
        notes = list(self._warnings)
        self._warnings.clear()
        return notes

    def clear_cache(self) -> None:
        """Forget every composed paragraph."""
        self._cache.clear()

    # ------------------------------------------------------------------ internal

    def _compose(self, block: Block, style: ParagraphStyle, measure: float) -> list[Line]:
        """Compose without looking at the cache."""
        if not block.has_text:
            return []
        atoms = self._marker_atoms(block, style) + self.itemizer.itemize(block, style)
        setter = LineSetter(style, measure, len(block.text))
        paragraph = ItemBuilder(style, self.itemizer, setter.line_start(0)).build(atoms, block.text)
        breaker = make_line_breaker(
            self.algorithm,
            ragged=style.alignment is not Alignment.JUSTIFY,
            balance_last=style.alignment is Alignment.CENTER,
            tolerance=style.tolerance,
        )
        broken = breaker.break_lines(paragraph.items, setter.line_width)
        return setter.set_lines(paragraph, broken)

    def _marker_atoms(self, block: Block, style: ParagraphStyle) -> list[Atom]:
        """Return synthetic atoms for a list marker and the tab after it."""
        if not block.marker:
            return []
        atoms = [_synthetic(atom) for atom in self.itemizer.itemize_text(block.marker, style.char)]
        atoms.append(Atom("\t", UnitKind.TAB, 0, 0, (), style.char, 0.0, synthetic=True))
        return atoms


def _synthetic(atom: Atom) -> Atom:
    """Return ``atom`` marked as engine-made, with an empty text range."""
    return Atom(
        text=atom.text,
        kind=atom.kind,
        start=0,
        end=0,
        glyphs=atom.glyphs,
        fmt=atom.fmt,
        advance=atom.advance,
        latin=atom.latin,
        synthetic=True,
    )
