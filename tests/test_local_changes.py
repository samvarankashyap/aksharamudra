"""Tests of local (per-selection) formatting: the change model, the editor
behind the Selection panel, the applier that writes changes into the
document, and what they do to the layout, the PDF and the IDML."""

from __future__ import annotations

import io
import zipfile

import pytest

from aksharamudra.document.local_changes import BlockLocator, LocalChangeApplier, LocalChangeEditor
from aksharamudra.document.model import Document
from aksharamudra.layout.selection import PageMapBuilder, SelectionInspector
from aksharamudra.local import (
    ANCHOR_LENGTH,
    MAX_LOCAL_CHANGES,
    PARAGRAPH,
    PROPERTIES,
    TEXT,
    LocalChange,
    changes_from_data,
    clean_values,
    local_schema,
)
from aksharamudra.pipeline import Typesetter
from aksharamudra.settings import Settings

#: A small manuscript: a title and three paragraphs.
MARKDOWN = """# కథ

రాముడు అడవికి వెళ్ళాడు. సీత కూడా అతనితో పాటు వెళ్ళింది. లక్ష్మణుడు వారిని అనుసరించాడు.

అడవిలో వారు చాలా కాలం గడిపారు. పక్షులు పాడాయి, నదులు పారాయి.

చివరికి వారు అయోధ్యకు తిరిగి వచ్చారు.
"""


@pytest.fixture(scope="module")
def typesetter() -> Typesetter:
    """One typesetter for the module (it loads the fonts once)."""
    return Typesetter()


@pytest.fixture(scope="module")
def document(typesetter: Typesetter) -> Document:
    """The analysed document of :data:`MARKDOWN`, without local changes."""
    return typesetter.typeset(MARKDOWN, Settings()).document


def first_body(document: Document) -> int:
    """Return the number of the first body paragraph."""
    return next(index for index, block in enumerate(document.blocks) if block.text.startswith("రాముడు"))


def with_changes(*changes: LocalChange) -> Settings:
    """Return default settings carrying ``changes``."""
    settings = Settings()
    settings.local_changes = list(changes)
    return settings


# --------------------------------------------------------------------- model


def test_schema_lists_both_scopes() -> None:
    schema = local_schema()
    assert set(schema) == {PARAGRAPH, TEXT}
    for scope in (PARAGRAPH, TEXT):
        keys = [entry["key"] for entry in schema[scope]]
        assert keys == list(PROPERTIES[scope])
        assert all(entry["label"] and entry["kind"] for entry in schema[scope])
    assert "alignment" in PROPERTIES[PARAGRAPH] and "alignment" not in PROPERTIES[TEXT]
    assert "bold" in PROPERTIES[TEXT] and "bold" not in PROPERTIES[PARAGRAPH]


def test_change_round_trips_through_json() -> None:
    change = LocalChange(TEXT, 3, 5, 12, anchor="రాముడు", values={"bold": True, "size": 14.0})
    assert LocalChange.from_dict(change.to_dict()) == change
    paragraph = LocalChange(PARAGRAPH, 2, anchor="అడవిలో", values={"alignment": "center"})
    assert "start" not in paragraph.to_dict()
    assert LocalChange.from_dict(paragraph.to_dict()) == paragraph


@pytest.mark.parametrize(
    "data",
    [
        None,
        "bold",
        {"scope": "page", "block": 0, "values": {"bold": True}},
        {"scope": TEXT, "block": -1, "start": 0, "end": 2, "values": {"bold": True}},
        {"scope": TEXT, "block": True, "start": 0, "end": 2, "values": {"bold": True}},
        {"scope": TEXT, "block": 0, "start": 4, "end": 4, "values": {"bold": True}},
        {"scope": TEXT, "block": 0, "start": 0, "end": 2, "values": {}},
        {"scope": TEXT, "block": 0, "start": 0, "end": 2, "values": {"alignment": "center"}},
        {"scope": PARAGRAPH, "block": 0, "values": {"bold": True}},
        {"scope": PARAGRAPH, "block": 0, "values": {"alignment": "diagonal"}},
        {"scope": PARAGRAPH, "block": 0, "values": {"size": "big"}},
        {"scope": PARAGRAPH, "block": 0, "anchor": 7, "values": {"size": 12}},
    ],
)
def test_bad_changes_are_rejected(data: object) -> None:
    with pytest.raises(ValueError):
        LocalChange.from_dict(data)


def test_numbers_are_clamped_and_anchors_cut() -> None:
    values = clean_values(TEXT, {"size": 9999, "akshara_spacing": -9999})
    size, spacing = PROPERTIES[TEXT]["size"], PROPERTIES[TEXT]["akshara_spacing"]
    assert values == {"size": size.maximum, "akshara_spacing": spacing.minimum}
    change = LocalChange.from_dict({"scope": PARAGRAPH, "block": 0, "anchor": "క" * 100, "values": {"size": 12}})
    assert len(change.anchor) == ANCHOR_LENGTH


def test_changes_from_data_reports_what_it_drops() -> None:
    problems: list[str] = []
    good = {"scope": PARAGRAPH, "block": 1, "values": {"alignment": "center"}}
    changes = changes_from_data([good, {"scope": "nonsense"}, good], problems)
    assert len(changes) == 2
    assert len(problems) == 1 and "local_changes[1]" in problems[0]
    assert changes_from_data(None, problems) == []
    assert changes_from_data({"not": "a list"}, problems) == []
    assert "expected a list" in problems[-1]


def test_changes_from_data_caps_the_list() -> None:
    problems: list[str] = []
    good = {"scope": PARAGRAPH, "block": 1, "values": {"alignment": "center"}}
    changes = changes_from_data([good] * (MAX_LOCAL_CHANGES + 3), problems)
    assert len(changes) == MAX_LOCAL_CHANGES
    assert any("only the first" in note for note in problems)


def test_settings_carry_local_changes_and_fingerprint_them() -> None:
    change = LocalChange(PARAGRAPH, 1, anchor="రాముడు", values={"alignment": "center"})
    settings = with_changes(change)
    data = settings.to_dict()
    assert data["local_changes"] == [change.to_dict()]
    problems: list[str] = []
    again = Settings.from_dict(data, problems)
    assert again.local_changes == [change] and problems == []
    assert again.fingerprint() == settings.fingerprint()
    assert Settings().fingerprint() != settings.fingerprint()
    assert settings.copy().local_changes == [change]


# -------------------------------------------------------------------- editor


def test_editor_sets_merges_and_clears_paragraph_properties(document: Document) -> None:
    editor = LocalChangeEditor(document)
    block = first_body(document)
    changes = editor.update([], PARAGRAPH, [{"block": block}], {"alignment": "center"})
    assert len(changes) == 1
    assert changes[0].anchor == document.blocks[block].text[:ANCHOR_LENGTH]
    changes = editor.update(changes, PARAGRAPH, [{"block": block}], {"size": 14})
    assert len(changes) == 1 and dict(changes[0].values) == {"alignment": "center", "size": 14.0}
    changes = editor.update(changes, PARAGRAPH, [{"block": block}], {"alignment": None})
    assert dict(changes[0].values) == {"size": 14.0}
    assert editor.update(changes, PARAGRAPH, [{"block": block}], {"size": None}) == []


def test_editor_handles_text_ranges(document: Document) -> None:
    editor = LocalChangeEditor(document)
    block = first_body(document)
    changes = editor.update([], TEXT, [{"block": block, "start": 0, "end": 6}], {"bold": True})
    changes = editor.update(changes, TEXT, [{"block": block, "start": 7, "end": 13}], {"italic": True})
    assert [(change.start, change.end) for change in changes] == [(0, 6), (7, 13)]
    # Clearing over a range that overlaps both removes the property from both.
    changes = editor.update(changes, TEXT, [{"block": block, "start": 3, "end": 9}], {"bold": None, "italic": None})
    assert changes == []


def test_editor_ignores_collapsed_ranges_and_clamps_long_ones(document: Document) -> None:
    editor = LocalChangeEditor(document)
    block = first_body(document)
    assert editor.update([], TEXT, [{"block": block, "start": 4, "end": 4}], {"bold": True}) == []
    (change,) = editor.update([], TEXT, [{"block": block, "start": 2, "end": 10**6}], {"bold": True})
    assert change.end == len(document.blocks[block].text)


def test_editor_touches_each_selected_paragraph_once(document: Document) -> None:
    editor = LocalChangeEditor(document)
    block = first_body(document)
    ranges = [{"block": block}, {"block": block + 1}, {"block": block}]
    changes = editor.update([], PARAGRAPH, ranges, {"alignment": "right"})
    assert [change.block for change in changes] == [block, block + 1]


def test_editor_rejects_nonsense(document: Document) -> None:
    editor = LocalChangeEditor(document)
    with pytest.raises(ValueError):
        editor.update([], "page", [{"block": 0}], {"bold": True})
    with pytest.raises(ValueError):
        editor.update([], PARAGRAPH, [{"block": 999}], {"alignment": "center"})
    with pytest.raises(ValueError):
        editor.update([], TEXT, [{"block": 0, "start": "a", "end": 3}], {"bold": True})
    with pytest.raises(ValueError):
        editor.update([], TEXT, [{"block": 0, "start": 0, "end": 3}], {"alignment": "center"})


# ------------------------------------------------------------------- locator


def test_changes_follow_their_paragraph_when_the_manuscript_is_edited(typesetter: Typesetter, document: Document) -> None:
    block = first_body(document)
    target = block + 1
    change = LocalChangeEditor(document).update([], PARAGRAPH, [{"block": target}], {"alignment": "center"})[0]
    edited = MARKDOWN.replace("రాముడు అడవికి", "ఇది కొత్త పేరా.\n\nరాముడు అడవికి")
    moved = typesetter.typeset(edited, Settings()).document
    assert BlockLocator(moved).find(change) == target + 1
    (normalised,) = LocalChangeEditor(moved).normalise([change])
    assert normalised.block == target + 1


def test_change_whose_paragraph_is_gone_is_reported_not_applied(typesetter: Typesetter) -> None:
    lost = LocalChange(PARAGRAPH, 2, anchor="ఈ పేరా లేదు", values={"alignment": "center"})
    job = typesetter.typeset(MARKDOWN, with_changes(lost))
    assert any("could not be placed" in note for note in job.problems)
    assert all(not block.local for block in job.document.blocks)


def test_identical_paragraphs_resolve_to_the_nearest(typesetter: Typesetter) -> None:
    document = typesetter.typeset("ఒకే మాట.\n\nవేరే మాట.\n\nఒకే మాట.\n", Settings()).document
    locator = BlockLocator(document)
    assert locator.find(LocalChange(PARAGRAPH, 0, anchor="ఒకే మాట.", values={"size": 12.0})) == 0
    assert locator.find(LocalChange(PARAGRAPH, 2, anchor="ఒకే మాట.", values={"size": 12.0})) == 2
    assert locator.find(LocalChange(PARAGRAPH, 1, anchor="ఒకే మాట.", values={"size": 12.0})) in (0, 2)


# ------------------------------------------------------------------- applier


def test_applier_splits_runs_without_changing_the_text(typesetter: Typesetter, document: Document) -> None:
    block = first_body(document)
    text = document.blocks[block].text
    change = LocalChange(TEXT, block, 7, 14, anchor=text[:ANCHOR_LENGTH], values={"bold": True})
    applied, notes = LocalChangeApplier(typesetter.registry).apply(document, [change])
    assert notes == []
    runs = applied.blocks[block].runs
    assert "".join(run.text for run in runs) == text
    assert [dict(run.local) for run in runs] == [{}, {"bold": True}, {}]
    assert runs[1].text == text[7:14]
    assert document.blocks[block].runs != runs, "the original document must be left alone"
    assert applied.blocks[block + 1] is document.blocks[block + 1]


def test_overlapping_text_changes_combine(typesetter: Typesetter, document: Document) -> None:
    block = first_body(document)
    anchor = document.blocks[block].text[:ANCHOR_LENGTH]
    changes = [
        LocalChange(TEXT, block, 0, 10, anchor=anchor, values={"bold": True}),
        LocalChange(TEXT, block, 5, 15, anchor=anchor, values={"italic": True}),
    ]
    applied, _ = LocalChangeApplier(typesetter.registry).apply(document, changes)
    assert [dict(run.local) for run in applied.blocks[block].runs] == [
        {"bold": True},
        {"bold": True, "italic": True},
        {"italic": True},
        {},
    ]


def test_unknown_font_is_dropped_with_a_note(typesetter: Typesetter, document: Document) -> None:
    block = first_body(document)
    anchor = document.blocks[block].text[:ANCHOR_LENGTH]
    change = LocalChange(PARAGRAPH, block, anchor=anchor, values={"font": "No Such Font", "size": 13.0})
    applied, notes = LocalChangeApplier(typesetter.registry).apply(document, [change])
    assert len(notes) == 1 and "No Such Font" in notes[0]
    assert dict(applied.blocks[block].local) == {"size": 13.0}


def test_no_changes_returns_the_same_document(typesetter: Typesetter, document: Document) -> None:
    applied, notes = LocalChangeApplier(typesetter.registry).apply(document, [])
    assert applied is document and notes == []


# -------------------------------------------------------------------- layout


def test_paragraph_change_affects_only_its_paragraph(typesetter: Typesetter, document: Document) -> None:
    block = first_body(document)
    anchor = document.blocks[block].text[:ANCHOR_LENGTH]
    change = LocalChange(PARAGRAPH, block, anchor=anchor, values={"alignment": "center", "size": 15.0, "leading": 22.0})
    plain = typesetter.typeset(MARKDOWN, Settings()).layout
    changed = typesetter.typeset(MARKDOWN, with_changes(change)).layout
    assert changed.blocks[block].style.alignment.value == "center"
    assert changed.blocks[block].style.char.size == 15.0
    assert all(line.leading == 22.0 for line in changed.blocks[block].lines)
    for index, composed in enumerate(changed.blocks):
        if index != block:
            assert composed.style == plain.blocks[index].style
            assert [line.text for line in composed.lines] == [line.text for line in plain.blocks[index].lines]


@pytest.mark.needs_jims
def test_text_change_formats_only_the_selected_aksharas(typesetter: Typesetter, document: Document) -> None:
    block = first_body(document)
    text = document.blocks[block].text
    start = text.index("సీత")
    end = start + len("సీత")
    change = LocalChange(
        TEXT, block, start, end, anchor=text[:ANCHOR_LENGTH], values={"font": "Ramabhadra", "size": 16.0, "akshara_spacing": 100.0}
    )
    layout = typesetter.typeset(MARKDOWN, with_changes(change)).layout
    for line in layout.blocks[block].lines:
        for placed in line.atoms:
            atom = placed.atom
            if atom.synthetic:
                continue
            inside = start <= atom.start and atom.end <= end
            assert (atom.fmt.size == 16.0) == inside
            assert (atom.fmt.face.family == "Ramabhadra") == inside
            assert (atom.fmt.tracking == 100.0) == inside


def test_local_changes_reach_the_pdf_and_the_idml(typesetter: Typesetter, document: Document) -> None:
    block = first_body(document)
    text = document.blocks[block].text
    start = text.index("సీత")
    changes = [
        LocalChange(TEXT, block, start, start + len("సీత"), anchor=text[:ANCHOR_LENGTH], values={"bold": True, "akshara_spacing": 80.0}),
        LocalChange(PARAGRAPH, block + 1, anchor=document.blocks[block + 1].text[:ANCHOR_LENGTH], values={"alignment": "right"}),
    ]
    settings = with_changes(*changes)
    assert typesetter.render_pdf(MARKDOWN, settings) != typesetter.render_pdf(MARKDOWN, Settings())
    with zipfile.ZipFile(io.BytesIO(typesetter.render_idml(MARKDOWN, settings))) as archive:
        story = max(
            (archive.read(name).decode("utf-8") for name in archive.namelist() if name.startswith("Stories/")), key=len
        )
    assert 'Tracking="80"' in story
    assert "CharacterStyle/Bold" in story
    assert 'Justification="RightAlign"' in story


# ----------------------------------------------------------------- selection


def test_page_map_covers_every_character_of_the_page(typesetter: Typesetter) -> None:
    job = typesetter.typeset(MARKDOWN, Settings())
    page = PageMapBuilder(job.layout).page(0)
    assert page["width"] == pytest.approx(job.layout.geometry.width)
    assert page["height"] == pytest.approx(job.layout.geometry.height)
    assert page["lines"], "the page has text"
    for line in page["lines"]:
        assert len(line["x"]) == len(line["o"]) >= 2
        assert line["x"] == sorted(line["x"])
        assert line["o"] == sorted(line["o"])
        assert 0 <= line["b"] < len(job.document.blocks)
    for index, composed in enumerate(job.layout.blocks):
        offsets = {offset for line in page["lines"] if line["b"] == index for offset in line["o"]}
        if composed.block.text:
            assert 0 in offsets and len(composed.block.text) in offsets


def test_page_map_offsets_fall_on_akshara_boundaries(typesetter: Typesetter) -> None:
    job = typesetter.typeset(MARKDOWN, Settings())
    page = PageMapBuilder(job.layout).page(0)
    for index, composed in enumerate(job.layout.blocks):
        boundaries = {0}
        for line in composed.lines:
            boundaries.update(placed.atom.end for placed in line.atoms if not placed.atom.synthetic)
            boundaries.update(placed.atom.start for placed in line.atoms if not placed.atom.synthetic)
        for line in page["lines"]:
            if line["b"] == index:
                assert set(line["o"]) <= boundaries


def test_inspector_reports_values_and_local_overrides(typesetter: Typesetter, document: Document) -> None:
    block = first_body(document)
    text = document.blocks[block].text
    changes = [
        LocalChange(PARAGRAPH, block, anchor=text[:ANCHOR_LENGTH], values={"alignment": "center"}),
        LocalChange(TEXT, block, 0, 6, anchor=text[:ANCHOR_LENGTH], values={"bold": True}),
    ]
    settings = with_changes(*changes)
    job = typesetter.typeset(MARKDOWN, settings)
    inspector = SelectionInspector(job.document, job.layout, settings.local_changes)

    inside = inspector.describe([{"block": block, "start": 0, "end": 6}])
    assert inside["paragraphs"] == 1 and inside["characters"] == 6
    assert inside["excerpt"] == text[:6]
    assert inside["paragraph"]["values"]["alignment"] == "center"
    assert inside["paragraph"]["local"] == ["alignment"]
    assert inside["text"]["values"]["bold"] is True
    assert inside["text"]["local"] == ["bold"]

    mixed = inspector.describe([{"block": block, "start": 0, "end": 12}])
    assert mixed["text"]["values"]["bold"] is None, "part bold, part not: the value is mixed"

    other = inspector.describe([{"block": block + 1, "start": 0, "end": 4}])
    assert other["paragraph"]["values"]["alignment"] == "justify"
    assert other["paragraph"]["local"] == [] and other["text"]["local"] == []
    assert other["text"]["values"]["bold"] is False

    both = inspector.describe([{"block": block, "start": 0, "end": 6}, {"block": block + 1, "start": 0, "end": 4}])
    assert both["paragraphs"] == 2
    assert both["paragraph"]["values"]["alignment"] is None
