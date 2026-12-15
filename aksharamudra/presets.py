"""Page-size presets: the publication sizes offered in the user interface.

The sizes live in a data file, ``aksharamudra/data/page_sizes.json``, so that
a press can add its own trim sizes without touching code.  Each entry
records the trim size in millimetres, inches and points together with
recommended margins and type sizes for a text-only book.

:class:`PageSizeCatalog` loads the file and looks presets up by id or by any
of their aliases (``"demy-1-8"``, ``"Demy 1/8"``, ``"1/8 demy"`` ...).
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

from .errors import SettingsError

#: Location of the bundled preset data.
DATA_FILE = Path(__file__).parent / "data" / "page_sizes.json"

#: Preset id meaning "use the width and height typed by the user".
CUSTOM_PRESET_ID = "custom"


@dataclass(frozen=True)
class Margins:
    """Page margins in points.  *Inside* is the spine side, *outside* the fore-edge."""

    top: float
    bottom: float
    inside: float
    outside: float


@dataclass(frozen=True)
class PagePreset:
    """One named trim size with its recommended defaults."""

    #: Stable identifier used in settings files, e.g. ``"demy-1-8"``.
    id: str
    #: Display name, e.g. ``"Demy 1/8"``.
    name: str
    #: Grouping for the user interface: ``indian-trade``, ``iso``, ``uk-trade``, ``us-trade`` or ``other``.
    category: str
    #: Trim size in points.
    width_pt: float
    height_pt: float
    #: The same size in millimetres and inches, for display.
    width_mm: float
    height_mm: float
    width_in: float
    height_in: float
    #: Recommended margins for a text-only book.
    margins: Margins
    #: Recommended body size and leading for Telugu text, in points.
    body_pt: float
    leading_pt: float
    #: Other names the size goes by.
    aliases: tuple[str, ...] = ()
    #: Parent sheet the size is cut from, e.g. ``"Demy 17.5 x 22.5 in"``.
    parent_sheet: str = ""
    #: True if the dimensions are the finished (trimmed) size.
    trimmed: bool = True
    notes: str = ""
    sources: tuple[str, ...] = field(default=(), compare=False)

    @property
    def label(self) -> str:
        """Name with dimensions, e.g. ``"Demy 1/8 — 5.5 × 8.5 in (140 × 216 mm)"``."""
        return (
            f"{self.name} — {self.width_in:g} × {self.height_in:g} in "
            f"({self.width_mm:.0f} × {self.height_mm:.0f} mm)"
        )

    def describe(self) -> dict:
        """Return a JSON-friendly description for the web API."""
        return {
            "id": self.id,
            "name": self.name,
            "label": self.label,
            "category": self.category,
            "width_pt": self.width_pt,
            "height_pt": self.height_pt,
            "width_mm": self.width_mm,
            "height_mm": self.height_mm,
            "width_in": self.width_in,
            "height_in": self.height_in,
            "margins": {
                "top": self.margins.top,
                "bottom": self.margins.bottom,
                "inside": self.margins.inside,
                "outside": self.margins.outside,
            },
            "body_pt": self.body_pt,
            "leading_pt": self.leading_pt,
            "aliases": list(self.aliases),
            "parent_sheet": self.parent_sheet,
            "trimmed": self.trimmed,
            "notes": self.notes,
        }


def _normalise(name: str) -> str:
    """Reduce a preset name to a comparison key: lower-case letters and digits only."""
    return re.sub(r"[^a-z0-9]+", "", name.lower())


class PageSizeCatalog:
    """The collection of page-size presets, searchable by id or alias."""

    def __init__(self, presets: list[PagePreset]) -> None:
        self._presets = list(presets)
        self._by_key: dict[str, PagePreset] = {}
        for preset in self._presets:
            for name in (preset.id, preset.name, *preset.aliases):
                # The first preset to claim a name keeps it.
                self._by_key.setdefault(_normalise(name), preset)

    @classmethod
    def from_file(cls, path: Path = DATA_FILE) -> "PageSizeCatalog":
        """Load a catalog from a JSON file (a list of preset objects)."""
        try:
            entries = json.loads(Path(path).read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise SettingsError(f"Cannot read page sizes from {path}: {exc}") from exc
        return cls([cls._preset_from_entry(entry) for entry in entries])

    @staticmethod
    def _preset_from_entry(entry: dict) -> PagePreset:
        """Build a :class:`PagePreset` from one JSON object."""
        margins = entry["default_margins_pt"]
        return PagePreset(
            id=entry["id"],
            name=entry["name"],
            category=entry.get("category", "other"),
            width_pt=float(entry["width_pt"]),
            height_pt=float(entry["height_pt"]),
            width_mm=float(entry["width_mm"]),
            height_mm=float(entry["height_mm"]),
            width_in=float(entry["width_in"]),
            height_in=float(entry["height_in"]),
            margins=Margins(
                top=float(margins["top"]),
                bottom=float(margins["bottom"]),
                inside=float(margins["inside"]),
                outside=float(margins["outside"]),
            ),
            body_pt=float(entry.get("default_body_pt", 11.5)),
            leading_pt=float(entry.get("default_leading_pt", 17.0)),
            aliases=tuple(entry.get("aliases", ())),
            parent_sheet=entry.get("parent_sheet") or "",
            trimmed=bool(entry.get("trimmed", True)),
            notes=entry.get("notes") or "",
            sources=tuple(entry.get("sources", ())),
        )

    def __iter__(self):
        return iter(self._presets)

    def __len__(self) -> int:
        return len(self._presets)

    def find(self, name: str) -> PagePreset | None:
        """Return the preset with the given id, name or alias, or ``None``."""
        return self._by_key.get(_normalise(name))

    def get(self, name: str) -> PagePreset:
        """Return the preset with the given id, name or alias.

        Raises :class:`~aksharamudra.errors.SettingsError` if there is none.
        """
        preset = self.find(name)
        if preset is None:
            known = ", ".join(p.id for p in self._presets)
            raise SettingsError(f"Unknown page size {name!r}. Known sizes: {known}")
        return preset

    def describe(self) -> list[dict]:
        """Return every preset as JSON-friendly data, in catalog order."""
        return [preset.describe() for preset in self._presets]


@lru_cache(maxsize=1)
def default_catalog() -> PageSizeCatalog:
    """Return the catalog bundled with the package (loaded once)."""
    return PageSizeCatalog.from_file(DATA_FILE)
