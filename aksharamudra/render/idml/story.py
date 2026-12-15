"""Stories: the text of the book as IDML ``Story`` files.

A story is a sequence of paragraphs (``ParagraphStyleRange``), each made of
runs of equally formatted characters (``CharacterStyleRange``).

The text of each paragraph comes from the manuscript; its formatting comes
from the *composed* paragraph, because only the layout knows which
characters were drawn with a fallback font (the ornament ✦ is not in a
Telugu text font) and where the lines were broken.

Line-break modes
    ``reflow``  The paragraph is written as it is; InDesign breaks the lines.
    ``locked``  A forced line break (U+2028) is written where the preview
                broke each line, and a hyphen where a word was divided.
                InDesign justifies a line that ends in a forced break, so the
                lines come out as in the PDF.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable, Sequence

from ...document.model import FORCED_LINE_BREAK, Block
from ...layout.model import ComposedBlock
from ...styles import BreakMode, CharacterFormat, ParagraphStyle, StyleSheet
from ...text.sentences import SentenceScanner
from .context import LOCKED, NO_CHARACTER_STYLE, IdmlOptions, style_id
from .styles import Formatting, StyleMapper, emphasis_style_name
from .xml import Element, Instruction, Node, document

#: InDesign's marker for the automatic page number.
PAGE_NUMBER = Instruction("ACE", "18")
#: Placeholder for the page number in running-head templates.
PAGE_PLACEHOLDER = "{page}"


@dataclass(frozen=True)
class CharKey:
    """Formatting of one character, as far as it can differ inside a paragraph."""

    bold: bool
    italic: bool
    #: The format the typesetter really used (it includes fallback fonts and
    #: local formatting).
    fmt: CharacterFormat
    latin: bool
    #: Part of a stretch InDesign must keep on one line (the first two words
    #: of a sentence, see :mod:`aksharamudra.text.sentences`).
    no_break: bool = False


@dataclass
class Span:
    """A run of characters with the same :class:`CharKey`."""

    text: str
    key: CharKey


class ParagraphText:
    """Works out the characters of one paragraph and their formatting."""

    def __init__(self, composed: ComposedBlock, locked: bool) -> None:
        """``locked`` writes the preview's line breaks into the text."""
        self.composed = composed
        self.block: Block = composed.block
        self.style: ParagraphStyle = composed.style
        self.locked = locked

    def spans(self) -> list[Span]:
        """Return the paragraph as spans of equally formatted text."""
        text = self.block.text
        keys = self._keys(text)
        spans: list[Span] = []
        for piece, key in self._marker():
            self._append(spans, piece, key)
        for start, end, extra in self._segments(text):
            for index in range(start, end):
                self._append(spans, text[index], keys[index])
            if extra:
                key = keys[end - 1] if end > start else self._plain_key()
                self._append(spans, extra, key)
        return spans

    # ------------------------------------------------------------------ internal

    def _plain_key(self) -> CharKey:
        """Formatting of unemphasised text in the paragraph's own font."""
        return CharKey(False, False, self.style.char, False)

    def _keys(self, text: str) -> list[CharKey]:
        """Return the formatting of every character of ``text``."""
        # Emphasis comes from the manuscript's runs ...
        emphasis: list[tuple[bool, bool]] = []
        for run in self.block.runs:
            local = dict(run.local)
            flags = (bool(local.get("bold", run.bold)), bool(local.get("italic", run.italic)))
            emphasis.extend([flags] * len(run.text))
        emphasis.extend([(False, False)] * (len(text) - len(emphasis)))
        # ... the format (fallback font? local size?) and the Latin flag from
        # the composed atoms.
        formats: list[CharacterFormat | None] = [None] * len(text)
        latin = [False] * len(text)
        for line in self.composed.lines:
            for placed in line.atoms:
                atom = placed.atom
                if atom.synthetic:
                    continue
                for index in range(atom.start, min(atom.end, len(text))):
                    formats[index] = atom.fmt
                    latin[index] = atom.latin
        # The first two words of a sentence stay on one line.  The typesetter
        # did that itself; InDesign is told with "No Break".
        kept = [False] * len(text)
        if self.style.keep_sentence_start:
            for opener in SentenceScanner().openers(text):
                for index in range(opener.start, opener.next_end):
                    kept[index] = True
        keys: list[CharKey] = []
        previous: CharacterFormat | None = None
        for index in range(len(text)):
            bold, italic = emphasis[index]
            # Characters the layout dropped (spaces at a line end) take the
            # format of the text before them.
            fmt = formats[index] or previous or self.style.format_for(bold, italic)
            previous = fmt
            keys.append(CharKey(bold, italic, fmt, latin[index], kept[index]))
        return keys

    def _marker(self) -> Iterable[tuple[str, CharKey]]:
        """Yield the list marker ("1." and a tab) that the layout put before the text."""
        if not self.composed.lines:
            return
        for placed in self.composed.lines[0].atoms:
            atom = placed.atom
            if not atom.synthetic:
                break
            yield atom.text, CharKey(False, False, atom.fmt, False)

    def _segments(self, text: str) -> Iterable[tuple[int, int, str]]:
        """Yield ``(start, end, extra)``: slices of the text and what to write after each.

        In reflow mode the whole text is one segment.  In locked mode every
        line is a segment followed by a forced line break (and a hyphen if
        the word was divided there); the spaces the break swallowed are left out.
        """
        lines = self.composed.lines
        if not self.locked or len(lines) < 2:
            yield 0, len(text), ""
            return
        hyphen = "-" if self.style.break_mode is BreakMode.HYPHEN else ""
        for number, line in enumerate(lines):
            is_last = number == len(lines) - 1
            end = len(text) if is_last else line.end
            if is_last:
                extra = ""
            elif FORCED_LINE_BREAK in text[line.start:lines[number + 1].start]:
                # The manuscript already breaks the line here.
                end, extra = lines[number + 1].start, ""
            else:
                # The line's range includes the space it was broken at; the
                # forced break takes that space's place.
                while end > line.start and text[end - 1] in " \t":
                    end -= 1
                extra = (hyphen if line.hyphenated else "") + FORCED_LINE_BREAK
            yield line.start, end, extra

    @staticmethod
    def _append(spans: list[Span], text: str, key: CharKey) -> None:
        """Add ``text`` to the last span if the formatting matches, else start a new one."""
        if spans and spans[-1].key == key:
            spans[-1].text += text
        else:
            spans.append(Span(text, key))


class StoryWriter:
    """Builds ``Story`` files."""

    def __init__(self, mapper: StyleMapper, options: IdmlOptions) -> None:
        """Use ``mapper`` to translate formatting."""
        self.mapper = mapper
        self.options = options
        self.stylesheet: StyleSheet = mapper.stylesheet
        self._emphasis = mapper.emphasis_styles()
        self._named: dict[str, Formatting] = {}

    # ------------------------------------------------------------------- stories

    def main_story(self, story_id: str, blocks: Sequence[ComposedBlock]) -> bytes:
        """Return the story holding the whole text of the book."""
        locked = self.options.line_breaks == LOCKED
        paragraphs = []
        for position, composed in enumerate(blocks):
            spans = ParagraphText(composed, locked).spans()
            paragraphs.append(
                self.paragraph(
                    composed.style,
                    [(span.text, span.key) for span in spans],
                    ends_story=position == len(blocks) - 1,
                    first_in_story=position == 0,
                )
            )
        return self._story(story_id, paragraphs)

    def furniture_story(self, story_id: str, style: ParagraphStyle, template: str) -> bytes:
        """Return a one-paragraph story for a folio or running head.

        ``template`` may contain ``{page}``, which becomes InDesign's
        automatic page number.
        """
        key = CharKey(False, False, style.char, False)
        pieces: list[tuple[Node, CharKey]] = []
        parts = template.split(PAGE_PLACEHOLDER)
        for index, part in enumerate(parts):
            if part:
                pieces.append((part, key))
            if index < len(parts) - 1:
                pieces.append((PAGE_NUMBER, key))
        return self._story(story_id, [self.paragraph(style, pieces, ends_story=True)])

    # ---------------------------------------------------------------- paragraphs

    def paragraph(
        self,
        style: ParagraphStyle,
        pieces: Sequence[tuple[Node, CharKey]],
        *,
        ends_story: bool = False,
        first_in_story: bool = False,
    ) -> Element:
        """Return one ``ParagraphStyleRange``.

        ``style`` may carry per-paragraph overrides; they are written as
        local formatting on top of the named style.
        """
        named = self._named_formatting(style.name)
        local = self.mapper.paragraph(style).differing_from(named)
        if first_in_story and named.attributes.get("StartParagraph") != "Anywhere":
            # The text already starts at the top of the first page.
            local.attributes["StartParagraph"] = "Anywhere"
        paragraph = Element(
            "ParagraphStyleRange",
            {"AppliedParagraphStyle": style_id("ParagraphStyle", style.name), **local.attributes},
        )
        paragraph.add(local.properties_element())
        base = self.mapper.character(style.char)
        ranges = [self._character_range(style, base, content, key) for content, key in pieces]
        if not ranges:
            ranges.append(Element("CharacterStyleRange", {"AppliedCharacterStyle": NO_CHARACTER_STYLE}))
        if not ends_story:
            ranges[-1].add(Element("Br"))
        return paragraph.add(*ranges)

    def _character_range(self, style: ParagraphStyle, base: Formatting, content: Node, key: CharKey) -> Element:
        """Return one ``CharacterStyleRange`` with its text."""
        wanted = self.mapper.character(key.fmt, latin=key.latin)
        name = emphasis_style_name(key.bold, key.italic)
        given = base.overlaid_with(self._emphasis[name]) if name else base
        # What the paragraph style and the character style do not already say.
        local = wanted.differing_from(given)
        if key.no_break:
            local.attributes["NoBreak"] = "true"
        element = Element(
            "CharacterStyleRange",
            {"AppliedCharacterStyle": style_id("CharacterStyle", name) if name else NO_CHARACTER_STYLE, **local.attributes},
        )
        element.add(local.properties_element())
        return element.add(Element("Content", children=[content]))

    def _named_formatting(self, name: str) -> Formatting:
        """Return (and remember) the full formatting of a named paragraph style."""
        if name not in self._named:
            self._named[name] = self.mapper.paragraph(self.stylesheet[name])
        return self._named[name]

    # ------------------------------------------------------------------ internal

    @staticmethod
    def _story(story_id: str, paragraphs: Sequence[Element]) -> bytes:
        """Wrap paragraphs in a complete story file."""
        story = Element(
            "Story",
            {
                "Self": story_id, "AppliedTOCStyle": "n", "UserText": "true", "IsEndnoteStory": "false",
                "TrackChanges": "false", "StoryTitle": "$ID/", "AppliedNamedGrid": "n",
            },
        )
        story.add(
            Element(
                "StoryPreference",
                {
                    "OpticalMarginAlignment": "false", "OpticalMarginSize": "12", "FrameType": "TextFrameType",
                    "StoryOrientation": "Horizontal", "StoryDirection": "LeftToRightDirection",
                },
            ),
            Element("InCopyExportOption", {"IncludeGraphicProxies": "true", "IncludeAllResources": "false"}),
            *paragraphs,
        )
        return document("Story", story)
