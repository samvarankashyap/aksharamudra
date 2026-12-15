"""Tests of :class:`aksharamudra.document.offsets.OffsetMap`."""

from __future__ import annotations

import pytest

from aksharamudra.document.offsets import OffsetMap

OLD = "రెండో పేరా లో బలమైన మాట ఉంది."


def test_unchanged_text_maps_onto_itself() -> None:
    offsets = OffsetMap(OLD, OLD)
    assert offsets.kept(3, 9) == [(3, 9)]
    assert offsets.kept_within(0, len(OLD)) == len(OLD)


def test_text_added_in_front_moves_everything_along() -> None:
    front = "ముందు మాట. "
    offsets = OffsetMap(OLD, front + OLD)
    assert offsets.kept(0, 5) == [(len(front), len(front) + 5)]
    assert offsets.kept_within(0, len(front)) == 0


def test_text_added_at_the_end_moves_nothing() -> None:
    offsets = OffsetMap(OLD, OLD + " ఇంకా కొంత.")
    assert offsets.kept(0, len(OLD)) == [(0, len(OLD))]


def test_a_stretch_with_text_inserted_inside_comes_back_in_two_parts() -> None:
    new = OLD.replace("బలమైన మాట", "బలమైన తీయని మాట")
    start, end = OLD.index("బలమైన"), OLD.index("మాట") + 3
    parts = OffsetMap(OLD, new).kept(start, end)
    assert len(parts) == 2
    assert new[parts[0][0]:parts[-1][1]] == "బలమైన తీయని మాట"


def test_deleted_text_is_not_kept() -> None:
    start = OLD.index("బలమైన ")
    new = OLD.replace("బలమైన ", "")
    assert OffsetMap(OLD, new).kept(start, start + len("బలమైన")) == []


def test_retyped_text_is_not_kept() -> None:
    start = OLD.index("బలమైన")
    new = OLD.replace("బలమైన", "మెత్తని")
    assert OffsetMap(OLD, new).kept(start, start + len("బలమైన")) == []


def test_a_break_put_into_the_text_splits_a_stretch() -> None:
    new = OLD.replace(" బలమైన", "\nబలమైన")
    assert [new[low:high] for low, high in OffsetMap(OLD, new).kept(0, len(OLD))] == ["రెండో పేరా లో", "బలమైన మాట ఉంది."]


def test_two_edits_in_one_go_keep_what_lies_between() -> None:
    new = "మొదట " + OLD.replace("ఉంది.", "ఉన్నది!")
    start = OLD.index("బలమైన")
    (part,) = OffsetMap(OLD, new).kept(start, start + len("బలమైన"))
    assert new[part[0]:part[1]] == "బలమైన"


@pytest.mark.parametrize("old, new", [("", ""), ("", "కొత్త"), ("పాత", ""), ("క", "క"), ("కక", "క"), ("క", "కక")])
def test_empty_and_tiny_texts(old: str, new: str) -> None:
    offsets = OffsetMap(old, new)
    kept = offsets.kept(0, len(old))
    assert sum(high - low for low, high in kept) <= min(len(old), len(new))
    assert all(0 <= low < high <= len(new) for low, high in kept)


def test_runs_never_overlap() -> None:
    old = "రామ వచ్చాడు. రామ నవ్వాడు. రామ వెళ్ళాడు."
    new = "రామ నవ్వాడు. రామ రామ వచ్చాడు. వెళ్ళాడు రామ."
    runs = OffsetMap(old, new).runs
    assert all(a[0] + a[2] <= b[0] and a[1] + a[2] <= b[1] for a, b in zip(runs, runs[1:]))


def test_a_very_long_rewritten_middle_is_not_compared() -> None:
    old = "క" + "అ" * 3000 + "గ"
    new = "క" + "ఇ" * 3000 + "గ"
    assert OffsetMap(old, new).runs == [(0, 0, 1), (3001, 3001, 1)]
