"""Tests of editing one paragraph in place: finding its lines in the
manuscript, rewriting them, and carrying local formatting over the edit."""

from __future__ import annotations

import pytest

from aksharamudra.document.editing import ManuscriptEditor
from aksharamudra.document.local_changes import LocalChangeEditor
from aksharamudra.document.markdown_parser import MarkdownParser
from aksharamudra.document.model import FORCED_LINE_BREAK, Document
from aksharamudra.local import ANCHOR_LENGTH, PARAGRAPH, TEXT, LocalChange

#: A manuscript with every kind of block the editor has to place.
MARKDOWN = """---
title: కథ
---
# చివరి అడుగు

రాముడు అడవికి
వెళ్ళాడు. **సీత** కూడా వెళ్ళింది.

> మొదటి కోట్ పేరా
> రెండో లైన్.
>
> రెండో కోట్ పేరా.

- ఒకటో అంశం
- రెండో అంశం
  కొనసాగుతుంది

***

## రెండో భాగం

చివరి పేరా.
"""


def parse(markdown: str) -> Document:
    """Parse ``markdown`` (the parser alone gives the same block numbers as the full pipeline)."""
    return MarkdownParser().parse(markdown)


def editor_of(markdown: str = MARKDOWN) -> ManuscriptEditor:
    """Return an editor on ``markdown``."""
    return ManuscriptEditor(markdown, parse(markdown))


def block_starting(document: Document, start: str) -> int:
    """Return the number of the block whose text starts with ``start``."""
    return next(index for index, block in enumerate(document.blocks) if block.text.startswith(start))


# ------------------------------------------------------------------ positions


def test_parser_records_the_lines_of_every_block() -> None:
    lines = MARKDOWN.split("\n")
    for block in parse(MARKDOWN).blocks:
        assert block.source_line and block.source_end and block.source_line <= block.source_end
        source = "\n".join(lines[block.source_line - 1:block.source_end])
        for word in block.text.split()[:2]:
            assert word in source


def test_source_strips_the_position_markers() -> None:
    editor = editor_of()
    document = editor.document
    cases = {
        "చివరి అడుగు": ("చివరి అడుగు", "# "),
        # A paragraph wrapped over two source lines is one line on the page, and in the box.
        "రాముడు": ("రాముడు అడవికి వెళ్ళాడు. **సీత** కూడా వెళ్ళింది.", ""),
        "మొదటి కోట్": ("మొదటి కోట్ పేరా రెండో లైన్.", "> "),
        "రెండో కోట్": ("రెండో కోట్ పేరా.", "> "),
        "ఒకటో": ("ఒకటో అంశం", "- "),
        "రెండో అంశం": ("రెండో అంశం కొనసాగుతుంది", "- "),
        "రెండో భాగం": ("రెండో భాగం", "## "),
        "చివరి పేరా": ("చివరి పేరా.", ""),
    }
    for start, (text, prefix) in cases.items():
        source = editor.source(block_starting(document, start))
        assert source.editable
        assert (source.text, source.prefix) == (text, prefix)


def test_inline_markup_stays_visible() -> None:
    editor = editor_of()
    assert "**సీత**" in editor.source(block_starting(editor.document, "రాముడు")).text


@pytest.mark.parametrize("block", range(len(parse(MARKDOWN).blocks)))
def test_putting_the_same_text_back_changes_nothing(block: int) -> None:
    editor = editor_of()
    source = editor.source(block)
    assert source.editable
    result = editor.replace(block, source.text)
    if source.first_line == source.last_line:
        assert result == MARKDOWN
    # A paragraph wrapped over several source lines comes back on one line;
    # the document it describes is the same.
    assert [(b.role, b.text) for b in parse(result).blocks] == [(b.role, b.text) for b in editor.document.blocks]


def test_unknown_blocks_are_refused() -> None:
    editor = editor_of()
    for bad in (-1, 999, True, "3", None):
        with pytest.raises(ValueError):
            editor.source(bad)


def test_blocks_that_share_lines_are_not_editable() -> None:
    markdown = '<div align="center">\n\nఒకటి\n\nరెండు\n\n</div>\n\nమామూలు పేరా.\n'
    editor = editor_of(markdown)
    shared = [index for index in range(len(editor.document.blocks)) if not editor.source(index).editable]
    plain = block_starting(editor.document, "మామూలు")
    assert editor.source(plain).editable
    for index in shared:
        assert "Manuscript tab" in editor.source(index).reason
        with pytest.raises(ValueError):
            editor.replace(index, "x")


# ------------------------------------------------------------------- rewriting


def test_replace_rewrites_only_that_paragraph() -> None:
    editor = editor_of()
    block = block_starting(editor.document, "రాముడు")
    result = editor.replace(block, "కొత్త వాక్యం.")
    assert result == MARKDOWN.replace("రాముడు అడవికి\nవెళ్ళాడు. **సీత** కూడా వెళ్ళింది.", "కొత్త వాక్యం.")
    again = parse(result)
    assert again.blocks[block].text == "కొత్త వాక్యం."
    assert len(again.blocks) == len(editor.document.blocks)


def test_markers_are_restored_on_every_line() -> None:
    editor = editor_of()
    quote = block_starting(editor.document, "మొదటి కోట్")
    result = editor.replace(quote, "కొత్త కోట్\nరెండో లైన్\n\nఅదే కోట్\u200cలో కొత్త పేరా")
    assert "> కొత్త కోట్\\\n> రెండో లైన్\n>\n> అదే కోట్\u200cలో కొత్త పేరా\n>\n> రెండో కోట్ పేరా." in result
    again = parse(result)
    assert [block.role.value for block in again.blocks].count("blockquote") == 3

    item = block_starting(editor.document, "రెండో అంశం")
    result = editor.replace(item, "మార్చిన అంశం\nరెండో లైన్")
    assert "- మార్చిన అంశం\\\n  రెండో లైన్\n" in result
    assert parse(result).blocks[item].text == f"మార్చిన అంశం{FORCED_LINE_BREAK}రెండో లైన్"

    heading = block_starting(editor.document, "రెండో భాగం")
    result = editor.replace(heading, "మూడో భాగం")
    assert "## మూడో భాగం\n" in result
    assert parse(result).blocks[heading].role.value == "heading"


def test_enter_in_the_box_is_a_line_break_on_the_page() -> None:
    """The reported case: a new line typed in the box must show in the layout."""
    editor = editor_of()
    block = block_starting(editor.document, "మొదటి కోట్")
    typed = "“నేనెవర్ని?” ప్రశ్నించింది ద్రౌపది.\nచిద్విలాసంగా నవ్వాడు కృష్ణుడు.\nనా పెళ్లి రోజున నవ్వాను."
    result = editor.replace(block, typed)
    again = parse(result)
    assert len(again.blocks) == len(editor.document.blocks), "a line break does not start a new paragraph"
    assert again.blocks[block].text == typed.replace("\n", FORCED_LINE_BREAK)
    assert again.blocks[block].role.value == "blockquote"
    # Opening the paragraph again shows the same three lines, and saving them changes nothing.
    reopened = ManuscriptEditor(result, again)
    assert reopened.source(block).text == typed
    assert reopened.replace(block, typed) == result


def test_line_breaks_already_in_the_manuscript_show_as_new_lines() -> None:
    for markdown in ("మొదటి పాదం\\\nరెండో పాదం\n", "మొదటి పాదం  \nరెండో పాదం\n"):
        editor = editor_of(markdown)
        assert editor.source(0).text == "మొదటి పాదం\nరెండో పాదం"
        assert parse(editor.replace(0, "మొదటి పాదం\nరెండో పాదం")).blocks[0].text == f"మొదటి పాదం{FORCED_LINE_BREAK}రెండో పాదం"
    escaped = editor_of("దారి C:\\\\\nతరువాత\n")  # an escaped backslash is text, not a line break
    assert escaped.source(0).text == "దారి C:\\\\ తరువాత"


def test_removing_a_line_break_joins_the_lines() -> None:
    editor = editor_of("మొదటి పాదం\\\nరెండో పాదం\n")
    result = editor.replace(0, "మొదటి పాదం రెండో పాదం")
    assert result == "మొదటి పాదం రెండో పాదం\n"
    assert FORCED_LINE_BREAK not in parse(result).blocks[0].text


def test_line_breaks_and_paragraph_breaks_together() -> None:
    editor = editor_of("పాత పేరా.\n")
    result = editor.replace(0, "ఒకటి\nరెండు\n\n\nమూడు\n   \nనాలుగు\nఐదు")
    assert result == "ఒకటి\\\nరెండు\n\nమూడు\n\nనాలుగు\\\nఐదు\n"
    assert [block.text for block in parse(result).blocks] == [
        f"ఒకటి{FORCED_LINE_BREAK}రెండు", "మూడు", f"నాలుగు{FORCED_LINE_BREAK}ఐదు",
    ]


def test_html_and_code_blocks_are_not_edited_in_place() -> None:
    markdown = 'పేరా.\n\n<div align="center"><strong>సమాప్తం</strong></div>\n\n```\ncode\n```\n'
    editor = editor_of(markdown)
    assert editor.source(0).editable
    for block in (1, 2):
        source = editor.source(block)
        assert not source.editable and "Manuscript tab" in source.reason and source.text == ""
        with pytest.raises(ValueError):
            editor.replace(block, "")
    assert editor.replace(0, "మారింది.").endswith(markdown[len("పేరా."):]), "the other blocks are untouched"


def test_a_blank_line_splits_the_paragraph() -> None:
    editor = editor_of()
    block = block_starting(editor.document, "చివరి పేరా")
    result = editor.replace(block, "మొదటి సగం.\n\nరెండో సగం.")
    again = parse(result)
    assert len(again.blocks) == len(editor.document.blocks) + 1
    assert [again.blocks[block].text, again.blocks[block + 1].text] == ["మొదటి సగం.", "రెండో సగం."]


def test_empty_text_deletes_the_paragraph() -> None:
    editor = editor_of()
    block = block_starting(editor.document, "రాముడు")
    for nothing in ("", "   ", "\n\n"):
        result = editor.replace(block, nothing)
        again = parse(result)
        assert len(again.blocks) == len(editor.document.blocks) - 1
        assert "రాముడు" not in result
        assert "\n\n\n" not in result, "no double blank line is left behind"


def test_typed_text_is_tidied() -> None:
    editor = editor_of()
    block = block_starting(editor.document, "చివరి పేరా")
    result = editor.replace(block, "\n\nకొత్తది.   \r\nఇంకా.\n\n")
    assert result.endswith("\nకొత్తది.\\\nఇంకా.\n")


def test_windows_line_endings_in_the_manuscript() -> None:
    crlf = MARKDOWN.replace("\n", "\r\n")
    editor = ManuscriptEditor(crlf, parse(crlf))
    block = block_starting(editor.document, "చివరి పేరా")
    assert editor.source(block).text == "చివరి పేరా."
    assert editor.replace(block, "మారింది.") == MARKDOWN.replace("చివరి పేరా.", "మారింది.")


def test_last_paragraph_without_final_newline() -> None:
    markdown = "ఒకటి.\n\nరెండు."
    editor = editor_of(markdown)
    assert editor.replace(1, "మూడు.") == "ఒకటి.\n\nమూడు."
    assert editor.replace(1, "") == "ఒకటి.\n"
    assert editor.replace(0, "") == "రెండు."


# ------------------------------------------------- local formatting over an edit

PLAIN = "ఒకటో పేరా ఇది.\n\nరెండో పేరా లో బలమైన మాట ఉంది.\n\nమూడో పేరా ఇది.\n"


def change(document: Document, scope: str, block: int, start: int = 0, end: int = 0, **values) -> LocalChange:
    """Build a local change on ``block`` of ``document``."""
    return LocalChange(scope, block, start, end, anchor=document.blocks[block].text[:ANCHOR_LENGTH], values=values)


def rebased(new_text: str, changes: list[LocalChange]) -> tuple[Document, list[LocalChange]]:
    """Edit paragraph 1 of :data:`PLAIN` to ``new_text`` and rebase ``changes``."""
    before = parse(PLAIN)
    after = parse(ManuscriptEditor(PLAIN, before).replace(1, new_text))
    return after, LocalChangeEditor(before).rebase(changes, 1, after)


def test_formatting_follows_its_text_when_text_is_added_before_it() -> None:
    before = parse(PLAIN)
    text = before.blocks[1].text
    start = text.index("బలమైన")
    bold = change(before, TEXT, 1, start, start + len("బలమైన"), bold=True)
    after, (moved,) = rebased("ముందు కొత్త మాటలు. " + text, [bold])
    assert after.blocks[1].text[moved.start:moved.end] == "బలమైన"
    assert moved.start == start + len("ముందు కొత్త మాటలు. ")
    assert moved.anchor == after.blocks[1].text[:ANCHOR_LENGTH]


def test_formatting_of_retyped_text_is_dropped() -> None:
    before = parse(PLAIN)
    text = before.blocks[1].text
    start = text.index("బలమైన")
    bold = change(before, TEXT, 1, start, start + len("బలమైన"), bold=True)
    _, kept = rebased(text.replace("బలమైన", "మెత్తని"), [bold])
    assert kept == []


def test_paragraph_formatting_survives_an_edit() -> None:
    before = parse(PLAIN)
    centred = change(before, PARAGRAPH, 1, alignment="center")
    after, (kept,) = rebased("పూర్తిగా కొత్త పేరా.", [centred])
    assert kept.block == 1 and dict(kept.values) == {"alignment": "center"}
    assert kept.anchor == "పూర్తిగా కొత్త పేరా."


def test_changes_on_later_paragraphs_move_with_them() -> None:
    before = parse(PLAIN)
    first = change(before, PARAGRAPH, 0, alignment="right")
    third = change(before, TEXT, 2, 0, 4, italic=True)

    after, kept = rebased("ఒక సగం.\n\nమరో సగం.", [first, third])
    assert [item.block for item in kept] == [0, 3]
    assert after.blocks[3].text.startswith(kept[1].anchor)

    after, kept = rebased("", [first, third])
    assert [item.block for item in kept] == [0, 1]
    assert after.blocks[1].text.startswith(kept[1].anchor)


def test_changes_on_a_deleted_paragraph_go_with_it() -> None:
    before = parse(PLAIN)
    doomed = [change(before, PARAGRAPH, 1, alignment="center"), change(before, TEXT, 1, 0, 5, bold=True)]
    _, kept = rebased("", doomed)
    assert kept == []


def test_a_split_keeps_text_formatting_on_both_halves() -> None:
    before = parse(PLAIN)
    text = before.blocks[1].text
    early = change(before, TEXT, 1, 0, len("రెండో"), bold=True)
    late_start = text.index("బలమైన")
    late = change(before, TEXT, 1, late_start, late_start + len("బలమైన"), italic=True)
    after, kept = rebased("రెండో పేరా లో\n\nబలమైన మాట ఉంది.", [early, late])
    assert [(item.block, item.start, item.end) for item in kept] == [(1, 0, len("రెండో")), (2, 0, len("బలమైన"))]
    assert after.blocks[2].text[kept[1].start:kept[1].end] == "బలమైన"
    assert kept[1].anchor == after.blocks[2].text[:ANCHOR_LENGTH] and dict(kept[1].values) == {"italic": True}


def test_a_formatted_stretch_cut_by_a_split_is_formatted_in_both_paragraphs() -> None:
    before = parse(PLAIN)
    text = before.blocks[1].text
    start, end = text.index("లో"), text.index("బలమైన") + len("బలమైన")
    after, kept = rebased("రెండో పేరా లో\n\nబలమైన మాట ఉంది.", [change(before, TEXT, 1, start, end, bold=True)])
    assert [after.blocks[item.block].text[item.start:item.end] for item in kept] == ["లో", "బలమైన"]
    assert [item.block for item in kept] == [1, 2]


def test_a_paragraph_typed_in_front_leaves_the_formatting_on_the_old_text() -> None:
    before = parse(PLAIN)
    text = before.blocks[1].text
    start = text.index("బలమైన")
    centred = change(before, PARAGRAPH, 1, alignment="center")
    bold = change(before, TEXT, 1, start, start + len("బలమైన"), bold=True)
    after, kept = rebased("కొత్త పేరా.\n\n" + text, [centred, bold])
    assert [(item.scope, item.block) for item in kept] == [(PARAGRAPH, 2), (TEXT, 2)]
    assert (kept[1].start, kept[1].end) == (start, start + len("బలమైన"))
    assert all(item.anchor == after.blocks[2].text[:ANCHOR_LENGTH] for item in kept)


def test_a_paragraph_typed_after_does_not_take_the_formatting() -> None:
    before = parse(PLAIN)
    centred = change(before, PARAGRAPH, 1, alignment="center")
    _, kept = rebased(before.blocks[1].text + "\n\nతరువాత కొత్త పేరా.", [centred])
    assert [item.block for item in kept] == [1]


def test_both_halves_of_a_split_keep_the_paragraph_formatting() -> None:
    before = parse(PLAIN)
    styled = change(before, PARAGRAPH, 1, alignment="center", starts_page=True)
    _, kept = rebased("రెండో పేరా లో\n\nబలమైన మాట ఉంది.", [styled])
    assert [(item.block, dict(item.values)) for item in kept] == [
        (1, {"alignment": "center", "starts_page": True}),
        (2, {"alignment": "center"}),  # one page break must not become two
    ]


def test_a_page_break_alone_stays_with_the_first_half() -> None:
    before = parse(PLAIN)
    _, kept = rebased("రెండో పేరా లో\n\nబలమైన మాట ఉంది.", [change(before, PARAGRAPH, 1, starts_page=True)])
    assert [item.block for item in kept] == [1]


def test_text_typed_inside_a_formatted_stretch_is_formatted_too() -> None:
    before = parse(PLAIN)
    text = before.blocks[1].text
    start, end = text.index("బలమైన"), text.index("మాట") + len("మాట")
    after, (kept,) = rebased(text.replace("బలమైన మాట", "బలమైన తీయని మాట"), [change(before, TEXT, 1, start, end, bold=True)])
    assert after.blocks[1].text[kept.start:kept.end] == "బలమైన తీయని మాట"


def test_formatting_stays_on_the_right_one_of_a_repeated_word() -> None:
    markdown = "ఒకటి.\n\nరామ వచ్చాడు. రామ నవ్వాడు. రామ వెళ్ళాడు.\n"
    before = parse(markdown)
    text = before.blocks[1].text
    third = text.rindex("రామ")
    front = "ముందు చాలా పొడవైన కొత్త వాక్యం ఒకటి. "
    after = parse(ManuscriptEditor(markdown, before).replace(1, front + text))
    (kept,) = LocalChangeEditor(before).rebase([change(before, TEXT, 1, third, third + 3, bold=True)], 1, after)
    assert kept.start == third + len(front)


def test_an_edit_that_swallows_the_paragraphs_below_does_not_fail() -> None:
    before = parse(PLAIN)
    first = change(before, PARAGRAPH, 0, alignment="right")
    third = change(before, PARAGRAPH, 2, alignment="center")
    bold = change(before, TEXT, 1, 0, 5, bold=True)
    # An opening code fence turns everything below into one code block.
    after = parse(ManuscriptEditor(PLAIN, before).replace(1, "```"))
    assert len(after.blocks) < len(before.blocks)
    kept = LocalChangeEditor(before).rebase([first, third, bold], 1, after)
    assert all(item.block >= 0 for item in kept)
    assert [item.block for item in kept if item.scope == PARAGRAPH and item.anchor == first.anchor] == [0]
    assert not [item for item in kept if item.scope == TEXT], "positions in a restructured paragraph cannot be trusted"