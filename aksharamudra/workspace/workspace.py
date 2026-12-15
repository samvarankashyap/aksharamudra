"""The manuscript file together with its history.

:class:`Workspace` is what the web application talks to when it was started
on a file (``python run.py --manuscript book.md``):

* :meth:`Workspace.save` writes the edited text into the file and records
  the state in the history;
* :meth:`Workspace.save_version` records a state the user wants to keep;
* :meth:`Workspace.restore` brings an earlier version back — after saving
  the present state, so that restoring can itself be undone.

The history and the working settings live beside the manuscript::

    book.md
    .aksharamudra/book.md/settings.json     the settings last used with it
    .aksharamudra/book.md/versions.json     the list of versions
    .aksharamudra/book.md/objects/          their texts

Before the application changes the file for the first time it stores the
file as it found it (the ``original`` version), so the text the user started
from can always be brought back.
"""

from __future__ import annotations

import json
import threading
import time
from pathlib import Path
from typing import Callable

from ..errors import FileConflictError, WorkspaceError
from .files import FileState, ManuscriptFile
from .versions import AUTOSAVE_WINDOW, EXTERNAL, MANUAL, ORIGINAL, RESTORE, Version, VersionStore

#: Folder, beside the manuscript, that holds settings and history.
STATE_FOLDER = ".aksharamudra"

_ORIGINAL_NOTE = "The file as it was before Akshara Mudra first changed it"
_EXTERNAL_NOTE = "The file as another program left it"


class Workspace:
    """A manuscript file, its working settings and its version history."""

    def __init__(
        self, path: str | Path, clock: Callable[[], float] = time.time, autosave_window: float = AUTOSAVE_WINDOW
    ) -> None:
        """Open the workspace of the manuscript at ``path`` (nothing is written yet)."""
        self.file = ManuscriptFile(path)
        self.folder = self.file.path.parent / STATE_FOLDER / self.file.name
        self.store = VersionStore(self.folder, clock=clock, autosave_window=autosave_window)
        # The web server answers requests on several threads.
        self._lock = threading.RLock()

    # -------------------------------------------------------------------- reading

    def state(self) -> dict:
        """Return the file as it is now, with the settings last saved for it."""
        with self._lock:
            return self._describe(self.file.read())

    def versions(self) -> list[dict]:
        """Return the history, newest version first."""
        with self._lock:
            return [version.describe() for version in reversed(self.store.versions())]

    def version(self, number: int) -> dict:
        """Return one version with its manuscript text and settings."""
        with self._lock:
            markdown, settings = self.store.load(number)
            return {"version": self.store.get(number).describe(), "markdown": markdown, "settings": settings}

    def diff(self, number: int, markdown: str) -> dict:
        """Compare version ``number`` with ``markdown`` (see :meth:`VersionStore.diff`)."""
        with self._lock:
            result = self.store.diff(number, markdown)
            result["version"] = self.store.get(number).describe()
            return result

    # -------------------------------------------------------------------- writing

    def save(self, markdown: str, settings: dict | None, base: str | None = None) -> dict:
        """Write the working state to disk and into the history.

        ``base`` is the file revision the editor started from; if another
        program changed the file meanwhile, nothing is written and
        :class:`~aksharamudra.errors.FileConflictError` is raised with the
        file's present state.
        """
        with self._lock:
            written = self._write(markdown, settings, base)
            version = self.store.autosave(written.text, settings)
            return self._saved(written, version)

    def save_version(self, markdown: str, settings: dict | None, note: str = "", base: str | None = None) -> dict:
        """Save the working state as a version the user asked for."""
        with self._lock:
            written = self._write(markdown, settings, base)
            version = self.store.commit(written.text, settings, kind=MANUAL, note=note)
            return self._saved(written, version)

    def set_note(self, number: int, note: str) -> dict:
        """Change the note of a version."""
        with self._lock:
            return self.store.set_note(number, note).describe()

    def restore(self, number: int, markdown: str | None = None, settings: dict | None = None) -> dict:
        """Bring version ``number`` back; return the new state of the file.

        ``markdown`` and ``settings`` are the editor's present state; they
        are saved as a version first, so nothing typed since the last save
        is lost by restoring.
        """
        with self._lock:
            target = self.store.get(number)
            text, restored_settings = self.store.load(number)
            disk = self.file.read()
            present = disk.text if markdown is None else markdown.replace("\r\n", "\n").replace("\r", "\n")
            latest = self.store.latest()
            unsaved = latest is None or self.store.load(latest.number) != (present, settings)
            if unsaved and (present or disk.exists):
                self.store.commit(present, settings, kind=RESTORE, note=f"Before going back to version {target.number}")
            written = self.file.write(text)
            self._write_settings(restored_settings)
            # The restored state heads the history, so the next automatic save starts from it.
            self.store.commit(text, restored_settings, kind=RESTORE, note=f"Went back to version {target.number}")
            state = self._describe(written)
            state["settings"] = restored_settings
            return state

    # ------------------------------------------------------------------ internal

    def _write(self, markdown: str, settings: dict | None, base: str | None) -> FileState:
        """Write the manuscript and the settings, recording what the file held before if need be."""
        disk = self.file.read()
        text = markdown.replace("\r\n", "\n").replace("\r", "\n")
        if base is not None and disk.revision != base and disk.text != text:
            raise FileConflictError(
                f"{self.file.name} was changed by another program since it was opened here.", self._describe(disk)
            )
        if disk.exists and disk.text != text:
            latest = self.store.latest()
            if latest is None:
                self.store.commit(disk.text, None, kind=ORIGINAL, note=_ORIGINAL_NOTE)
            elif self.store.load(latest.number)[0] != disk.text:
                self.store.commit(disk.text, None, kind=EXTERNAL, note=_EXTERNAL_NOTE)
        written = self.file.write(text)
        self._write_settings(settings)
        return written

    def _settings_path(self) -> Path:
        """Return the file that holds the working settings."""
        return self.folder / "settings.json"

    def _read_settings(self) -> dict | None:
        """Return the settings last saved for this manuscript, if any."""
        try:
            data = json.loads(self._settings_path().read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        return data if isinstance(data, dict) else None

    def _write_settings(self, settings: dict | None) -> None:
        """Store the working settings beside the history."""
        if settings is None:
            return
        try:
            self.folder.mkdir(parents=True, exist_ok=True)
            self._settings_path().write_text(json.dumps(settings, ensure_ascii=False, indent=1), encoding="utf-8")
        except OSError as error:
            raise WorkspaceError(f"The settings cannot be saved in {self.folder}: {error.strerror or error}.") from error

    def _describe(self, state: FileState) -> dict:
        """Return a file state as the web application sends it."""
        return {
            "name": self.file.name,
            "path": str(self.file.path),
            "exists": state.exists,
            "markdown": state.text,
            "revision": state.revision,
            "settings": self._read_settings(),
            "versions": len(self.store.versions()),
        }

    def _saved(self, state: FileState, version: Version) -> dict:
        """Return the answer to a save."""
        return {
            "name": self.file.name,
            "revision": state.revision,
            "version": version.describe(),
            "versions": len(self.store.versions()),
        }
