"""Paragraph and character styles: from the layout's style sheet to ``Resources/Styles.xml``.

The translation is done in two steps so that the story writer can reuse it:

1. :class:`StyleMapper` turns a :class:`~aksharamudra.styles.ParagraphStyle`
   or :class:`~aksharamudra.styles.CharacterFormat` into a
   :class:`Formatting` — a plain set of IDML attributes and properties.
2. A ``Formatting`` can be *diffed* against another.  A style based on
   ``Body`` stores only what differs from ``Body``; a paragraph with a local
   change stores only what differs from its style.  This is exactly how
   InDesign itself models "based on" and overrides.

How the typographic model maps to InDesign
    ==============================  =========================================
    akshara spacing (1/1000 em)     ``Tracking``
    word spacing min/opt/max        ``Minimum/Desired/MaximumWordSpacing``
    akshara stretch / shrink        ``Maximum/MinimumLetterSpacing`` (percent
                                    of the space width, InDesign's unit)
    synthetic bold                  a stroke around the glyphs
    synthetic italic                ``Skew``
    orphans / widows                ``KeepFirstLines`` / ``KeepLastLines``
    thematic break                  an empty paragraph with a rule above
    ==============================  =========================================
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Mapping

from ...fonts.face import FontFace
from ...styles import (
    BODY_FIRST_STYLE,
    FOLIO_STYLE,
    STYLE_NAME_FOR_ROLE,
    Alignment,
    CharacterFormat,
    ParagraphStyle,
    StyleSheet,
)
from ...document.model import BlockRole
from ...layout.paginator import RULE_RAISE_EM
from .context import BLACK, NO_CHARACTER_STYLE, NO_PARAGRAPH_STYLE, NO_SWATCH, IdmlOptions, style_id
from .xml import Element, boolean, number, prop

#: Names of the character styles for emphasis.
BOLD, ITALIC, BOLD_ITALIC = "Bold", "Italic", "Bold Italic"
#: The paragraph style all others are based on.
BASE_STYLE = STYLE_NAME_FOR_ROLE[BlockRole.BODY]
RULE_STYLE = STYLE_NAME_FOR_ROLE[BlockRole.RULE]

_JUSTIFICATION = {
    Alignment.JUSTIFY: "LeftJustified",
    Alignment.LEFT: "LeftAlign",
    Alignment.CENTER: "CenterAlign",
    Alignment.RIGHT: "RightAlign",
}


def font_style_name(face: FontFace) -> str:
    """Return the style name InDesign lists the face under (``Regular``, ``Italic`` …)."""
    return face.style or "Regular"


@dataclass
class Formatting:
    """IDML formatting: XML attributes plus typed ``<Properties>`` children."""

    attributes: dict[str, str] = field(default_factory=dict)
    #: Property name → the element written inside ``<Properties>``.
    properties: dict[str, Element] = field(default_factory=dict)

    def differing_from(self, base: "Formatting") -> "Formatting":
        """Return only the entries whose value is not already given by ``base``."""
        return Formatting(
            {name: value for name, value in self.attributes.items() if base.attributes.get(name) != value},
            {
                name: element
                for name, element in self.properties.items()
                if name not in base.properties or base.properties[name].serialize() != element.serialize()
            },
        )

    def overlaid_with(self, other: "Formatting") -> "Formatting":
        """Return this formatting with ``other``'s entries on top."""
        return Formatting({**self.attributes, **other.attributes}, {**self.properties, **other.properties})

    def properties_element(self, *first: Element) -> Element | None:
        """Return the ``<Properties>`` element (``first`` entries lead), or ``None`` if empty."""
        children = [*first, *self.properties.values()]
        return Element("Properties", children=list(children)) if children else None


class StyleMapper:
    """Translates the typesetter's styles into IDML formatting."""

    def __init__(self, options: IdmlOptions, text_width: float, stylesheet: StyleSheet) -> None:
        """``text_width`` is needed for the centred rule of thematic breaks."""
        self.options = options
        self.text_width = text_width
        self.stylesheet = stylesheet

    # ----------------------------------------------------------------- character

    def character(self, fmt: CharacterFormat, *, latin: bool = False) -> Formatting:
        """Return the character-level formatting of ``fmt``.

        ``latin`` selects the spacing of Latin letters and digits instead of
        the akshara spacing.
        """
        bold = fmt.faux_bold > 0
        return Formatting(
            {
                "FontStyle": font_style_name(fmt.face),
                "PointSize": number(fmt.size),
                "Tracking": number(fmt.latin_tracking if latin else fmt.tracking),
                "FillColor": BLACK,
                # A tint of -1 means "full strength"; gray 0.4 is a 60 % tint of black.
                "FillTint": "-1" if fmt.gray <= 0 else number((1.0 - fmt.gray) * 100.0),
                # Synthetic bold: a stroke of the same colour thickens the letters.
                "StrokeColor": BLACK if bold else NO_SWATCH,
                "StrokeWeight": number(fmt.faux_bold * fmt.size / 1000.0) if bold else "0",
                "Skew": number(fmt.skew),
            },
            {"AppliedFont": prop("AppliedFont", "string", fmt.face.family)},
        )

    # ----------------------------------------------------------------- paragraph

    def paragraph(self, style: ParagraphStyle) -> Formatting:
        """Return the complete formatting of a paragraph style."""
        fmt = style.char
        space = fmt.space_width or fmt.size / 4.0
        # InDesign measures letter spacing in percent of the space width.
        to_percent = fmt.size / 1000.0 / space * 100.0
        keep_lines = style.orphans > 1 or style.widows > 1
        formatting = self.character(fmt)
        formatting.attributes.update(
            {
                "KerningMethod": "$ID/Metrics",
                "Composer": self.options.composer,
                "AppliedLanguage": self.options.language_ref,
                "Justification": _JUSTIFICATION[style.alignment],
                "SingleWordJustification": "LeftAlign",
                "LeftIndent": number(style.left_indent),
                "RightIndent": number(style.right_indent),
                "FirstLineIndent": number(style.first_line_indent),
                "SpaceBefore": number(style.space_before),
                "SpaceAfter": number(style.space_after),
                # Telugu words are divided by the typesetter, never by a dictionary.
                "Hyphenation": "false",
                "MinimumWordSpacing": number(style.word_space_min * 100.0),
                "DesiredWordSpacing": number(style.word_space_opt * 100.0),
                "MaximumWordSpacing": number(style.word_space_max * 100.0),
                "MinimumLetterSpacing": number(-style.letter_shrink * to_percent),
                "DesiredLetterSpacing": "0",
                "MaximumLetterSpacing": number(style.letter_stretch * to_percent),
                "MinimumGlyphScaling": "100",
                "DesiredGlyphScaling": "100",
                "MaximumGlyphScaling": "100",
                "StartParagraph": "NextPage" if style.starts_page else "Anywhere",
                "KeepWithNext": str(max(0, min(5, style.keep_with_next))),
                "KeepLinesTogether": boolean(keep_lines),
                "KeepAllLinesTogether": "false",
                "KeepFirstLines": str(max(1, style.orphans)),
                "KeepLastLines": str(max(1, style.widows)),
                "DigitsType": "TeluguDigits" if style.name == FOLIO_STYLE and self.options.telugu_digits else "DefaultDigits",
            }
        )
        formatting.attributes.update(self._rule(style))
        formatting.properties["Leading"] = prop("Leading", "unit", number(style.leading))
        formatting.properties["TabList"] = self._tabs(style)
        if style.name == RULE_STYLE and self.stylesheet.rule.kind == "line":
            formatting.properties["RuleAboveColor"] = prop("RuleAboveColor", "object", BLACK)
            formatting.properties["RuleAboveType"] = prop("RuleAboveType", "object", "StrokeStyle/$ID/Solid")
        return formatting

    def _rule(self, style: ParagraphStyle) -> dict[str, str]:
        """Return the paragraph-rule attributes (a centred line for thematic breaks)."""
        rule = self.stylesheet.rule
        if style.name != RULE_STYLE or rule.kind != "line":
            return {"RuleAbove": "false"}
        side = max(0.0, self.text_width * (1.0 - rule.length) / 2.0)
        return {
            "RuleAbove": "true",
            "RuleAboveLineWeight": number(rule.weight),
            "RuleAboveTint": "-1",
            # InDesign measures from the baseline up to the rule's lower edge;
            # the typesetter centres the rule RULE_RAISE_EM above the baseline.
            "RuleAboveOffset": number(RULE_RAISE_EM * style.char.size - rule.weight / 2.0),
            "RuleAboveLeftIndent": number(side),
            "RuleAboveRightIndent": number(side),
            "RuleAboveWidth": "ColumnWidth",
        }

    @staticmethod
    def _tabs(style: ParagraphStyle) -> Element:
        """Return the tab stops as a ``<TabList>`` (used by list items)."""
        stops = [
            Element(
                "ListItem",
                {"type": "record"},
                [
                    prop("Alignment", "enumeration", "LeftAlign"),
                    prop("AlignmentCharacter", "string", "."),
                    Element("Leader", {"type": "string"}),
                    prop("Position", "unit", number(position)),
                ],
            )
            for position in style.tab_stops
        ]
        return Element("TabList", {"type": "list"}, stops)

    # ------------------------------------------------------------------ emphasis

    def emphasis_styles(self) -> dict[str, Formatting]:
        """Return what each emphasis character style changes, measured on body text."""
        body = self.stylesheet[BASE_STYLE]
        plain = self.character(body.char)
        return {
            BOLD: self.character(body.bold).differing_from(plain),
            ITALIC: self.character(body.italic).differing_from(plain),
            BOLD_ITALIC: self.character(body.bold_italic).differing_from(plain),
        }


def emphasis_style_name(bold: bool, italic: bool) -> str | None:
    """Return the character style for an emphasis combination (``None`` for plain text)."""
    if bold and italic:
        return BOLD_ITALIC
    if bold:
        return BOLD
    if italic:
        return ITALIC
    return None


class StylesWriter:
    """Writes ``Resources/Styles.xml``."""

    def __init__(self, mapper: StyleMapper) -> None:
        """Use ``mapper`` for the translation of every style."""
        self.mapper = mapper

    def build(self) -> list[Element]:
        """Return the three style groups: character, paragraph and object styles."""
        return [self._character_styles(), self._paragraph_styles(), self._object_styles()]

    def _character_styles(self) -> Element:
        group = Element("RootCharacterStyleGroup", {"Self": "u70"})
        group.add(Element("CharacterStyle", {"Self": NO_CHARACTER_STYLE, "Imported": "false", "Name": "$ID/[No character style]"}))
        for name, formatting in self.mapper.emphasis_styles().items():
            style = Element(
                "CharacterStyle",
                {"Self": style_id("CharacterStyle", name), "Imported": "false", "KeyboardShortcut": "0 0", "Name": name, **formatting.attributes},
            )
            style.add(
                formatting.properties_element(
                    prop("BasedOn", "string", "$ID/[No character style]"),
                    prop("PreviewColor", "enumeration", "Nothing"),
                )
            )
            group.add(style)
        return group

    def _paragraph_styles(self) -> Element:
        stylesheet = self.mapper.stylesheet
        group = Element("RootParagraphStyleGroup", {"Self": "u71"})
        group.add(self._root_paragraph_style(stylesheet[BASE_STYLE].char.face.family))
        group.add(
            Element(
                "ParagraphStyle",
                {
                    "Self": "ParagraphStyle/$ID/NormalParagraphStyle",
                    "Name": "$ID/NormalParagraphStyle",
                    "Imported": "false",
                    "NextStyle": "ParagraphStyle/$ID/NormalParagraphStyle",
                    "KeyboardShortcut": "0 0",
                },
                [Element("Properties", children=[prop("BasedOn", "string", "$ID/[No paragraph style]"), prop("PreviewColor", "enumeration", "Nothing")])],
            )
        )
        base = self.mapper.paragraph(stylesheet[BASE_STYLE])
        for name, style in self._ordered(stylesheet.paragraph_styles).items():
            full = self.mapper.paragraph(style)
            if name == BASE_STYLE:
                formatting, based_on = full, prop("BasedOn", "string", "$ID/[No paragraph style]")
            else:
                formatting = full.differing_from(base)
                based_on = prop("BasedOn", "object", style_id("ParagraphStyle", BASE_STYLE))
            # After a heading, a scene break or an opening paragraph comes ordinary text.
            next_style = name if name in (BASE_STYLE, "Block Quote", "List Item", FOLIO_STYLE, "Running Head") else BASE_STYLE
            if name in ("Title", "Heading", "Subheading", "Scene Break", RULE_STYLE) and BODY_FIRST_STYLE in stylesheet.paragraph_styles:
                next_style = BODY_FIRST_STYLE
            element = Element(
                "ParagraphStyle",
                {
                    "Self": style_id("ParagraphStyle", name),
                    "Name": name,
                    "Imported": "false",
                    "NextStyle": style_id("ParagraphStyle", next_style),
                    "KeyboardShortcut": "0 0",
                    **formatting.attributes,
                },
            )
            element.add(formatting.properties_element(based_on, prop("PreviewColor", "enumeration", "Nothing")))
            group.add(element)
        return group

    @staticmethod
    def _ordered(styles: Mapping[str, ParagraphStyle]) -> dict[str, ParagraphStyle]:
        """Return the styles with the base style first (a style must follow its parent)."""
        ordered = {BASE_STYLE: styles[BASE_STYLE]}
        ordered.update({name: style for name, style in styles.items() if name != BASE_STYLE})
        return ordered

    @staticmethod
    def _root_paragraph_style(family: str) -> Element:
        """InDesign's built-in root style, with its factory values.

        Its font is set to the book's text font so that opening the file
        never asks for a font the book does not use.
        """
        return Element(
            "ParagraphStyle",
            {
                "Self": NO_PARAGRAPH_STYLE,
                "Name": "$ID/[No paragraph style]",
                "Imported": "false",
                "FillColor": BLACK,
                "StrokeColor": NO_SWATCH,
                "StrokeWeight": "1",
                "FontStyle": "Regular",
                "PointSize": "12",
                "Tracking": "0",
                "Skew": "0",
                "KerningMethod": "$ID/Metrics",
                "Composer": "HL Composer",
                "AppliedLanguage": "$ID/English: USA",
                "AutoLeading": "120",
                "Justification": "LeftAlign",
                "Hyphenation": "true",
            },
            [Element("Properties", children=[prop("Leading", "enumeration", "Auto"), prop("AppliedFont", "string", family)])],
        )

    @staticmethod
    def _object_styles() -> Element:
        """The built-in object styles; text frames use "[Normal Text Frame]"."""
        frame_options = {
            "EnableFill": "true", "EnableStroke": "true", "EnableParagraphStyle": "false",
            "EnableTextFrameGeneralOptions": "true", "EnableTextFrameBaselineOptions": "true",
            "EnableStoryOptions": "false", "EnableTextWrapAndOthers": "false", "EnableAnchoredObjectOptions": "false",
        }
        based_on = Element("Properties", children=[prop("BasedOn", "string", "$ID/[None]")])
        group = Element("RootObjectStyleGroup", {"Self": "u74"})
        group.add(
            Element(
                "ObjectStyle",
                {
                    "Self": "ObjectStyle/$ID/[None]", "Name": "$ID/[None]", "AppliedParagraphStyle": NO_PARAGRAPH_STYLE,
                    "FillColor": NO_SWATCH, "FillTint": "-1", "StrokeWeight": "0", "StrokeColor": NO_SWATCH, "StrokeTint": "-1",
                },
            ),
            Element(
                "ObjectStyle",
                {
                    "Self": "ObjectStyle/$ID/[Normal Graphics Frame]", "Name": "$ID/[Normal Graphics Frame]",
                    "AppliedParagraphStyle": NO_PARAGRAPH_STYLE, **{**frame_options, "EnableTextFrameGeneralOptions": "false", "EnableTextFrameBaselineOptions": "false"},
                    "FillColor": NO_SWATCH, "StrokeWeight": "1", "StrokeColor": BLACK,
                },
                [based_on],
            ),
            Element(
                "ObjectStyle",
                {
                    "Self": "ObjectStyle/$ID/[Normal Text Frame]", "Name": "$ID/[Normal Text Frame]",
                    "AppliedParagraphStyle": "ParagraphStyle/$ID/NormalParagraphStyle", **frame_options,
                    "FillColor": NO_SWATCH, "StrokeWeight": "0", "StrokeColor": NO_SWATCH,
                },
                [based_on],
            ),
            Element(
                "ObjectStyle",
                {
                    "Self": "ObjectStyle/$ID/[Normal Grid]", "Name": "$ID/[Normal Grid]",
                    "AppliedParagraphStyle": "ParagraphStyle/$ID/NormalParagraphStyle", **{**frame_options, "EnableStoryOptions": "true"},
                    "FillColor": NO_SWATCH, "StrokeWeight": "0", "StrokeColor": NO_SWATCH,
                },
                [based_on],
            ),
        )
        return group
