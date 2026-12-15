"""What the preview needs to let the user select text, like in an editor.

The preview shows pictures of pages.  To turn a mouse position into "this
akshara of that paragraph" the browser needs to know where every line and
every akshara was placed.  :class:`PageMapBuilder` extracts exactly that
from the layout, page by page.

:class:`SelectionInspector` answers the opposite question for the
formatting panel: given a selection, what formatting does it have now, and
which of it was set locally?
"""

from __future__ import annotations

from typing import Any, Mapping, Sequence

from ..document.model import Document
from ..local import PARAGRAPH, PARAGRAPH_PROPERTIES, TEXT, TEXT_PROPERTIES, LocalChange
from ..styles import ParagraphStyle
from .model import ComposedBlock, LayoutResult

#: Marks a property whose value differs across the selection.
MIXED = None


def _round(value: float) -> float:
    """Round a coordinate to 1/100 pt, plenty for hit testing."""
    return round(value, 2)


class PageMapBuilder:
    """Describes where the text of each page lies."""

    def __init__(self, layout: LayoutResult) -> None:
        """Wrap a finished layout."""
        self.layout = layout

    def page(self, index: int) -> dict:
        """Return the map of page ``index`` (0-based).

        ``lines`` holds, for every line of text: its paragraph number ``b``,
        baseline ``y``, ascent ``a`` and descent ``d``, the x positions
        ``x`` of the akshara boundaries and the matching character offsets
        ``o`` in the paragraph's text.  All measures are points from the
        top-left corner of the page.
        """
        page = self.layout.pages[index]
        lines = []
        blocks: dict[int, dict] = {}
        for placed in page.lines:
            if placed.block_index < 0:
                continue
            line = placed.line
            xs: list[float] = []
            offsets: list[int] = []
            right = placed.x
            for atom in line.atoms:
                if atom.atom.synthetic:
                    continue  # list markers and hyphens are not part of the text
                xs.append(_round(placed.x + atom.x))
                offsets.append(atom.atom.start)
                right = placed.x + atom.x + atom.atom.advance
            if not xs:
                continue
            xs.append(_round(right))
            offsets.append(max(offsets[-1], line.atoms[-1].atom.end if not line.atoms[-1].atom.synthetic else offsets[-1]))
            lines.append(
                {
                    "b": placed.block_index,
                    "y": _round(placed.baseline),
                    "a": _round(line.ascent),
                    "d": _round(line.descent),
                    "x": xs,
                    "o": offsets,
                }
            )
            if placed.block_index not in blocks:
                composed = self.layout.blocks[placed.block_index]
                blocks[placed.block_index] = {
                    "style": composed.style.name,
                    "role": composed.block.role.value,
                    "length": len(composed.block.text),
                }
        return {
            "page": index,
            "width": page.width,
            "height": page.height,
            "frame": [page.frame.x, page.frame.y, page.frame.width, page.frame.height],
            "lines": lines,
            "blocks": blocks,
        }


class SelectionInspector:
    """Reports the formatting of a selection."""

    def __init__(self, document: Document, layout: LayoutResult, changes: Sequence[LocalChange]) -> None:
        """``document`` and ``layout`` are those of the current preview."""
        self.document = document
        self.layout = layout
        self.changes = list(changes)

    def describe(self, ranges: Sequence[Mapping[str, Any]]) -> dict:
        """Return the current values for the selection, per scope.

        A property that differs inside the selection is reported as
        ``None`` ("mixed").  ``local`` lists the properties that a local
        change sets somewhere in the selection.
        """
        targets = self._targets(ranges)
        composed = [self.layout.blocks[block] for block, _, _ in targets]
        characters = sum(end - start for _, start, end in targets)
        excerpt = ""
        if targets:
            block, start, end = targets[0]
            text = self.document.blocks[block].text
            excerpt = text[start:end] if end > start else text
        return {
            "paragraphs": len({block for block, _, _ in targets}),
            "characters": characters,
            "styles": sorted({item.style.name for item in composed}),
            "excerpt": excerpt[:80],
            PARAGRAPH: {
                "values": self._common([self._paragraph_values(item.style) for item in composed], PARAGRAPH_PROPERTIES),
                "local": self._local(PARAGRAPH, targets),
            },
            TEXT: {
                "values": self._common(self._text_values(targets), TEXT_PROPERTIES) if characters else {},
                "local": self._local(TEXT, targets) if characters else [],
            },
        }

    # ------------------------------------------------------------------ internal

    def _targets(self, ranges: Sequence[Mapping[str, Any]]) -> list[tuple[int, int, int]]:
        """Return the selection as ``(block, start, end)`` with offsets inside the text."""
        targets = []
        for entry in ranges:
            block = entry.get("block") if isinstance(entry, Mapping) else None
            if isinstance(block, bool) or not isinstance(block, int) or not 0 <= block < len(self.layout.blocks):
                continue
            length = len(self.document.blocks[block].text)
            start, end = entry.get("start", 0), entry.get("end", length)
            if any(isinstance(value, bool) or not isinstance(value, int) for value in (start, end)):
                continue
            targets.append((block, max(0, min(start, length)), max(0, min(end, length))))
        return targets

    @staticmethod
    def _paragraph_values(style: ParagraphStyle) -> dict[str, Any]:
        """Return the paragraph properties of a resolved style."""
        return {
            "alignment": style.alignment.value,
            "font": style.char.face.id,
            "size": style.char.size,
            "leading": style.leading,
            "akshara_spacing": style.char.tracking,
            "first_line_indent": style.first_line_indent,
            "left_indent": style.left_indent,
            "right_indent": style.right_indent,
            "space_before": style.space_before,
            "space_after": style.space_after,
            "starts_page": style.starts_page,
            "keep_with_next": style.keep_with_next > 0,
        }

    def _text_values(self, targets: Sequence[tuple[int, int, int]]) -> list[dict[str, Any]]:
        """Return the character properties of every stretch of the selection."""
        found: list[dict[str, Any]] = []
        for block, start, end in targets:
            composed: ComposedBlock = self.layout.blocks[block]
            # Bold and italic come from the runs (manuscript emphasis or local formatting).
            position = 0
            for run in composed.block.runs:
                run_end = position + len(run.text)
                if position < end and start < run_end:
                    local = dict(run.local)
                    emphasis = {"bold": bool(local.get("bold", run.bold)), "italic": bool(local.get("italic", run.italic))}
                    # Font, size and spacing come from what was actually set in type.
                    for line in composed.lines:
                        for placed in line.atoms:
                            atom = placed.atom
                            if atom.synthetic or not (max(start, position) <= atom.start < min(end, run_end)):
                                continue
                            found.append(
                                {
                                    **emphasis,
                                    "font": atom.fmt.face.id,
                                    "size": atom.fmt.size,
                                    "akshara_spacing": atom.fmt.tracking,
                                    "ink": round((1.0 - atom.fmt.gray) * 100.0, 2),
                                }
                            )
                position = run_end
        return found

    @staticmethod
    def _common(values: Sequence[Mapping[str, Any]], properties) -> dict[str, Any]:
        """Return the value each property has everywhere, or ``MIXED``."""
        common: dict[str, Any] = {}
        for item in properties:
            seen = {entry[item.key] for entry in values if item.key in entry}
            common[item.key] = next(iter(seen)) if len(seen) == 1 else MIXED
        return common

    def _local(self, scope: str, targets: Sequence[tuple[int, int, int]]) -> list[str]:
        """Return the properties set by local changes that touch the selection."""
        keys: set[str] = set()
        for change in self.changes:
            for block, start, end in targets:
                if change.overlaps(scope, block, start, end):
                    keys.update(change.values)
        return sorted(keys)
