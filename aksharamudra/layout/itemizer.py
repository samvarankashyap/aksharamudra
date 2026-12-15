"""From text to atoms.

The paragraph composer does not work on characters.  It works on *atoms*:
the smallest pieces of text that can never be pulled apart.  For Telugu an
atom is one akshara with the glyphs that draw it; for Latin text it is one
letter (or a ligature such as "fi").

The :class:`Itemizer` produces the atoms of a paragraph in four steps:

1. **Tokenize.**  The akshara tokenizer cuts the text into units.
2. **Find runs.**  Neighbouring units with the same character format and the
   same script are shaped together, because fonts may adjust glyphs across
   unit boundaries (kerning, ligatures).  Spaces and punctuation have no
   script of their own; they join the run of the text before them.
3. **Shape.**  HarfBuzz returns the glyphs of each run.  Every glyph names
   the *cluster* (group of characters) it belongs to.
4. **Cut.**  The glyphs are cut back into atoms.  A cut is made only where a
   unit boundary and a cluster boundary coincide, so an atom is never
   smaller than an akshara nor smaller than what the font treats as one.

Font fallback happens per atom: when the paragraph's font has no glyph for
an atom (the scene-break ornament in a Telugu font, say), the atom is shaped
again with the fallback fonts.
"""

from __future__ import annotations

import unicodedata
from typing import Callable, Sequence

from ..document.model import Block, InlineRun
from ..fonts.face import FontFace
from ..fonts.shaped import ShapedGlyph
from ..fonts.shaper import Shaper, contains_notdef
from ..styles import CharacterFormat, ParagraphStyle
from ..text.akshara import AksharaTokenizer
from ..text.units import TextUnit, UnitKind
from .model import Atom

#: Script codes that mean "no particular script".
_NEUTRAL_SCRIPTS = frozenset({"Zyyy", "Zinh", "Zzzz", ""})
#: Unit kinds that are never sent to the shaper and always end a run.
_UNSHAPED_KINDS = frozenset({UnitKind.TAB, UnitKind.LINEBREAK})
#: The character of an engine-made hyphen.
HYPHEN = "-"


class Itemizer:
    """Turns text into shaped atoms."""

    def __init__(self, tokenizer: AksharaTokenizer, shaper: Shaper, fallbacks: Sequence[FontFace] = ()) -> None:
        """Create an itemizer.

        ``fallbacks`` are the fonts tried, in order, for atoms the styled
        font cannot draw.
        """
        self.tokenizer = tokenizer
        self.shaper = shaper
        self.fallbacks = tuple(fallbacks)
        #: Notes about characters no font could draw (callers clear this).
        self.warnings: list[str] = []
        self._derived: dict[tuple[CharacterFormat, int], CharacterFormat] = {}

    # -------------------------------------------------------------------- public

    def itemize(self, block: Block, style: ParagraphStyle) -> list[Atom]:
        """Return the atoms of ``block``; ``Atom.start``/``end`` index ``block.text``."""
        boundaries: list[tuple[int, CharacterFormat]] = []
        position = 0
        for run in block.runs:
            boundaries.append((position, self._run_format(run, style)))
            position += len(run.text)

        def format_at(index: int) -> CharacterFormat:
            """Return the format of the run containing character ``index``."""
            chosen = boundaries[0][1]
            for start, fmt in boundaries:
                if start > index:
                    break
                chosen = fmt
            return chosen

        return self._itemize(block.text, format_at if boundaries else (lambda index: style.char))

    @staticmethod
    def _run_format(run: InlineRun, style: ParagraphStyle) -> CharacterFormat:
        """Return the format of ``run``: the style's, plus the run's local formatting."""
        if not run.local:
            return style.format_for(run.bold, run.italic)
        local = dict(run.local)
        # Local bold / italic replace the emphasis of the manuscript.
        fmt = style.format_for(bool(local.get("bold", run.bold)), bool(local.get("italic", run.italic)))
        return fmt.with_local(local)

    def itemize_text(self, text: str, fmt: CharacterFormat) -> list[Atom]:
        """Return the atoms of a plain string set in one format."""
        return self._itemize(text, lambda index: fmt)

    def hyphen_atom(self, fmt: CharacterFormat, position: int) -> Atom:
        """Return the hyphen the engine puts at the end of a divided line.

        It is *synthetic*: not part of the source text, so it has an empty
        character range at ``position``.
        """
        glyphs = self.shaper.shape(HYPHEN, fmt.face, features=fmt.features, language=fmt.language, script="Latn")
        glyphs, fmt = self._with_fallback(HYPHEN, glyphs, fmt, "Latn", 0)
        return Atom(
            text=HYPHEN,
            kind=UnitKind.PUNCT,
            start=position,
            end=position,
            glyphs=tuple(ShapedGlyph(g.gid, position, g.advance, g.dx, g.dy) for g in glyphs),
            fmt=fmt,
            advance=self._advance(glyphs, fmt),
            synthetic=True,
        )

    # ------------------------------------------------------------------ internal

    def _itemize(self, text: str, format_at: Callable[[int], CharacterFormat]) -> list[Atom]:
        """Tokenize, group into runs, shape and cut."""
        units = self.tokenizer.tokenize(text)
        formats = [format_at(unit.start) for unit in units]
        atoms: list[Atom] = []
        index = 0
        while index < len(units):
            unit, fmt = units[index], formats[index]
            if unit.kind in _UNSHAPED_KINDS:
                atoms.append(Atom(unit.text, unit.kind, unit.start, unit.end, (), fmt, 0.0))
                index += 1
                continue
            # A segment: units of one format up to the next tab or line break.
            end = index
            while end < len(units) and units[end].kind not in _UNSHAPED_KINDS and formats[end] == fmt:
                end += 1
            segment = units[index:end]
            scripts = self._resolve_scripts(segment)
            start = 0
            while start < len(segment):
                stop = start
                while stop < len(segment) and scripts[stop] == scripts[start]:
                    stop += 1
                atoms.extend(self._shape_run(text, segment[start:stop], fmt, scripts[start]))
                start = stop
            index = end
        return atoms

    @staticmethod
    def _resolve_scripts(units: Sequence[TextUnit]) -> list[str | None]:
        """Give every unit a script: neutral units inherit from the text
        before them, leading neutral units from the text after them."""
        scripts: list[str | None] = [None if unit.script in _NEUTRAL_SCRIPTS else unit.script for unit in units]
        current: str | None = None
        for position, script in enumerate(scripts):
            if script is None:
                scripts[position] = current
            else:
                current = script
        following: str | None = None
        for position in range(len(scripts) - 1, -1, -1):
            if scripts[position] is None:
                scripts[position] = following
            else:
                following = scripts[position]
        return scripts

    def _shape_run(self, text: str, units: Sequence[TextUnit], fmt: CharacterFormat, script: str | None) -> list[Atom]:
        """Shape one run and cut its glyphs into atoms."""
        run_start, run_end = units[0].start, units[-1].end
        run_text = text[run_start:run_end]
        glyphs = self.shaper.shape(run_text, fmt.face, features=fmt.features, language=fmt.language, script=script)

        # An atom may start only where a unit starts AND a glyph cluster starts.
        cluster_starts = {glyph.cluster for glyph in glyphs}
        unit_at = {unit.start - run_start: unit for unit in units}
        cuts = sorted(offset for offset in unit_at if offset in cluster_starts or offset == 0)
        cuts.append(len(run_text))

        # Hand every glyph to the atom whose character range holds its cluster.
        buckets: list[list[ShapedGlyph]] = [[] for _ in cuts[:-1]]
        slot = 0
        for glyph in glyphs:  # clusters never decrease in left-to-right text
            while slot + 1 < len(buckets) and glyph.cluster >= cuts[slot + 1]:
                slot += 1
            while slot > 0 and glyph.cluster < cuts[slot]:
                slot -= 1
            buckets[slot].append(glyph)

        atoms: list[Atom] = []
        for position, bucket in enumerate(buckets):
            first, last = cuts[position], cuts[position + 1]
            unit = unit_at[first]
            atom_text = run_text[first:last]
            atom_glyphs, atom_fmt = tuple(bucket), fmt
            if contains_notdef(atom_glyphs):
                atom_glyphs, atom_fmt = self._with_fallback(atom_text, atom_glyphs, fmt, script, first)
            atoms.append(
                Atom(
                    text=atom_text,
                    kind=unit.kind,
                    start=run_start + first,
                    end=run_start + last,
                    # Rebase clusters from the run to the whole text.
                    glyphs=tuple(
                        ShapedGlyph(g.gid, g.cluster + run_start, g.advance, g.dx, g.dy) for g in atom_glyphs
                    ),
                    fmt=atom_fmt,
                    advance=self._advance(atom_glyphs, atom_fmt),
                    latin=unit.latin_spaced,
                )
            )
        return atoms

    def _with_fallback(
        self,
        atom_text: str,
        glyphs: tuple[ShapedGlyph, ...],
        fmt: CharacterFormat,
        script: str | None,
        offset: int,
    ) -> tuple[tuple[ShapedGlyph, ...], CharacterFormat]:
        """Re-shape an atom the styled font cannot draw with the fallback fonts.

        Returns the glyphs (clusters relative to the run, like the input)
        and the format carrying the font finally used.
        """
        if not contains_notdef(glyphs):
            return glyphs, fmt
        for face in self.fallbacks:
            if face is fmt.face:
                continue
            candidate = self.shaper.shape(atom_text, face, features=fmt.features, language=fmt.language, script=script)
            if candidate and not contains_notdef(candidate):
                shifted = tuple(ShapedGlyph(g.gid, g.cluster + offset, g.advance, g.dx, g.dy) for g in candidate)
                return shifted, self._derive(fmt, face)
        for char in atom_text:
            if not fmt.face.has_char(char) and unicodedata.category(char) not in ("Cf", "Zs"):
                name = unicodedata.name(char, "unnamed character")
                note = f"No font has a glyph for {char} (U+{ord(char):04X} {name}); an empty box is shown."
                if note not in self.warnings:
                    self.warnings.append(note)
        return glyphs, fmt

    def _derive(self, fmt: CharacterFormat, face: FontFace) -> CharacterFormat:
        """Return ``fmt`` with another font, reusing one object per pair."""
        key = (fmt, id(face))
        derived = self._derived.get(key)
        if derived is None:
            derived = self._derived[key] = fmt.derive(face=face)
        return derived

    @staticmethod
    def _advance(glyphs: Sequence[ShapedGlyph], fmt: CharacterFormat) -> float:
        """Return the summed advance of ``glyphs`` in points at the format's size."""
        return sum(glyph.advance for glyph in glyphs) * fmt.size / fmt.face.units_per_em
