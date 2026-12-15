"""Tests for the line-breaking algorithms (pure numbers, no fonts involved)."""

from __future__ import annotations

import random

import pytest

from aksharamudra.layout.linebreak import (
    FORCED,
    NEVER,
    Box,
    BrokenLine,
    Glue,
    GreedyLineBreaker,
    OptimalLineBreaker,
    Penalty,
    is_forced,
    is_legal_break,
    make_line_breaker,
    next_line_start,
)

SPACE = Glue(width=4.0, stretch=2.0, shrink=1.0)
END = Penalty(cost=FORCED)


def words(*widths: float) -> list:
    """Build a paragraph of word boxes separated by stretchable spaces."""
    items: list = []
    for i, width in enumerate(widths):
        if i:
            items.append(SPACE)
        items.append(Box(width, atom=i))
    items.append(END)
    return items


def set_width(items: list, line: BrokenLine) -> float:
    """Width of ``line`` as it would be set (glue flexed by the line's ratio)."""
    total = 0.0
    for item in items[line.start : line.end]:
        if isinstance(item, Box):
            total += item.width
        elif isinstance(item, Glue):
            flex = item.stretch if line.ratio > 0 else item.shrink
            total += item.width + line.ratio * flex
    end = items[line.end]
    if isinstance(end, Penalty):
        total += end.width
    return total


def check_invariants(items: list, lines: list[BrokenLine], width) -> None:
    """Assert the structural guarantees every breaker must give."""
    assert lines, "a non-empty paragraph gives at least one line"
    assert lines[0].start == 0
    assert lines[-1].end == len(items) - 1, "the last line ends at the final forced penalty"
    for number, line in enumerate(lines):
        assert line.start <= line.end
        assert is_legal_break(items, line.end)
        if number + 1 < len(lines):
            assert lines[number + 1].start == next_line_start(items, line.end)
        if not line.overfull:
            assert line.ratio >= -1.0 - 1e-9
            assert set_width(items, line) <= width(number) + 1e-6
    # No box is lost or set twice.
    boxes_set = [i for line in lines for i in range(line.start, line.end) if isinstance(items[i], Box)]
    assert boxes_set == [i for i, item in enumerate(items) if isinstance(item, Box)]


BREAKERS = [
    pytest.param(lambda: GreedyLineBreaker(), id="greedy"),
    pytest.param(lambda: OptimalLineBreaker(), id="optimal"),
    pytest.param(lambda: GreedyLineBreaker(ragged=True), id="greedy-ragged"),
    pytest.param(lambda: OptimalLineBreaker(ragged=True), id="optimal-ragged"),
]


@pytest.mark.parametrize("make", BREAKERS)
def test_empty_item_list_gives_no_lines(make):
    assert make().break_lines([], lambda n: 100.0) == []


@pytest.mark.parametrize("make", BREAKERS)
def test_single_line_paragraph(make):
    items = words(10, 10, 10)
    lines = make().break_lines(items, lambda n: 100.0)
    assert len(lines) == 1
    assert lines[0].ratio == 0.0, "a last line is set at natural width"
    check_invariants(items, lines, lambda n: 100.0)


@pytest.mark.parametrize("make", BREAKERS)
def test_wraps_and_keeps_every_word(make):
    items = words(*[12.0] * 30)
    width = lambda n: 60.0
    lines = make().break_lines(items, width)
    assert len(lines) > 5
    check_invariants(items, lines, width)


def test_justified_lines_reach_the_measure():
    items = words(*[11.0, 13.0, 9.0, 14.0, 10.0, 12.0] * 6)
    width = lambda n: 62.0
    lines = OptimalLineBreaker().break_lines(items, width)
    for number, line in enumerate(lines[:-1]):
        assert set_width(items, line) == pytest.approx(62.0, abs=1e-6)


def test_first_line_indent_narrows_only_the_first_line():
    items = words(*[10.0] * 12)
    width = lambda n: 30.0 if n == 0 else 58.0
    for breaker in (GreedyLineBreaker(), OptimalLineBreaker()):
        lines = breaker.break_lines(items, width)
        check_invariants(items, lines, width)
        first_boxes = sum(isinstance(i, Box) for i in items[lines[0].start : lines[0].end])
        second_boxes = sum(isinstance(i, Box) for i in items[lines[1].start : lines[1].end])
        assert first_boxes < second_boxes


@pytest.mark.parametrize("make", BREAKERS)
def test_forced_break_ends_the_line(make):
    items = [Box(10, 0), SPACE, Box(10, 1), Penalty(cost=FORCED), Box(10, 2), SPACE, Box(10, 3), END]
    lines = make().break_lines(items, lambda n: 200.0)
    assert [(line.start, line.end) for line in lines] == [(0, 3), (4, 7)]
    assert all(line.ratio == 0.0 for line in lines)


@pytest.mark.parametrize("make", BREAKERS)
def test_two_forced_breaks_make_an_empty_line(make):
    items = [Box(10, 0), Penalty(cost=FORCED), Penalty(cost=FORCED), Box(10, 1), END]
    lines = make().break_lines(items, lambda n: 200.0)
    assert [(line.start, line.end) for line in lines] == [(0, 1), (2, 2), (3, 4)]


@pytest.mark.parametrize("make", BREAKERS)
def test_unbreakable_box_wider_than_the_line_is_overfull_not_fatal(make):
    items = words(10, 300, 10, 10)
    lines = make().break_lines(items, lambda n: 50.0)
    assert any(line.overfull for line in lines)
    assert lines[-1].end == len(items) - 1
    boxes_set = [i for line in lines for i in range(line.start, line.end) if isinstance(items[i], Box)]
    assert len(boxes_set) == 4


def test_nonbreakable_glue_is_never_a_break():
    # One long "word" of 12 aksharas joined by unbreakable glue, then a space.
    items: list = []
    for i in range(12):
        if i:
            items.append(Glue(width=1.0, breakable=False))
        items.append(Box(8.0, atom=i))
    items += [SPACE, Box(8.0, atom=12), END]
    for breaker in (GreedyLineBreaker(), OptimalLineBreaker()):
        lines = breaker.break_lines(items, lambda n: 60.0)
        for line in lines:
            end = items[line.end]
            assert not (isinstance(end, Glue) and not end.breakable)


def test_word_division_penalty_allows_break_and_adds_hyphen_width():
    # The same long word, now divisible between aksharas with a 3pt hyphen.
    items: list = []
    for i in range(12):
        if i:
            items.append(Penalty(cost=50.0, width=3.0, flagged=True))
            items.append(Glue(width=1.0, breakable=False))
        items.append(Box(8.0, atom=i))
    items.append(END)
    width = lambda n: 60.0
    for breaker in (GreedyLineBreaker(), OptimalLineBreaker()):
        lines = breaker.break_lines(items, width)
        assert len(lines) == 2
        assert isinstance(items[lines[0].end], Penalty) and items[lines[0].end].flagged
        check_invariants(items, lines, width)
        # The second line starts at a box: the gap after the hyphen is discarded.
        assert isinstance(items[lines[1].start], Box)


def test_never_penalty_is_not_a_break():
    items = [Box(30, 0), Penalty(cost=NEVER), Box(30, 1), SPACE, Box(30, 2), END]
    for breaker in (GreedyLineBreaker(), OptimalLineBreaker()):
        lines = breaker.break_lines(items, lambda n: 70.0)
        assert all(not (isinstance(items[l.end], Penalty) and items[l.end].cost >= NEVER) for l in lines)


def reference_demerits(items: list, lines: list[BrokenLine], width, tolerance: float) -> float | None:
    """Score a set of lines with TeX's demerits formula, independently of the breaker.

    Returns ``None`` if any line is infeasible (too tight, or looser than ``tolerance``).
    """
    total, previous_fitness, previous_flagged = 0.0, 1, False
    for number, line in enumerate(lines):
        end = items[line.end]
        natural = sum(i.width for i in items[line.start : line.end] if isinstance(i, (Box, Glue)))
        stretch = sum(i.stretch for i in items[line.start : line.end] if isinstance(i, Glue))
        shrink = sum(i.shrink for i in items[line.start : line.end] if isinstance(i, Glue))
        cost = end.cost if isinstance(end, Penalty) else 0.0
        if isinstance(end, Penalty):
            natural += end.width
        forced = cost <= FORCED
        target = width(number)
        if forced and natural <= target + 1e-6:
            ratio = 0.0
        elif natural < target - 1e-6:
            ratio = (target - natural) / stretch if stretch > 0 else float("inf")
        elif natural > target + 1e-6:
            ratio = (target - natural) / shrink if shrink > 0 else float("-inf")
        else:
            ratio = 0.0
        if ratio < -1.0 or ratio > tolerance:
            return None
        demerits = (10.0 + min(100.0 * abs(ratio) ** 3, 10000.0)) ** 2
        if cost >= 0:
            demerits += cost * cost
        elif not forced:
            demerits -= cost * cost
        flagged = isinstance(end, Penalty) and end.flagged
        if flagged and previous_flagged:
            demerits += 10000.0
        fitness = 0 if ratio < -0.5 else 1 if ratio <= 0.5 else 2 if ratio <= 1.0 else 3
        if abs(fitness - previous_fitness) > 1:
            demerits += 10000.0
        total += demerits
        previous_fitness, previous_flagged = fitness, flagged
    return total


def all_breakings(items: list):
    """Yield every structurally valid way of breaking ``items`` into lines."""
    from itertools import combinations

    optional = [i for i in range(len(items)) if is_legal_break(items, i) and not is_forced(items[i])]
    forced = [i for i in range(len(items)) if is_forced(items[i])]
    for size in range(len(optional) + 1):
        for chosen in combinations(optional, size):
            lines, start, valid = [], 0, True
            for position in sorted((*chosen, *forced)):
                if position < start or (position == start and not is_forced(items[position])):
                    valid = False  # the break lies in a discarded stretch, or makes an empty line
                    break
                lines.append(BrokenLine(start=start, end=position, ratio=0.0))
                start = next_line_start(items, position)
            if valid:
                yield lines


@pytest.mark.parametrize("seed", range(60))
def test_optimal_breaker_matches_exhaustive_search(seed):
    """On small paragraphs the Knuth-Plass result has exactly the minimum demerits."""
    rng = random.Random(1000 + seed)
    items: list = []
    for word in range(rng.randint(3, 8)):
        if word:
            items.append(Glue(width=4.0, stretch=rng.choice([1.0, 2.0, 3.0]), shrink=rng.choice([0.5, 1.0])))
        for akshara in range(rng.randint(1, 3)):
            if akshara:
                if rng.random() < 0.6:
                    items.append(Penalty(cost=rng.choice([0.0, 50.0, 200.0]), width=3.0, flagged=True))
                items.append(Glue(width=0.5, stretch=rng.choice([0.0, 0.4]), breakable=False))
            items.append(Box(rng.uniform(6.0, 22.0)))
    items.append(END)
    measure = rng.uniform(45.0, 110.0)
    indent = rng.choice([0.0, 12.0])
    width = lambda n: measure - (indent if n == 0 else 0.0)
    tolerance = rng.choice([1.0, 2.0, 5.0])

    scores = [reference_demerits(items, lines, width, tolerance) for lines in all_breakings(items)]
    feasible = [score for score in scores if score is not None]
    chosen = OptimalLineBreaker(tolerance).break_lines(items, width)
    check_invariants(items, chosen, width)
    if feasible:
        assert reference_demerits(items, chosen, width, tolerance) == pytest.approx(min(feasible), rel=1e-9)


def test_optimal_is_never_worse_than_greedy():
    """Whenever greedy's answer is acceptable, the optimal answer scores at least as well."""
    comparable = improved = 0
    for seed in range(200):
        rng = random.Random(5000 + seed)
        items = words(*[rng.uniform(8.0, 34.0) for _ in range(rng.randint(12, 60))])
        width = lambda n: 220.0
        greedy_score = reference_demerits(items, GreedyLineBreaker().break_lines(items, width), width, 4.0)
        optimal_score = reference_demerits(items, OptimalLineBreaker(4.0).break_lines(items, width), width, 4.0)
        if greedy_score is None:
            continue  # greedy made a line looser than the tolerance: nothing to compare
        comparable += 1
        assert optimal_score is not None and optimal_score <= greedy_score * (1 + 1e-9)
        improved += optimal_score < greedy_score * 0.999
    assert comparable > 100, "the test data should mostly be settable by greedy"
    assert improved > comparable / 4, "optimal breaking should beat greedy on a good share of paragraphs"


def test_ragged_optimal_balances_a_centred_heading():
    # Four equal words on a measure that holds three: balanced is 2 + 2, greedy is 3 + 1.
    items = words(30, 30, 30, 30)
    width = lambda n: 105.0
    greedy = GreedyLineBreaker(ragged=True).break_lines(items, width)
    balanced = OptimalLineBreaker(ragged=True, balance_last=True, ragged_stretch=50).break_lines(items, width)
    count = lambda line: sum(isinstance(i, Box) for i in items[line.start : line.end])
    assert [count(line) for line in greedy] == [3, 1]
    assert [count(line) for line in balanced] == [2, 2]
    assert all(line.ratio == 0.0 for line in balanced), "ragged lines are never stretched"


def test_ragged_text_is_never_shrunk():
    items = words(*[10.0] * 20)
    lines = OptimalLineBreaker(ragged=True).break_lines(items, lambda n: 55.0)
    for line in lines:
        natural = sum(i.width for i in items[line.start : line.end] if isinstance(i, (Box, Glue)))
        assert natural <= 55.0 + 1e-6


def test_factory_selects_algorithm():
    assert isinstance(make_line_breaker("greedy"), GreedyLineBreaker)
    assert isinstance(make_line_breaker("optimal"), OptimalLineBreaker)
    assert make_line_breaker("optimal", ragged=True).ragged


@pytest.mark.parametrize("seed", range(40))
@pytest.mark.parametrize("make", BREAKERS)
def test_random_paragraphs_keep_invariants(make, seed):
    """Fuzz: random words, divisions, forced breaks and measures never break the guarantees."""
    rng = random.Random(seed)
    items: list = []
    atom = 0
    for _ in range(rng.randint(1, 60)):
        for a in range(rng.randint(1, 7)):  # aksharas of one word
            if a:
                if rng.random() < 0.5:
                    items.append(Penalty(cost=rng.choice([0.0, 50.0, 500.0]), width=rng.choice([0.0, 3.0]), flagged=True))
                items.append(Glue(width=rng.choice([0.0, 0.5]), stretch=rng.choice([0.0, 0.3]), breakable=False))
            items.append(Box(rng.uniform(3.0, 14.0), atom=atom))
            atom += 1
        roll = rng.random()
        if roll < 0.08:
            items.append(Penalty(cost=FORCED))
        else:
            items.append(Glue(width=4.0, stretch=rng.choice([0.0, 2.0]), shrink=rng.choice([0.0, 1.0])))
    # The composer never leaves a space before the final forced break.
    while items and isinstance(items[-1], (Glue, Penalty)):
        items.pop()
    items.append(END)
    measure = rng.uniform(40.0, 260.0)
    width = lambda n: measure - (10.0 if n == 0 else 0.0)
    lines = make().break_lines(items, width)
    check_invariants(items, lines, width)
