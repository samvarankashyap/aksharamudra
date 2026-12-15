"""Local formatting: changes that apply to a selection, not to the whole book.

The settings describe the book as a whole ("body text is 11.5 pt").  A
*local change* says "…except here": these paragraphs are centred, this
phrase is larger, this word has wider akshara spacing.  It is what a
designer does in InDesign by selecting text and changing a value.

A local change has

* a **scope** — ``paragraph`` (whole paragraphs) or ``text`` (a range of
  characters inside one paragraph);
* a **target** — the paragraph's number in the document and, for text, the
  character range inside it.  The first characters of the paragraph are
  stored as an *anchor*, so that the change finds its paragraph again after
  text was added or removed above it;
* **values** — the properties it sets (see :data:`PARAGRAPH_PROPERTIES` and
  :data:`TEXT_PROPERTIES`).

Local changes are part of the settings (``Settings.local_changes``): they
are saved, loaded and exported with them, and the same manuscript with the
same settings always gives the same book.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Mapping

#: The two scopes.
PARAGRAPH = "paragraph"
TEXT = "text"
SCOPES = (PARAGRAPH, TEXT)
#: How many characters of a paragraph are kept to recognise it later.
ANCHOR_LENGTH = 32
#: Upper limit on stored local changes (a safety net for the web API).
MAX_LOCAL_CHANGES = 5000


@dataclass(frozen=True)
class LocalProperty:
    """One property a local change may set, with its limits and UI description."""

    key: str
    label: str
    #: ``number``, ``length``, ``boolean``, ``choice`` or ``font`` (as in the settings schema).
    kind: str
    minimum: float | None = None
    maximum: float | None = None
    step: float | None = None
    unit: str = ""
    choices: tuple[tuple[str, str], ...] = ()
    help: str = ""

    def clean(self, value: Any) -> Any:
        """Return ``value`` as a valid value of this property; raise ``ValueError`` if it is not one."""
        if self.kind == "boolean":
            if isinstance(value, bool):
                return value
            raise ValueError(f"{self.label}: expected true or false")
        if self.kind in ("number", "length"):
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise ValueError(f"{self.label}: expected a number")
            number = float(value)
            if number != number or number in (float("inf"), float("-inf")):
                raise ValueError(f"{self.label}: expected a finite number")
            if self.minimum is not None:
                number = max(self.minimum, number)
            if self.maximum is not None:
                number = min(self.maximum, number)
            return number
        if self.kind == "choice":
            if value in {choice for choice, _ in self.choices}:
                return value
            raise ValueError(f"{self.label}: {value!r} is not one of the choices")
        if isinstance(value, str) and value.strip():
            return value.strip()  # a font id
        raise ValueError(f"{self.label}: expected a font name")

    def describe(self) -> dict:
        """Return the property in the shape of a settings-schema field."""
        return {
            "key": self.key, "label": self.label, "kind": self.kind, "min": self.minimum, "max": self.maximum,
            "step": self.step, "unit": self.unit, "help": self.help,
            "choices": [{"value": value, "label": label} for value, label in self.choices] or None,
        }


_FONT = LocalProperty("font", "Font", "font")
_SIZE = LocalProperty("size", "Size", "number", 4, 144, 0.25, "pt")
_SPACING = LocalProperty(
    "akshara_spacing", "Akshara spacing", "number", -100, 500, 1, "‰ em",
    help="Extra space between aksharas, in thousandths of an em.",
)

#: Properties of a ``text`` change, in the order the interface shows them.
TEXT_PROPERTIES: tuple[LocalProperty, ...] = (
    _FONT,
    _SIZE,
    _SPACING,
    LocalProperty("bold", "Bold", "boolean"),
    LocalProperty("italic", "Italic", "boolean"),
    LocalProperty("ink", "Ink", "number", 5, 100, 5, "%", help="Strength of the black: 100 is full black, 50 a mid grey."),
)

#: Properties of a ``paragraph`` change.
PARAGRAPH_PROPERTIES: tuple[LocalProperty, ...] = (
    LocalProperty(
        "alignment", "Alignment", "choice",
        choices=(("justify", "Justified"), ("left", "Left"), ("center", "Centre"), ("right", "Right")),
    ),
    _FONT,
    _SIZE,
    LocalProperty("leading", "Line spacing", "number", 4, 200, 0.25, "pt"),
    _SPACING,
    LocalProperty("first_line_indent", "First-line indent", "length", -144, 288, 0.5, "pt"),
    LocalProperty("left_indent", "Left indent", "length", 0, 288, 0.5, "pt"),
    LocalProperty("right_indent", "Right indent", "length", 0, 288, 0.5, "pt"),
    LocalProperty("space_before", "Space before", "length", 0, 288, 0.5, "pt"),
    LocalProperty("space_after", "Space after", "length", 0, 288, 0.5, "pt"),
    LocalProperty("starts_page", "Start on a new page", "boolean"),
    LocalProperty("keep_with_next", "Keep with next paragraph", "boolean"),
)

PROPERTIES: Mapping[str, Mapping[str, LocalProperty]] = {
    TEXT: {item.key: item for item in TEXT_PROPERTIES},
    PARAGRAPH: {item.key: item for item in PARAGRAPH_PROPERTIES},
}


def local_schema() -> dict:
    """Describe the local properties for the user interface."""
    return {
        TEXT: [item.describe() for item in TEXT_PROPERTIES],
        PARAGRAPH: [item.describe() for item in PARAGRAPH_PROPERTIES],
    }


@dataclass(frozen=True)
class LocalChange:
    """One local change (see the module description)."""

    scope: str
    #: Number of the paragraph in the analysed document (0-based).
    block: int
    #: Character range inside the paragraph (``text`` scope only).
    start: int = 0
    end: int = 0
    #: The paragraph's first characters, to find it again after edits.
    anchor: str = ""
    #: Property → value.
    values: Mapping[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict:
        """Return the change as a JSON-friendly dictionary."""
        data: dict[str, Any] = {"scope": self.scope, "block": self.block}
        if self.scope == TEXT:
            data.update(start=self.start, end=self.end)
        data.update(anchor=self.anchor, values=dict(self.values))
        return data

    @classmethod
    def from_dict(cls, data: Any) -> "LocalChange":
        """Build a change from untrusted data; raise ``ValueError`` if it makes no sense."""
        if not isinstance(data, dict):
            raise ValueError("a local change must be an object")
        scope = data.get("scope")
        if scope not in SCOPES:
            raise ValueError(f"unknown scope {scope!r}")
        block = data.get("block")
        if isinstance(block, bool) or not isinstance(block, int) or block < 0:
            raise ValueError("'block' must be a paragraph number")
        start, end = data.get("start", 0), data.get("end", 0)
        if scope == TEXT:
            if any(isinstance(v, bool) or not isinstance(v, int) for v in (start, end)) or not 0 <= start < end:
                raise ValueError("'start' and 'end' must mark a range of characters")
        else:
            start = end = 0
        anchor = data.get("anchor", "")
        if not isinstance(anchor, str):
            raise ValueError("'anchor' must be text")
        values = clean_values(scope, data.get("values"))
        if not values:
            raise ValueError("a local change must set at least one property")
        return cls(scope=scope, block=block, start=start, end=end, anchor=anchor[:ANCHOR_LENGTH], values=values)

    def same_target(self, other: "LocalChange") -> bool:
        """True if both changes apply to exactly the same paragraph or range."""
        return (self.scope, self.block, self.start, self.end) == (other.scope, other.block, other.start, other.end)

    def overlaps(self, scope: str, block: int, start: int, end: int) -> bool:
        """True if this change touches the given target."""
        if self.scope != scope or self.block != block:
            return False
        return scope == PARAGRAPH or (self.start < end and start < self.end)


def clean_values(scope: str, values: Any) -> dict[str, Any]:
    """Validate the values of a change; unknown properties raise ``ValueError``."""
    if not isinstance(values, dict):
        raise ValueError("'values' must be an object")
    known = PROPERTIES[scope]
    cleaned: dict[str, Any] = {}
    for key, value in values.items():
        if key not in known:
            raise ValueError(f"{key!r} cannot be changed for a {scope} selection")
        cleaned[key] = known[key].clean(value)
    return cleaned


def changes_from_data(data: Any, problems: list[str]) -> list[LocalChange]:
    """Read a list of local changes from untrusted data, reporting the ones dropped."""
    if data is None:
        return []
    if not isinstance(data, list):
        problems.append("local_changes: expected a list")
        return []
    changes: list[LocalChange] = []
    for position, entry in enumerate(data[:MAX_LOCAL_CHANGES]):
        try:
            changes.append(LocalChange.from_dict(entry))
        except ValueError as error:
            problems.append(f"local_changes[{position}]: {error}; ignored")
    if len(data) > MAX_LOCAL_CHANGES:
        problems.append(f"local_changes: only the first {MAX_LOCAL_CHANGES} are used")
    return changes
