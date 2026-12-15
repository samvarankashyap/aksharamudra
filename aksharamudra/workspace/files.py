"""Reading and writing the manuscript file.

The web application edits a real file on disk.  Two things must never
happen to it: a half-written file after a crash, and edits made in another
program (a text editor, say) being overwritten without anyone noticing.

:class:`ManuscriptFile` therefore

* writes through a temporary file that replaces the manuscript in one step,
* gives every state of the file a *revision* (a hash of its text), and
  refuses to write when the caller's revision is not the one on disk, and
* keeps the file's own conventions: its line endings and byte-order mark.
"""

from __future__ import annotations

import hashlib
import os
import shutil
import tempfile
from dataclasses import dataclass
from pathlib import Path

from ..errors import FileConflictError, WorkspaceError

_BOM = "\ufeff"


def revision_of(text: str) -> str:
    """Return the revision (a SHA-256 hash) of a manuscript text."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class FileState:
    """The manuscript file at one moment."""

    #: The text with ``\\n`` line endings and without a byte-order mark.
    text: str
    #: Hash of ``text``; changes whenever the text changes.
    revision: str
    #: False if the file does not exist (``text`` is then empty).
    exists: bool = True
    #: Line ending the file uses on disk.
    newline: str = "\n"
    #: True if the file starts with a byte-order mark.
    bom: bool = False


class ManuscriptFile:
    """One Markdown file on disk."""

    def __init__(self, path: str | Path) -> None:
        """``path`` need not exist yet; the first write creates it."""
        self.path = Path(path).expanduser().resolve()

    @property
    def name(self) -> str:
        """The file name without its folder."""
        return self.path.name

    def read(self) -> FileState:
        """Return the file as it is on disk now."""
        try:
            raw = self.path.read_bytes()
        except FileNotFoundError:
            return FileState(text="", revision=revision_of(""), exists=False)
        except OSError as error:
            raise WorkspaceError(f"{self.name} cannot be read: {error.strerror or error}.") from error
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError as error:
            raise WorkspaceError(f"{self.name} is not a UTF-8 text file.") from error
        bom = text.startswith(_BOM)
        if bom:
            text = text[1:]
        newline = "\r\n" if "\r\n" in text else "\n"
        text = text.replace("\r\n", "\n").replace("\r", "\n")
        return FileState(text=text, revision=revision_of(text), newline=newline, bom=bom)

    def write(self, text: str, base: str | None = None) -> FileState:
        """Replace the file's text and return its new state.

        ``base`` is the revision the caller last saw.  If the file on disk
        has another revision (and does not already hold ``text``) nothing is
        written and :class:`~aksharamudra.errors.FileConflictError` is
        raised.  ``base=None`` writes regardless.
        """
        text = text.replace("\r\n", "\n").replace("\r", "\n")
        current = self.read()
        if current.exists and current.text == text:
            return current
        if base is not None and current.revision != base:
            raise FileConflictError(f"{self.name} was changed by another program since it was opened here.")
        encoded = ((_BOM if current.bom else "") + text.replace("\n", current.newline)).encode("utf-8")
        self._replace(encoded)
        return FileState(text=text, revision=revision_of(text), newline=current.newline, bom=current.bom)

    # ------------------------------------------------------------------ internal

    def _replace(self, data: bytes) -> None:
        """Write ``data`` to a temporary file and move it over the manuscript."""
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            handle, temporary = tempfile.mkstemp(prefix=f".{self.name}.", suffix=".tmp", dir=self.path.parent)
            try:
                with os.fdopen(handle, "wb") as stream:
                    stream.write(data)
                    stream.flush()
                    os.fsync(stream.fileno())
                if self.path.exists():
                    shutil.copymode(self.path, temporary)
                os.replace(temporary, self.path)
            except BaseException:
                Path(temporary).unlink(missing_ok=True)
                raise
        except OSError as error:
            raise WorkspaceError(f"{self.name} cannot be written: {error.strerror or error}.") from error
