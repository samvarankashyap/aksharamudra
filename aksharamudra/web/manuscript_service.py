"""Editing the manuscript from the web application.

:class:`ManuscriptService` holds what goes beyond typesetting:

* editing one paragraph in place (the preview's inline editor), and
* the manuscript file on disk — saving to it and its version history
  (only when the application was started on a file).

Settings cross this class in two forms.  The browser sends and receives
them complete.  On disk they are records of what differs from the defaults
(see :mod:`aksharamudra.settings_record`), so that a manuscript saved today
still gets the better defaults of tomorrow.  The service packs on the way
in and unpacks on the way out; the workspace stores what it is given.

Like :class:`~aksharamudra.web.service.PreviewService` it knows nothing
about HTTP; :mod:`aksharamudra.web.manuscript_api` puts it on the web.
"""

from __future__ import annotations

from ..document.editing import ManuscriptEditor
from ..document.local_changes import LocalChangeEditor
from ..errors import FileConflictError, SettingsError
from ..pipeline import Typesetter
from ..settings_record import SettingsRecord
from ..workspace.workspace import Workspace
from .inputs import read_manuscript, read_number, read_settings


class ManuscriptService:
    """Paragraph editing, saving and version history."""

    def __init__(self, typesetter: Typesetter, workspace: Workspace | None = None) -> None:
        """``workspace`` is the manuscript file being edited, if there is one."""
        self.typesetter = typesetter
        self.workspace = workspace
        self.record = SettingsRecord()

    # ------------------------------------------------------------------ paragraphs

    def paragraph_source(self, markdown: object, settings_data: object, block: object) -> dict:
        """Return the Markdown of one paragraph, ready to be edited."""
        settings, _ = read_settings(settings_data)
        text = read_manuscript(markdown)
        document = self.typesetter.analyse(text, settings)
        try:
            return ManuscriptEditor(text, document).source(read_number(block, "The paragraph")).describe()
        except ValueError as error:
            raise SettingsError(self._sentence(error)) from error

    def replace_paragraph(self, markdown: object, settings_data: object, block: object, text: object) -> dict:
        """Rewrite one paragraph; return the new manuscript and settings.

        The settings come back too because the local formatting is carried
        over the edit (see :meth:`LocalChangeEditor.rebase`).
        """
        settings, problems = read_settings(settings_data)
        before_text = read_manuscript(markdown)
        number = read_number(block, "The paragraph")
        if not isinstance(text, str):
            raise SettingsError("The paragraph's new text must be text.")
        before = self.typesetter.analyse(before_text, settings)
        try:
            after_text = ManuscriptEditor(before_text, before).replace(number, text)
        except ValueError as error:
            raise SettingsError(self._sentence(error)) from error
        after = self.typesetter.analyse(after_text, settings)
        settings.local_changes = LocalChangeEditor(before).rebase(settings.local_changes, number, after)
        return {
            "markdown": after_text,
            "settings": settings.to_dict(),
            "block": min(number, max(0, len(after.blocks) - 1)),
            "changed": after_text != before_text.replace("\r\n", "\n").replace("\r", "\n"),
            "problems": problems,
        }

    # -------------------------------------------------------------------- the file

    def describe(self) -> dict | None:
        """Return the state of the manuscript file, or ``None`` if there is none."""
        return self._opened(self.workspace.state()) if self.workspace else None

    def state(self) -> dict:
        """Return the manuscript file as it is on disk now."""
        return self._opened(self._workspace().state())

    def save(self, markdown: object, settings_data: object, base: object = None) -> dict:
        """Write the manuscript into its file and record the state in the history."""
        settings, _ = read_settings(settings_data)
        workspace = self._workspace()
        text, revision = read_manuscript(markdown), self._revision(base)
        return self._unless_conflict(lambda: workspace.save(text, self.record.pack(settings), revision))

    # ----------------------------------------------------------------- the history

    def versions(self) -> dict:
        """List the saved versions, newest first."""
        return {"versions": self._workspace().versions()}

    def save_version(self, markdown: object, settings_data: object, note: object = "", base: object = None) -> dict:
        """Save the present state as a version to keep."""
        settings, _ = read_settings(settings_data)
        workspace = self._workspace()
        text, revision = read_manuscript(markdown), self._revision(base)
        return self._unless_conflict(
            lambda: workspace.save_version(text, self.record.pack(settings), str(note or ""), revision)
        )

    def version(self, number: int) -> dict:
        """Return one version with its text and settings."""
        return self._opened(self._workspace().version(number))

    def set_note(self, number: int, note: object) -> dict:
        """Change the note of a version."""
        return {"version": self._workspace().set_note(number, str(note or ""))}

    def diff(self, number: int, markdown: object) -> dict:
        """Compare a version with the manuscript being edited."""
        return self._workspace().diff(number, read_manuscript(markdown))

    def restore(self, number: int, markdown: object = None, settings_data: object = None) -> dict:
        """Bring a version back, after saving the present state."""
        present = read_manuscript(markdown) if markdown is not None else None
        settings = self.record.pack(read_settings(settings_data)[0]) if settings_data is not None else None
        return self._opened(self._workspace().restore(number, present, settings))

    # ------------------------------------------------------------------ internal

    def _opened(self, answer: dict) -> dict:
        """Return a workspace answer with its stored settings unpacked for the browser."""
        if "settings" not in answer:
            return answer
        settings = self.record.unpack(answer["settings"])
        return {**answer, "settings": settings.to_dict() if settings is not None else None}

    def _unless_conflict(self, write):
        """Run ``write``; if the file changed on disk, pass the refusal on with settings the browser can read."""
        try:
            return write()
        except FileConflictError as error:
            error.state = self._opened(error.state)
            raise

    def _workspace(self) -> Workspace:
        """Return the workspace, or explain that there is none."""
        if self.workspace is None:
            raise SettingsError(
                "The application was not started on a manuscript file, so there is nothing to save to. "
                "Start it with: python run.py --manuscript your_book.md"
            )
        return self.workspace

    @staticmethod
    def _sentence(error: Exception) -> str:
        """Return an error's message as a sentence for the user."""
        message = str(error)
        message = message[:1].upper() + message[1:]
        return message if message.endswith(".") else message + "."

    @staticmethod
    def _revision(base: object) -> str | None:
        """Check the file revision sent by the browser."""
        if base is None or base == "":
            return None
        if not isinstance(base, str) or len(base) > 128:
            raise SettingsError("'base' must be a file revision.")
        return base
