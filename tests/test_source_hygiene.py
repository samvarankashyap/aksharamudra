"""Guards on the source code itself."""

from __future__ import annotations

import importlib.util
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def _load_checker():
    """Import ``scripts/check_source.py`` (it is a script, not a package module)."""
    spec = importlib.util.spec_from_file_location("check_source", PROJECT_ROOT / "scripts" / "check_source.py")
    module = importlib.util.module_from_spec(spec)
    import sys

    sys.modules[spec.name] = module  # dataclasses need the module to be registered
    spec.loader.exec_module(module)
    return module


def test_no_literal_invisible_characters_in_source() -> None:
    """Joiners, no-break spaces and the like must be written as escapes."""
    module = _load_checker()
    checker = module.SourceChecker()
    findings = [finding.describe(checker.root) for finding in checker.scan()]
    assert findings == [], "run: python scripts/check_source.py --fix"


def test_every_python_module_has_a_docstring() -> None:
    """Inline documentation is a requirement of this project: every module,
    class and public function carries a docstring."""
    import ast

    missing: list[str] = []
    for path in sorted((PROJECT_ROOT / "aksharamudra").rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        relative = path.relative_to(PROJECT_ROOT)
        if ast.get_docstring(tree) is None:
            missing.append(f"{relative}: module")
        for node in ast.walk(tree):
            if isinstance(node, ast.ClassDef) and ast.get_docstring(node) is None:
                missing.append(f"{relative}:{node.lineno}: class {node.name}")
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                is_public = not node.name.startswith("_")
                if is_public and ast.get_docstring(node) is None:
                    missing.append(f"{relative}:{node.lineno}: def {node.name}")
    assert missing == []
