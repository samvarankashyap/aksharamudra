"""The paginator: composed lines in, pages out.

The paragraph composer has already decided what is on every line and where
each atom sits horizontally.  The paginator decides the rest: on which page
a line goes and at what height.

The vertical rules deliberately copy InDesign's, so that the exported IDML
document breaks its pages in the same places:

* The first baseline on a page lies one *leading* below the top of the text
  frame; every further baseline one leading below the previous one.
* *Space before* and *space after* of neighbouring paragraphs add up.  Space
  before is ignored at the top of a page.
* A line fits as long as its baseline is inside the frame; descenders may
  hang below it.

On top of that come the rules that make pages look right:

*Orphans and widows*
    a paragraph split over two pages leaves at least ``orphans`` lines at
    the foot of the first page and takes at least ``widows`` lines to the
    next.  A paragraph too short for that moves as a whole.
*Keep with next*
    a heading (or scene break) is never left at the foot of a page: it
    stays with the first lines of what follows.
*Sink*
    a paragraph that opens a page may lower that page's text frame (the
    white space above a chapter title).
*Thematic rules*
    a ``RULE`` block has no text; it reserves one line and draws a short
    centred line in it.

If the rules cannot all be met (a frame shorter than a line, say), they are
relaxed rather than looping for ever: at least one line is placed per page.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Sequence

from ..document.model import BlockRole
from ..styles import ParagraphStyle, StyleSheet
from .geometry import PageGeometry, Rect
from .model import ComposedBlock, PageLayout, PlacedLine, RuleSegment

#: A thematic rule is drawn this many ems (of the Rule style's type size)
#: above the baseline of the line it reserves.  The IDML exporter uses the
#: same value for the paragraph rule's offset.
RULE_RAISE_EM: float = 0.3
#: Slack for floating-point noise when testing whether a line fits, in points.
FIT_TOLERANCE: float = 0.01


@dataclass
class _Unit:
    """One block as the paginator sees it: a stack of line slots."""

    composed: ComposedBlock
    #: Leading of each line slot (a thematic rule has exactly one).
    leadings: list[float]
    is_rule: bool = False

    @property
    def style(self) -> ParagraphStyle:
        """The block's paragraph style."""
        return self.composed.style

    @property
    def splittable(self) -> bool:
        """True if the widow and orphan rules allow the block to be split."""
        return len(self.leadings) >= self.style.orphans + self.style.widows


@dataclass
class _Cursor:
    """The vertical position on a page while it is being filled."""

    #: Baseline of the last line placed, or the frame top on an empty page.
    y: float
    #: Bottom of the text frame.
    bottom: float
    empty: bool = True
    #: Space after the paragraph that was completed last.
    pending_after: float = 0.0
    #: How far the frame was lowered by a sink.
    sunk: float = 0.0

    def advance(self, unit: _Unit, start: int, count: int) -> list[float]:
        """Move over ``count`` line slots of ``unit`` from slot ``start`` and
        return their baselines."""
        baselines: list[float] = []
        style = unit.style
        for slot in range(start, start + count):
            if self.empty:
                # Top of the page: no space before; a sink lowers the frame.
                if slot == 0 and style.sink > 0:
                    self.sunk = style.sink
                    self.y += style.sink
            elif slot == 0:
                self.y += self.pending_after + style.space_before
            self.y += unit.leadings[slot]
            self.empty = False
            baselines.append(self.y)
        if start + count >= len(unit.leadings):
            self.pending_after = style.space_after
        return baselines

    def fits(self, baseline: float) -> bool:
        """True if a line with this baseline is inside the frame."""
        return baseline <= self.bottom + FIT_TOLERANCE

    def copy(self) -> "_Cursor":
        """Return an independent copy, for trying things out."""
        return replace(self)


class _PageBuilder:
    """Fills one page."""

    def __init__(self, index: int, geometry: PageGeometry, stylesheet: StyleSheet) -> None:
        """Start an empty page at position ``index`` of the book."""
        is_recto = geometry.is_recto(index)
        frame = geometry.frame(is_recto)
        self.page = PageLayout(
            index=index, label="", is_recto=is_recto, width=geometry.width, height=geometry.height, frame=frame
        )
        self.cursor = _Cursor(y=frame.y, bottom=frame.bottom)
        self._stylesheet = stylesheet
        self._frame_lowered = False

    @property
    def empty(self) -> bool:
        """True while nothing has been placed on the page."""
        return self.cursor.empty

    def count_fit(self, unit: _Unit, start: int) -> int:
        """Return how many line slots of ``unit``, from ``start``, fit on the page."""
        probe = self.cursor.copy()
        count = 0
        for slot in range(start, len(unit.leadings)):
            if not probe.fits(probe.advance(unit, slot, 1)[0]):
                break
            count += 1
        return count

    def place(self, unit: _Unit, start: int, count: int) -> None:
        """Put ``count`` line slots of ``unit`` on the page."""
        baselines = self.cursor.advance(unit, start, count)
        if self.cursor.sunk and not self._frame_lowered:
            # First placement on a sunk page: record the lowered frame.
            frame = self.page.frame
            self.page.frame = Rect(frame.x, frame.y + self.cursor.sunk, frame.width, frame.height - self.cursor.sunk)
            self._frame_lowered = True
        frame = self.page.frame
        for offset, baseline in enumerate(baselines):
            if unit.is_rule:
                self._draw_rule(unit, baseline)
                continue
            line_index = start + offset
            self.page.lines.append(
                PlacedLine(
                    line=unit.composed.lines[line_index],
                    x=frame.x,
                    baseline=baseline,
                    block_index=unit.composed.index,
                    line_index=line_index,
                )
            )

    def _draw_rule(self, unit: _Unit, baseline: float) -> None:
        """Add the short centred line of a thematic break."""
        rule = self._stylesheet.rule
        if rule.kind != "line":
            return
        frame = self.page.frame
        length = rule.length * frame.width
        left = frame.x + (frame.width - length) / 2.0
        y = baseline - RULE_RAISE_EM * unit.style.char.size
        self.page.rules.append(RuleSegment(left, y, left + length, y, weight=rule.weight))


class Paginator:
    """Distributes composed blocks over pages."""

    def __init__(self, geometry: PageGeometry, stylesheet: StyleSheet) -> None:
        """Paginate for the given page geometry and styles."""
        self.geometry = geometry
        self.stylesheet = stylesheet

    def paginate(self, blocks: Sequence[ComposedBlock]) -> list[PageLayout]:
        """Return the pages holding every line of ``blocks`` (at least one page)."""
        units = self._units(blocks)
        pages: list[PageLayout] = []
        builder = self._new_page(pages)
        for index, unit in enumerate(units):
            if unit.style.starts_page and not builder.empty:
                builder = self._new_page(pages)
            if not builder.empty and not self._kept_together(units, index, builder.cursor):
                builder = self._new_page(pages)
            start, total = 0, len(unit.leadings)
            while start < total:
                take = self._lines_to_take(unit, start, builder)
                if take == 0:
                    builder = self._new_page(pages)
                    continue
                builder.place(unit, start, take)
                start += take
                if start < total:
                    builder = self._new_page(pages)
        return pages

    # ------------------------------------------------------------------ internal

    def _new_page(self, pages: list[PageLayout]) -> _PageBuilder:
        """Append an empty page and return its builder."""
        builder = _PageBuilder(len(pages), self.geometry, self.stylesheet)
        pages.append(builder.page)
        return builder

    @staticmethod
    def _units(blocks: Sequence[ComposedBlock]) -> list[_Unit]:
        """Turn blocks into units, dropping blocks that take no room."""
        units: list[_Unit] = []
        for composed in blocks:
            if composed.block.role is BlockRole.RULE:
                units.append(_Unit(composed, [composed.style.leading], is_rule=True))
            elif composed.lines:
                units.append(_Unit(composed, [line.leading for line in composed.lines]))
        return units

    @staticmethod
    def _lines_to_take(unit: _Unit, start: int, builder: _PageBuilder) -> int:
        """Decide how many line slots of ``unit`` go on the current page.

        0 means: start a new page first.  On an empty page the answer is
        never 0, which guarantees progress.
        """
        remaining = len(unit.leadings) - start
        fit = builder.count_fit(unit, start)
        if fit >= remaining:
            return remaining
        take = fit
        if unit.splittable:
            # Widows: leave enough lines for the next page.
            take = min(take, remaining - unit.style.widows)
            # Orphans: the first part of a paragraph must not be too short.
            if start == 0 and take < unit.style.orphans:
                take = 0
        else:
            take = 0
        if take > 0:
            return take
        if not builder.empty:
            return 0
        # A fresh page and the rules still cannot be met: relax them.
        return max(1, min(fit, remaining))

    @staticmethod
    def _kept_together(units: Sequence[_Unit], index: int, cursor: _Cursor) -> bool:
        """True if ``units[index]`` and what it must stay with fit on the page.

        A block with ``keep_with_next`` must end on the same page as the
        first lines of the following block; chains of such blocks (a heading,
        a rule, then a paragraph) are followed to their end.
        """
        unit = units[index]
        if unit.style.keep_with_next <= 0:
            return True
        probe = cursor.copy()
        position = index
        while True:
            unit = units[position]
            keep = unit.style.keep_with_next
            if not all(probe.fits(y) for y in probe.advance(unit, 0, len(unit.leadings))):
                return False
            following = units[position + 1] if position + 1 < len(units) else None
            if keep <= 0 or following is None or following.style.starts_page:
                return True
            if following.style.keep_with_next > 0:
                position += 1
                continue
            lines = len(following.leadings)
            needed = min(lines, max(keep, following.style.orphans)) if following.splittable else lines
            return all(probe.fits(y) for y in probe.advance(following, 0, needed))
