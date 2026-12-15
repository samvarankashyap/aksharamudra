"""Markdown to :class:`~aksharamudra.document.model.Document`.

The manuscript is written in Markdown because it is plain text an author can
type anywhere.  This module reads it into the flat, semantic document model:
a list of blocks, each with a role (title, paragraph, quoted passage ...) and
runs of text with bold/italic emphasis.

It builds on ``markdown-it-py``, a CommonMark parser, but uses only its
*token stream*; no HTML is ever generated.  Structures the book model has no
place for are flattened or reported:

* nested block quotes and lists are flattened into one group;
* code blocks and tables are kept as plain paragraphs, with a warning;
* images are dropped, with a warning.

A little HTML is understood because authors use it for what Markdown lacks:
``<div align="center">...</div>`` (also ``<p align=...>``, ``<center>`` and
``style="text-align: ..."``) sets a paragraph's alignment, ``<br>`` forces a
line break, and ``<b>``, ``<strong>``, ``<i>``, ``<em>`` set emphasis.

The parser does not depend on any settings, so its result can be cached per
manuscript.  Interpretation that *does* depend on settings (which line is
the author line, what counts as a scene break) lives in
:mod:`aksharamudra.document.analyzer`.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from markdown_it import MarkdownIt
from markdown_it.token import Token

from .model import FORCED_LINE_BREAK, Block, BlockRole, Document, InlineRun

#: Marker text of bullet-list items.
BULLET = "\N{BULLET}"
#: Whitespace that collapses to one space (a NO-BREAK SPACE is not in here).
_COLLAPSIBLE = re.compile(r"[ \t\r\n\f\v]+")
#: An opening HTML tag at the start of an HTML block, with its attributes.
_OPEN_TAG = re.compile(r"^\s*<(div|p|center)\b([^>]*)>", re.IGNORECASE)
#: Any closing div/p/center tag.
_CLOSE_TAG = re.compile(r"</(div|p|center)\s*>", re.IGNORECASE)
#: Any further opening div/p/center tag inside a block.
_INNER_OPEN_TAG = re.compile(r"<(div|p|center)\b[^>]*>", re.IGNORECASE)
#: ``align="center"`` or ``text-align: center`` inside a tag's attributes.
_ALIGN = re.compile(r"(?:\balign\s*=\s*[\"']?|text-align\s*:\s*)(left|center|right|justify)", re.IGNORECASE)
_COMMENT = re.compile(r"<!--.*?-->", re.DOTALL)
_ANY_TAG = re.compile(r"<[^>]+>")
#: An inline HTML tag: optional slash, name.
_INLINE_TAG = re.compile(r"^<\s*(/?)\s*([a-zA-Z0-9]+)")
#: A front-matter line: ``key: value``.
_FRONT_MATTER_LINE = re.compile(r"^([A-Za-z_][\w\-]*)\s*:\s*(.*)$")
_BOLD_TAGS = frozenset({"b", "strong"})
_ITALIC_TAGS = frozenset({"i", "em"})


class RunBuilder:
    """Collects the text of one block as runs of uniform emphasis.

    Emphasis is tracked as nesting depth, so ``**bold *both* bold**`` works.
    """

    def __init__(self) -> None:
        """Start with no text and no emphasis."""
        self._pieces: list[InlineRun] = []
        self.bold = 0
        self.italic = 0

    def add(self, text: str) -> None:
        """Append ``text`` with the current emphasis."""
        if text:
            self._pieces.append(InlineRun(text, bold=self.bold > 0, italic=self.italic > 0))

    def runs(self) -> list[InlineRun]:
        """Return the cleaned-up runs.

        Adjacent runs with equal emphasis are merged, whitespace is collapsed
        to single spaces and the block is stripped at both ends.
        """
        merged: list[InlineRun] = []
        for piece in self._pieces:
            if merged and (merged[-1].bold, merged[-1].italic) == (piece.bold, piece.italic):
                merged[-1] = InlineRun(merged[-1].text + piece.text, piece.bold, piece.italic)
            else:
                merged.append(piece)
        # Collapse whitespace across run boundaries: a run may not begin with
        # a space if the one before it ended with one.
        cleaned: list[InlineRun] = []
        previous_ends_with_space = True  # strips the start of the block
        for run in merged:
            text = _COLLAPSIBLE.sub(" ", run.text)
            # No ordinary space next to a forced line break.
            text = text.replace(" " + FORCED_LINE_BREAK, FORCED_LINE_BREAK).replace(FORCED_LINE_BREAK + " ", FORCED_LINE_BREAK)
            if previous_ends_with_space:
                text = text.lstrip(" ")
            if text:
                cleaned.append(InlineRun(text, run.bold, run.italic))
                previous_ends_with_space = text.endswith((" ", FORCED_LINE_BREAK))
        # Strip the end of the block.
        while cleaned:
            text = cleaned[-1].text.rstrip(" " + FORCED_LINE_BREAK)
            if text:
                cleaned[-1] = InlineRun(text, cleaned[-1].bold, cleaned[-1].italic)
                break
            cleaned.pop()
        if cleaned:
            first = cleaned[0].text.lstrip(FORCED_LINE_BREAK)
            cleaned[0] = InlineRun(first, cleaned[0].bold, cleaned[0].italic)
        return [run for run in cleaned if run.text]


class InlineReader:
    """Turns markdown-it inline tokens into runs."""

    def __init__(self, warnings: list[str]) -> None:
        """Notes about dropped content are appended to ``warnings``."""
        self._warnings = warnings

    def read(self, children: list[Token] | None, line: int | None, bold: bool = False) -> list[InlineRun]:
        """Return the runs for the inline ``children`` of one block.

        ``bold`` makes the whole block bold (used for headings inside quotes).
        """
        builder = RunBuilder()
        builder.bold = 1 if bold else 0
        for token in children or []:
            self._read_token(token, builder, line)
        return builder.runs()

    def _read_token(self, token: Token, builder: RunBuilder, line: int | None) -> None:
        """Apply one inline token to ``builder``."""
        kind = token.type
        if kind in ("text", "code_inline"):
            builder.add(token.content)
        elif kind == "softbreak":
            builder.add(" ")
        elif kind == "hardbreak":
            builder.add(FORCED_LINE_BREAK)
        elif kind == "strong_open":
            builder.bold += 1
        elif kind == "strong_close":
            builder.bold = max(0, builder.bold - 1)
        elif kind == "em_open":
            builder.italic += 1
        elif kind == "em_close":
            builder.italic = max(0, builder.italic - 1)
        elif kind == "image":
            name = token.attrGet("src") or token.content or "image"
            self._warnings.append(f"Line {line}: the image {name} was left out (images are not supported).")
        elif kind == "html_inline":
            self._read_html(token.content, builder)
        # Link open/close and anything else contribute no text of their own;
        # the link's text arrives as ordinary text tokens.

    @staticmethod
    def _read_html(tag: str, builder: RunBuilder) -> None:
        """Apply an inline HTML tag: emphasis, line break, or nothing."""
        match = _INLINE_TAG.match(tag)
        if not match:
            return
        closing, name = match.group(1) == "/", match.group(2).lower()
        if name == "br":
            builder.add(FORCED_LINE_BREAK)
        elif name in _BOLD_TAGS:
            builder.bold = max(0, builder.bold + (-1 if closing else 1))
        elif name in _ITALIC_TAGS:
            builder.italic = max(0, builder.italic + (-1 if closing else 1))


@dataclass
class _ListState:
    """Where the parser is inside one (possibly nested) list."""

    ordered: bool
    number: int
    #: True until the current item's first paragraph has been emitted.
    item_open: bool = False


@dataclass
class _ParseState:
    """Mutable state of one parse."""

    blocks: list[Block] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    quote_depth: int = 0
    lists: list[_ListState] = field(default_factory=list)
    group: int | None = None
    next_group: int = 1
    #: Role and level waiting for the next ``inline`` token.
    pending_role: BlockRole | None = None
    pending_level: int = 0
    pending_line: int | None = None
    #: Last source line of the block waiting for its ``inline`` token.
    pending_end: int | None = None
    #: Source kind of that block (see :attr:`Block.source_kind`).
    pending_kind: str = ""
    table_row: list[str] | None = None
    nesting_reported: bool = False

    def open_group(self) -> None:
        """Start a new quote/list group unless one is already open."""
        if self.group is None:
            self.group = self.next_group
            self.next_group += 1

    def close_group(self) -> None:
        """Leave the group when the outermost quote or list ends."""
        if self.quote_depth == 0 and not self.lists:
            self.group = None


class MarkdownParser:
    """Parses a Markdown manuscript into a :class:`Document`."""

    def __init__(self) -> None:
        """Create the underlying CommonMark parser (HTML allowed, tables recognised)."""
        self._markdown = MarkdownIt("commonmark", {"html": True}).enable("table")

    # -------------------------------------------------------------------- public

    def parse(self, text: str) -> Document:
        """Return the document described by ``text``."""
        text = text.replace("\r\n", "\n").replace("\r", "\n")
        metadata, body, line_offset = self._split_front_matter(text)
        state = _ParseState()
        inline = InlineReader(state.warnings)
        for token in self._markdown.parse(body):
            self._handle(token, state, inline, line_offset)
        title = next((block.text for block in state.blocks if block.role is BlockRole.TITLE), None)
        return Document(
            blocks=state.blocks,
            title=title or metadata.get("title") or None,
            author=metadata.get("author") or None,
            warnings=state.warnings,
        )

    # -------------------------------------------------------------- front matter

    @staticmethod
    def _split_front_matter(text: str) -> tuple[dict[str, str], str, int]:
        """Separate YAML-style front matter from the body.

        Returns the metadata, the remaining text and the number of lines
        removed (so that reported line numbers stay those of the file).
        Only simple ``key: value`` lines between two ``---`` lines at the very
        top count as front matter.
        """
        lines = text.split("\n")
        if not lines or lines[0].strip() != "---":
            return {}, text, 0
        metadata: dict[str, str] = {}
        for index in range(1, len(lines)):
            line = lines[index]
            if line.strip() == "---":
                if not metadata:
                    break
                return metadata, "\n".join(lines[index + 1 :]), index + 1
            match = _FRONT_MATTER_LINE.match(line.strip())
            if not match:
                break
            metadata[match.group(1).lower()] = match.group(2).strip().strip("\"'")
        return {}, text, 0

    # ------------------------------------------------------------------- tokens

    def _handle(self, token: Token, state: _ParseState, inline: InlineReader, line_offset: int) -> None:
        """Process one block-level token."""
        kind = token.type
        line = token.map[0] + 1 + line_offset if token.map else state.pending_line
        # token.map is [first, after-last) counted from 0; lines here count from 1.
        end = token.map[1] + line_offset if token.map else state.pending_end

        if kind == "heading_open":
            level = int(token.tag[1:]) if token.tag[1:].isdigit() else 1
            role = BlockRole.TITLE if level == 1 else BlockRole.HEADING if level == 2 else BlockRole.SUBHEADING
            state.pending_role, state.pending_level, state.pending_line, state.pending_end = role, level, line, end
            state.pending_kind = "heading"
        elif kind == "paragraph_open":
            state.pending_role, state.pending_level, state.pending_line, state.pending_end = BlockRole.BODY, 0, line, end
            state.pending_kind = "paragraph"
        elif kind == "inline":
            self._handle_inline(token, state, inline)
        elif kind == "blockquote_open":
            state.quote_depth += 1
            state.open_group()
        elif kind == "blockquote_close":
            state.quote_depth -= 1
            state.close_group()
        elif kind in ("bullet_list_open", "ordered_list_open"):
            if state.lists and not state.nesting_reported:
                state.warnings.append(f"Line {line}: nested lists are set as one flat list.")
                state.nesting_reported = True
            start = int(token.attrGet("start") or 1) if kind == "ordered_list_open" else 1
            state.lists.append(_ListState(ordered=kind == "ordered_list_open", number=start))
            state.open_group()
        elif kind in ("bullet_list_close", "ordered_list_close"):
            state.lists.pop()
            state.close_group()
        elif kind == "list_item_open":
            state.lists[-1].item_open = True
        elif kind == "list_item_close":
            if state.lists[-1].item_open is False:
                state.lists[-1].number += 1
            else:  # an item without any paragraph still takes its number
                state.lists[-1].item_open = False
                state.lists[-1].number += 1
        elif kind == "hr":
            state.blocks.append(Block(role=BlockRole.RULE, source_line=line, source_end=end, source_kind="rule"))
        elif kind in ("fence", "code_block"):
            self._handle_code(token, state, line, end)
        elif kind == "html_block":
            self._handle_html_block(token.content, state, inline, line, end)
        elif kind == "table_open":
            state.warnings.append(f"Line {line}: a table was set as plain paragraphs (tables are not supported).")
        elif kind == "tr_open":
            state.table_row = []
        elif kind == "tr_close":
            cells = [cell for cell in (state.table_row or []) if cell]
            state.table_row = None
            if cells:
                self._emit(state, BlockRole.BODY, [InlineRun(" | ".join(cells))], line=line, end=end, kind="table")

    def _handle_inline(self, token: Token, state: _ParseState, inline: InlineReader) -> None:
        """Emit the block an ``inline`` token belongs to."""
        line, end, kind = state.pending_line, state.pending_end, state.pending_kind
        if state.table_row is not None:
            state.table_row.append("".join(run.text for run in inline.read(token.children, line)))
            return
        role = state.pending_role or BlockRole.BODY
        level = state.pending_level
        state.pending_role, state.pending_level = None, 0
        heading_in_flow = role.is_heading and (state.quote_depth or state.lists)
        runs = inline.read(token.children, line, bold=bool(heading_in_flow))
        if not runs:
            return
        if state.lists:
            current = state.lists[-1]
            marker = None
            if current.item_open:
                marker = f"{current.number}." if current.ordered else BULLET
                current.item_open = False
            self._emit(state, BlockRole.LIST_ITEM, runs, line=line, end=end, marker=marker, kind=kind)
        elif state.quote_depth:
            self._emit(state, BlockRole.BLOCKQUOTE, runs, line=line, end=end, kind=kind)
        else:
            self._emit(state, role, runs, line=line, end=end, level=level, kind=kind)

    def _handle_code(self, token: Token, state: _ParseState, line: int | None, end: int | None = None) -> None:
        """Keep a code block as one paragraph with forced line breaks."""
        lines = [part for part in token.content.split("\n")]
        while lines and not lines[-1].strip():
            lines.pop()
        if not lines:
            return
        state.warnings.append(f"Line {line}: a code block was set as plain text.")
        role = BlockRole.BLOCKQUOTE if state.quote_depth else BlockRole.BODY
        self._emit(
            state, role, [InlineRun(FORCED_LINE_BREAK.join(part.strip() for part in lines))], line=line, end=end, kind="code"
        )

    def _handle_html_block(
        self, html: str, state: _ParseState, inline: InlineReader, line: int | None, end: int | None = None
    ) -> None:
        """Interpret an HTML block: an aligned paragraph, a comment, or plain text."""
        html = _COMMENT.sub("", html).strip()
        if not html:
            return
        opening = _OPEN_TAG.match(html)
        align: str | None = None
        if opening:
            found = _ALIGN.search(opening.group(2))
            if opening.group(1).lower() == "center":
                align = "center"
            elif found:
                align = found.group(1).lower()
            inner = _INNER_OPEN_TAG.sub("\n\n", _CLOSE_TAG.sub("\n\n", html))
        else:
            state.warnings.append(f"Line {line}: an HTML block was reduced to its text.")
            inner = html
        for paragraph in re.split(r"\n\s*\n", inner):
            if not paragraph.strip():
                continue
            children = self._markdown.parseInline(paragraph.strip())[0].children
            if not opening:
                children = [child for child in (children or []) if child.type != "html_inline"]
            runs = inline.read(children, line)
            if not runs:
                continue
            role = BlockRole.CENTERED if align == "center" else BlockRole.BODY
            if state.quote_depth:
                role = BlockRole.BLOCKQUOTE
            self._emit(state, role, runs, line=line, end=end, align=align, kind="html")

    @staticmethod
    def _emit(
        state: _ParseState,
        role: BlockRole,
        runs: list[InlineRun],
        *,
        line: int | None,
        end: int | None = None,
        kind: str = "",
        level: int = 0,
        marker: str | None = None,
        align: str | None = None,
    ) -> None:
        """Append a block to the document being built."""
        group = state.group if role in (BlockRole.BLOCKQUOTE, BlockRole.LIST_ITEM) else None
        state.blocks.append(
            Block(
                role=role, runs=runs, level=level, group=group, align=align, marker=marker,
                source_line=line, source_end=end, source_kind=kind,
            )
        )
