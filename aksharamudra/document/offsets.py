"""Where the characters of a text went when the text was edited.

Local formatting is stored as character positions inside a paragraph
(``start`` and ``end`` of a :class:`~aksharamudra.local.LocalChange`).  When
the paragraph is edited those positions are stale: text typed in front moves
everything along, a split sends the second half to another paragraph.
:class:`OffsetMap` compares the text before and after an edit and answers the
one question the rest of the code needs: *where are the characters that
survived?*

The comparison is deterministic and has no knowledge of language.  What the
two texts share at the start and at the end is matched first (an edit usually
touches one place, so this settles nearly everything and costs almost
nothing); only what lies between is compared with :mod:`difflib`.
"""

from __future__ import annotations

from difflib import SequenceMatcher

#: The middle parts are compared only while ``len(old) * len(new)`` stays
#: under this; beyond it the middle counts as retyped.  It keeps the time of
#: an edit bounded for a paragraph of any length.
_MAX_COMPARISON = 4_000_000
#: Shortest stretch of the middle part that counts as surviving.  A single
#: matching character between two retyped words is a coincidence (Telugu
#: text is full of viramas and spaces), not text that was kept.
_SHORTEST_MATCH = 2


class OffsetMap:
    """Maps positions in a text to positions in its edited form."""

    def __init__(self, old: str, new: str) -> None:
        """Compare ``old`` (before the edit) with ``new`` (after it)."""
        self.old_length = len(old)
        self.new_length = len(new)
        #: Stretches both texts share, as ``(old_start, new_start, length)``,
        #: ascending and without overlap in either text.
        self.runs: list[tuple[int, int, int]] = self._match(old, new)

    def kept(self, start: int, end: int) -> list[tuple[int, int]]:
        """Return where the surviving characters of ``old[start:end]`` are now.

        The answer is a list of ``(start, end)`` stretches of the new text,
        in order.  It is empty if nothing of the stretch survived the edit.
        """
        found: list[tuple[int, int]] = []
        for old_start, new_start, length in self.runs:
            low, high = max(old_start, start), min(old_start + length, end)
            if low < high:
                found.append((new_start + low - old_start, new_start + high - old_start))
        return found

    def kept_within(self, new_start: int, new_end: int) -> int:
        """Return how many characters of ``new[new_start:new_end]`` come from the old text."""
        total = 0
        for _, run_start, length in self.runs:
            total += max(0, min(run_start + length, new_end) - max(run_start, new_start))
        return total

    # ------------------------------------------------------------------ internal

    @staticmethod
    def _match(old: str, new: str) -> list[tuple[int, int, int]]:
        """Find the stretches the two texts share."""
        limit = min(len(old), len(new))
        head = 0
        while head < limit and old[head] == new[head]:
            head += 1
        tail = 0
        while tail < limit - head and old[len(old) - 1 - tail] == new[len(new) - 1 - tail]:
            tail += 1
        runs: list[tuple[int, int, int]] = []
        if head:
            runs.append((0, 0, head))
        old_middle, new_middle = old[head:len(old) - tail], new[head:len(new) - tail]
        if old_middle and new_middle and len(old_middle) * len(new_middle) <= _MAX_COMPARISON:
            matcher = SequenceMatcher(None, old_middle, new_middle, autojunk=False)
            for old_start, new_start, length in matcher.get_matching_blocks():
                if length >= _SHORTEST_MATCH:
                    runs.append((head + old_start, head + new_start, length))
        if tail:
            runs.append((len(old) - tail, len(new) - tail, tail))
        return runs
