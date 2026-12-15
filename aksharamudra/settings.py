"""Every user-adjustable value, in one place.

:class:`Settings` is a tree of small dataclasses, one per topic (page,
body text, spacing ...).  It is the single source of truth for three things:

* the **defaults** (the dataclass field defaults);
* **validation**: :meth:`Settings.from_dict` accepts untrusted JSON from the
  browser or a settings file, coerces types, clamps numbers to their allowed
  range and reports what it had to correct;
* the **user interface**: :meth:`Settings.schema` describes every field
  (label, help text, range, unit, choices), and the web page builds its
  controls from that description.  Adding a setting here makes it appear in
  the UI without touching any JavaScript.

Conventions
-----------
* Lengths are points (the UI may display them in mm or inches).
* Spacing between aksharas is in thousandths of an em, like InDesign's
  Tracking, so it scales with the type size.
* Word-space limits are percentages of the font's own space character.
* A font field holds a font id from the font registry; the empty string
  means "choose automatically" (the meaning is given by the field's ``auto``
  text).
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field, fields
from typing import Any, ClassVar, Sequence

from .layout.geometry import PageGeometry
from .local import LocalChange, changes_from_data
from .presets import CUSTOM_PRESET_ID, PagePreset, PageSizeCatalog, default_catalog

# --------------------------------------------------------------------------
# Field declaration helper
# --------------------------------------------------------------------------

#: Field kinds understood by the user interface.
KIND_NUMBER = "number"  #: a float
KIND_LENGTH = "length"  #: a float in points; the UI may show mm or inches
KIND_INTEGER = "integer"
KIND_BOOLEAN = "boolean"
KIND_CHOICE = "choice"  #: one of a fixed list of values
KIND_TEXT = "text"
KIND_FONT = "font"  #: a font id from the registry, or "" for automatic
KIND_PAGE_PRESET = "page_preset"  #: a page-size preset id, or "custom"


def setting(
    default: Any,
    *,
    label: str,
    kind: str,
    help: str = "",
    minimum: float | None = None,
    maximum: float | None = None,
    step: float | None = None,
    unit: str = "",
    choices: Sequence[tuple[str, str]] | None = None,
    advanced: bool = False,
    auto: str = "",
):
    """Declare one setting: a dataclass field plus its UI description.

    ``choices`` is a list of ``(value, label)`` pairs for ``KIND_CHOICE``.
    ``advanced`` fields are tucked away behind a disclosure in the UI.
    ``auto`` is the label shown for the empty value of a font field.
    """
    ui = {
        "label": label,
        "kind": kind,
        "help": help,
        "min": minimum,
        "max": maximum,
        "step": step,
        "unit": unit,
        "choices": [{"value": value, "label": text} for value, text in choices] if choices else None,
        "advanced": advanced,
        "auto": auto,
    }
    return field(default=default, metadata={"ui": ui})


def group(factory, *, title: str, description: str = ""):
    """Declare one group of the settings tree with its heading for the UI."""
    return field(default_factory=factory, metadata={"group": {"title": title, "description": description}})


_TRUE_WORDS = {"1", "true", "yes", "on"}
_FALSE_WORDS = {"0", "false", "no", "off", ""}


def _coerce(ui: dict, value: Any, fallback: Any, where: str, problems: list[str]) -> Any:
    """Convert an untrusted ``value`` to the type the field expects.

    Returns ``fallback`` (the current/default value) and records a message in
    ``problems`` when the value cannot be used.  Numbers outside the allowed
    range are clamped, which is also reported.
    """
    kind = ui["kind"]
    try:
        if kind == KIND_BOOLEAN:
            if isinstance(value, bool):
                return value
            word = str(value).strip().lower()
            if word in _TRUE_WORDS:
                return True
            if word in _FALSE_WORDS:
                return False
            raise ValueError("not a yes/no value")
        if kind in (KIND_NUMBER, KIND_LENGTH, KIND_INTEGER):
            if isinstance(value, bool):
                raise ValueError("not a number")
            number = float(value)
            if number != number or number in (float("inf"), float("-inf")):
                raise ValueError("not a finite number")
            low, high = ui["min"], ui["max"]
            clamped = number
            if low is not None and clamped < low:
                clamped = float(low)
            if high is not None and clamped > high:
                clamped = float(high)
            if clamped != number:
                problems.append(f"{where}: {number:g} is outside {low}..{high}; using {clamped:g}")
            return int(round(clamped)) if kind == KIND_INTEGER else clamped
        if kind == KIND_CHOICE:
            text = str(value)
            allowed = [choice["value"] for choice in ui["choices"]]
            if text not in allowed:
                raise ValueError(f"must be one of {', '.join(allowed)}")
            return text
        # Text-like kinds: plain text, font ids and page-preset ids.
        if value is None:
            return ""
        return str(value)
    except (TypeError, ValueError) as exc:
        problems.append(f"{where}: {value!r} rejected ({exc}); using {fallback!r}")
        return fallback


class SettingsGroup:
    """Base class of every settings group: conversion to/from JSON and UI schema."""

    def to_dict(self) -> dict:
        """Return the group as a plain dictionary."""
        return {f.name: getattr(self, f.name) for f in fields(self)}  # type: ignore[arg-type]

    def updated(self, data: dict | None, where: str, problems: list[str]) -> "SettingsGroup":
        """Return a copy with the valid values of ``data`` applied.

        Unknown keys are ignored; missing keys keep their current value.
        """
        if not isinstance(data, dict):
            if data is not None:
                problems.append(f"{where}: expected an object, got {type(data).__name__}")
            data = {}
        values = {}
        for f in fields(self):  # type: ignore[arg-type]
            current = getattr(self, f.name)
            if f.name in data:
                values[f.name] = _coerce(f.metadata["ui"], data[f.name], current, f"{where}.{f.name}", problems)
            else:
                values[f.name] = current
        return type(self)(**values)

    def schema(self) -> list[dict]:
        """Describe every field of the group for the user interface.

        The ``default`` reported is this instance's value, so the same class
        can describe several groups with different defaults (the three
        heading levels).
        """
        described = []
        for f in fields(self):  # type: ignore[arg-type]
            entry = {"key": f.name, "default": getattr(self, f.name)}
            entry.update(f.metadata["ui"])
            described.append(entry)
        return described


# --------------------------------------------------------------------------
# The groups
# --------------------------------------------------------------------------

_ALIGN_CHOICES = (("left", "Left"), ("center", "Centre"), ("right", "Right"))


@dataclass
class PageSettings(SettingsGroup):
    """Trim size and margins."""

    preset: str = setting(
        "demy-1-8",
        label="Page size",
        kind=KIND_PAGE_PRESET,
        help="Trim size of the book. Choose Custom to enter your own width and height.",
    )
    width: float = setting(
        396.0, label="Width", kind=KIND_LENGTH, minimum=144, maximum=1728, step=0.5, unit="pt",
        help="Page width. Used when the page size is Custom.",
    )
    height: float = setting(
        612.0, label="Height", kind=KIND_LENGTH, minimum=144, maximum=1728, step=0.5, unit="pt",
        help="Page height. Used when the page size is Custom.",
    )
    margin_top: float = setting(
        54.0, label="Top margin", kind=KIND_LENGTH, minimum=0, maximum=432, step=0.5, unit="pt",
    )
    margin_bottom: float = setting(
        60.0, label="Bottom margin", kind=KIND_LENGTH, minimum=0, maximum=432, step=0.5, unit="pt",
    )
    margin_inside: float = setting(
        54.0, label="Inside margin", kind=KIND_LENGTH, minimum=0, maximum=432, step=0.5, unit="pt",
        help="Margin on the spine side (left on right-hand pages).",
    )
    margin_outside: float = setting(
        45.0, label="Outside margin", kind=KIND_LENGTH, minimum=0, maximum=432, step=0.5, unit="pt",
        help="Margin on the fore-edge side.",
    )
    facing_pages: bool = setting(
        True, label="Facing pages", kind=KIND_BOOLEAN,
        help="Mirror the inside and outside margins on left and right pages, as in a bound book.",
    )
    bleed: float = setting(
        0.0, label="Bleed", kind=KIND_LENGTH, minimum=0, maximum=36, step=0.5, unit="pt", advanced=True,
        help="Extra area beyond the trim on each edge. Text-only books need none.",
    )


@dataclass
class BodySettings(SettingsGroup):
    """The running text."""

    font: str = setting(
        "", label="Font", kind=KIND_FONT, auto="Automatic (first Telugu text font)",
        help="Typeface of the body text.",
    )
    size: float = setting(11.5, label="Size", kind=KIND_NUMBER, minimum=5, maximum=48, step=0.25, unit="pt")
    leading: float = setting(
        17.0, label="Line spacing", kind=KIND_NUMBER, minimum=5, maximum=96, step=0.25, unit="pt",
        help="Distance from one baseline to the next (leading).",
    )
    alignment: str = setting(
        "justify", label="Alignment", kind=KIND_CHOICE,
        choices=(("justify", "Justified"), ("left", "Left, ragged right")),
    )
    first_line_indent: float = setting(
        16.0, label="First-line indent", kind=KIND_LENGTH, minimum=0, maximum=144, step=0.5, unit="pt",
        help="Indent that marks the start of each paragraph.",
    )
    paragraph_spacing: float = setting(
        0.0, label="Space between paragraphs", kind=KIND_LENGTH, minimum=0, maximum=72, step=0.5, unit="pt",
        help="Extra space after every paragraph. Books usually use an indent instead (0).",
    )
    indent_after_heading: bool = setting(
        False, label="Indent the opening paragraph", kind=KIND_BOOLEAN,
        help="By convention the first paragraph after a title, heading or scene break is not indented.",
    )


@dataclass
class HeadingSettings(SettingsGroup):
    """One level of heading (used for the title, headings and subheadings)."""

    font: str = setting("", label="Font", kind=KIND_FONT, auto="Automatic (display font)")
    size: float = setting(24.0, label="Size", kind=KIND_NUMBER, minimum=5, maximum=144, step=0.5, unit="pt")
    leading: float = setting(32.0, label="Line spacing", kind=KIND_NUMBER, minimum=5, maximum=200, step=0.5, unit="pt")
    alignment: str = setting("center", label="Alignment", kind=KIND_CHOICE, choices=_ALIGN_CHOICES)
    space_before: float = setting(
        0.0, label="Space before", kind=KIND_LENGTH, minimum=0, maximum=288, step=0.5, unit="pt",
        help="Space above the heading when it falls in the middle of a page.",
    )
    space_after: float = setting(10.0, label="Space after", kind=KIND_LENGTH, minimum=0, maximum=288, step=0.5, unit="pt")
    sink: float = setting(
        0.0, label="Drop from top of page", kind=KIND_LENGTH, minimum=0, maximum=432, step=0.5, unit="pt",
        help="How far the text frame is lowered when this heading starts a page.",
    )
    starts_page: bool = setting(
        False, label="Start on a new page", kind=KIND_BOOLEAN,
        help="Begin every heading of this level on a fresh page (chapter openings).",
    )
    akshara_spacing: float = setting(
        0.0, label="Akshara spacing", kind=KIND_NUMBER, minimum=-100, maximum=500, step=1, unit="‰ em",
        help="Extra space between aksharas in this heading, in thousandths of an em.",
    )


@dataclass
class BylineSettings(SettingsGroup):
    """The author line under the title."""

    detect: bool = setting(
        True, label="Detect author line", kind=KIND_BOOLEAN,
        help="Treat the short paragraph directly under the title as the author line.",
    )
    font: str = setting("", label="Font", kind=KIND_FONT, auto="Same as body text")
    size: float = setting(10.5, label="Size", kind=KIND_NUMBER, minimum=5, maximum=48, step=0.25, unit="pt")
    leading: float = setting(15.0, label="Line spacing", kind=KIND_NUMBER, minimum=5, maximum=96, step=0.25, unit="pt")
    alignment: str = setting("center", label="Alignment", kind=KIND_CHOICE, choices=_ALIGN_CHOICES)
    space_before: float = setting(4.0, label="Space before", kind=KIND_LENGTH, minimum=0, maximum=144, step=0.5, unit="pt")
    space_after: float = setting(26.0, label="Space after", kind=KIND_LENGTH, minimum=0, maximum=288, step=0.5, unit="pt")


@dataclass
class QuoteSettings(SettingsGroup):
    """Quoted passages (Markdown ``>``)."""

    indent_left: float = setting(18.0, label="Left indent", kind=KIND_LENGTH, minimum=0, maximum=144, step=0.5, unit="pt")
    indent_right: float = setting(18.0, label="Right indent", kind=KIND_LENGTH, minimum=0, maximum=144, step=0.5, unit="pt")
    size: float = setting(
        0.0, label="Size", kind=KIND_NUMBER, minimum=0, maximum=48, step=0.25, unit="pt",
        help="Type size of quoted text. 0 uses the body size.",
    )
    leading: float = setting(
        0.0, label="Line spacing", kind=KIND_NUMBER, minimum=0, maximum=96, step=0.25, unit="pt",
        help="Line spacing of quoted text. 0 uses the body line spacing.",
    )
    space_around: float = setting(
        8.5, label="Space above and below", kind=KIND_LENGTH, minimum=0, maximum=72, step=0.5, unit="pt",
        help="Space separating a quoted passage from the text around it.",
    )
    paragraph_spacing: float = setting(
        4.0, label="Space between quoted paragraphs", kind=KIND_LENGTH, minimum=0, maximum=72, step=0.5, unit="pt",
    )
    italic: bool = setting(False, label="Slant quoted text", kind=KIND_BOOLEAN)


@dataclass
class SceneBreakSettings(SettingsGroup):
    """Scene breaks (ornament lines) and thematic breaks (Markdown ``---``)."""

    ornament: str = setting(
        "", label="Ornament", kind=KIND_TEXT,
        help="Text of the scene-break line, e.g. ✦ ✦ ✦. Leave empty to keep what the manuscript has.",
    )
    font: str = setting("", label="Ornament font", kind=KIND_FONT, auto="Same as body text (symbols fall back automatically)")
    size: float = setting(
        0.0, label="Ornament size", kind=KIND_NUMBER, minimum=0, maximum=72, step=0.25, unit="pt",
        help="0 uses the body size.",
    )
    space_before: float = setting(8.5, label="Space before", kind=KIND_LENGTH, minimum=0, maximum=144, step=0.5, unit="pt")
    space_after: float = setting(8.5, label="Space after", kind=KIND_LENGTH, minimum=0, maximum=144, step=0.5, unit="pt")
    rule_style: str = setting(
        "line", label="Rule (---) drawn as", kind=KIND_CHOICE,
        choices=(("line", "Short centred line"), ("ornament", "Scene-break ornament"), ("none", "Blank space only")),
        help="How a Markdown thematic break is shown.",
    )
    rule_length: float = setting(
        25.0, label="Rule length", kind=KIND_NUMBER, minimum=1, maximum=100, step=1, unit="% of text width", advanced=True,
    )
    rule_weight: float = setting(0.5, label="Rule thickness", kind=KIND_NUMBER, minimum=0.1, maximum=6, step=0.1, unit="pt", advanced=True)


@dataclass
class SpacingSettings(SettingsGroup):
    """Akshara spacing and word spacing: the heart of the engine."""

    akshara_spacing: float = setting(
        0.0, label="Akshara spacing", kind=KIND_NUMBER, minimum=-100, maximum=500, step=1, unit="‰ em",
        help="Extra space between aksharas, in thousandths of an em. It is added only between "
        "whole aksharas, never inside one, so conjuncts and vowel signs stay together.",
    )
    latin_spacing: float = setting(
        0.0, label="Latin letter spacing", kind=KIND_NUMBER, minimum=-100, maximum=500, step=1, unit="‰ em",
        help="Extra space between non-Telugu letters and digits.",
    )
    word_spacing: float = setting(
        100.0, label="Word spacing", kind=KIND_NUMBER, minimum=25, maximum=400, step=1, unit="%",
        help="Ideal space between words, as a percentage of the font's own space.",
    )
    word_spacing_min: float = setting(
        80.0, label="Word spacing, minimum", kind=KIND_NUMBER, minimum=25, maximum=400, step=1, unit="%",
        help="How far justification may tighten word spaces.",
    )
    word_spacing_max: float = setting(
        150.0, label="Word spacing, maximum", kind=KIND_NUMBER, minimum=25, maximum=600, step=1, unit="%",
        help="How far justification may widen word spaces before a line counts as loose.",
    )
    akshara_stretch: float = setting(
        20.0, label="Akshara stretch when justifying", kind=KIND_NUMBER, minimum=0, maximum=300, step=1, unit="‰ em",
        help="Extra space justification may add between aksharas to avoid large word gaps. "
        "Telugu words are long and are not divided by default, so a little stretch (20 = 2% of "
        "the type size) keeps justified lines even; 0 leaves all the stretching to the word spaces.",
    )
    akshara_shrink: float = setting(
        0.0, label="Akshara shrink when justifying", kind=KIND_NUMBER, minimum=0, maximum=100, step=1, unit="‰ em",
        help="Space justification may remove between aksharas to fit a line.",
    )


@dataclass
class LineBreakSettings(SettingsGroup):
    """How paragraphs are broken into lines."""

    algorithm: str = setting(
        "optimal", label="Method", kind=KIND_CHOICE,
        choices=(("optimal", "Optimal (whole paragraph)"), ("greedy", "Greedy (line by line)")),
        help="Optimal considers the whole paragraph to even out spacing, like InDesign's Paragraph Composer.",
    )
    akshara_break: str = setting(
        "off", label="Divide words between aksharas", kind=KIND_CHOICE,
        choices=(("off", "Never"), ("hyphen", "Yes, with a hyphen"), ("bare", "Yes, without a hyphen")),
        help="Allow a long word to continue on the next line. Words are only ever divided between aksharas.",
    )
    min_aksharas_before: int = setting(
        2, label="Aksharas before a division", kind=KIND_INTEGER, minimum=1, maximum=10, step=1,
        help="Fewest aksharas left at the end of the line.",
    )
    min_aksharas_after: int = setting(
        2, label="Aksharas after a division", kind=KIND_INTEGER, minimum=1, maximum=10, step=1,
        help="Fewest aksharas carried to the next line.",
    )
    keep_sentence_start: bool = setting(
        True, label="Keep a sentence's first word off the line end", kind=KIND_BOOLEAN,
        help="A line never ends with the lone first word of a new sentence: the word moves to the next line "
        "(or takes the following word along). Sentences end in . ! ? … or a danda.",
    )
    break_penalty: float = setting(
        50.0, label="Division cost", kind=KIND_NUMBER, minimum=0, maximum=10000, step=10, advanced=True,
        help="Higher values make the optimal method divide words less often.",
    )
    tolerance: float = setting(
        2.0, label="Looseness tolerance", kind=KIND_NUMBER, minimum=1, maximum=20, step=0.5, advanced=True,
        help="How many times the allowed stretch a line may use before the optimal method rejects it.",
    )


@dataclass
class PaginationSettings(SettingsGroup):
    """How lines are distributed over pages."""

    widows: int = setting(
        2, label="Widow lines", kind=KIND_INTEGER, minimum=1, maximum=6, step=1,
        help="Fewest lines of a paragraph allowed at the top of a page.",
    )
    orphans: int = setting(
        2, label="Orphan lines", kind=KIND_INTEGER, minimum=1, maximum=6, step=1,
        help="Fewest lines of a paragraph allowed at the bottom of a page.",
    )
    heading_keep_lines: int = setting(
        2, label="Lines kept with a heading", kind=KIND_INTEGER, minimum=0, maximum=6, step=1,
        help="A heading or scene break is never left at the bottom of a page without this many following lines.",
    )


@dataclass
class FolioSettings(SettingsGroup):
    """Page numbers."""

    show: bool = setting(True, label="Show page numbers", kind=KIND_BOOLEAN)
    position: str = setting(
        "bottom-center", label="Position", kind=KIND_CHOICE,
        choices=(
            ("bottom-center", "Bottom, centred"),
            ("bottom-outside", "Bottom, outside corner"),
            ("top-center", "Top, centred"),
            ("top-outside", "Top, outside corner"),
        ),
    )
    numerals: str = setting(
        "latin", label="Numerals", kind=KIND_CHOICE,
        choices=(("latin", "1 2 3"), ("telugu", "౧ ౨ ౩")),
    )
    font: str = setting("", label="Font", kind=KIND_FONT, auto="Same as body text")
    size: float = setting(9.5, label="Size", kind=KIND_NUMBER, minimum=5, maximum=36, step=0.25, unit="pt")
    gap: float = setting(
        24.0, label="Distance from text", kind=KIND_LENGTH, minimum=0, maximum=144, step=0.5, unit="pt",
        help="Distance from the edge of the text area to the baseline of the page number.",
    )
    start_number: int = setting(1, label="First page number", kind=KIND_INTEGER, minimum=1, maximum=9999, step=1)
    show_on_first_page: bool = setting(True, label="Number the first page", kind=KIND_BOOLEAN)


@dataclass
class RunningHeadSettings(SettingsGroup):
    """Running heads: the line of text repeated at the top of each page."""

    show: bool = setting(False, label="Show running heads", kind=KIND_BOOLEAN)
    verso_text: str = setting(
        "{title}", label="Left-hand pages", kind=KIND_TEXT,
        help="Text on left-hand pages. {title} and {author} are replaced from the manuscript.",
    )
    recto_text: str = setting("{author}", label="Right-hand pages", kind=KIND_TEXT)
    font: str = setting("", label="Font", kind=KIND_FONT, auto="Same as body text")
    size: float = setting(9.0, label="Size", kind=KIND_NUMBER, minimum=5, maximum=36, step=0.25, unit="pt")
    gap: float = setting(
        18.0, label="Distance from text", kind=KIND_LENGTH, minimum=0, maximum=144, step=0.5, unit="pt",
        help="Distance from the running head's baseline down to the top of the text area.",
    )
    alignment: str = setting(
        "center", label="Alignment", kind=KIND_CHOICE,
        choices=(("center", "Centred"), ("outside", "Outside edge"), ("inside", "Inside edge")),
    )
    skip_first_page: bool = setting(True, label="Omit on the first page", kind=KIND_BOOLEAN)


@dataclass
class EmphasisSettings(SettingsGroup):
    """Bold and italic.  Most Telugu families have neither, so both can be synthesised."""

    bold_font: str = setting("", label="Bold font", kind=KIND_FONT, auto="Synthesise from the text font")
    bold_strength: float = setting(
        28.0, label="Synthetic bold strength", kind=KIND_NUMBER, minimum=0, maximum=120, step=1, unit="‰ em",
        help="Thickness of the outline added to fake a bold weight.",
    )
    italic_font: str = setting("", label="Italic font", kind=KIND_FONT, auto="Synthesise from the text font")
    italic_angle: float = setting(
        12.0, label="Synthetic italic angle", kind=KIND_NUMBER, minimum=0, maximum=30, step=1, unit="°",
    )


@dataclass
class ShapingSettings(SettingsGroup):
    """Text analysis and OpenType shaping options."""

    language: str = setting(
        "te", label="Language", kind=KIND_TEXT, advanced=True,
        help="BCP 47 language tag given to the shaper and written to the IDML file.",
    )
    features: str = setting(
        "", label="OpenType features", kind=KIND_TEXT, advanced=True,
        help="Comma-separated feature tags to switch on, or off with a leading minus: kern, liga, -clig.",
    )
    fallback_fonts: str = setting(
        "", label="Fallback fonts", kind=KIND_TEXT, advanced=True,
        help="Comma-separated font ids tried for characters the chosen font lacks. Empty tries every installed font.",
    )
    final_virama: str = setting(
        "separate", label="Word-final pollu", kind=KIND_CHOICE, advanced=True,
        choices=(("separate", "Its own akshara"), ("attach", "Joined to the previous akshara")),
        help="Whether a consonant with a virama at the end of a word (as in రామన్) may be spaced away from the akshara before it.",
    )


@dataclass
class PdfSettings(SettingsGroup):
    """PDF output."""

    title: str = setting("", label="Document title", kind=KIND_TEXT, help="PDF metadata. Empty uses the manuscript's title.")
    author: str = setting("", label="Author", kind=KIND_TEXT, help="PDF metadata. Empty uses the manuscript's author line.")
    show_frames: bool = setting(False, label="Show text frames", kind=KIND_BOOLEAN, help="Outline the margins on every page.")
    show_baselines: bool = setting(False, label="Show baselines", kind=KIND_BOOLEAN)
    show_aksharas: bool = setting(
        False, label="Show akshara boxes", kind=KIND_BOOLEAN,
        help="Draw a box around every akshara, to see exactly where spacing can be added.",
    )
    crop_marks: bool = setting(False, label="Crop marks", kind=KIND_BOOLEAN, advanced=True)


@dataclass
class IdmlSettings(SettingsGroup):
    """InDesign (IDML) output."""

    line_breaks: str = setting(
        "reflow", label="Line breaks", kind=KIND_CHOICE,
        choices=(("reflow", "Let InDesign compose"), ("locked", "Lock to the preview")),
        help="Reflow gives normal editable paragraphs, which InDesign breaks with its own composer. "
        "Locked forces the same line and page breaks as the PDF.",
    )
    composer: str = setting(
        "paragraph", label="Composer", kind=KIND_CHOICE, advanced=True,
        choices=(("paragraph", "World-Ready Paragraph Composer"), ("single-line", "World-Ready Single-line Composer")),
        help="Telugu needs one of InDesign's World-Ready composers.",
    )
    smart_reflow: bool = setting(
        True, label="Smart text reflow", kind=KIND_BOOLEAN, advanced=True,
        help="Let InDesign add or remove pages if the text runs longer or shorter there.",
    )
    document_name: str = setting("", label="Document name", kind=KIND_TEXT, advanced=True, help="Empty uses the manuscript's title.")


# --------------------------------------------------------------------------
# The root
# --------------------------------------------------------------------------


def _title_defaults() -> HeadingSettings:
    """Defaults for the work's title (Markdown ``#``)."""
    return HeadingSettings(size=24.0, leading=32.0, alignment="center", space_before=0.0, space_after=6.0, sink=36.0)


def _heading_defaults() -> HeadingSettings:
    """Defaults for chapter/section headings (``##``)."""
    return HeadingSettings(size=15.0, leading=22.0, alignment="center", space_before=22.0, space_after=10.0)


def _subheading_defaults() -> HeadingSettings:
    """Defaults for lower-level headings (``###`` and deeper)."""
    return HeadingSettings(size=12.5, leading=18.0, alignment="left", space_before=14.0, space_after=6.0)


@dataclass
class Settings:
    """All settings for one render."""

    page: PageSettings = group(PageSettings, title="Page", description="Trim size and margins.")
    body: BodySettings = group(BodySettings, title="Body text", description="The running text of the book.")
    spacing: SpacingSettings = group(
        SpacingSettings, title="Akshara & word spacing",
        description="Spacing between aksharas and between words, and how justification may flex them.",
    )
    line_breaking: LineBreakSettings = group(
        LineBreakSettings, title="Line breaking", description="How paragraphs are broken into lines."
    )
    title: HeadingSettings = group(_title_defaults, title="Title", description="The work's title (Markdown #).")
    byline: BylineSettings = group(BylineSettings, title="Author line", description="The line under the title.")
    heading: HeadingSettings = group(_heading_defaults, title="Headings", description="Chapter or section headings (##).")
    subheading: HeadingSettings = group(
        _subheading_defaults, title="Subheadings", description="Lower-level headings (### and deeper)."
    )
    blockquote: QuoteSettings = group(QuoteSettings, title="Quoted passages", description="Markdown block quotes (>).")
    scene_break: SceneBreakSettings = group(
        SceneBreakSettings, title="Scene breaks & rules", description="Ornament lines and thematic breaks."
    )
    pagination: PaginationSettings = group(
        PaginationSettings, title="Pagination", description="Widow and orphan control."
    )
    folio: FolioSettings = group(FolioSettings, title="Page numbers")
    running_head: RunningHeadSettings = group(RunningHeadSettings, title="Running heads")
    emphasis: EmphasisSettings = group(EmphasisSettings, title="Bold & italic")
    shaping: ShapingSettings = group(ShapingSettings, title="Shaping", description="Text analysis and OpenType options.")
    pdf: PdfSettings = group(PdfSettings, title="PDF", description="PDF metadata and diagnostic overlays.")
    idml: IdmlSettings = group(IdmlSettings, title="InDesign (IDML)", description="Options for the IDML export.")

    #: Formatting that applies to a selection only (see :mod:`aksharamudra.local`).
    #: Not a settings group: it has no place in the settings panel.
    local_changes: list[LocalChange] = field(default_factory=list)

    #: Bumped when the meaning of a stored setting changes.
    FORMAT_VERSION: ClassVar[int] = 1
    #: Key of the local changes in the JSON form.
    LOCAL_KEY: ClassVar[str] = "local_changes"

    @classmethod
    def _groups(cls):
        """Return the dataclass fields that are settings groups."""
        return [f for f in fields(cls) if "group" in f.metadata]

    # ----------------------------------------------------------- serialisation

    def to_dict(self) -> dict:
        """Return the whole tree as plain JSON-friendly dictionaries."""
        data = {f.name: getattr(self, f.name).to_dict() for f in self._groups()}
        data[self.LOCAL_KEY] = [change.to_dict() for change in self.local_changes]
        return data

    @classmethod
    def from_dict(cls, data: dict | None, problems: list[str] | None = None) -> "Settings":
        """Build settings from untrusted data, falling back to defaults.

        Missing groups and keys keep their defaults, unknown keys are ignored,
        and invalid values are replaced by the default.  A description of
        every correction is appended to ``problems`` when a list is given.
        """
        notes: list[str] = problems if problems is not None else []
        if not isinstance(data, dict):
            if data is not None:
                notes.append(f"settings: expected an object, got {type(data).__name__}")
            data = {}
        defaults = cls()
        values = {
            f.name: getattr(defaults, f.name).updated(data.get(f.name), f.name, notes) for f in cls._groups()
        }
        return cls(**values, local_changes=changes_from_data(data.get(cls.LOCAL_KEY), notes))

    def copy(self) -> "Settings":
        """Return an independent copy."""
        return Settings.from_dict(self.to_dict())

    def fingerprint(self) -> str:
        """Return a short stable hash of all values (used as a cache key)."""
        canonical = json.dumps(self.to_dict(), sort_keys=True, ensure_ascii=False)
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:16]

    @classmethod
    def schema(cls) -> list[dict]:
        """Describe every group and field for the user interface."""
        defaults = cls()
        described = []
        for f in cls._groups():
            meta = f.metadata["group"]
            described.append(
                {
                    "key": f.name,
                    "title": meta["title"],
                    "description": meta["description"],
                    "fields": getattr(defaults, f.name).schema(),
                }
            )
        return described

    # ------------------------------------------------------------------- pages

    def page_size(self, catalog: PageSizeCatalog | None = None) -> tuple[float, float]:
        """Return the page ``(width, height)`` in points.

        A named preset supplies its own dimensions; ``custom`` (or an unknown
        preset id) uses the ``width`` and ``height`` fields.
        """
        if self.page.preset and self.page.preset != CUSTOM_PRESET_ID:
            preset = (catalog or default_catalog()).find(self.page.preset)
            if preset is not None:
                return preset.width_pt, preset.height_pt
        return self.page.width, self.page.height

    def page_geometry(self, catalog: PageSizeCatalog | None = None) -> PageGeometry:
        """Return the page geometry (size and margins) these settings describe."""
        width, height = self.page_size(catalog)
        return PageGeometry(
            width=width,
            height=height,
            margin_top=self.page.margin_top,
            margin_bottom=self.page.margin_bottom,
            margin_inside=self.page.margin_inside,
            margin_outside=self.page.margin_outside,
            facing_pages=self.page.facing_pages,
            bleed=self.page.bleed,
        )

    def apply_page_preset(self, preset: PagePreset, *, margins: bool = True, type_size: bool = False) -> None:
        """Switch to ``preset`` in place.

        ``margins`` also adopts the preset's recommended margins;
        ``type_size`` also adopts its recommended body size and leading.
        """
        self.page.preset = preset.id
        self.page.width = preset.width_pt
        self.page.height = preset.height_pt
        if margins:
            self.page.margin_top = preset.margins.top
            self.page.margin_bottom = preset.margins.bottom
            self.page.margin_inside = preset.margins.inside
            self.page.margin_outside = preset.margins.outside
        if type_size:
            self.body.size = preset.body_pt
            self.body.leading = preset.leading_pt
