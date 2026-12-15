"""Checks on what a request sends, shared by the services of the web API."""

from __future__ import annotations

from ..errors import SettingsError
from ..settings import Settings

#: Longest manuscript the API accepts, in characters (a long novel is ~1.5 million).
MAX_MANUSCRIPT_CHARS = 4_000_000


def read_settings(data: object) -> tuple[Settings, list[str]]:
    """Build settings from request data; bad values are replaced and reported."""
    if data is not None and not isinstance(data, dict):
        raise SettingsError("The settings must be a JSON object.")
    problems: list[str] = []
    return Settings.from_dict(data, problems), problems


def read_manuscript(markdown: object) -> str:
    """Check the manuscript text of a request and return it."""
    if not isinstance(markdown, str):
        raise SettingsError("The manuscript must be text.")
    if len(markdown) > MAX_MANUSCRIPT_CHARS:
        raise SettingsError(f"The manuscript is longer than {MAX_MANUSCRIPT_CHARS:,} characters.")
    return markdown


def read_number(value: object, what: str) -> int:
    """Check a whole number sent by the browser and return it."""
    if isinstance(value, bool) or not isinstance(value, int):
        raise SettingsError(f"{what} must be a whole number.")
    return value
