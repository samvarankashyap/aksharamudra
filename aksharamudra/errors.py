"""Exception hierarchy.

All errors raised deliberately by the typesetter derive from
:class:`TypesetError`, so callers (the web API, the command line) can catch a
single type and turn it into a readable message instead of a stack trace.
"""

from __future__ import annotations


class TypesetError(Exception):
    """Base class for every error the typesetter raises on purpose."""


class SettingsError(TypesetError):
    """A settings value is missing, of the wrong type or out of range."""


class FontError(TypesetError):
    """A font file could not be read or is unusable (for example, not embeddable)."""


class FontNotFoundError(FontError):
    """A font requested by id or family/style is not in the font registry."""


class LayoutError(TypesetError):
    """The layout engine could not place the content (for example, a frame too small for one line)."""


class IdmlError(TypesetError):
    """An IDML package could not be built, or failed structural validation."""


class WorkspaceError(TypesetError):
    """The manuscript file or its version history could not be read or written."""


class VersionNotFoundError(WorkspaceError):
    """A version asked for by number is not in the history."""


class FileConflictError(WorkspaceError):
    """The manuscript file changed on disk since the editor last read it.

    ``state`` is the file as it is now (see
    :meth:`aksharamudra.workspace.workspace.Workspace.state`), so the caller
    can show both sides and let the user choose.
    """

    def __init__(self, message: str, state: dict | None = None) -> None:
        """Remember the current state of the file beside the message."""
        super().__init__(message)
        self.state = state or {}
