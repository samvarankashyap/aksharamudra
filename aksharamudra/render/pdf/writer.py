"""A minimal PDF object writer.

A PDF file is a collection of numbered *objects* (dictionaries, arrays,
numbers, strings and binary streams) that refer to each other by number,
followed by a table saying where each object starts.  This module knows how
to serialise such objects and assemble the file; it knows nothing about
fonts, text or pages.  The font and page layers build their objects with it.

Python values map to PDF values as follows:

=====================  ==========================================
``True`` / ``False``   ``true`` / ``false``
``int``, ``float``     numbers
:class:`PdfName`       a name, written ``/Like-This``
``str``                a text string (ASCII literal or UTF-16 hex)
``bytes``              a hexadecimal string
``list`` / ``tuple``   an array
``dict``               a dictionary (keys are names)
:class:`PdfRef`        an indirect reference, written ``12 0 R``
``None``               ``null``
=====================  ==========================================

The output is deterministic: the same objects give the same bytes.  There
are no timestamps, and the file identifier is a hash of the content.
"""

from __future__ import annotations

import hashlib
import zlib
from dataclasses import dataclass
from typing import Any

#: File header.  The comment line with four bytes above 127 tells transfer
#: programs that the file is binary.
_HEADER = b"%PDF-1.7\n%\xe2\xe3\xcf\xd3\n"


class PdfName(str):
    """A PDF name such as ``/Type`` (written without the slash here)."""


@dataclass(frozen=True)
class PdfRef:
    """A reference to an indirect object."""

    number: int


def format_number(value: float) -> str:
    """Format a number compactly: at most three decimals, no trailing zeros."""
    if isinstance(value, int):
        return str(value)
    text = f"{value:.3f}".rstrip("0").rstrip(".")
    return "0" if text in ("-0", "") else text


def utf16_hex(text: str) -> bytes:
    """Return ``text`` as a hexadecimal UTF-16BE string with byte-order mark."""
    return b"<" + ("\ufeff" + text).encode("utf-16-be").hex().upper().encode("ascii") + b">"


def serialize(value: Any) -> bytes:
    """Return the PDF syntax for a Python value (see the module docstring)."""
    if value is None:
        return b"null"
    if isinstance(value, bool):
        return b"true" if value else b"false"
    if isinstance(value, PdfRef):
        return f"{value.number} 0 R".encode("ascii")
    if isinstance(value, PdfName):
        return b"/" + _escape_name(value)
    if isinstance(value, (int, float)):
        return format_number(value).encode("ascii")
    if isinstance(value, bytes):
        return b"<" + value.hex().upper().encode("ascii") + b">"
    if isinstance(value, str):
        return _text_string(value)
    if isinstance(value, (list, tuple)):
        return b"[" + b" ".join(serialize(item) for item in value) + b"]"
    if isinstance(value, dict):
        parts = [b"/" + _escape_name(str(key)) + b" " + serialize(item) for key, item in value.items()]
        return b"<<" + b" ".join(parts) + b">>"
    raise TypeError(f"cannot write {type(value).__name__} to a PDF")


def _escape_name(name: str) -> bytes:
    """Encode a name, escaping characters that are not regular."""
    out = bytearray()
    for byte in name.encode("utf-8"):
        if 33 <= byte <= 126 and byte not in b"#/()<>[]{}%":
            out.append(byte)
        else:
            out.extend(f"#{byte:02X}".encode("ascii"))
    return bytes(out)


def _text_string(text: str) -> bytes:
    """Encode a text string: ASCII as a literal, anything else as UTF-16."""
    if all(32 <= ord(char) < 127 for char in text):
        escaped = text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
        return b"(" + escaped.encode("ascii") + b")"
    return utf16_hex(text)


class PdfWriter:
    """Collects objects and writes the finished file."""

    def __init__(self, compress: bool = True) -> None:
        """``compress`` deflates streams (switch off to read them while debugging)."""
        self.compress = compress
        self._objects: list[bytes | None] = []

    def reserve(self) -> PdfRef:
        """Reserve an object number to be filled in later with :meth:`add`."""
        self._objects.append(None)
        return PdfRef(len(self._objects))

    def add(self, value: Any, ref: PdfRef | None = None) -> PdfRef:
        """Store ``value`` as an indirect object and return its reference."""
        ref = ref or self.reserve()
        self._objects[ref.number - 1] = serialize(value)
        return ref

    def add_stream(self, data: bytes, entries: dict | None = None, ref: PdfRef | None = None) -> PdfRef:
        """Store a stream object (binary data with a dictionary)."""
        ref = ref or self.reserve()
        dictionary = dict(entries or {})
        if self.compress:
            data = zlib.compress(data, 9)
            dictionary["Filter"] = PdfName("FlateDecode")
        dictionary["Length"] = len(data)
        self._objects[ref.number - 1] = serialize(dictionary) + b"\nstream\n" + data + b"\nendstream"
        return ref

    def write(self, root: PdfRef, info: PdfRef | None = None) -> bytes:
        """Return the complete file with ``root`` as its catalog."""
        out = bytearray(_HEADER)
        offsets: list[int] = []
        for number, body in enumerate(self._objects, start=1):
            if body is None:
                raise ValueError(f"PDF object {number} was reserved but never written")
            offsets.append(len(out))
            out += f"{number} 0 obj\n".encode("ascii") + body + b"\nendobj\n"
        identifier = hashlib.md5(bytes(out)).digest()
        xref_start = len(out)
        out += f"xref\n0 {len(self._objects) + 1}\n".encode("ascii")
        out += b"0000000000 65535 f \n"
        for offset in offsets:
            out += f"{offset:010d} 00000 n \n".encode("ascii")
        trailer: dict[str, Any] = {"Size": len(self._objects) + 1, "Root": root, "ID": [identifier, identifier]}
        if info is not None:
            trailer["Info"] = info
        out += b"trailer\n" + serialize(trailer) + f"\nstartxref\n{xref_start}\n%%EOF\n".encode("ascii")
        return bytes(out)
