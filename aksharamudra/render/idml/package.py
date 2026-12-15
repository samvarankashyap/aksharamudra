"""The IDML container: a zip archive with a strict layout.

An IDML file is a zip archive whose first entry is a file called
``mimetype``, stored without compression, holding the media type of the
format.  InDesign refuses a package that gets this wrong.  Everything else
is compressed XML.

All entries get the same fixed timestamp, so exporting the same book twice
produces byte-identical files.
"""

from __future__ import annotations

import io
import zipfile

from .resources import MIMETYPE

#: Timestamp written for every entry (the earliest date the zip format can hold).
FIXED_TIMESTAMP = (1980, 1, 1, 0, 0, 0)


class IdmlPackage:
    """Collects the files of a package and writes the archive."""

    def __init__(self) -> None:
        """Start with an empty package."""
        self._files: dict[str, bytes] = {}

    def add(self, path: str, data: bytes) -> str:
        """Add a file; returns ``path`` for convenience."""
        if path in self._files:
            raise ValueError(f"The package already has a file called {path}")
        self._files[path] = data
        return path

    @property
    def files(self) -> dict[str, bytes]:
        """The files added so far, by path."""
        return dict(self._files)

    def to_bytes(self) -> bytes:
        """Return the finished archive."""
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as archive:
            # The media type goes first and uncompressed (ZIP_STORED).
            self._write(archive, "mimetype", MIMETYPE.encode("ascii"), zipfile.ZIP_STORED)
            for path, data in self._files.items():
                self._write(archive, path, data, zipfile.ZIP_DEFLATED)
        return buffer.getvalue()

    @staticmethod
    def _write(archive: zipfile.ZipFile, path: str, data: bytes, compression: int) -> None:
        """Write one entry with a fixed date and ordinary file permissions."""
        entry = zipfile.ZipInfo(path, date_time=FIXED_TIMESTAMP)
        entry.compress_type = compression
        entry.external_attr = 0o644 << 16
        archive.writestr(entry, data)
