"""The font registry: every font the application may use.

Fonts are *not* taken from the operating system.  They are loaded from the
project's ``fonts/`` folder (and any extra folders given), so that a
manuscript typesets identically on every machine and the fonts can be handed
to the printer together with the IDML file.  Drop a ``.ttf`` or ``.otf`` file
into the folder and it appears in the user interface after a rescan.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Iterable, Sequence

from ..errors import FontError, FontNotFoundError
from .face import FontFace

#: The project's fonts folder (``<project root>/fonts``), used when no other
#: folder is given.
DEFAULT_FONT_DIR = Path(__file__).resolve().parent.parent.parent / "fonts"

#: File extensions recognised as fonts.
FONT_EXTENSIONS = (".ttf", ".otf")

#: Families preferred, in order, for body text when the user has not chosen one.
DEFAULT_TEXT_FAMILIES = ("JIMS", "Mandali", "NTR", "Noto Serif Telugu", "Noto Sans Telugu")

#: Families preferred, in order, for titles and headings.
DEFAULT_DISPLAY_FAMILIES = ("Ramabhadra", "NTR", "Mallanna")


def _key(name: str) -> str:
    """Reduce a font name to a comparison key (lower-case letters and digits)."""
    return re.sub(r"[^a-z0-9]+", "", name.lower())


class FontRegistry:
    """Loads the fonts in one or more folders and finds them by name."""

    def __init__(self, directories: Sequence[str | Path]) -> None:
        """Create a registry over ``directories`` and scan them immediately."""
        self.directories = [Path(directory) for directory in directories]
        #: Messages about files that could not be loaded.
        self.problems: list[str] = []
        self._faces: list[FontFace] = []
        self._by_key: dict[str, FontFace] = {}
        self.scan()

    # ------------------------------------------------------------------ loading

    def scan(self) -> None:
        """(Re)load every font file found under the registry's folders."""
        self.problems = []
        faces: list[FontFace] = []
        seen_ids: set[str] = set()
        for path in self._font_files():
            try:
                face = FontFace(path)
            except FontError as exc:
                self.problems.append(str(exc))
                continue
            if face.is_variable:
                self.problems.append(
                    f"{path.name}: variable fonts are not supported; add a static instance instead"
                )
                continue
            if not face.embeddable:
                self.problems.append(f"{path.name}: the font's licence flags forbid embedding; skipped")
                continue
            if face.id in seen_ids:
                self.problems.append(f"{path.name}: duplicate of font id {face.id!r}; skipped")
                continue
            seen_ids.add(face.id)
            faces.append(face)

        # Stable, human-friendly order: by family, then weight, upright before
        # italic, then style name.
        faces.sort(key=lambda f: (f.family.lower(), f.weight, f.italic_angle != 0, f.style.lower()))
        self._faces = faces
        self._by_key = {}
        for face in faces:
            # A face answers to its id, its full name, and "family style".
            for name in (face.id, face.postscript_name, face.full_name, f"{face.family} {face.style}"):
                self._by_key.setdefault(_key(name), face)
        for face in faces:
            # The bare family name means its regular (lightest listed) face.
            self._by_key.setdefault(_key(face.family), face)

    def _font_files(self) -> Iterable[Path]:
        """Yield every font file under the registry folders, in sorted order."""
        for directory in self.directories:
            if not directory.is_dir():
                continue
            for path in sorted(directory.rglob("*")):
                if path.is_file() and path.suffix.lower() in FONT_EXTENSIONS:
                    yield path

    # ------------------------------------------------------------------- lookup

    def faces(self) -> list[FontFace]:
        """Return every loaded face, sorted by family and weight."""
        return list(self._faces)

    def __len__(self) -> int:
        return len(self._faces)

    def find(self, name: str | None) -> FontFace | None:
        """Return the face called ``name``, or ``None``.

        ``name`` may be a font id, a PostScript name, a full name
        (``"JIMS Bold"``) or a bare family name (``"Ramabhadra"``).
        """
        if not name:
            return None
        return self._by_key.get(_key(name))

    def get(self, name: str) -> FontFace:
        """Return the face called ``name``.

        Raises :class:`~aksharamudra.errors.FontNotFoundError` if it is not loaded.
        """
        face = self.find(name)
        if face is None:
            known = ", ".join(f.id for f in self._faces) or "none"
            raise FontNotFoundError(f"Font {name!r} is not in the fonts folder. Available: {known}")
        return face

    # ----------------------------------------------------------------- defaults

    def _first_preferred(self, families: Sequence[str], telugu_only: bool = True) -> FontFace | None:
        """Return the first face whose family is in ``families``, else any suitable face."""
        for family in families:
            face = self.find(family)
            if face is not None and (face.supports_telugu or not telugu_only):
                return face
        for face in self._faces:
            if face.supports_telugu:
                return face
        return self._faces[0] if self._faces else None

    def default_text_face(self) -> FontFace:
        """Return the face used for body text when the settings name none."""
        face = self._first_preferred(DEFAULT_TEXT_FAMILIES)
        if face is None:
            folders = ", ".join(str(d) for d in self.directories)
            raise FontNotFoundError(f"No usable fonts were found in: {folders}")
        return face

    def default_display_face(self) -> FontFace:
        """Return the face used for titles and headings when the settings name none."""
        return self._first_preferred(DEFAULT_DISPLAY_FAMILIES) or self.default_text_face()

    def fallback_faces(self, names: Sequence[str] = ()) -> list[FontFace]:
        """Return the fallback chain for characters a styled font cannot draw.

        With ``names`` the chain is exactly those fonts (unknown names are
        skipped).  Without, it is every loaded face: Telugu-capable faces
        first, then the rest (symbol fonts), each group in registry order.
        """
        if names:
            return [face for face in (self.find(name) for name in names) if face is not None]
        telugu = [face for face in self._faces if face.supports_telugu]
        others = [face for face in self._faces if not face.supports_telugu]
        return telugu + others

    def describe(self) -> list[dict]:
        """Return every face as JSON-friendly data for the web API."""
        return [face.describe() for face in self._faces]
