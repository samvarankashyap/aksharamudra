"""Resolved typographic styles.

The user edits :class:`~aksharamudra.settings.Settings` (plain numbers and
font ids).  Before layout those are *resolved* into the immutable objects
defined here, which hold everything a paragraph needs in ready-to-use form:
actual :class:`~aksharamudra.fonts.face.FontFace` objects, sizes in points,
spacing limits and so on.

The same :class:`StyleSheet` drives both outputs.  The layout engine reads it
to set type for the PDF; the IDML exporter writes it out as InDesign
paragraph and character styles.  Keeping one resolved description is what
makes the two outputs agree.

Units: lengths are points; ``tracking`` values are thousandths of an em
(InDesign's Tracking unit); word-space limits are fractions of the font's
natural space width (1.0 = 100 %).
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from enum import Enum
from typing import Mapping, Sequence

from .document.model import Block, BlockRole
from .fonts.face import FontFace


class Alignment(str, Enum):
    """Horizontal alignment of a paragraph's lines."""

    JUSTIFY = "justify"  #: both edges flush; the last line is set flush left
    LEFT = "left"  #: flush left, ragged right
    CENTER = "center"  #: every line centred
    RIGHT = "right"  #: flush right, ragged left


class BreakMode(str, Enum):
    """Whether a word may be divided between two aksharas at the end of a line."""

    OFF = "off"  #: words are never divided
    HYPHEN = "hyphen"  #: divided between aksharas, with a hyphen at the line end
    BARE = "bare"  #: divided between aksharas with no hyphen (traditional Telugu practice)


@dataclass(frozen=True)
class CharacterFormat:
    """Character-level formatting of a run of text."""

    #: The font to draw with (fallback fonts are chosen per unit at layout time).
    face: FontFace
    #: Type size in points.
    size: float
    #: Akshara spacing: extra space after every unit set in an Indic script and
    #: after punctuation, symbols and spaces, in 1/1000 em.
    tracking: float = 0.0
    #: Letter spacing after non-Indic letters and digits, in 1/1000 em.
    latin_tracking: float = 0.0
    #: Fill colour as a grey level: 0.0 is black, 1.0 is white.
    gray: float = 0.0
    #: Synthetic bold: outline stroke width in 1/1000 em (0 = none).  Used when
    #: the family has no real bold face, which is the norm for Telugu fonts.
    faux_bold: float = 0.0
    #: Synthetic italic: slant angle in degrees (0 = upright).
    skew: float = 0.0
    #: OpenType feature switches passed to the shaper, e.g. ``(("kern", True),)``.
    features: tuple[tuple[str, bool], ...] = ()
    #: BCP 47 language tag passed to the shaper and written to IDML.
    language: str = "te"

    def tracking_after(self, latin: bool = False) -> float:
        """Return the spacing, in points, added after one unit of text.

        ``latin`` selects ``latin_tracking`` (for letters and digits of
        non-Indic scripts, see ``TextUnit.latin_spaced``); everything else
        (aksharas, punctuation, symbols, spaces) uses ``tracking``.  The IDML
        export applies InDesign's Tracking attribute by the same rule, so
        that InDesign reproduces the same spacing.
        """
        thousandths = self.latin_tracking if latin else self.tracking
        return thousandths * self.size / 1000.0

    @property
    def space_width(self) -> float:
        """Natural width of the font's space character, in points."""
        return self.face.space_advance * self.size / self.face.units_per_em

    @property
    def ascent(self) -> float:
        """Font ascender at this size, in points (positive)."""
        return self.face.ascender * self.size / self.face.units_per_em

    @property
    def descent(self) -> float:
        """Font descender at this size, in points (positive, measured downwards)."""
        return -self.face.descender * self.size / self.face.units_per_em

    def derive(self, **changes) -> "CharacterFormat":
        """Return a copy with the given fields replaced."""
        return replace(self, **changes)

    def with_local(self, values: Mapping[str, object]) -> "CharacterFormat":
        """Return this format with local formatting applied.

        ``values`` uses the property names of :mod:`aksharamudra.local`:
        ``font`` (a :class:`FontFace`), ``size``, ``akshara_spacing`` and
        ``ink`` (percent of black).  Other keys are ignored here.
        """
        changes: dict[str, object] = {}
        if isinstance(values.get("font"), FontFace):
            changes["face"] = values["font"]
        if "size" in values:
            changes["size"] = float(values["size"])
        if "akshara_spacing" in values:
            changes["tracking"] = float(values["akshara_spacing"])
        if "ink" in values:
            changes["gray"] = min(1.0, max(0.0, 1.0 - float(values["ink"]) / 100.0))
        return replace(self, **changes) if changes else self


@dataclass(frozen=True)
class ParagraphStyle:
    """Everything needed to set one kind of paragraph."""

    #: Style name, also used as the InDesign paragraph style name.
    name: str
    #: Format of unemphasised text.
    char: CharacterFormat
    #: Format of ``**bold**`` text.
    bold: CharacterFormat
    #: Format of ``*italic*`` text.
    italic: CharacterFormat
    #: Format of text that is both bold and italic.
    bold_italic: CharacterFormat
    #: Baseline-to-baseline distance in points.
    leading: float
    alignment: Alignment = Alignment.JUSTIFY
    #: Indent of the first line relative to ``left_indent`` (may be negative
    #: for a hanging indent).
    first_line_indent: float = 0.0
    left_indent: float = 0.0
    right_indent: float = 0.0
    #: Space above the paragraph; ignored at the top of a page, as in InDesign.
    space_before: float = 0.0
    #: Space below the paragraph.  Adjacent ``space_after`` and
    #: ``space_before`` values add up (they do not collapse), as in InDesign.
    space_after: float = 0.0
    #: Keep this paragraph on the same page as the first N lines of the next
    #: one (0 = no constraint).  Used for headings and scene breaks.
    keep_with_next: int = 0
    #: Start the paragraph at the top of a new page (chapter openings).
    starts_page: bool = False
    #: When the paragraph is the first thing on a page, lower that page's text
    #: frame by this many points (the "sink" of a chapter opening).  InDesign
    #: ignores Space Before at the top of a frame, so a sink is expressed as a
    #: shorter frame, which both outputs can reproduce exactly.
    sink: float = 0.0
    #: Minimum lines of a paragraph left at the bottom of a page (orphan control).
    orphans: int = 1
    #: Minimum lines of a paragraph carried to the top of a page (widow control).
    widows: int = 1
    #: Narrowest, ideal and widest word space when justifying, as fractions of
    #: the font's natural space (InDesign: Justification > Word Spacing).
    word_space_min: float = 0.8
    word_space_opt: float = 1.0
    word_space_max: float = 1.33
    #: How far justification may tighten / loosen the gaps between aksharas,
    #: in 1/1000 em (InDesign: Justification > Letter Spacing).
    letter_shrink: float = 0.0
    letter_stretch: float = 0.0
    #: Word division between aksharas at line ends.
    break_mode: BreakMode = BreakMode.OFF
    #: Minimum aksharas left before / carried after a word division.
    break_min_before: int = 2
    break_min_after: int = 2
    #: Cost of a word division for the optimising line breaker (0-10000).
    break_penalty: float = 50.0
    #: Never end a line after the lone first word of a new sentence (the
    #: space after that word is then no place to break).
    keep_sentence_start: bool = False
    #: How many times the allowed stretch a justified line may use before the
    #: optimising line breaker rejects it (TeX calls this the tolerance).
    tolerance: float = 2.0
    #: Tab stop positions in points, measured from the left edge of the text
    #: frame.  A tab character moves the pen to the next stop (list markers).
    tab_stops: tuple[float, ...] = ()
    #: Names of fields that were changed for one particular paragraph and so
    #: differ from the named style (written to IDML as local overrides).
    overrides: frozenset[str] = field(default_factory=frozenset)

    def format_for(self, bold: bool = False, italic: bool = False) -> CharacterFormat:
        """Return the character format for a run with the given emphasis."""
        if bold and italic:
            return self.bold_italic
        if bold:
            return self.bold
        if italic:
            return self.italic
        return self.char

    def override(self, **changes) -> "ParagraphStyle":
        """Return a per-paragraph variant with ``changes`` recorded as overrides."""
        return replace(self, **changes, overrides=self.overrides | frozenset(changes))

    def with_local(self, values: Mapping[str, object]) -> "ParagraphStyle":
        """Return the style with local paragraph formatting applied.

        ``values`` uses the paragraph property names of
        :mod:`aksharamudra.local`.  Font, size and akshara spacing change
        all four character formats of the style (plain, bold, italic, bold
        italic), so emphasis inside the paragraph follows along.
        """
        changes: dict[str, object] = {}
        for name in ("first_line_indent", "left_indent", "right_indent", "space_before", "space_after", "leading"):
            if name in values:
                changes[name] = float(values[name])
        if "alignment" in values:
            changes["alignment"] = Alignment(values["alignment"])
            if changes["alignment"] in (Alignment.CENTER, Alignment.RIGHT) and "first_line_indent" not in values:
                # A centred or right-aligned paragraph is not indented unless asked.
                changes["first_line_indent"] = 0.0
        if "starts_page" in values:
            changes["starts_page"] = bool(values["starts_page"])
        if "keep_with_next" in values:
            changes["keep_with_next"] = 1 if values["keep_with_next"] else 0
        if any(name in values for name in ("font", "size", "akshara_spacing", "ink")):
            for name in ("char", "bold", "italic", "bold_italic"):
                changes[name] = getattr(self, name).with_local(values)
        return self.override(**changes) if changes else self


#: Name of the paragraph style for each block role.
STYLE_NAME_FOR_ROLE: Mapping[BlockRole, str] = {
    BlockRole.TITLE: "Title",
    BlockRole.HEADING: "Heading",
    BlockRole.SUBHEADING: "Subheading",
    BlockRole.BYLINE: "Byline",
    BlockRole.BODY: "Body",
    BlockRole.BLOCKQUOTE: "Block Quote",
    BlockRole.LIST_ITEM: "List Item",
    BlockRole.CENTERED: "Centered",
    BlockRole.SCENE_BREAK: "Scene Break",
    BlockRole.RULE: "Rule",
}

#: Style for a BODY paragraph that opens a section (no first-line indent).
BODY_FIRST_STYLE = "Body First"
#: Styles for page furniture.
FOLIO_STYLE = "Folio"
RUNNING_HEAD_STYLE = "Running Head"


@dataclass(frozen=True)
class RuleStyle:
    """How a thematic break (Markdown ``---``) is drawn."""

    #: ``"none"`` (only vertical space), ``"line"`` (a short centred line).
    kind: str = "none"
    #: Line length as a fraction of the text width.
    length: float = 0.25
    #: Line thickness in points.
    weight: float = 0.5
    #: Vertical space taken above and below the rule, in points.
    space_before: float = 0.0
    space_after: float = 0.0


@dataclass(frozen=True)
class StyleSheet:
    """The complete set of resolved styles for one render."""

    #: Named paragraph styles, keyed by style name.
    paragraph_styles: Mapping[str, ParagraphStyle]
    #: Fonts tried, in order, for characters the styled font cannot draw
    #: (for example the ornament ✦ in a Telugu text font).
    fallbacks: tuple[FontFace, ...] = ()
    #: Extra space put before the first and after the last paragraph of a
    #: block-quote group, in points.
    quote_group_space: float = 0.0
    #: Extra space before the first and after the last item of a list.
    list_group_space: float = 0.0
    #: Drawing of thematic breaks.
    rule: RuleStyle = field(default_factory=RuleStyle)

    def __getitem__(self, name: str) -> ParagraphStyle:
        return self.paragraph_styles[name]

    @property
    def folio(self) -> ParagraphStyle:
        """Style of page numbers."""
        return self.paragraph_styles[FOLIO_STYLE]

    @property
    def running_head(self) -> ParagraphStyle:
        """Style of running heads."""
        return self.paragraph_styles[RUNNING_HEAD_STYLE]

    def base_style_for(self, block: Block) -> ParagraphStyle:
        """Return the named style for ``block``, ignoring its neighbours."""
        if block.role is BlockRole.BODY and block.opens_section:
            return self.paragraph_styles[BODY_FIRST_STYLE]
        return self.paragraph_styles[STYLE_NAME_FOR_ROLE[block.role]]

    def style_for(self, blocks: Sequence[Block], index: int) -> ParagraphStyle:
        """Return the style for ``blocks[index]``, with per-paragraph overrides.

        Overrides are applied for:

        * an explicit alignment in the source markup (``block.align``);
        * the edges of a block-quote or list group, which get extra space
          before the first and after the last member.
        """
        block = blocks[index]
        style = self.base_style_for(block)

        if block.align and block.role is not BlockRole.RULE:
            try:
                alignment = Alignment(block.align)
            except ValueError:
                alignment = style.alignment
            if alignment is not style.alignment:
                # An explicitly aligned paragraph is never indented.
                style = style.override(alignment=alignment, first_line_indent=0.0)

        group_space = {
            BlockRole.BLOCKQUOTE: self.quote_group_space,
            BlockRole.LIST_ITEM: self.list_group_space,
        }.get(block.role, 0.0)
        if group_space:
            previous = blocks[index - 1] if index > 0 else None
            following = blocks[index + 1] if index + 1 < len(blocks) else None
            starts_group = not _same_group(previous, block)
            ends_group = not _same_group(following, block)
            # Inside a group the style's own space_after separates the members.
            # At the edges the group space takes over, so that the passage sits
            # symmetrically between the paragraphs around it.
            if starts_group:
                style = style.override(space_before=style.space_before + group_space)
            if ends_group:
                style = style.override(space_after=group_space)
        # Formatting the user applied to this paragraph alone comes last.
        if block.local:
            style = style.with_local(dict(block.local))
        return style

    def faces(self) -> list[FontFace]:
        """Return every font face the style sheet can use, without duplicates."""
        seen: dict[int, FontFace] = {}
        for style in self.paragraph_styles.values():
            for fmt in (style.char, style.bold, style.italic, style.bold_italic):
                seen.setdefault(id(fmt.face), fmt.face)
        for face in self.fallbacks:
            seen.setdefault(id(face), face)
        return list(seen.values())


def _same_group(neighbour: Block | None, block: Block) -> bool:
    """True if ``neighbour`` belongs to the same quote/list group as ``block``."""
    return (
        neighbour is not None
        and neighbour.role is block.role
        and neighbour.group is not None
        and neighbour.group == block.group
    )
