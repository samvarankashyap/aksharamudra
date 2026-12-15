"""Resolve user settings into a :class:`~aksharamudra.styles.StyleSheet`.

:class:`StyleSheetBuilder` is the only place that knows how the flat numbers
in :class:`~aksharamudra.settings.Settings` combine into paragraph styles:
which font a heading falls back to, how bold is produced when the family has
no bold face, which paragraphs may be justified, and so on.  Everything
downstream (layout, PDF, IDML) reads the resulting style sheet and never
looks at the raw settings for typography.
"""

from __future__ import annotations

from dataclasses import replace

from .fonts.face import FontFace
from .fonts.registry import FontRegistry
from .settings import HeadingSettings, Settings
from .styles import (
    BODY_FIRST_STYLE,
    FOLIO_STYLE,
    RUNNING_HEAD_STYLE,
    STYLE_NAME_FOR_ROLE,
    Alignment,
    BreakMode,
    CharacterFormat,
    ParagraphStyle,
    RuleStyle,
    StyleSheet,
)
from .document.model import BlockRole

#: Hanging indent of list items, as a multiple of the body type size.
LIST_INDENT_EMS = 1.5

#: Leading of single-line page furniture, as a multiple of its type size.
FURNITURE_LEADING_RATIO = 1.2


class StyleSheetBuilder:
    """Builds the resolved style sheet for one set of settings."""

    def __init__(self, registry: FontRegistry) -> None:
        """Create a builder that looks fonts up in ``registry``."""
        self.registry = registry

    # -------------------------------------------------------------------- public

    def build(self, settings: Settings, problems: list[str] | None = None) -> StyleSheet:
        """Return the style sheet described by ``settings``.

        Fonts named in the settings but missing from the registry are
        replaced by a default; each replacement is noted in ``problems``.
        """
        self._settings = settings
        self._notes: list[str] = problems if problems is not None else []
        self._features = self._parse_features(settings.shaping.features)
        self._language = settings.shaping.language.strip() or "te"
        self._body_face = self._face(settings.body.font, self.registry.default_text_face(), "Body font")
        self._display_face = self.registry.default_display_face()

        styles = [
            *self._body_styles(),
            self._heading_style(BlockRole.TITLE, settings.title),
            self._heading_style(BlockRole.HEADING, settings.heading),
            self._heading_style(BlockRole.SUBHEADING, settings.subheading),
            self._byline_style(),
            self._quote_style(),
            self._list_style(),
            self._centered_style(),
            self._scene_break_style(),
            self._rule_placeholder_style(),
            self._folio_style(),
            self._running_head_style(),
        ]
        scene = settings.scene_break
        return StyleSheet(
            paragraph_styles={style.name: style for style in styles},
            fallbacks=tuple(self.registry.fallback_faces(self._split_names(settings.shaping.fallback_fonts))),
            quote_group_space=settings.blockquote.space_around,
            list_group_space=settings.body.leading / 2,
            rule=RuleStyle(
                # "ornament" rules are turned into scene breaks by the document
                # analyzer, so nothing is drawn for them here.
                kind=scene.rule_style if scene.rule_style in ("line", "none") else "none",
                length=scene.rule_length / 100.0,
                weight=scene.rule_weight,
                space_before=scene.space_before,
                space_after=scene.space_after,
            ),
        )

    # ------------------------------------------------------------------- helpers

    def _face(self, font_id: str, default: FontFace, what: str) -> FontFace:
        """Return the face for ``font_id``; empty or unknown ids give ``default``."""
        if not font_id:
            return default
        face = self.registry.find(font_id)
        if face is None:
            self._notes.append(f"{what}: font {font_id!r} is not in the fonts folder; using {default.family}")
            return default
        return face

    @staticmethod
    def _split_names(text: str) -> list[str]:
        """Split a comma-separated list, dropping empty items."""
        return [item.strip() for item in text.split(",") if item.strip()]

    @classmethod
    def _parse_features(cls, text: str) -> tuple[tuple[str, bool], ...]:
        """Parse ``"kern, liga, -clig"`` into ``(("kern", True), ..., ("clig", False))``."""
        features = []
        for item in cls._split_names(text):
            enabled = not item.startswith("-")
            tag = item.lstrip("+-").strip()
            if 1 <= len(tag) <= 4:
                features.append((tag, enabled))
        return tuple(features)

    def _format(self, face: FontFace, size: float, tracking: float) -> CharacterFormat:
        """Return a plain character format in ``face`` at ``size``."""
        return CharacterFormat(
            face=face,
            size=size,
            tracking=tracking,
            latin_tracking=self._settings.spacing.latin_spacing,
            features=self._features,
            language=self._language,
        )

    def _emphasis(self, fmt: CharacterFormat) -> tuple[CharacterFormat, CharacterFormat, CharacterFormat]:
        """Return the bold, italic and bold-italic variants of ``fmt``.

        A real bold or italic font is used when the settings name one.
        Otherwise the variant is synthesised: bold by stroking the outlines,
        italic by slanting them.
        """
        emphasis = self._settings.emphasis
        bold_face = self.registry.find(emphasis.bold_font)
        italic_face = self.registry.find(emphasis.italic_font)
        if emphasis.bold_font and bold_face is None:
            self._note_once(f"Bold font {emphasis.bold_font!r} is not in the fonts folder; synthesising bold")
        if emphasis.italic_font and italic_face is None:
            self._note_once(f"Italic font {emphasis.italic_font!r} is not in the fonts folder; synthesising italic")

        bold = fmt.derive(face=bold_face) if bold_face else fmt.derive(faux_bold=emphasis.bold_strength)
        italic = fmt.derive(face=italic_face) if italic_face else fmt.derive(skew=emphasis.italic_angle)
        # Bold italic: start from the bold variant and slant it (a second
        # real font cannot be combined with the first).
        bold_italic = bold.derive(skew=emphasis.italic_angle)
        return bold, italic, bold_italic

    def _note_once(self, message: str) -> None:
        """Record ``message`` unless it has been recorded already."""
        if message not in self._notes:
            self._notes.append(message)

    def _paragraph(self, name: str, fmt: CharacterFormat, leading: float, **attributes) -> ParagraphStyle:
        """Assemble a paragraph style around ``fmt`` and its emphasis variants."""
        bold, italic, bold_italic = self._emphasis(fmt)
        return ParagraphStyle(
            name=name, char=fmt, bold=bold, italic=italic, bold_italic=bold_italic, leading=leading, **attributes
        )

    def _flow_attributes(self) -> dict:
        """Attributes shared by running-prose styles: justification limits,
        word division and widow/orphan control."""
        spacing, breaking, pagination = (
            self._settings.spacing,
            self._settings.line_breaking,
            self._settings.pagination,
        )
        ideal = spacing.word_spacing / 100.0
        return {
            # The limits are kept on the right side of the ideal even if the
            # user typed them the wrong way round.
            "word_space_min": min(spacing.word_spacing_min / 100.0, ideal),
            "word_space_opt": ideal,
            "word_space_max": max(spacing.word_spacing_max / 100.0, ideal),
            "letter_shrink": spacing.akshara_shrink,
            "letter_stretch": spacing.akshara_stretch,
            "break_mode": BreakMode(breaking.akshara_break),
            "break_min_before": breaking.min_aksharas_before,
            "break_min_after": breaking.min_aksharas_after,
            "break_penalty": breaking.break_penalty,
            "keep_sentence_start": breaking.keep_sentence_start,
            "tolerance": breaking.tolerance,
            "orphans": pagination.orphans,
            "widows": pagination.widows,
        }

    def _display_attributes(self) -> dict:
        """Attributes shared by display styles (headings, folios): natural
        word spaces and no word division."""
        ideal = self._settings.spacing.word_spacing / 100.0
        return {
            "word_space_min": ideal,
            "word_space_opt": ideal,
            "word_space_max": ideal,
            "break_mode": BreakMode.OFF,
        }

    # -------------------------------------------------------------------- styles

    def _body_styles(self) -> list[ParagraphStyle]:
        """Return "Body" and "Body First" (the unindented section opener)."""
        body, spacing = self._settings.body, self._settings.spacing
        fmt = self._format(self._body_face, body.size, spacing.akshara_spacing)
        style = self._paragraph(
            STYLE_NAME_FOR_ROLE[BlockRole.BODY],
            fmt,
            body.leading,
            alignment=Alignment(body.alignment),
            first_line_indent=body.first_line_indent,
            space_after=body.paragraph_spacing,
            **self._flow_attributes(),
        )
        first_indent = body.first_line_indent if body.indent_after_heading else 0.0
        return [style, replace(style, name=BODY_FIRST_STYLE, first_line_indent=first_indent)]

    def _heading_style(self, role: BlockRole, heading: HeadingSettings) -> ParagraphStyle:
        """Return the style of one heading level."""
        name = STYLE_NAME_FOR_ROLE[role]
        face = self._face(heading.font, self._display_face, f"{name} font")
        return self._paragraph(
            name,
            self._format(face, heading.size, heading.akshara_spacing),
            heading.leading,
            alignment=Alignment(heading.alignment),
            space_before=heading.space_before,
            space_after=heading.space_after,
            keep_with_next=self._settings.pagination.heading_keep_lines,
            starts_page=heading.starts_page,
            sink=heading.sink,
            **self._display_attributes(),
        )

    def _byline_style(self) -> ParagraphStyle:
        """Return the style of the author line."""
        byline = self._settings.byline
        face = self._face(byline.font, self._body_face, "Author line font")
        return self._paragraph(
            STYLE_NAME_FOR_ROLE[BlockRole.BYLINE],
            self._format(face, byline.size, self._settings.spacing.akshara_spacing),
            byline.leading,
            alignment=Alignment(byline.alignment),
            space_before=byline.space_before,
            space_after=byline.space_after,
            keep_with_next=self._settings.pagination.heading_keep_lines,
            **self._display_attributes(),
        )

    def _quote_style(self) -> ParagraphStyle:
        """Return the style of block-quote paragraphs."""
        quote, body, emphasis = self._settings.blockquote, self._settings.body, self._settings.emphasis
        fmt = self._format(self._body_face, quote.size or body.size, self._settings.spacing.akshara_spacing)
        if quote.italic:
            italic_face = self.registry.find(emphasis.italic_font)
            fmt = fmt.derive(face=italic_face) if italic_face else fmt.derive(skew=emphasis.italic_angle)
        return self._paragraph(
            STYLE_NAME_FOR_ROLE[BlockRole.BLOCKQUOTE],
            fmt,
            quote.leading or body.leading,
            alignment=Alignment(body.alignment),
            left_indent=quote.indent_left,
            right_indent=quote.indent_right,
            space_after=quote.paragraph_spacing,
            **self._flow_attributes(),
        )

    def _list_style(self) -> ParagraphStyle:
        """Return the style of list items: a hanging indent with one tab stop."""
        body = self._settings.body
        hang = round(LIST_INDENT_EMS * body.size, 2)
        fmt = self._format(self._body_face, body.size, self._settings.spacing.akshara_spacing)
        return self._paragraph(
            STYLE_NAME_FOR_ROLE[BlockRole.LIST_ITEM],
            fmt,
            body.leading,
            alignment=Alignment(body.alignment),
            left_indent=hang,
            first_line_indent=-hang,
            tab_stops=(hang,),
            space_after=body.paragraph_spacing,
            **self._flow_attributes(),
        )

    def _centered_style(self) -> ParagraphStyle:
        """Return the style of explicitly centred paragraphs (such as an end mark)."""
        body = self._settings.body
        fmt = self._format(self._body_face, body.size, self._settings.spacing.akshara_spacing)
        return self._paragraph(
            STYLE_NAME_FOR_ROLE[BlockRole.CENTERED],
            fmt,
            body.leading,
            alignment=Alignment.CENTER,
            space_before=body.leading / 2,
            space_after=body.leading / 2,
            **self._display_attributes(),
        )

    def _scene_break_style(self) -> ParagraphStyle:
        """Return the style of scene-break ornament lines."""
        scene, body = self._settings.scene_break, self._settings.body
        face = self._face(scene.font, self._body_face, "Ornament font")
        # Ornaments are never letter-spaced by the akshara setting; the spaces
        # typed between them in the ornament text control their rhythm.
        fmt = self._format(face, scene.size or body.size, 0.0)
        return self._paragraph(
            STYLE_NAME_FOR_ROLE[BlockRole.SCENE_BREAK],
            fmt,
            body.leading,
            alignment=Alignment.CENTER,
            space_before=scene.space_before,
            space_after=scene.space_after,
            keep_with_next=self._settings.pagination.heading_keep_lines,
            **self._display_attributes(),
        )

    def _rule_placeholder_style(self) -> ParagraphStyle:
        """Return the style that reserves the line a thematic break is drawn in."""
        scene, body = self._settings.scene_break, self._settings.body
        fmt = self._format(self._body_face, body.size, 0.0)
        return self._paragraph(
            STYLE_NAME_FOR_ROLE[BlockRole.RULE],
            fmt,
            body.leading,
            alignment=Alignment.CENTER,
            space_before=scene.space_before,
            space_after=scene.space_after,
            # A rule must not be stranded at the foot of a page.
            keep_with_next=self._settings.pagination.heading_keep_lines,
            **self._display_attributes(),
        )

    def _folio_style(self) -> ParagraphStyle:
        """Return the style of page numbers."""
        folio = self._settings.folio
        face = self._face(folio.font, self._body_face, "Page number font")
        return self._paragraph(
            FOLIO_STYLE,
            self._format(face, folio.size, 0.0),
            round(folio.size * FURNITURE_LEADING_RATIO, 2),
            alignment=Alignment.CENTER,
            **self._display_attributes(),
        )

    def _running_head_style(self) -> ParagraphStyle:
        """Return the style of running heads."""
        head = self._settings.running_head
        face = self._face(head.font, self._body_face, "Running head font")
        return self._paragraph(
            RUNNING_HEAD_STYLE,
            self._format(face, head.size, self._settings.spacing.akshara_spacing),
            round(head.size * FURNITURE_LEADING_RATIO, 2),
            alignment=Alignment.CENTER,
            **self._display_attributes(),
        )
