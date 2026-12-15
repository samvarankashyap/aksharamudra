"""Hand-off packages: everything a designer or printer needs, in one zip.

A package mirrors what InDesign's own *File > Package* command produces::

    <name>/
        <name>.pdf              the typeset book
        <name>.idml             the same book as an editable InDesign document
        <name>.md               the manuscript it was made from
        <name>.settings.json    the settings used (re-importable in the app)
        README.txt              what is inside and how to use it
        Document fonts/         the fonts the book uses

InDesign automatically activates fonts found in a folder called
``Document fonts`` next to the document it opens, so the IDML file shows the
right typefaces without installing anything.

Fonts and licences
------------------
A font file may only be copied into a package if its licence allows
redistribution.  The rule used here is simple and conservative: a font is
bundled only when its folder (under ``fonts/``) contains a licence text
(``OFL.txt``, ``LICENSE``...).  Fonts without one, such as free-to-use but
"all rights reserved" fonts, are *named* in the README instead, so the
recipient knows what to install.

The zip is deterministic: the same inputs give the same bytes (entries carry
a fixed timestamp), which keeps exports reproducible.
"""

from __future__ import annotations

import io
import json
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Sequence

from .fonts.face import FontFace

#: Name of the folder InDesign searches for fonts next to a document.
DOCUMENT_FONTS_FOLDER = "Document fonts"
#: Timestamp given to every zip entry (the earliest date the format allows).
_FIXED_TIMESTAMP = (1980, 1, 1, 0, 0, 0)
#: Lower-case file-name beginnings that identify a licence text.
_LICENCE_PREFIXES = ("ofl", "license", "licence", "copying", "ufl", "apache")
#: Extensions a licence text may have.
_LICENCE_SUFFIXES = ("", ".txt", ".md")


@dataclass(frozen=True)
class FontLicence:
    """The licence situation of one font face."""

    face: FontFace
    #: Licence files found next to the font; empty if there are none.
    files: tuple[Path, ...]

    @property
    def redistributable(self) -> bool:
        """True if the font may be copied into a package."""
        return bool(self.files)

    @classmethod
    def of(cls, face: FontFace) -> "FontLicence":
        """Look for licence texts in the folder that holds ``face``."""
        folder = Path(face.path).parent
        found = [
            path
            for path in sorted(folder.iterdir())
            if path.is_file()
            and path.suffix.lower() in _LICENCE_SUFFIXES
            and path.name.lower().startswith(_LICENCE_PREFIXES)
        ]
        return cls(face=face, files=tuple(found))


class PackageBuilder:
    """Builds the hand-off zip for one typeset book."""

    def __init__(self, basename: str) -> None:
        """``basename`` names the top folder and the files inside it."""
        self.basename = basename

    def build(
        self,
        *,
        pdf: bytes,
        idml: bytes,
        markdown: str,
        settings: dict,
        faces: Sequence[FontFace],
    ) -> bytes:
        """Return the bytes of the package zip.

        ``settings`` is the plain-dict form of the settings
        (:meth:`aksharamudra.settings.Settings.to_dict`); ``faces`` are the
        fonts the layout actually uses.
        """
        licences = [FontLicence.of(face) for face in faces]
        name = self.basename
        archive = io.BytesIO()
        with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as bundle:
            self._add(bundle, f"{name}/{name}.pdf", pdf)
            self._add(bundle, f"{name}/{name}.idml", idml)
            self._add(bundle, f"{name}/{name}.md", markdown.encode("utf-8"))
            self._add(
                bundle,
                f"{name}/{name}.settings.json",
                json.dumps(settings, indent=2, ensure_ascii=False).encode("utf-8"),
            )
            self._add(bundle, f"{name}/README.txt", self._readme(licences).encode("utf-8"))
            for licence in licences:
                if not licence.redistributable:
                    continue
                font_path = Path(licence.face.path)
                self._add(bundle, f"{name}/{DOCUMENT_FONTS_FOLDER}/{font_path.name}", font_path.read_bytes())
                for text in licence.files:
                    target = f"{name}/{DOCUMENT_FONTS_FOLDER}/{licence.face.family} - {text.name}"
                    self._add(bundle, target, text.read_bytes())
        return archive.getvalue()

    # ------------------------------------------------------------------ internal

    @staticmethod
    def _add(bundle: zipfile.ZipFile, name: str, data: bytes) -> None:
        """Add one file with the fixed timestamp."""
        info = zipfile.ZipInfo(name, date_time=_FIXED_TIMESTAMP)
        info.compress_type = zipfile.ZIP_DEFLATED
        info.external_attr = 0o644 << 16  # a regular, world-readable file
        bundle.writestr(info, data)

    def _readme(self, licences: Sequence[FontLicence]) -> str:
        """Return the text of the package's README."""
        name = self.basename
        bundled = [licence for licence in licences if licence.redistributable]
        missing = [licence for licence in licences if not licence.redistributable]
        lines = [
            f"{name}",
            "=" * max(len(name), 3),
            "",
            "Typeset with Akshara Mudra.",
            "",
            "Contents",
            "--------",
            f"{name}.pdf            The typeset book, ready for proofing or print.",
            f"{name}.idml           The same book for Adobe InDesign (File > Open).",
            f"{name}.md             The manuscript (Markdown).",
            f"{name}.settings.json  The settings used; import them in the app to reproduce this result.",
            f"{DOCUMENT_FONTS_FOLDER}/       Fonts used by the book.",
            "",
            "Opening the IDML file",
            "---------------------",
            "Keep the 'Document fonts' folder next to the .idml file: InDesign activates",
            "the fonts in it automatically. Telugu needs InDesign's World-Ready composer,",
            "which the file already selects (Paragraph panel menu > Adobe World-Ready",
            "Paragraph Composer).",
            "",
            "Fonts",
            "-----",
        ]
        for licence in bundled:
            lines.append(f"Included: {licence.face.full_name} ({Path(licence.face.path).name})")
        for licence in missing:
            lines.append(
                f"NOT included: {licence.face.full_name} ({Path(licence.face.path).name}). "
                "Its licence does not state that it may be redistributed. "
                "Install it on the computer that opens the IDML file."
            )
        if not licences:
            lines.append("The book uses no fonts.")
        return "\n".join(lines) + "\n"
