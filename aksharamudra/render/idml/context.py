"""Shared state of one IDML export: options, identifiers and names.

Every object in an IDML package has a ``Self`` identifier that other
objects refer to (a text frame names its story, a page names its master).
:class:`IdAllocator` hands out those identifiers in a fixed order so that
exporting the same book twice gives identical files.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:  # for type hints only
    from ...settings import Settings

#: InDesign's names for its World-Ready composers (the only ones that shape Telugu).
COMPOSERS = {
    "paragraph": "HL Composer Optyca",
    "single-line": "HL Single Optyca",
}
#: InDesign language names by the language code used for shaping.
LANGUAGES = {
    "te": "te_IN", "hi": "hi_IN", "kn": "kn_IN", "ta": "ta_IN", "ml": "ml_IN",
    "mr": "mr_IN", "bn": "bn_IN", "gu": "gu_IN", "pa": "pa_IN", "or": "or_IN",
}
#: Line-break modes of the export.
REFLOW = "reflow"
LOCKED = "locked"

#: Identifiers that never change.
LAYER_ID = "ub0"
NO_CHARACTER_STYLE = "CharacterStyle/$ID/[No character style]"
NO_PARAGRAPH_STYLE = "ParagraphStyle/$ID/[No paragraph style]"
TEXT_FRAME_STYLE = "ObjectStyle/$ID/[Normal Text Frame]"
BLACK = "Color/Black"
NO_SWATCH = "Swatch/None"


def style_id(kind: str, name: str) -> str:
    """Return the ``Self`` of a named style, e.g. ``ParagraphStyle/Body First``.

    IDML escapes a colon in such identifiers as ``%3a``.
    """
    return f"{kind}/{name.replace('%', '%25').replace(':', '%3a')}"


class IdAllocator:
    """Hands out ``Self`` identifiers: ``u100``, ``u101`` …"""

    def __init__(self, start: int = 0x100) -> None:
        """Begin counting at ``start``."""
        self._next = start

    def new(self) -> str:
        """Return a fresh identifier."""
        value = f"u{self._next:x}"
        self._next += 1
        return value


@dataclass(frozen=True)
class IdmlOptions:
    """Choices that shape the IDML export."""

    #: ``"reflow"``: InDesign breaks the lines itself.  ``"locked"``: every
    #: line break of the preview is written as a forced line break.
    line_breaks: str = REFLOW
    #: InDesign composer name.
    composer: str = COMPOSERS["paragraph"]
    #: InDesign language name without the ``$ID/`` prefix, e.g. ``te_IN``.
    language: str = "te_IN"
    #: Let InDesign add or remove pages when the text runs long or short.
    smart_reflow: bool = True
    #: Number printed on the first page.
    first_page_number: int = 1
    #: Print page numbers in Telugu digits.
    telugu_digits: bool = False

    @classmethod
    def from_settings(cls, settings: "Settings") -> "IdmlOptions":
        """Read the options from the settings."""
        language = (settings.shaping.language or "te").split("-")[0].lower()
        return cls(
            line_breaks=LOCKED if settings.idml.line_breaks == LOCKED else REFLOW,
            composer=COMPOSERS.get(settings.idml.composer, COMPOSERS["paragraph"]),
            language=LANGUAGES.get(language, "te_IN"),
            smart_reflow=settings.idml.smart_reflow,
            first_page_number=settings.folio.start_number,
            telugu_digits=settings.folio.numerals == "telugu",
        )

    @property
    def language_ref(self) -> str:
        """The value of ``AppliedLanguage``."""
        return f"$ID/{self.language}"
