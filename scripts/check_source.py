#!/usr/bin/env python3
"""Find invisible characters written literally in the source code.

Telugu typesetting code is full of characters nobody can see in an editor:
ZERO WIDTH JOINER, ZERO WIDTH NON-JOINER, NO-BREAK SPACE, LINE SEPARATOR.
Written literally inside a string they make the code impossible to review
(``"క్\u200cష"`` with and without a hidden joiner look identical) and they are
easily destroyed by editors and copy-paste.  The rule of this code base is
therefore: *invisible characters appear in source only as escapes*
(``"\\u200c"``) or through the named constants in
``aksharamudra.text.scripts``.

This script enforces the rule::

    python scripts/check_source.py            # report, exit status 1 if any found
    python scripts/check_source.py --fix      # rewrite them as \\uXXXX escapes

``--fix`` is a plain textual replacement.  It is correct inside ordinary
string literals, docstrings and comments, which is everywhere such characters
occur here.  It would be wrong inside a raw string (``r"..."``), so review
the reported lines after fixing.

The test-suite runs the same check (``tests/test_source_hygiene.py``).
"""

from __future__ import annotations

import argparse
import sys
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Iterator

#: Project root (the parent of this ``scripts`` folder).
PROJECT_ROOT = Path(__file__).resolve().parent.parent
#: Folders checked by default, relative to the project root.
DEFAULT_FOLDERS = ("aksharamudra", "tests", "scripts")
#: File types checked.
SOURCE_SUFFIXES = frozenset({".py"})
#: Control characters that are a normal part of a text file.
_ALLOWED_CONTROLS = frozenset("\n\r\t")


def is_invisible(char: str) -> bool:
    """Return True if ``char`` must not be written literally in source.

    That is: format characters (joiners, zero-width space, soft hyphen,
    byte-order mark), every space other than the ordinary one, line and
    paragraph separators, and stray control characters.
    """
    if char == " " or char in _ALLOWED_CONTROLS:
        return False
    category = unicodedata.category(char)
    return category in ("Cf", "Zs", "Zl", "Zp", "Cc")


def escape_of(char: str) -> str:
    """Return the Python escape sequence for ``char``."""
    codepoint = ord(char)
    return f"\\u{codepoint:04x}" if codepoint <= 0xFFFF else f"\\U{codepoint:08x}"


@dataclass(frozen=True)
class Finding:
    """One invisible character found in a file."""

    path: Path
    line: int
    column: int
    char: str

    def describe(self, root: Path) -> str:
        """Return a ``path:line:column`` message naming the character."""
        try:
            shown = self.path.relative_to(root)
        except ValueError:
            shown = self.path
        name = unicodedata.name(self.char, "unnamed character")
        return f"{shown}:{self.line}:{self.column}: literal U+{ord(self.char):04X} {name}"


class SourceChecker:
    """Scans source files for literal invisible characters."""

    def __init__(self, root: Path = PROJECT_ROOT, folders: Iterable[str] = DEFAULT_FOLDERS) -> None:
        """Check the given ``folders`` below ``root``."""
        self.root = root
        self.folders = tuple(folders)

    def files(self) -> Iterator[Path]:
        """Yield every source file to check, in a stable order."""
        for folder in self.folders:
            base = self.root / folder
            if not base.is_dir():
                continue
            for path in sorted(base.rglob("*")):
                if path.suffix in SOURCE_SUFFIXES and "__pycache__" not in path.parts:
                    yield path

    def scan_file(self, path: Path) -> list[Finding]:
        """Return the findings in one file."""
        findings: list[Finding] = []
        text = path.read_text(encoding="utf-8")
        for line_number, line in enumerate(text.split("\n"), start=1):
            for column, char in enumerate(line, start=1):
                if is_invisible(char):
                    findings.append(Finding(path, line_number, column, char))
        return findings

    def scan(self) -> list[Finding]:
        """Return the findings in all files."""
        return [finding for path in self.files() for finding in self.scan_file(path)]

    def fix_file(self, path: Path) -> int:
        """Replace literal invisible characters in ``path`` by escapes.

        Returns the number of characters replaced.
        """
        text = path.read_text(encoding="utf-8")
        replaced = 0
        pieces: list[str] = []
        for char in text:
            if is_invisible(char):
                pieces.append(escape_of(char))
                replaced += 1
            else:
                pieces.append(char)
        if replaced:
            path.write_text("".join(pieces), encoding="utf-8")
        return replaced


def main(argv: list[str] | None = None) -> int:
    """Command-line entry point.  Returns the process exit status."""
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--fix", action="store_true", help="rewrite the characters as escapes")
    parser.add_argument("folders", nargs="*", default=list(DEFAULT_FOLDERS), help="folders to check")
    arguments = parser.parse_args(argv)

    checker = SourceChecker(folders=arguments.folders)
    findings = checker.scan()
    for finding in findings:
        print(finding.describe(checker.root))
    if not findings:
        print("No literal invisible characters.")
        return 0
    if arguments.fix:
        for path in sorted({finding.path for finding in findings}):
            count = checker.fix_file(path)
            print(f"fixed {count} in {path.relative_to(checker.root)}")
        return 0
    print(f"{len(findings)} literal invisible character(s). Run with --fix to escape them.")
    return 1


if __name__ == "__main__":
    sys.exit(main())
