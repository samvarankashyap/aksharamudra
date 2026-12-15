"""Version history of a manuscript.

Every version is a full copy of the manuscript and of the settings that
went with it (the settings hold the local formatting, which only makes sense
together with the text it was applied to).  Nothing is ever changed in
place, so any earlier state can be looked at, compared and brought back.

Kinds of version
    ``original``  the file as it was before the application first changed it
    ``auto``      saved by the application while the user works
    ``manual``    saved by the user, usually with a note ("before the rewrite")
    ``restore``   the state just before an earlier version was brought back
    ``external``  the file as another program left it

Automatic versions would pile up if every key stroke made one, so
:meth:`VersionStore.autosave` keeps updating the newest automatic version
for a while (ten minutes by default) before it starts the next.

On disk::

    <folder>/versions.json           the list of versions
    <folder>/objects/<sha256>.txt    the texts, stored once each

The format is plain files on purpose: the history can be read, copied and
backed up without this program.
"""

from __future__ import annotations

import difflib
import hashlib
import json
import os
import tempfile
import time
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from typing import Any, Callable

from ..errors import VersionNotFoundError, WorkspaceError

ORIGINAL = "original"
AUTO = "auto"
MANUAL = "manual"
RESTORE = "restore"
EXTERNAL = "external"
KINDS = (ORIGINAL, AUTO, MANUAL, RESTORE, EXTERNAL)

#: Seconds during which one automatic version keeps absorbing new saves.
AUTOSAVE_WINDOW = 600.0
#: Automatic versions kept; older ones are removed (other kinds never are).
MAX_AUTO_VERSIONS = 200
#: Longest note stored with a version.
MAX_NOTE_LENGTH = 200
_FORMAT = 1


@dataclass(frozen=True)
class Version:
    """One saved state of the manuscript."""

    #: Running number, starting at 1; never reused.
    number: int
    kind: str
    #: When the version was last written (seconds since 1970, UTC).
    time: float
    #: When the version was first written (differs from ``time`` only for
    #: automatic versions that absorbed later saves).
    started: float
    note: str
    #: Object ids of the manuscript text and of the settings (``""`` if none).
    markdown: str
    settings: str
    #: Size of the manuscript, for the list in the user interface.
    characters: int = 0
    words: int = 0
    lines: int = 0

    def describe(self) -> dict:
        """Return the version as a JSON-friendly dictionary."""
        return {
            "id": self.number,
            "kind": self.kind,
            "time": self.time,
            "started": self.started,
            "note": self.note,
            "characters": self.characters,
            "words": self.words,
            "lines": self.lines,
            "has_settings": bool(self.settings),
        }


class VersionStore:
    """The saved versions of one manuscript, in a folder of their own."""

    def __init__(
        self,
        folder: str | Path,
        clock: Callable[[], float] = time.time,
        autosave_window: float = AUTOSAVE_WINDOW,
        max_auto_versions: int = MAX_AUTO_VERSIONS,
    ) -> None:
        """``clock`` returns the current time; tests pass their own."""
        self.folder = Path(folder)
        self.clock = clock
        self.autosave_window = autosave_window
        self.max_auto_versions = max_auto_versions

    # -------------------------------------------------------------------- reading

    def versions(self) -> list[Version]:
        """Return every version, oldest first."""
        index = self.folder / "versions.json"
        try:
            data = json.loads(index.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return []
        except (OSError, ValueError) as error:
            raise WorkspaceError(f"The version history in {self.folder} cannot be read: {error}.") from error
        fields = set(Version.__dataclass_fields__)
        try:
            return [Version(**{key: value for key, value in entry.items() if key in fields}) for entry in data["versions"]]
        except (KeyError, TypeError) as error:
            raise WorkspaceError(f"The version history in {self.folder} is damaged: {error}.") from error

    def latest(self) -> Version | None:
        """Return the newest version, or ``None`` if there is none yet."""
        versions = self.versions()
        return versions[-1] if versions else None

    def get(self, number: int) -> Version:
        """Return version ``number``; raise :class:`VersionNotFoundError` if it is unknown."""
        for version in self.versions():
            if version.number == number:
                return version
        raise VersionNotFoundError(f"There is no version {number}.")

    def load(self, number: int) -> tuple[str, dict | None]:
        """Return the manuscript text and the settings of version ``number``."""
        version = self.get(number)
        settings = json.loads(self._read_object(version.settings)) if version.settings else None
        return self._read_object(version.markdown), settings

    def diff(self, number: int, markdown: str) -> dict:
        """Compare version ``number`` (old) with ``markdown`` (new), line by line.

        Returns ``{"added", "removed", "hunks"}``; each hunk has the line
        numbers where it starts on both sides and its lines as ``{"op",
        "text"}`` with ``op`` one of ``" "`` (unchanged), ``"-"`` (only in
        the version) and ``"+"`` (only in ``markdown``).
        """
        old, _ = self.load(number)
        old_lines = old.split("\n")
        new_lines = markdown.replace("\r\n", "\n").replace("\r", "\n").split("\n")
        matcher = difflib.SequenceMatcher(a=old_lines, b=new_lines, autojunk=False)
        hunks = []
        added = removed = 0
        for group in matcher.get_grouped_opcodes(1):
            lines = []
            for tag, old_from, old_to, new_from, new_to in group:
                if tag == "equal":
                    lines.extend({"op": " ", "text": text} for text in old_lines[old_from:old_to])
                    continue
                lines.extend({"op": "-", "text": text} for text in old_lines[old_from:old_to])
                lines.extend({"op": "+", "text": text} for text in new_lines[new_from:new_to])
                removed += old_to - old_from
                added += new_to - new_from
            hunks.append({"old_start": group[0][1] + 1, "new_start": group[0][3] + 1, "lines": lines})
        return {"added": added, "removed": removed, "hunks": hunks}

    # -------------------------------------------------------------------- writing

    def commit(self, markdown: str, settings: dict | None, *, kind: str = MANUAL, note: str = "") -> Version:
        """Save a new version and return it."""
        if kind not in KINDS:
            raise WorkspaceError(f"Unknown kind of version {kind!r}.")
        versions = self.versions()
        now = self.clock()
        version = self._version(
            number=(versions[-1].number + 1) if versions else 1, kind=kind, now=now, started=now,
            note=note, markdown=markdown, settings=settings,
        )
        self._write_index(self._pruned([*versions, version]))
        return version

    def autosave(self, markdown: str, settings: dict | None) -> Version:
        """Save the working state: update the running automatic version or start a new one.

        Saving a state identical to the newest version changes nothing.
        """
        versions = self.versions()
        latest = versions[-1] if versions else None
        markdown_id = self._object_id(markdown)
        settings_id = self._object_id(self._settings_text(settings)) if settings is not None else ""
        if latest and (latest.markdown, latest.settings) == (markdown_id, settings_id):
            return latest
        now = self.clock()
        if latest and latest.kind == AUTO and now - latest.started < self.autosave_window:
            updated = self._version(
                number=latest.number, kind=AUTO, now=now, started=latest.started,
                note=latest.note, markdown=markdown, settings=settings,
            )
            self._write_index([*versions[:-1], updated])
            return updated
        return self.commit(markdown, settings, kind=AUTO)

    def set_note(self, number: int, note: str) -> Version:
        """Change the note of version ``number``; a noted automatic version becomes a kept one."""
        versions = self.versions()
        for position, version in enumerate(versions):
            if version.number == number:
                kind = MANUAL if version.kind == AUTO and note.strip() else version.kind
                versions[position] = replace(version, note=self._clean_note(note), kind=kind)
                self._write_index(versions)
                return versions[position]
        raise VersionNotFoundError(f"There is no version {number}.")

    # ------------------------------------------------------------------ internal

    def _version(
        self, *, number: int, kind: str, now: float, started: float, note: str, markdown: str, settings: dict | None
    ) -> Version:
        """Store the texts of a version and return its record."""
        markdown = markdown.replace("\r\n", "\n").replace("\r", "\n")
        return Version(
            number=number,
            kind=kind,
            time=now,
            started=started,
            note=self._clean_note(note),
            markdown=self._write_object(markdown),
            settings=self._write_object(self._settings_text(settings)) if settings is not None else "",
            characters=len(markdown),
            words=len(markdown.split()),
            lines=markdown.count("\n") + (1 if markdown and not markdown.endswith("\n") else 0),
        )

    @staticmethod
    def _clean_note(note: Any) -> str:
        """Return a note as one line of bounded length."""
        return " ".join(str(note or "").split())[:MAX_NOTE_LENGTH]

    @staticmethod
    def _settings_text(settings: dict | None) -> str:
        """Return settings as canonical JSON, so equal settings give equal objects."""
        return json.dumps(settings, ensure_ascii=False, sort_keys=True, indent=1)

    @staticmethod
    def _object_id(text: str) -> str:
        """Return the id under which ``text`` is stored."""
        return hashlib.sha256(text.replace("\r\n", "\n").replace("\r", "\n").encode("utf-8")).hexdigest()

    def _object_path(self, object_id: str) -> Path:
        """Return the file that holds object ``object_id``."""
        if not object_id or any(char not in "0123456789abcdef" for char in object_id):
            raise WorkspaceError("The version history names an object that cannot exist.")
        return self.folder / "objects" / f"{object_id}.txt"

    def _write_object(self, text: str) -> str:
        """Store ``text`` (once) and return its id."""
        object_id = self._object_id(text)
        path = self._object_path(object_id)
        if not path.exists():
            self._write_file(path, text)
        return object_id

    def _read_object(self, object_id: str) -> str:
        """Return the text stored under ``object_id``."""
        try:
            return self._object_path(object_id).read_text(encoding="utf-8")
        except OSError as error:
            raise WorkspaceError(f"A stored version is missing from {self.folder}: {error}.") from error

    def _pruned(self, versions: list[Version]) -> list[Version]:
        """Drop the oldest automatic versions beyond the limit."""
        surplus = sum(version.kind == AUTO for version in versions) - self.max_auto_versions
        if surplus <= 0:
            return versions
        kept = []
        for version in versions:
            if surplus > 0 and version.kind == AUTO and version is not versions[-1]:
                surplus -= 1
                continue
            kept.append(version)
        return kept

    def _write_index(self, versions: list[Version]) -> None:
        """Write the list of versions and remove texts no version uses any more."""
        data = {"format": _FORMAT, "versions": [asdict(version) for version in versions]}
        self._write_file(self.folder / "versions.json", json.dumps(data, ensure_ascii=False, indent=1))
        used = {version.markdown for version in versions} | {version.settings for version in versions if version.settings}
        objects = self.folder / "objects"
        if objects.is_dir():
            for path in objects.glob("*.txt"):
                if path.stem not in used:
                    path.unlink(missing_ok=True)

    @staticmethod
    def _write_file(path: Path, text: str) -> None:
        """Write a file in one step (temporary file, then rename)."""
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            handle, temporary = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
            try:
                with os.fdopen(handle, "w", encoding="utf-8", newline="\n") as stream:
                    stream.write(text)
                os.replace(temporary, path)
            except BaseException:
                Path(temporary).unlink(missing_ok=True)
                raise
        except OSError as error:
            raise WorkspaceError(f"The version history in {path.parent} cannot be written: {error.strerror or error}.") from error
