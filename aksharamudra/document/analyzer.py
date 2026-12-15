"""Settings-dependent interpretation of a parsed document.

Markdown has no notion of an "author line" or a "scene break"; authors write
them as ordinary paragraphs::

    # చివరి అడుగు
    రచయిత: డాక్టర్ ...          <- the author line (byline)

    ✦ ✦ ✦                       <- a scene break

The :class:`DocumentAnalyzer` recognises such paragraphs and gives them their
proper role, so that they can be styled on their own.  It also marks the
paragraphs that open a section (by convention they are set without a
first-line indent).

Which rules apply is decided by the user's settings, condensed into
:class:`AnalyzerOptions`.  The analyzer never changes the document it is
given (the parser's result is cached and analysed again whenever settings
change); it returns a new one.

Each rule is a small method, applied in a fixed order: the author line
first, then scene breaks, then thematic rules, and section openings last
because they depend on the roles assigned before.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

from .model import Block, BlockRole, Document, InlineRun

if TYPE_CHECKING:  # imported for type hints only, to keep this module light
    from ..settings import Settings

#: Words that introduce an author's name.  Longer labels come first so that
#: "రచయిత్రి" is not cut short by "రచయిత".  Extend freely.
AUTHOR_LABELS: tuple[str, ...] = (
    "రచయిత్రి",
    "రచయిత",
    "రచన",
    "కథకుడు",
    "written by",
    "author",
    "by",
    "लेखक",
)
#: Ornament used for thematic breaks shown as ornaments when none is configured.
DEFAULT_ORNAMENT = "✦ ✦ ✦"
#: An author line without a label may be at most this long.
BYLINE_MAX_CHARS = 60
BYLINE_MAX_WORDS = 8
#: A scene-break line may be at most this long.
SCENE_BREAK_MAX_CHARS = 40
#: Characters that end a sentence (a byline does not end in one).
_SENTENCE_END = ".?!।॥"
#: Separators allowed between an author label and the name.
_LABEL_SEPARATOR = re.compile(r"^\s*[:\-–—]?\s*")
#: Roles after which a paragraph opens a section.
_SECTION_STARTERS = frozenset(
    {
        BlockRole.TITLE,
        BlockRole.HEADING,
        BlockRole.SUBHEADING,
        BlockRole.BYLINE,
        BlockRole.SCENE_BREAK,
        BlockRole.RULE,
    }
)


@dataclass(frozen=True)
class AnalyzerOptions:
    """The settings the analyzer depends on."""

    #: Recognise the paragraph under the title as the author line.
    detect_byline: bool = True
    #: Text that replaces every scene-break line; empty keeps the manuscript's own.
    scene_break_ornament: str = ""
    #: How a thematic break (``---``) is shown: ``line``, ``ornament`` or ``none``.
    rule_as: str = "line"
    #: Indent the first paragraph of a section like any other.
    indent_after_heading: bool = False

    @classmethod
    def from_settings(cls, settings: "Settings") -> "AnalyzerOptions":
        """Pick the relevant values out of the full settings."""
        return cls(
            detect_byline=settings.byline.detect,
            scene_break_ornament=settings.scene_break.ornament.strip(),
            rule_as=settings.scene_break.rule_style,
            indent_after_heading=settings.body.indent_after_heading,
        )


class DocumentAnalyzer:
    """Assigns the roles Markdown cannot express."""

    def __init__(self, options: AnalyzerOptions | None = None) -> None:
        """Create an analyzer for the given options (defaults if omitted)."""
        self.options = options or AnalyzerOptions()

    # -------------------------------------------------------------------- public

    def analyze(self, document: Document) -> Document:
        """Return an interpreted copy of ``document``."""
        blocks = [replace(block, runs=list(block.runs)) for block in document.blocks]
        author = document.author
        if self.options.detect_byline:
            author = self._mark_byline(blocks) or author
        self._mark_scene_breaks(blocks)
        self._convert_rules(blocks)
        self._mark_section_openings(blocks)
        return Document(blocks=blocks, title=document.title, author=author, warnings=list(document.warnings))

    # ---------------------------------------------------------------- author line

    def _mark_byline(self, blocks: list[Block]) -> str | None:
        """Turn the paragraph under the title into a BYLINE; return the author's name."""
        for index, block in enumerate(blocks[:-1]):
            if block.role is not BlockRole.TITLE:
                continue
            candidate = blocks[index + 1]
            if candidate.role is not BlockRole.BODY:
                return None
            name = self._author_name(candidate.text)
            if name is None:
                return None
            blocks[index + 1] = replace(candidate, role=BlockRole.BYLINE)
            return name
        return None

    @staticmethod
    def _author_name(text: str) -> str | None:
        """Return the author's name if ``text`` reads like an author line."""
        stripped = text.strip()
        lowered = stripped.lower()
        for label in AUTHOR_LABELS:
            if lowered.startswith(label):
                rest = stripped[len(label) :]
                # The label must be a whole word: followed by a separator or a space.
                if rest and not (rest[0].isspace() or rest[0] in ":-–—"):
                    continue
                name = _LABEL_SEPARATOR.sub("", rest, count=1).strip()
                if name:
                    return name
        short = len(stripped) <= BYLINE_MAX_CHARS and len(stripped.split()) <= BYLINE_MAX_WORDS
        if short and stripped and stripped[-1] not in _SENTENCE_END and not _is_ornament(stripped):
            return stripped
        return None

    # --------------------------------------------------------------- scene breaks

    def _mark_scene_breaks(self, blocks: list[Block]) -> None:
        """Turn ornament-only paragraphs into SCENE_BREAK blocks."""
        for index, block in enumerate(blocks):
            if block.role in (BlockRole.BODY, BlockRole.CENTERED) and _is_ornament(block.text):
                text = self.options.scene_break_ornament or block.text
                blocks[index] = replace(block, role=BlockRole.SCENE_BREAK, runs=[InlineRun(text)], align=None)

    def _convert_rules(self, blocks: list[Block]) -> None:
        """Show thematic breaks as ornaments when the settings ask for it."""
        if self.options.rule_as != "ornament":
            return
        text = self.options.scene_break_ornament or DEFAULT_ORNAMENT
        for index, block in enumerate(blocks):
            if block.role is BlockRole.RULE:
                blocks[index] = replace(block, role=BlockRole.SCENE_BREAK, runs=[InlineRun(text)])

    # ----------------------------------------------------------- section openings

    def _mark_section_openings(self, blocks: list[Block]) -> None:
        """Flag the first prose paragraph after a heading, byline or break."""
        if self.options.indent_after_heading:
            return
        for index, block in enumerate(blocks):
            if block.role is not BlockRole.BODY:
                continue
            if index == 0 or blocks[index - 1].role in _SECTION_STARTERS:
                blocks[index] = replace(block, opens_section=True)


def _is_ornament(text: str) -> bool:
    """True if ``text`` consists only of symbols, punctuation and spaces."""
    stripped = text.strip()
    if not stripped or len(stripped) > SCENE_BREAK_MAX_CHARS:
        return False
    for char in stripped:
        category = unicodedata.category(char)
        # Letters, marks (dependent signs) and numbers make it real text.
        if category[0] in ("L", "M", "N"):
            return False
    return True
