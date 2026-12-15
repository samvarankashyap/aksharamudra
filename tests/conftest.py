"""Shared pytest fixtures.

Fonts are loaded once per test session: opening a font and building its
HarfBuzz face is the slowest thing the tests do.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from aksharamudra.fonts.registry import FontRegistry
from aksharamudra.fonts.shaper import Shaper

#: The project root (the folder holding ``aksharamudra/``, ``fonts/`` and ``tests/``).
PROJECT_ROOT = Path(__file__).resolve().parent.parent
#: The bundled fonts folder.
FONTS_DIR = PROJECT_ROOT / "fonts"
#: The guinea-pig manuscript: a copy kept with the tests.  The story in the
#: project root is a working file (the web application edits it in place),
#: and several tests count this text's words, aksharas and pages.
STORY_PATH = Path(__file__).resolve().parent / "data" / "chivari_adugu.md"


#: The two JIMS font files.  JIMS may not be redistributed, so it is not in
#: the repository: a fresh checkout has the folder but not the fonts (see
#: ``fonts/JIMS/README.md`` for how to fetch them).
JIMS_FILES = (FONTS_DIR / "JIMS" / "JIMS.otf", FONTS_DIR / "JIMS" / "JIMSItalic.otf")
#: Reason shown for tests skipped on a checkout without JIMS.
JIMS_MISSING = "needs the JIMS font, which is not in the repository (see fonts/JIMS/README.md)"


def pytest_configure(config: pytest.Config) -> None:
    """Register the ``needs_jims`` marker, so that ``--strict-markers`` accepts it."""
    config.addinivalue_line("markers", "needs_jims: the test expects JIMS to be the text font; skipped when the font files are absent")


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    """Skip the tests marked ``needs_jims`` when the JIMS files are not installed.

    Without JIMS the application falls back to Ramabhadra for body text.
    That is correct behaviour, and every other test passes with it; only the
    few tests that name JIMS in their expectations cannot hold.
    """
    if all(path.is_file() for path in JIMS_FILES):
        return
    skip = pytest.mark.skip(reason=JIMS_MISSING)
    for item in items:
        if "needs_jims" in item.keywords:
            item.add_marker(skip)


@pytest.fixture(scope="session")
def project_root() -> Path:
    """Path of the project root."""
    return PROJECT_ROOT


@pytest.fixture(scope="session")
def registry() -> FontRegistry:
    """A font registry over the project's ``fonts/`` folder."""
    return FontRegistry([FONTS_DIR])


@pytest.fixture(scope="session")
def ramabhadra(registry: FontRegistry):
    """The Ramabhadra face (openly licensed, always bundled)."""
    return registry.get("Ramabhadra")


@pytest.fixture(scope="session")
def symbols_face(registry: FontRegistry):
    """The Noto Sans Symbols 2 face (fallback for ornaments such as ✦)."""
    return registry.get("Noto Sans Symbols 2")


@pytest.fixture(scope="session")
def shaper() -> Shaper:
    """One shared shaper, so that its cache is warm across tests."""
    return Shaper()


@pytest.fixture(scope="session")
def story_text() -> str:
    """The Markdown source of the guinea-pig story."""
    return STORY_PATH.read_text(encoding="utf-8")
