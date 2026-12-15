"""Line breaking: choosing where each line of a paragraph ends.

The paragraph composer describes a paragraph as a flat list of three kinds of
item, the model introduced by Knuth and Plass for TeX:

:class:`Box`
    something of fixed width that cannot be broken: an akshara, a
    punctuation mark, a tab.
:class:`Glue`
    flexible space with a natural width that may *stretch* or *shrink* when
    a line is justified: the space between words, and (when the user allows
    it) the gap between two aksharas.
:class:`Penalty`
    a place where a line may end that is not a space, with a cost.  A word
    division between two aksharas is a penalty whose ``width`` is the width
    of the hyphen that appears if the break is taken.  A forced line break
    is a penalty with cost :data:`FORCED`.

A line may end at a glue that directly follows a box and is ``breakable``,
or at a penalty whose cost is below :data:`NEVER`.  Glue and penalties at
the start of the next line are discarded.

Two strategies implement :class:`LineBreaker`:

* :class:`GreedyLineBreaker` fills each line as full as it can and moves on
  (what a word processor or web browser does).
* :class:`OptimalLineBreaker` is the Knuth-Plass "total fit" algorithm.  It
  considers every way of breaking the whole paragraph and picks the one with
  the most even spacing, like InDesign's Paragraph Composer.

Both return a list of :class:`BrokenLine`.  This module works purely on
numbers; it knows nothing about fonts or glyphs.

Rules the caller (the paragraph composer) must follow:

* the item list ends with a forced penalty;
* spaces directly before a forced break are left out of the item list
  (otherwise the line could be broken at that space, leaving an empty line);
* only the first line may have a different width from the others.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Callable, Sequence, Union

#: Penalty cost meaning "never break here".
NEVER: float = 10000.0
#: Penalty cost meaning "the line must end here".
FORCED: float = -10000.0
#: Stretch that marks "filler" glue able to absorb any amount of space.
#: Large but finite, because the algorithm subtracts running totals and
#: ``inf - inf`` is undefined.
FILL: float = 1.0e6
#: Tolerance for floating-point comparisons of widths, in points.
_EPSILON: float = 1.0e-6
#: Demerits charged for a line that cannot be made to fit.  Far above
#: anything a loose line can cost, so text only sticks out as a last resort.
_OVERFULL_DEMERITS: float = 1.0e18
#: Badness of a justified line is capped here, as in TeX ("infinitely bad").
_MAX_BADNESS: float = 10000.0
#: The cap used when a paragraph has to be set outside the tolerance.  It is
#: much higher so that, of two lines that are both too loose, the less loose
#: one still wins (a ratio of about 46 reaches this cap).
_MAX_RESCUE_BADNESS: float = 1.0e7


@dataclass(frozen=True, slots=True)
class Box:
    """Unbreakable content of fixed width."""

    width: float
    #: Index of the atom this box stands for, or -1.
    atom: int = -1


@dataclass(frozen=True, slots=True)
class Glue:
    """Flexible space."""

    width: float
    #: How much wider the glue may get (at adjustment ratio 1).
    stretch: float = 0.0
    #: How much narrower the glue may get (at adjustment ratio -1).
    shrink: float = 0.0
    #: False for glue a line must not end at (the gap between two aksharas
    #: of one word, a non-breaking space).
    breakable: bool = True
    #: Index of the space atom this glue stands for, or -1.
    atom: int = -1


@dataclass(frozen=True, slots=True)
class Penalty:
    """A possible break that is not a space."""

    #: Cost of breaking here; :data:`FORCED` forces a break, :data:`NEVER` forbids it.
    cost: float = 0.0
    #: Width added to the line if the break is taken (a hyphen), else 0.
    width: float = 0.0
    #: Flagged breaks (word divisions) are discouraged on consecutive lines.
    flagged: bool = False


Item = Union[Box, Glue, Penalty]

#: Maps a 0-based line number to the width available to that line.
LineWidth = Callable[[int], float]


@dataclass(frozen=True, slots=True)
class BrokenLine:
    """One line chosen by a line breaker."""

    #: Index of the first item on the line.
    start: int
    #: Index of the item the line ends at.  ``items[start:end]`` is the
    #: line's content; if ``items[end]`` is a penalty with a width (a word
    #: division), that width (the hyphen) also belongs to the line.
    end: int
    #: Adjustment ratio: every glue on the line is set to
    #: ``width + ratio * stretch`` (ratio > 0) or ``width + ratio * shrink``
    #: (ratio < 0).  0 means natural spacing.
    ratio: float
    #: True if the content does not fit even with all glue fully shrunk.
    overfull: bool = False


def is_forced(item: Item) -> bool:
    """True if ``item`` is a penalty that forces a line break."""
    return isinstance(item, Penalty) and item.cost <= FORCED


def is_legal_break(items: Sequence[Item], index: int) -> bool:
    """True if a line may end at ``items[index]``."""
    item = items[index]
    if isinstance(item, Penalty):
        return item.cost < NEVER
    if isinstance(item, Glue):
        return item.breakable and index > 0 and isinstance(items[index - 1], Box)
    return False


def next_line_start(items: Sequence[Item], break_index: int) -> int:
    """Return the index of the first item of the line after a break.

    Glue and penalties directly after a break are discarded, as is the glue
    the break was made at.  A forced break is never discarded, so two forced
    breaks in a row produce an empty line.
    """
    index = break_index if isinstance(items[break_index], Glue) else break_index + 1
    while index < len(items):
        item = items[index]
        if isinstance(item, Box) or (is_forced(item) and index > break_index):
            break
        index += 1
    return index


class _Totals:
    """Running totals of width, stretch and shrink before every item."""

    def __init__(self, items: Sequence[Item]) -> None:
        width, stretch, shrink = [0.0], [0.0], [0.0]
        for item in items:
            if isinstance(item, Box):
                width.append(width[-1] + item.width)
                stretch.append(stretch[-1])
                shrink.append(shrink[-1])
            elif isinstance(item, Glue):
                width.append(width[-1] + item.width)
                stretch.append(stretch[-1] + item.stretch)
                shrink.append(shrink[-1] + item.shrink)
            else:  # a penalty takes no room unless the line breaks at it
                width.append(width[-1])
                stretch.append(stretch[-1])
                shrink.append(shrink[-1])
        self.width, self.stretch, self.shrink = width, stretch, shrink

    def measure(self, items: Sequence[Item], start: int, end: int) -> tuple[float, float, float]:
        """Return natural width, stretch and shrink of ``items[start:end]`` broken at ``end``."""
        item = items[end]
        natural = self.width[end] - self.width[start]
        if isinstance(item, Penalty):
            natural += item.width
        return natural, self.stretch[end] - self.stretch[start], self.shrink[end] - self.shrink[start]


def adjustment_ratio(natural: float, stretch: float, shrink: float, target: float) -> float:
    """Return the ratio by which glue must flex for ``natural`` to become ``target``.

    A positive result means the line must stretch, a negative one that it
    must shrink; below -1 the content cannot fit.  ``float("inf")`` means the
    line is short and has nothing to stretch.  A line containing filler glue
    (stretch of :data:`FILL`) is simply set at its natural width: ratio 0.
    """
    if natural < target - _EPSILON:
        if stretch >= FILL / 2:
            return 0.0
        return (target - natural) / stretch if stretch > 0 else float("inf")
    if natural > target + _EPSILON:
        return (target - natural) / shrink if shrink > 0 else float("-inf")
    return 0.0


class LineBreaker(ABC):
    """Strategy interface: turns a list of items into lines."""

    #: True when the breaker sets unjustified (ragged) text.
    ragged: bool = False

    @abstractmethod
    def break_lines(self, items: Sequence[Item], line_width: LineWidth) -> list[BrokenLine]:
        """Break ``items`` into lines.

        ``items`` must end with a forced penalty.  ``line_width`` gives the
        width of each line by number; only line 0 may differ from the rest
        (a first-line indent).  An empty item list gives no lines.
        """

    def _ratio(
        self, natural: float, stretch: float, shrink: float, target: float, forced: bool
    ) -> float:
        """Adjustment ratio of a justified line; a line ending in a forced
        break that fits is left at its natural width."""
        if forced and natural <= target + _EPSILON:
            return 0.0
        return adjustment_ratio(natural, stretch, shrink, target)


class GreedyLineBreaker(LineBreaker):
    """First-fit line breaking: each line takes as much as fits."""

    def __init__(self, *, ragged: bool = False) -> None:
        """``ragged`` sets unjustified text: lines are never shrunk to fit more."""
        self.ragged = ragged

    def break_lines(self, items: Sequence[Item], line_width: LineWidth) -> list[BrokenLine]:
        """Fill each line with as much as fits, then start the next one."""
        if not items:
            return []
        totals = _Totals(items)
        lines: list[BrokenLine] = []
        start = 0  # first item of the line being filled
        last_fit: int | None = None  # the latest break at which that line fits
        index = 0
        while index < len(items):
            if index < start or not is_legal_break(items, index):
                index += 1
                continue
            forced = is_forced(items[index])
            natural, _, shrink = totals.measure(items, start, index)
            fits = natural - (0.0 if self.ragged else shrink) <= line_width(len(lines)) + _EPSILON

            if fits and not forced:
                last_fit = index
                index += 1
            elif fits or last_fit is None:
                # Either a forced break that fits, or a single unbreakable
                # stretch wider than the line (it sticks out): end the line here.
                start = self._emit(items, totals, lines, start, index, line_width)
                last_fit = None
                index += 1
            else:
                # Does not fit: end the line at the last good break, then look
                # at this same break again against the new, emptier line.
                start = self._emit(items, totals, lines, start, last_fit, line_width)
                last_fit = None
        return lines

    def _emit(
        self,
        items: Sequence[Item],
        totals: _Totals,
        lines: list[BrokenLine],
        start: int,
        end: int,
        line_width: LineWidth,
    ) -> int:
        """Append the line ``items[start:end]`` and return where the next line starts."""
        target = line_width(len(lines))
        natural, stretch, shrink = totals.measure(items, start, end)
        if self.ragged:
            ratio, overfull = 0.0, natural > target + _EPSILON
        else:
            ratio = self._ratio(natural, stretch, shrink, target, is_forced(items[end]))
            overfull = ratio < -1.0
            if overfull:
                ratio = -1.0
            elif ratio == float("inf"):
                ratio = 0.0  # nothing to stretch: leave the line short
        lines.append(BrokenLine(start=start, end=end, ratio=ratio, overfull=overfull))
        return next_line_start(items, end)


@dataclass(slots=True)
class _Node:
    """A feasible break under consideration by the optimal breaker."""

    position: int  # item index of the break (-1 for the start of the paragraph)
    line: int  # number of lines ending at this break
    fitness: int  # tightness class of the line ending here (0 tight ... 3 very loose)
    start: int  # index of the first item of the next line
    demerits: float  # total demerits of the best way to get here
    ratio: float  # adjustment ratio of the line ending here
    flagged: bool  # whether this break is a word division
    forced: bool  # whether this break is a forced one (or the paragraph start)
    overfull: bool
    previous: "_Node | None"


class OptimalLineBreaker(LineBreaker):
    """Knuth-Plass total-fit line breaking.

    The algorithm walks through the legal breaks keeping a list of *active
    nodes*: breaks that could still be the start of a later line.  For every
    new break it measures the line from each active node, scores it in
    *demerits* (badness of the spacing, plus the cost of the break, plus
    extras for two word divisions in a row and for a tight line next to a
    loose one), and keeps the cheapest route to it.  The answer is the
    cheapest route to the paragraph's final forced break.
    """

    def __init__(
        self,
        tolerance: float = 2.0,
        *,
        ragged: bool = False,
        ragged_stretch: float = 36.0,
        balance_last: bool = False,
        line_penalty: float = 10.0,
        flagged_demerits: float = 10000.0,
        fitness_demerits: float = 10000.0,
    ) -> None:
        """Configure the breaker.

        ``tolerance``
            largest adjustment ratio a line may have in the first attempt
            (1 = the full allowed stretch).  If no solution exists the
            paragraph is retried without a limit, so a result is guaranteed.
        ``ragged``
            set unjustified text.  Lines are not stretched; instead each
            line's shortfall is scored against ``ragged_stretch`` (points of
            acceptable raggedness), which evens out the line lengths.
        ``balance_last``
            in ragged mode, score the last line (and lines before forced
            breaks) too.  Used for centred headings, where a long first line
            over a one-word second line looks wrong.
        ``line_penalty``, ``flagged_demerits``, ``fitness_demerits``
            TeX's ``\\linepenalty``, ``\\doublehyphendemerits`` and
            ``\\adjdemerits``.
        """
        self.tolerance = tolerance
        self.ragged = ragged
        self.ragged_stretch = ragged_stretch
        self.balance_last = balance_last
        self.line_penalty = line_penalty
        self.flagged_demerits = flagged_demerits
        self.fitness_demerits = fitness_demerits

    def break_lines(self, items: Sequence[Item], line_width: LineWidth) -> list[BrokenLine]:
        """Choose the set of breaks with the fewest total demerits."""
        if not items:
            return []
        totals = _Totals(items)
        # First try within the tolerance; if the paragraph cannot be set that
        # way, accept any amount of stretch and, as a last resort, overfull lines.
        best = self._search(items, totals, line_width, self.tolerance, rescue=False)
        if best is None:
            best = self._search(items, totals, line_width, float("inf"), rescue=True)
        if best is None:  # cannot happen when the items end in a forced penalty
            return GreedyLineBreaker(ragged=self.ragged).break_lines(items, line_width)
        return self._collect(best)

    # ------------------------------------------------------------------ internals

    def _line_ratio(self, natural: float, stretch: float, shrink: float, target: float, forced: bool) -> float:
        """Return the adjustment ratio (or raggedness) of one candidate line."""
        if not self.ragged:
            return self._ratio(natural, stretch, shrink, target, forced)
        if natural > target + _EPSILON:
            return float("-inf")  # ragged text is never squeezed
        if forced and not self.balance_last:
            return 0.0  # the last line may be any length
        return (target - natural) / self.ragged_stretch if self.ragged_stretch > 0 else 0.0

    def _search(
        self, items: Sequence[Item], totals: _Totals, line_width: LineWidth, tolerance: float, rescue: bool
    ) -> _Node | None:
        """Run one pass and return the best final node, or ``None`` if stuck."""
        active: list[_Node] = [
            _Node(
                position=-1, line=0, fitness=1, start=0, demerits=0.0, ratio=0.0,
                flagged=False, forced=True, overfull=False, previous=None,
            )
        ]
        last = len(items) - 1
        if self.ragged:
            tolerance = float("inf")  # raggedness is scored, never rejected

        for index, item in enumerate(items):
            if not is_legal_break(items, index):
                continue
            if isinstance(item, Penalty):
                cost, flagged = item.cost, item.flagged
            else:
                cost, flagged = 0.0, False
            forced = cost <= FORCED

            # Best candidate per fitness class for a break at this item:
            # (total demerits, node the line starts from, ratio, overfull).
            best: list[tuple[float, _Node, float, bool] | None] = [None, None, None, None]
            survivors: list[_Node] = []
            doomed: _Node | None = None  # the last node dropped for being overfull

            for node in active:
                if node.start > index:
                    # This break lies in the stretch discarded after the
                    # node's own break; it cannot end a line from there.
                    survivors.append(node)
                    continue
                natural, stretch, shrink = totals.measure(items, node.start, index)
                ratio = self._line_ratio(natural, stretch, shrink, line_width(node.line), forced)
                if ratio < -1.0:
                    # Too much for one line from this node; no later break can
                    # work from it either.
                    doomed = node
                    continue
                if not forced:
                    survivors.append(node)
                if ratio > tolerance:
                    continue  # too loose to end a line here, but the node lives on
                if node.start == index and not node.forced:
                    continue  # an empty line is only made by two forced breaks

                worst = _MAX_RESCUE_BADNESS if rescue else _MAX_BADNESS
                if ratio == float("inf"):
                    # A short line with nothing to stretch (a single word) is
                    # the worst a line can be: any stretched line beats it.
                    badness = worst
                else:
                    badness = 100.0 * abs(ratio) ** 3
                    if not self.ragged:
                        badness = min(badness, worst)
                demerits = (self.line_penalty + badness) ** 2
                if cost >= 0:
                    demerits += cost * cost
                elif not forced:
                    demerits -= cost * cost
                if flagged and node.flagged:
                    demerits += self.flagged_demerits
                fitness = 0 if ratio < -0.5 else 1 if ratio <= 0.5 else 2 if ratio <= 1.0 else 3
                if abs(fitness - node.fitness) > 1:
                    demerits += self.fitness_demerits
                demerits += node.demerits
                current = best[fitness]
                if current is None or demerits < current[0]:
                    best[fitness] = (demerits, node, ratio, False)

            if rescue and not survivors and doomed is not None and all(entry is None for entry in best):
                # Nothing fits at all: an unbreakable stretch is wider than the
                # line.  Let it stick out so that the paragraph can continue.
                best[1] = (doomed.demerits + _OVERFULL_DEMERITS, doomed, -1.0, True)

            active = survivors
            start_after = next_line_start(items, index)
            for fitness, entry in enumerate(best):
                if entry is None:
                    continue
                demerits, node, ratio, overfull = entry
                if ratio == float("inf"):
                    ratio = 0.0  # a short line with nothing to stretch stays short
                active.append(
                    _Node(
                        position=index, line=node.line + 1, fitness=fitness, start=start_after,
                        demerits=demerits, ratio=ratio, flagged=flagged, forced=forced,
                        overfull=overfull, previous=node,
                    )
                )
            if not active:
                return None

        finals = [node for node in active if node.position == last]
        return min(finals, key=lambda node: node.demerits) if finals else None

    def _collect(self, final: _Node) -> list[BrokenLine]:
        """Follow the chain of nodes back from ``final`` and return the lines in order."""
        lines: list[BrokenLine] = []
        node = final
        while node.previous is not None:
            ratio = 0.0 if self.ragged else node.ratio
            lines.append(BrokenLine(start=node.previous.start, end=node.position, ratio=ratio, overfull=node.overfull))
            node = node.previous
        lines.reverse()
        return lines


def make_line_breaker(
    algorithm: str,
    *,
    ragged: bool = False,
    balance_last: bool = False,
    tolerance: float = 2.0,
    ragged_stretch: float = 36.0,
) -> LineBreaker:
    """Return the line breaker for a settings value (``"optimal"`` or ``"greedy"``)."""
    if algorithm == "greedy":
        return GreedyLineBreaker(ragged=ragged)
    return OptimalLineBreaker(tolerance, ragged=ragged, ragged_stretch=ragged_stretch, balance_last=balance_last)
