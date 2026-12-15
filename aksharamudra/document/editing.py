"""Editing one paragraph of a manuscript in place.

The preview lets the user double-click a paragraph and retype it.  What they
edit is that paragraph's own Markdown, and the result has to land in the
right lines of the manuscript, leaving every other line exactly as it was.

The parser records which source lines each block came from
(:attr:`Block.source_line` … :attr:`Block.source_end`).
:class:`ManuscriptEditor` uses that to

* hand out the paragraph's text without the markers that only say *where*
  it sits — the ``>`` of a block quote, a list bullet, the ``#`` of a
  heading (:meth:`ManuscriptEditor.source`), and
* write edited text back with those markers restored
  (:meth:`ManuscriptEditor.replace`).

Inline Markdown such as ``**bold**`` stays visible while editing: it is part
of the paragraph's text.  An empty text deletes the paragraph; a blank line
inside the text splits it in two.

Line breaks
    In the editing box a new line *is* a line break: what the user sees in
    the box is what the page shows.  Markdown itself works differently — a
    plain new line inside a paragraph is only a space, and a line break is
    written as a backslash at the end of the line.  The editor translates
    both ways, so the user never has to know::

        in the box            in the manuscript
        ------------------    ------------------
        మొదటి పాదం             మొదటి పాదం\
        రెండో పాదం             రెండో పాదం

    A paragraph that is merely wrapped over several source lines is shown
    in the box as one line, because that is what it is on the page.

Some blocks cannot be edited this way: those that are not plain text in the
manuscript (HTML blocks, code blocks) and those that share their source lines
with others (table rows).  They are reported as not editable, with the
reason; the Manuscript tab edits those.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from .model import Document

#: Block-quote markers at the start of a line (``> > text``).
_QUOTE = re.compile(r"^(?:[ ]{0,3}>[ ]?)+")
#: A list marker after optional indentation (``- text``, ``12. text``).
_LIST_MARKER = re.compile(r"^[ ]*(?:[-*+]|\d{1,9}[.)])[ ]+")
#: The hashes of an ATX heading (``## text``).
_HEADING = re.compile(r"^[ ]{0,3}#{1,6}[ ]+")
#: One or more blank lines: the border between two paragraphs.
_BLANK_LINES = re.compile(r"\n(?:[ \t]*\n)+")
#: Backslashes at the end of a line (an odd number of them is a line break).
_TRAILING_BACKSLASHES = re.compile(r"\\+$")
#: Source kinds whose text can be retyped in place (see :attr:`Block.source_kind`).
_PLAIN_KINDS = ("paragraph", "heading", "rule")
#: Why the other kinds cannot.
_NOT_PLAIN = {
    "html": "This paragraph is written as HTML in the manuscript. Edit it in the Manuscript tab.",
    "code": "This is a code block in the manuscript. Edit it in the Manuscript tab.",
    "table": "This is a table row in the manuscript. Edit it in the Manuscript tab.",
}


def normalise_newlines(text: str) -> str:
    """Return ``text`` with every line ending as ``\\n`` (as the parser reads it)."""
    return text.replace("\r\n", "\n").replace("\r", "\n")


@dataclass(frozen=True)
class ParagraphSource:
    """The Markdown source of one block."""

    #: Number of the block in the document.
    block: int
    #: First and last source line (1-based, inclusive); 0 if unknown.
    first_line: int = 0
    last_line: int = 0
    #: The paragraph's Markdown without its position markers.
    text: str = ""
    #: Markers of the first line (``"> "``, ``"- "``, ``"## "`` …).
    prefix: str = ""
    #: Markers of every further line (the quote marks, the list indentation).
    continuation: str = ""
    #: False if the block cannot be edited in place; ``reason`` says why.
    editable: bool = True
    reason: str = ""

    def describe(self) -> dict:
        """Return the source as a JSON-friendly dictionary."""
        return {
            "block": self.block,
            "first_line": self.first_line,
            "last_line": self.last_line,
            "text": self.text,
            "editable": self.editable,
            "reason": self.reason,
        }


class ManuscriptEditor:
    """Reads and rewrites single paragraphs of a manuscript."""

    def __init__(self, markdown: str, document: Document) -> None:
        """``document`` must be the parse of ``markdown``."""
        self.markdown = normalise_newlines(markdown)
        self.lines = self.markdown.split("\n")
        self.document = document

    # -------------------------------------------------------------------- public

    def source(self, block: int) -> ParagraphSource:
        """Return the Markdown of block number ``block``.

        Raises ``ValueError`` if there is no such block.
        """
        blocks = self.document.blocks
        if isinstance(block, bool) or not isinstance(block, int) or not 0 <= block < len(blocks):
            raise ValueError("there is no such paragraph")
        first, last = blocks[block].source_line, blocks[block].source_end
        if not first or not last or last < first or last > len(self.lines):
            return ParagraphSource(block, editable=False, reason="The place of this paragraph in the manuscript is not known.")
        shared = any(
            index != block and other.source_line and other.source_end
            and other.source_line <= last and first <= other.source_end
            for index, other in enumerate(blocks)
        )
        kind = blocks[block].source_kind
        if kind not in _PLAIN_KINDS:
            reason = _NOT_PLAIN.get(kind, "This paragraph cannot be edited in place. Edit it in the Manuscript tab.")
            return ParagraphSource(block, first, last, editable=False, reason=reason)
        if shared:
            return ParagraphSource(
                block, first, last, editable=False,
                reason="This paragraph shares its lines with others. Edit it in the Manuscript tab.",
            )
        raw = self.lines[first - 1:last]
        prefix, continuation = self._markers(raw[0])
        stripped = [raw[0][len(prefix):]]
        for line in raw[1:]:
            stripped.append(self._without_markers(line, continuation))
        text = self._shown(stripped) if kind == "paragraph" else "\n".join(stripped)
        return ParagraphSource(block, first, last, text, prefix, continuation)

    def replace(self, block: int, text: str) -> str:
        """Return the manuscript with block ``block`` rewritten as ``text``.

        Raises ``ValueError`` if the block does not exist or is not editable.
        """
        source = self.source(block)
        if not source.editable:
            raise ValueError(source.reason)
        typed = normalise_newlines(text).strip("\n")
        if not typed.strip():
            new_lines: list[str] = []
        elif self.document.blocks[block].source_kind == "paragraph":
            new_lines = self._written(typed)
        else:
            new_lines = [line.rstrip() for line in typed.split("\n")]
        before = self.lines[:source.first_line - 1]
        after = self.lines[source.last_line:]
        if not new_lines:
            # The paragraph is deleted: do not leave two blank lines behind.
            if after and not after[0].strip() and (not before or not before[-1].strip()):
                after = after[1:]
            return "\n".join(before + after)
        written = [source.prefix + new_lines[0]]
        for line in new_lines[1:]:
            written.append((source.continuation + line) if line else source.continuation.rstrip())
        return "\n".join(before + written + after)

    # ------------------------------------------------------------------ internal

    @staticmethod
    def _ends_with_break(line: str) -> bool:
        """True if a source line ends in a Markdown line break (``\\`` or two spaces)."""
        backslashes = _TRAILING_BACKSLASHES.search(line.rstrip(" "))
        return line.endswith("  ") or bool(backslashes and len(backslashes.group(0)) % 2)

    @classmethod
    def _shown(cls, lines: list[str]) -> str:
        """Return a paragraph's source lines as the editing box shows them.

        A Markdown line break becomes a new line; a plain new line, which
        Markdown reads as a space, becomes a space.
        """
        shown = ""
        for position, line in enumerate(lines):
            if position == len(lines) - 1:
                shown += line.strip() if position else line.rstrip()
                break
            words = line.strip() if position else line.rstrip()
            if cls._ends_with_break(line):
                shown += (words[:-1].rstrip() if words.endswith("\\") else words) + "\n"
            else:
                shown += words + " "
        return shown

    @classmethod
    def _written(cls, typed: str) -> list[str]:
        """Return the text of the editing box as Markdown lines.

        Every new line inside a paragraph is written as a Markdown line
        break; blank lines separate paragraphs and stay blank.
        """
        written: list[str] = []
        for paragraph in _BLANK_LINES.split(typed):
            lines = [line.strip() for line in paragraph.split("\n") if line.strip()]
            if not lines:
                continue
            if written:
                written.append("")
            for line in lines[:-1]:
                written.append(line if cls._ends_with_break(line) else line + "\\")
            written.append(lines[-1])
        return written

    @staticmethod
    def _markers(first_line: str) -> tuple[str, str]:
        """Return the markers of a block's first line and of its further lines."""
        quote = _QUOTE.match(first_line)
        prefix = quote.group(0) if quote else ""
        continuation = prefix
        rest = first_line[len(prefix):]
        marker = _LIST_MARKER.match(rest)
        if marker:
            prefix += marker.group(0)
            continuation += " " * len(marker.group(0))
            rest = rest[len(marker.group(0)):]
        heading = _HEADING.match(rest)
        if heading:
            prefix += heading.group(0)
        return prefix, continuation

    @staticmethod
    def _without_markers(line: str, continuation: str) -> str:
        """Return a further line of a block without quote marks and list indentation."""
        if continuation and line.startswith(continuation):
            return line[len(continuation):]
        quote = _QUOTE.match(line)
        return (line[len(quote.group(0)):] if quote else line).lstrip(" ")
