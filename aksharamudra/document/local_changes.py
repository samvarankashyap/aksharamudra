"""Putting local changes onto a document, and editing the list of changes.

:class:`LocalChangeApplier` runs between the document analyzer and the
layout engine.  It takes the analysed document and the local changes of the
settings and returns a document whose paragraphs and runs carry that
formatting (``Block.local`` and ``InlineRun.local``); the layout engine
then needs no knowledge of selections at all.

:class:`LocalChangeEditor` is what the user interface calls when the user
changes a value for a selection: it adds to, merges with or trims the list
of changes.  Both classes are pure: they return new objects and never
modify what they are given.
"""

from __future__ import annotations

from dataclasses import replace
from typing import Any, Mapping, Sequence

from ..fonts.registry import FontRegistry
from ..local import ANCHOR_LENGTH, PARAGRAPH, TEXT, LocalChange, clean_values
from .model import Block, Document, InlineRun
from .offsets import OffsetMap


def _pairs(values: Mapping[str, Any]) -> tuple[tuple[str, Any], ...]:
    """Return ``values`` as pairs sorted by name (a hashable, stable form)."""
    return tuple(sorted(values.items(), key=lambda pair: pair[0]))


class BlockLocator:
    """Finds the paragraph a local change belongs to.

    A change stores the paragraph's number and its first characters.  If
    the manuscript was edited the number may be stale; the paragraph is then
    looked up by those first characters, preferring the nearest match.
    """

    def __init__(self, document: Document) -> None:
        """Index the paragraphs of ``document``."""
        self.blocks = document.blocks

    def find(self, change: LocalChange) -> int | None:
        """Return the paragraph number for ``change``, or ``None`` if it is gone."""
        blocks = self.blocks
        if change.block < len(blocks) and blocks[change.block].text.startswith(change.anchor):
            return change.block
        if not change.anchor:
            return None
        matches = [index for index, block in enumerate(blocks) if block.text.startswith(change.anchor)]
        if not matches:
            return None
        return min(matches, key=lambda index: abs(index - change.block))


class LocalChangeApplier:
    """Writes local changes into a document."""

    def __init__(self, registry: FontRegistry) -> None:
        """``registry`` resolves the font names used in changes."""
        self.registry = registry

    def apply(self, document: Document, changes: Sequence[LocalChange]) -> tuple[Document, list[str]]:
        """Return ``document`` with ``changes`` applied, and notes about any that could not be."""
        if not changes:
            return document, []
        notes: list[str] = []
        locator = BlockLocator(document)
        paragraph_values: dict[int, dict[str, Any]] = {}
        text_changes: dict[int, list[tuple[int, int, dict[str, Any]]]] = {}
        for change in changes:
            index = locator.find(change)
            if index is None:
                notes.append(
                    f"A local change could not be placed: the paragraph starting “{change.anchor}” is no longer in the manuscript."
                )
                continue
            values = self._resolve_fonts(change.values, notes)
            if not values:
                continue
            if change.scope == PARAGRAPH:
                # Later changes win over earlier ones, property by property.
                paragraph_values.setdefault(index, {}).update(values)
            else:
                text_changes.setdefault(index, []).append((change.start, change.end, values))

        blocks = []
        for index, block in enumerate(document.blocks):
            if index in paragraph_values or index in text_changes:
                block = replace(
                    block,
                    local=_pairs({**dict(block.local), **paragraph_values.get(index, {})}),
                    runs=self._split_runs(block, text_changes.get(index, [])),
                )
            blocks.append(block)
        return replace(document, blocks=blocks), notes

    # ------------------------------------------------------------------ internal

    def _resolve_fonts(self, values: Mapping[str, Any], notes: list[str]) -> dict[str, Any]:
        """Replace a font name by the font itself; drop it (with a note) if it is not installed."""
        resolved = dict(values)
        if "font" in resolved:
            face = self.registry.find(str(resolved["font"]))
            if face is None:
                note = f"Font {resolved['font']!r} used by a local change is not in the fonts folder; ignored."
                if note not in notes:
                    notes.append(note)
                del resolved["font"]
            else:
                resolved["font"] = face
        return resolved

    @staticmethod
    def _split_runs(block: Block, changes: Sequence[tuple[int, int, dict[str, Any]]]) -> list[InlineRun]:
        """Return the runs of ``block`` cut at the edges of ``changes`` and formatted."""
        if not changes:
            return list(block.runs)
        length = len(block.text)
        cuts = sorted({min(max(edge, 0), length) for start, end, _ in changes for edge in (start, end)})
        runs: list[InlineRun] = []
        position = 0
        for run in block.runs:
            run_end = position + len(run.text)
            edges = [position, *[cut for cut in cuts if position < cut < run_end], run_end]
            for left, right in zip(edges, edges[1:]):
                if left == right:
                    continue
                local = dict(run.local)
                for start, end, values in changes:
                    if start <= left and right <= end:
                        local.update(values)
                piece = replace(run, text=run.text[left - position:right - position], local=_pairs(local))
                same = runs and (runs[-1].bold, runs[-1].italic, runs[-1].local) == (piece.bold, piece.italic, piece.local)
                if same:
                    runs[-1] = replace(runs[-1], text=runs[-1].text + piece.text)
                else:
                    runs.append(piece)
            position = run_end
        return runs


class EditedParagraph:
    """Carries the local changes of one paragraph over an edit of its text.

    The edit replaced the paragraph by ``pieces``: one paragraph (the usual
    case), several (the user split it with a blank line) or none (it was
    deleted).  The rules, which are those of an ordinary text editor:

    * **Text formatting follows its text.**  Text typed in front moves it
      along; after a split it is on the paragraph that now holds that text,
      and a formatted stretch cut by the split is formatted in both.  Text
      typed *inside* a formatted stretch takes the formatting too.  If less
      than half of the stretch survived, it was retyped and the formatting
      is dropped.
    * **Paragraph formatting stays with the paragraph's text.**  After a
      split every piece made mostly of the old text keeps it (two halves of
      a centred paragraph are both centred), a newly typed paragraph does
      not get it.  "Start on a new page" stays with the first such piece
      only: one page break must not become two.
    """

    #: Paragraph properties that only the first piece of a split keeps.
    FIRST_PIECE_ONLY = frozenset({"starts_page"})

    def __init__(self, old_text: str, pieces: Sequence[tuple[int, str]]) -> None:
        """``pieces`` are the ``(paragraph number, text)`` that took the paragraph's place."""
        self.old_text = old_text
        self.pieces = list(pieces)
        #: Where each piece begins in the pieces joined by a newline.
        self.starts: list[int] = []
        position = 0
        for _, text in self.pieces:
            self.starts.append(position)
            position += len(text) + 1
        self.offsets = OffsetMap(old_text, "\n".join(text for _, text in self.pieces))

    def carry(self, change: LocalChange) -> list[LocalChange]:
        """Return ``change`` as it applies after the edit: no, one or several changes."""
        if not self.pieces:
            return []
        if change.scope == PARAGRAPH:
            return self._carry_paragraph(change)
        return self._carry_text(change)

    # ------------------------------------------------------------------ internal

    def _carry_text(self, change: LocalChange) -> list[LocalChange]:
        """Move a text change to where its characters are now."""
        start, end = max(0, change.start), min(change.end, len(self.old_text))
        stretches = self.offsets.kept(start, end)
        survived = sum(high - low for low, high in stretches)
        if start >= end or survived * 2 < end - start:
            return []
        carried: list[LocalChange] = []
        for (index, text), begins in zip(self.pieces, self.starts):
            inside = [
                (max(low, begins), min(high, begins + len(text)))
                for low, high in stretches
                if low < begins + len(text) and high > begins
            ]
            if inside:
                # From the first to the last surviving character: what was typed between them is formatted too.
                carried.append(
                    replace(change, block=index, start=inside[0][0] - begins, end=inside[-1][1] - begins, anchor=text[:ANCHOR_LENGTH])
                )
        return carried

    def _carry_paragraph(self, change: LocalChange) -> list[LocalChange]:
        """Keep a paragraph change on the pieces that hold the paragraph's text."""
        if len(self.pieces) == 1:
            index, text = self.pieces[0]
            return [replace(change, block=index, anchor=text[:ANCHOR_LENGTH])]
        shares = [self.offsets.kept_within(begins, begins + len(text)) for (_, text), begins in zip(self.pieces, self.starts)]
        heirs = [number for number, (_, text) in enumerate(self.pieces) if text and shares[number] * 2 >= len(text)]
        if not heirs:
            heirs = [max(range(len(self.pieces)), key=lambda number: (shares[number], -number))]
        carried: list[LocalChange] = []
        for position, number in enumerate(heirs):
            index, text = self.pieces[number]
            values = change.values if position == 0 else {k: v for k, v in change.values.items() if k not in self.FIRST_PIECE_ONLY}
            if values:
                carried.append(replace(change, block=index, anchor=text[:ANCHOR_LENGTH], values=dict(values)))
        return carried


class LocalChangeEditor:
    """Edits the list of local changes on behalf of the user interface."""

    def __init__(self, document: Document) -> None:
        """``document`` is the analysed document the selection refers to."""
        self.document = document
        self.locator = BlockLocator(document)

    def normalise(self, changes: Sequence[LocalChange]) -> list[LocalChange]:
        """Bring paragraph numbers and anchors up to date with the document."""
        current: list[LocalChange] = []
        for change in changes:
            index = self.locator.find(change)
            if index is None:
                current.append(change)  # kept: its paragraph may come back with an undo
                continue
            current.append(replace(change, block=index, anchor=self._anchor(index)))
        return current

    def update(
        self,
        changes: Sequence[LocalChange],
        scope: str,
        ranges: Sequence[Mapping[str, Any]],
        values: Mapping[str, Any],
    ) -> list[LocalChange]:
        """Set or clear properties for a selection and return the new list.

        ``ranges`` lists the selected stretches as ``{"block", "start",
        "end"}`` (paragraph scope uses only ``block``).  In ``values`` a
        value sets the property; ``None`` clears it, wherever in the
        selection it was set.
        """
        if scope not in (PARAGRAPH, TEXT):
            raise ValueError(f"unknown scope {scope!r}")
        setting = clean_values(scope, {key: value for key, value in values.items() if value is not None})
        clearing = {key for key, value in values.items() if value is None}
        result = self.normalise(changes)
        for target in self._targets(scope, ranges):
            if clearing:
                result = self._clear(result, target, clearing)
            if setting:
                result = self._set(result, target, setting)
        return result

    def rebase(self, changes: Sequence[LocalChange], block: int, edited: Document) -> list[LocalChange]:
        """Carry the changes over an edit of paragraph ``block``.

        ``self.document`` is the manuscript before the edit and ``edited``
        the manuscript after it; the edit replaced that one paragraph by
        zero, one or several paragraphs.  Changes on other paragraphs keep
        their text and only move.  On the edited paragraph the formatting
        follows the text it was put on (see :class:`EditedParagraph`): to a
        new position, and across a split into the paragraph that now holds
        that text.  It is dropped where the paragraph or the text is gone.

        An edit can reach beyond its own paragraph (typing an opening code
        fence swallows the paragraphs below).  The changes are then looked
        up again by their anchors, and those that cannot be placed are kept
        unplaced, as after any other change of the manuscript.
        """
        added = len(edited.blocks) - len(self.document.blocks)
        if not self._edit_stayed_inside(block, added, edited):
            return self._rebase_by_anchor(changes, block, edited)
        pieces = [(index, edited.blocks[index].text) for index in range(block, block + added + 1)]
        paragraph = EditedParagraph(self.document.blocks[block].text, pieces)
        result: list[LocalChange] = []
        for change in changes:
            index = self.locator.find(change)
            if index is None:
                result.append(change)  # already homeless; an undo may bring its paragraph back
            elif index < block:
                result.append(replace(change, block=index, anchor=self._anchor(index)))
            elif index > block:
                moved = index + added
                result.append(replace(change, block=moved, anchor=edited.blocks[moved].text[:ANCHOR_LENGTH]))
            else:
                result.extend(paragraph.carry(change))
        return result

    # ------------------------------------------------------------------ internal

    def _edit_stayed_inside(self, block: int, added: int, edited: Document) -> bool:
        """True if the edit changed paragraph ``block`` and nothing else.

        ``added`` is how many paragraphs the manuscript gained (-1 for a
        deleted paragraph).  Every other paragraph must still be there with
        its text, before the edited one in place and after it moved by
        ``added``.
        """
        before, after = self.document.blocks, edited.blocks
        if added < -1 or not 0 <= block < len(before):
            return False
        if any(before[index].text != after[index].text for index in range(block)):
            return False
        return all(before[index].text == after[index + added].text for index in range(block + 1, len(before)))

    def _rebase_by_anchor(self, changes: Sequence[LocalChange], block: int, edited: Document) -> list[LocalChange]:
        """Carry the changes over an edit that restructured the manuscript.

        Nothing is known about which paragraph became which, so each change
        is found again by the first characters of its paragraph.  Text
        formatting on the edited paragraph is dropped: its positions cannot
        be trusted any more.
        """
        current: list[LocalChange] = []
        for change in changes:
            index = self.locator.find(change)
            if index == block and change.scope == TEXT:
                continue
            current.append(change if index is None else replace(change, block=index, anchor=self._anchor(index)))
        return LocalChangeEditor(edited).normalise(current)

    def _anchor(self, index: int) -> str:
        """Return the characters that identify paragraph ``index``."""
        return self.document.blocks[index].text[:ANCHOR_LENGTH]

    def _targets(self, scope: str, ranges: Sequence[Mapping[str, Any]]) -> list[LocalChange]:
        """Turn the selection into empty changes, one per paragraph touched."""
        targets: list[LocalChange] = []
        seen: set[int] = set()
        for entry in ranges:
            block = entry.get("block") if isinstance(entry, Mapping) else None
            if isinstance(block, bool) or not isinstance(block, int) or not 0 <= block < len(self.document.blocks):
                raise ValueError("the selection names a paragraph that does not exist")
            if scope == PARAGRAPH:
                if block not in seen:
                    seen.add(block)
                    targets.append(LocalChange(PARAGRAPH, block, anchor=self._anchor(block)))
                continue
            length = len(self.document.blocks[block].text)
            start, end = entry.get("start", 0), entry.get("end", length)
            if any(isinstance(value, bool) or not isinstance(value, int) for value in (start, end)):
                raise ValueError("the selection's range must be whole numbers")
            start, end = max(0, min(start, length)), max(0, min(end, length))
            if start < end:
                targets.append(LocalChange(TEXT, block, start, end, anchor=self._anchor(block)))
        return targets

    @staticmethod
    def _set(changes: list[LocalChange], target: LocalChange, values: Mapping[str, Any]) -> list[LocalChange]:
        """Merge ``values`` into the change with the same target, or add a new change."""
        for position, change in enumerate(changes):
            if change.same_target(target):
                merged = replace(change, values={**change.values, **values})
                return [*changes[:position], merged, *changes[position + 1:]]
        return [*changes, replace(target, values=dict(values))]

    @staticmethod
    def _clear(changes: list[LocalChange], target: LocalChange, keys: set[str]) -> list[LocalChange]:
        """Remove ``keys`` from every change that touches the target."""
        kept: list[LocalChange] = []
        for change in changes:
            if change.overlaps(target.scope, target.block, target.start, target.end):
                remaining = {key: value for key, value in change.values.items() if key not in keys}
                if not remaining:
                    continue
                change = replace(change, values=remaining)
            kept.append(change)
        return kept
