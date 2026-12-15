"""The semantic document model.

A :class:`Document` is what the Markdown parser produces and what every later
stage consumes.  It records *meaning* (this is the title, this is a quoted
passage, this is a scene break) and deliberately knows nothing about fonts,
sizes or pages: the same document is laid out differently for every page size
and settings combination.

The model is intentionally flat: a document is a list of :class:`Block`
objects, each with a :class:`BlockRole` and a list of :class:`InlineRun`
text runs.  Nested Markdown structures are flattened by the parser (a
block quote of three paragraphs becomes three ``BLOCKQUOTE`` blocks sharing a
``group`` number).  A flat list maps one-to-one onto InDesign's model of a
story as a sequence of paragraphs, which keeps the IDML export simple.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum

#: Character used *inside* run text for a forced line break (Markdown hard
#: break, ``<br>``).  U+2028 LINE SEPARATOR is also the character InDesign
#: uses for a forced line break, so it passes straight through to IDML.
FORCED_LINE_BREAK = "\u2028"


class BlockRole(str, Enum):
    """What a block *is*; each role is given its own paragraph style."""

    TITLE = "title"  #: the work's title (Markdown ``#``)
    HEADING = "heading"  #: a chapter or section heading (``##``)
    SUBHEADING = "subheading"  #: a lower-level heading (``###`` and deeper)
    BYLINE = "byline"  #: the author line directly under the title
    BODY = "body"  #: an ordinary paragraph
    BLOCKQUOTE = "blockquote"  #: a paragraph inside a quoted passage (``>``)
    LIST_ITEM = "list_item"  #: one item of a bulleted or numbered list
    CENTERED = "centered"  #: a paragraph the source explicitly centres
    SCENE_BREAK = "scene_break"  #: an ornamental break between scenes
    RULE = "rule"  #: a thematic break (``---``); has no text

    @property
    def is_heading(self) -> bool:
        """True for the roles that head a section (title and headings)."""
        return self in (BlockRole.TITLE, BlockRole.HEADING, BlockRole.SUBHEADING)

    @property
    def is_flowing_text(self) -> bool:
        """True for running prose, where a first-line indent is meaningful."""
        return self in (BlockRole.BODY, BlockRole.BLOCKQUOTE)


@dataclass(frozen=True)
class InlineRun:
    """A stretch of text with uniform inline emphasis.

    ``text`` may contain :data:`FORCED_LINE_BREAK` characters.  It never
    contains paragraph breaks: those separate blocks.
    """

    text: str
    bold: bool = False
    italic: bool = False
    #: Local formatting of this run as sorted ``(property, value)`` pairs
    #: (see :mod:`aksharamudra.local`); empty for ordinary text.
    local: tuple[tuple[str, object], ...] = ()


@dataclass
class Block:
    """One paragraph-level element of the document."""

    role: BlockRole
    #: The text of the block as runs of uniform emphasis (empty for RULE).
    runs: list[InlineRun] = field(default_factory=list)
    #: Heading level from the source (1 for ``#``, 2 for ``##`` ...); 0 otherwise.
    level: int = 0
    #: Blocks from the same block quote or the same list share a group number,
    #: so the layout can put space around the group instead of every member.
    group: int | None = None
    #: Alignment explicitly requested by the source markup
    #: (``"left"``, ``"center"``, ``"right"`` or ``"justify"``), else ``None``.
    align: str | None = None
    #: True for the first prose paragraph after a title, heading, byline,
    #: scene break or rule.  By convention such a paragraph is set flush left
    #: (no first-line indent).  Set by the document analyzer.
    opens_section: bool = False
    #: List marker text such as ``"•"`` or ``"3."`` (LIST_ITEM only).
    marker: str | None = None
    #: 1-based line number in the Markdown source, for diagnostics.
    source_line: int | None = None
    #: 1-based number of the last source line of the block (``None`` if
    #: unknown).  With ``source_line`` it says which lines of the manuscript
    #: to rewrite when the paragraph is edited in the preview.
    source_end: int | None = None
    #: What the block is in the Markdown source: ``"paragraph"``,
    #: ``"heading"``, ``"rule"``, ``"code"``, ``"html"`` or ``"table"``
    #: (``""`` if unknown).  The in-place editor needs it: only a paragraph's
    #: or a heading's source is plain text that can be retyped safely.
    source_kind: str = ""
    #: Local paragraph formatting as sorted ``(property, value)`` pairs
    #: (see :mod:`aksharamudra.local`); empty for ordinary paragraphs.
    local: tuple[tuple[str, object], ...] = ()

    @property
    def text(self) -> str:
        """The plain text of the block (all runs concatenated)."""
        return "".join(run.text for run in self.runs)

    @property
    def has_text(self) -> bool:
        """True when the block has at least one non-space character."""
        return bool(self.text.strip())


@dataclass
class Document:
    """A parsed manuscript: an ordered list of blocks plus metadata."""

    blocks: list[Block] = field(default_factory=list)
    #: Title text (from the first TITLE block), used for PDF metadata and
    #: running heads.
    title: str | None = None
    #: Author name (from the BYLINE block with any "Author:" prefix removed).
    author: str | None = None
    #: Human-readable notes about anything the parser could not represent
    #: (images, tables ...).  Surfaced in the user interface.
    warnings: list[str] = field(default_factory=list)

    @property
    def plain_text(self) -> str:
        """All block texts joined by newlines (useful for tests and statistics)."""
        return "\n".join(block.text for block in self.blocks if block.runs)
