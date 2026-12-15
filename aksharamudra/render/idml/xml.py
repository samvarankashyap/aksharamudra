"""A very small XML writer for IDML files.

IDML needs three things the standard library's ElementTree makes awkward:
processing instructions inside text (``<?ACE 18?>`` is InDesign's automatic
page number), a fixed attribute order (so that the same book always gives
byte-identical files) and control over white space (text inside
``<Content>`` must not gain line breaks).  This module does exactly that and
nothing more.

    story = Element("Story", {"Self": "u1"}, [Element("Content", children=["text"])])
    data = document("Story", story)      # bytes of an idPkg:Story file
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Iterable, Mapping, Union
from xml.sax.saxutils import escape, quoteattr

#: XML namespace of the ``idPkg:`` wrapper elements.
PACKAGING_NAMESPACE = "http://ns.adobe.com/AdobeInDesign/idml/1.0/packaging"
#: IDML version written to every file (15.0 = InDesign 2020).
DOM_VERSION = "15.0"
#: First line of every XML file.
XML_DECLARATION = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'


def number(value: float) -> str:
    """Format a measurement: at most four decimals, no trailing zeros, never ``-0``."""
    text = f"{value:.4f}".rstrip("0").rstrip(".")
    return "0" if text in ("-0", "") else text


def boolean(value: bool) -> str:
    """Format a truth value the way IDML spells it."""
    return "true" if value else "false"


@dataclass(frozen=True)
class Instruction:
    """A processing instruction, for example ``Instruction("ACE", "18")``."""

    target: str
    data: str = ""

    def serialize(self) -> str:
        """Return the instruction as XML text."""
        return f"<?{self.target} {self.data}?>" if self.data else f"<?{self.target}?>"


#: Things an element may contain.
Node = Union["Element", Instruction, str]


@dataclass
class Element:
    """One XML element."""

    tag: str
    attributes: Mapping[str, str] = field(default_factory=dict)
    children: list[Node] = field(default_factory=list)

    def add(self, *nodes: Node | None) -> "Element":
        """Append children (``None`` is skipped) and return ``self`` for chaining."""
        self.children.extend(node for node in nodes if node is not None)
        return self

    @property
    def is_inline(self) -> bool:
        """True if the element holds text, so no white space may be added inside it."""
        return any(not isinstance(child, Element) for child in self.children)

    def serialize(self, indent: int = 0) -> str:
        """Return the element as XML text, indented with tabs."""
        pad = "\t" * indent
        attributes = "".join(f" {name}={quoteattr(value)}" for name, value in self.attributes.items())
        if not self.children:
            return f"{pad}<{self.tag}{attributes} />"
        if self.is_inline:
            inner = "".join(_inline(child) for child in self.children)
            return f"{pad}<{self.tag}{attributes}>{inner}</{self.tag}>"
        inner = "\n".join(child.serialize(indent + 1) for child in self.children if isinstance(child, Element))
        return f"{pad}<{self.tag}{attributes}>\n{inner}\n{pad}</{self.tag}>"

    def iter(self) -> Iterable["Element"]:
        """Yield this element and every element below it."""
        yield self
        for child in self.children:
            if isinstance(child, Element):
                yield from child.iter()


def _inline(node: Node) -> str:
    """Serialize a child of a text-holding element without adding white space."""
    if isinstance(node, str):
        return escape(node)
    if isinstance(node, Instruction):
        return node.serialize()
    return node.serialize().strip()


def prop(name: str, kind: str, value: str) -> Element:
    """Return a typed property element, e.g. ``<Leading type="unit">17</Leading>``."""
    return Element(name, {"type": kind}, [value] if value != "" else [])


def document(wrapper: str, *content: Element, header: str = "") -> bytes:
    """Return a complete ``idPkg:<wrapper>`` file as UTF-8 bytes."""
    root = Element(
        f"idPkg:{wrapper}",
        {"xmlns:idPkg": PACKAGING_NAMESPACE, "DOMVersion": DOM_VERSION},
        list(content),
    )
    return raw_document(root, header)


def raw_document(root: Element, header: str = "") -> bytes:
    """Return ``root`` as a complete XML file (``header`` goes after the XML declaration)."""
    lines = [XML_DECLARATION]
    if header:
        lines.append(header)
    lines.append(root.serialize())
    return ("\n".join(lines) + "\n").encode("utf-8")
