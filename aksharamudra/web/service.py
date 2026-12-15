"""What the web API does, free of any Flask code.

:class:`PreviewService` turns plain request data (dictionaries decoded from
JSON) into results (bytes and dictionaries).  The HTTP layer in
:mod:`aksharamudra.web.api` only decodes requests and encodes responses, so
everything here can be tested without a web server.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from .. import __version__
from ..document.local_changes import BlockLocator, LocalChangeEditor
from ..errors import SettingsError
from .inputs import read_manuscript, read_settings
from ..layout.selection import PageMapBuilder, SelectionInspector
from ..local import local_schema
from ..pipeline import Typesetter
from ..presets import CUSTOM_PRESET_ID
from ..settings import Settings
from ..settings_record import SettingsRecord
from ..text.akshara import AksharaTokenizer, TokenizerOptions
from ..text.units import UnitKind

#: Longest text the akshara inspector analyses.
MAX_INSPECTOR_CHARS = 5_000
#: How many problem messages are sent with a preview (the rest are counted).
MAX_PROBLEMS = 25


@dataclass(frozen=True)
class Sample:
    """The manuscript the editor opens with."""

    name: str = "untitled.md"
    markdown: str = ""

    @classmethod
    def load(cls, path: str | Path | None) -> "Sample":
        """Read the sample from ``path``; an absent or unreadable file gives an empty sample."""
        if not path:
            return cls()
        file = Path(path)
        try:
            return cls(name=file.name, markdown=file.read_text(encoding="utf-8"))
        except OSError:
            return cls()


@dataclass(frozen=True)
class Export:
    """A file ready to be downloaded."""

    data: bytes
    filename: str
    mimetype: str


@dataclass
class Preview:
    """A rendered preview: the PDF and what the status bar shows about it."""

    pdf: bytes
    info: dict = field(default_factory=dict)


class PreviewService:
    """The operations behind the web API."""

    #: Export kinds: file extension and MIME type.
    EXPORTS = {
        "pdf": ("pdf", "application/pdf"),
        "idml": ("idml", "application/vnd.adobe.indesign-idml-package"),
        "package": ("zip", "application/zip"),
    }

    def __init__(self, typesetter: Typesetter | None = None, sample: Sample | None = None) -> None:
        """Create the service around a typesetter (a default one if omitted)."""
        self.typesetter = typesetter or Typesetter()
        self.sample = sample or Sample()

    # ----------------------------------------------------------------- bootstrap

    def bootstrap(self) -> dict:
        """Return everything the page needs to build itself."""
        return {
            "version": __version__,
            "schema": Settings.schema(),
            "defaults": self.typesetter.default_settings().to_dict(),
            "retired_defaults": SettingsRecord().retired_for_browser(),
            "presets": self.typesetter.catalog.describe(),
            "custom_preset": CUSTOM_PRESET_ID,
            "fonts": self.typesetter.registry.describe(),
            "font_problems": list(self.typesetter.registry.problems),
            "sample": {"name": self.sample.name, "markdown": self.sample.markdown},
            "exports": sorted(self.EXPORTS),
            "local_schema": local_schema(),
        }

    # ------------------------------------------------------------------- preview

    def preview(self, markdown: str, settings_data: dict | None) -> Preview:
        """Typeset ``markdown`` and return the PDF with its statistics."""
        settings, problems = self._settings(settings_data)
        markdown = self._manuscript(markdown)
        pdf = self.typesetter.render_pdf(markdown, settings)
        job = self.typesetter.typeset(markdown, settings)  # cached by the call above
        info = job.info()
        all_problems = problems + [note for note in info.get("problems", []) if note not in problems]
        info["problems"] = all_problems[:MAX_PROBLEMS]
        info["more_problems"] = max(0, len(all_problems) - MAX_PROBLEMS)
        info["bytes"] = len(pdf)
        info["basename"] = self.typesetter.suggest_basename(job.document)
        return Preview(pdf=pdf, info=info)

    # ------------------------------------------------------------------- exports

    def export(self, kind: str, markdown: str, settings_data: dict | None, name: str | None = None) -> Export:
        """Return the book as a downloadable file of the given kind."""
        if kind not in self.EXPORTS:
            raise SettingsError(f"Unknown export format {kind!r}; choose one of {', '.join(sorted(self.EXPORTS))}.")
        settings, _ = self._settings(settings_data)
        markdown = self._manuscript(markdown)
        job = self.typesetter.typeset(markdown, settings)
        basename = (name or "").strip() or settings.idml.document_name.strip() or self.typesetter.suggest_basename(job.document)
        if kind == "pdf":
            data = self.typesetter.render_pdf(markdown, settings)
        elif kind == "idml":
            data = self.typesetter.render_idml(markdown, settings)
        else:
            data = self.typesetter.render_package(markdown, settings, basename)
        extension, mimetype = self.EXPORTS[kind]
        return Export(data=data, filename=f"{basename}.{extension}", mimetype=mimetype)

    # ------------------------------------------------------------------ settings

    def apply_preset(self, settings_data: dict | None, preset_id: str, *, margins: bool = True, type_size: bool = False) -> dict:
        """Return ``settings_data`` switched to another page-size preset."""
        settings, problems = self._settings(settings_data)
        if preset_id == CUSTOM_PRESET_ID:
            settings.page.preset = CUSTOM_PRESET_ID
        else:
            settings.apply_page_preset(self.typesetter.catalog.get(preset_id), margins=margins, type_size=type_size)
        return {"settings": settings.to_dict(), "problems": problems}

    def rescan_fonts(self) -> dict:
        """Reload the fonts folder and return the new font list."""
        self.typesetter.rescan_fonts()
        return {
            "fonts": self.typesetter.registry.describe(),
            "font_problems": list(self.typesetter.registry.problems),
        }

    # ----------------------------------------------------------------- selection

    def page_map(self, job_key: str, page: int) -> dict | None:
        """Return where the text lies on one page of a previewed job.

        ``None`` means the job is no longer cached; the page then simply
        asks for a fresh preview.
        """
        job = self.typesetter.job(job_key)
        if job is None or not 0 <= page < len(job.layout.pages):
            return None
        return PageMapBuilder(job.layout).page(page)

    def describe_selection(self, markdown: str, settings_data: dict | None, ranges: object) -> dict:
        """Return the formatting of a selection (see :class:`SelectionInspector`)."""
        settings, _ = self._settings(settings_data)
        job = self.typesetter.typeset(self._manuscript(markdown), settings)
        return SelectionInspector(job.document, job.layout, settings.local_changes).describe(self._ranges(ranges))

    def format_selection(self, markdown: str, settings_data: dict | None, scope: str, ranges: object, values: object) -> dict:
        """Set or clear formatting for a selection; return the new settings."""
        settings, problems = self._settings(settings_data)
        if not isinstance(values, dict):
            raise SettingsError("'values' must be an object.")
        job = self.typesetter.typeset(self._manuscript(markdown), settings)
        try:
            settings.local_changes = LocalChangeEditor(job.document).update(
                settings.local_changes, str(scope), self._ranges(ranges), values
            )
        except ValueError as error:
            raise SettingsError(str(error)) from error
        return {"settings": settings.to_dict(), "problems": problems}

    def local_changes(self, markdown: str, settings_data: dict | None) -> dict:
        """List the local changes with a readable excerpt of what each applies to."""
        settings, _ = self._settings(settings_data)
        job = self.typesetter.typeset(self._manuscript(markdown), settings)
        locator = BlockLocator(job.document)
        listed = []
        for position, change in enumerate(settings.local_changes):
            block = locator.find(change)
            text = job.document.blocks[block].text if block is not None else ""
            excerpt = text[change.start:change.end] if change.scope == "text" else text
            listed.append(
                {
                    "index": position,
                    "scope": change.scope,
                    "block": block,
                    "start": change.start,
                    "end": change.end if change.scope == "text" else len(text),
                    "excerpt": (excerpt or change.anchor)[:60],
                    "values": dict(change.values),
                    "placed": block is not None,
                }
            )
        return {"changes": listed}

    @staticmethod
    def _ranges(ranges: object) -> list[dict]:
        """Check the shape of a selection sent by the browser."""
        if not isinstance(ranges, list) or len(ranges) > 20000:
            raise SettingsError("The selection must be a list of ranges.")
        return [entry for entry in ranges if isinstance(entry, dict)]

    # ----------------------------------------------------------------- inspector

    def aksharas(self, text: str, final_virama: str = "separate") -> dict:
        """Cut ``text`` into aksharas, for the inspector panel."""
        text = str(text or "")[:MAX_INSPECTOR_CHARS]
        tokenizer = AksharaTokenizer(TokenizerOptions(final_virama=final_virama))
        units = tokenizer.tokenize(text)
        counts: dict[str, int] = {}
        for unit in units:
            counts[unit.kind.value] = counts.get(unit.kind.value, 0) + 1
        return {
            "units": [
                {
                    "text": unit.text,
                    "kind": unit.kind.value,
                    "codepoints": [f"U+{ord(char):04X}" for char in unit.text],
                }
                for unit in units
            ],
            "counts": counts,
            "aksharas": counts.get(UnitKind.AKSHARA.value, 0),
        }

    # ------------------------------------------------------------------ internal

    @staticmethod
    def _settings(data: dict | None) -> tuple[Settings, list[str]]:
        """Build settings from request data; bad values are replaced and reported."""
        return read_settings(data)

    @staticmethod
    def _manuscript(markdown: object) -> str:
        """Check the manuscript text of a request."""
        return read_manuscript(markdown)
