"""The form in which settings are kept from one session to the next.

A manuscript's settings are saved beside it (``settings.json`` and every
version of the history).  If they were saved complete, each setting would be
frozen at the value it had on that day, including all those the user never
touched: a later improvement of a default would never reach a manuscript
that already exists.  A record therefore holds only **what differs from the
defaults**, plus the local formatting::

    {"stored": "changes", "body": {"size": 13.0}, "local_changes": [...]}

Reading a record puts the present defaults under it, so an untouched
setting always has today's default.

Records written before this module existed are complete snapshots and carry
no ``"stored"`` mark.  They are still read.  In them a value equal to a
*retired default* (see :data:`RETIRED_DEFAULTS`) is taken for a setting
that was never touched, because that is what it almost certainly is.
"""

from __future__ import annotations

from typing import Any, Mapping

from .settings import Settings

#: Key and value that mark a record holding only the changed settings.
MARK_KEY = "stored"
MARK_CHANGES = "changes"

#: Defaults of earlier releases, as ``{group: {field: (old values...)}}``.
#: When a default is changed, add the old value here: complete snapshots
#: saved before the change then follow the new default instead of keeping
#: the old one for ever.
RETIRED_DEFAULTS: Mapping[str, Mapping[str, tuple[Any, ...]]] = {
    # Until 2026-12-15 justification never widened the gaps between aksharas.
    "spacing": {"akshara_stretch": (0.0,)},
}


class SettingsRecord:
    """Packs settings for storage and unpacks stored settings."""

    def __init__(self, retired: Mapping[str, Mapping[str, tuple[Any, ...]]] = RETIRED_DEFAULTS) -> None:
        """``retired`` lists the former defaults (see :data:`RETIRED_DEFAULTS`)."""
        self.retired = retired

    def pack(self, settings: Settings) -> dict:
        """Return ``settings`` as a record: the values that differ from the defaults."""
        defaults = Settings().to_dict()
        record: dict = {MARK_KEY: MARK_CHANGES}
        for group, values in settings.to_dict().items():
            if group == Settings.LOCAL_KEY:
                if values:
                    record[group] = values
                continue
            changed = {key: value for key, value in values.items() if value != defaults[group].get(key)}
            if changed:
                record[group] = changed
        return record

    def unpack(self, data: object, problems: list[str] | None = None) -> Settings | None:
        """Return the settings a stored record stands for (``None`` if there is no record).

        Works for records made by :meth:`pack` and for the complete
        snapshots of earlier releases.
        """
        if not isinstance(data, dict):
            return None
        if data.get(MARK_KEY) != MARK_CHANGES:
            data = self._without_retired_defaults(data)
        return Settings.from_dict({key: value for key, value in data.items() if key != MARK_KEY}, problems)

    def retired_for_browser(self) -> dict:
        """Return the retired defaults as JSON data (the browser keeps settings too)."""
        return {group: {key: list(values) for key, values in fields.items()} for group, fields in self.retired.items()}

    # ------------------------------------------------------------------ internal

    def _without_retired_defaults(self, snapshot: dict) -> dict:
        """Return a complete snapshot without the values that were only old defaults."""
        cleaned = dict(snapshot)
        for group, fields in self.retired.items():
            values = cleaned.get(group)
            if not isinstance(values, dict):
                continue
            cleaned[group] = {
                key: value
                for key, value in values.items()
                if not (key in fields and self._is_one_of(value, fields[key]))
            }
        return cleaned

    @staticmethod
    def _is_one_of(value: object, candidates: tuple[Any, ...]) -> bool:
        """True if ``value`` equals one of ``candidates`` (``True`` is never taken for ``1``)."""
        return any(isinstance(value, bool) == isinstance(candidate, bool) and value == candidate for candidate in candidates)
