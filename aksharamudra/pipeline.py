"""The :class:`Typesetter` facade: one object that runs the whole pipeline.

Callers (the web application, the command line, scripts) do not assemble the
stages themselves.  They hand a Markdown string and a
:class:`~aksharamudra.settings.Settings` object to a :class:`Typesetter` and
ask for a PDF, an IDML file or a complete package::

    typesetter = Typesetter()
    settings = Settings()
    pdf_bytes = typesetter.render_pdf(markdown_text, settings)
    idml_bytes = typesetter.render_idml(markdown_text, settings)

Stages, in order (see the package docstring for the picture):

1. :class:`~aksharamudra.document.markdown_parser.MarkdownParser`:
   Markdown -> :class:`~aksharamudra.document.model.Document`.
2. :class:`~aksharamudra.document.analyzer.DocumentAnalyzer`:
   settings-dependent interpretation (author line, scene breaks).
3. :class:`~aksharamudra.layout.engine.LayoutEngine`:
   Document -> :class:`~aksharamudra.layout.model.LayoutResult`.
4. :class:`~aksharamudra.render.pdf.renderer.PdfRenderer` and
   :class:`~aksharamudra.render.idml.renderer.IdmlRenderer`.

The typesetter caches the most recent jobs, so asking for the IDML right
after previewing the PDF with the same settings does not lay the book out
again.  A lock makes it safe to share one instance between the web server's
threads (HarfBuzz objects and the caches are not thread-safe).
"""

from __future__ import annotations

import hashlib
import threading
import time
import unicodedata
from collections import OrderedDict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Sequence

from .document.analyzer import AnalyzerOptions, DocumentAnalyzer
from .document.local_changes import LocalChangeApplier
from .document.markdown_parser import MarkdownParser
from .document.model import Document
from .fonts.registry import DEFAULT_FONT_DIR, FontRegistry
from .fonts.shaper import Shaper
from .layout.engine import LayoutEngine
from .layout.model import LayoutResult
from .packaging import PackageBuilder
from .presets import PageSizeCatalog, default_catalog
from .render.pdf.renderer import PdfOptions, PdfRenderer
from .settings import Settings


#: How many recent jobs (manuscript + settings pairs) are kept in memory.
JOB_CACHE_SIZE = 4


@dataclass
class TypesetJob:
    """Everything produced for one manuscript and one set of settings."""

    settings: Settings
    #: The analysed document that was laid out.
    document: Document
    layout: LayoutResult
    #: Notes for the user: corrected settings, substituted fonts, unsupported
    #: Markdown, lines that do not fit.
    problems: list[str] = field(default_factory=list)
    #: Milliseconds spent per stage.
    timings_ms: dict[str, float] = field(default_factory=dict)
    #: Identifies the job in the typesetter's cache (used by the preview to
    #: ask for more about the same result, such as the selection map of a page).
    key: str = ""

    def info(self) -> dict:
        """Return a JSON-friendly summary for the user interface."""
        return {
            "title": self.document.title,
            "author": self.document.author,
            "pages": len(self.layout.pages),
            "stats": self.layout.stats.as_dict(),
            "timings_ms": {name: round(value, 2) for name, value in self.timings_ms.items()},
            "problems": list(self.problems),
            "job": self.key,
            "local_changes": len(self.settings.local_changes),
        }


class Typesetter:
    """Runs the pipeline and caches its results."""

    def __init__(
        self,
        font_dirs: Sequence[str | Path] | None = None,
        catalog: PageSizeCatalog | None = None,
    ) -> None:
        """Create a typesetter.

        ``font_dirs`` lists the folders to load fonts from (default: the
        project's ``fonts/`` folder).  ``catalog`` supplies the page-size
        presets (default: the bundled catalog).
        """
        self.registry = FontRegistry(list(font_dirs) if font_dirs else [DEFAULT_FONT_DIR])
        self.catalog = catalog or default_catalog()
        self.shaper = Shaper()
        self._parser = MarkdownParser()
        self._engine = LayoutEngine(self.registry, shaper=self.shaper, catalog=self.catalog)
        self._lock = threading.RLock()
        self._jobs: OrderedDict[str, TypesetJob] = OrderedDict()
        self._parsed: OrderedDict[str, Document] = OrderedDict()

    # ------------------------------------------------------------------ pipeline

    def typeset(self, markdown: str, settings: Settings) -> TypesetJob:
        """Parse and lay out ``markdown`` with ``settings`` (cached)."""
        key = self._job_key(markdown, settings)
        with self._lock:
            job = self._jobs.get(key)
            if job is not None:
                self._jobs.move_to_end(key)
                return job

            problems: list[str] = list(self.registry.problems)
            timings: dict[str, float] = {}

            started = time.perf_counter()
            parsed = self._parse(markdown)
            document = DocumentAnalyzer(AnalyzerOptions.from_settings(settings)).analyze(parsed)
            # Formatting the user gave to single paragraphs or stretches of text.
            document, local_notes = LocalChangeApplier(self.registry).apply(document, settings.local_changes)
            timings["parse"] = (time.perf_counter() - started) * 1000.0
            problems.extend(document.warnings)
            problems.extend(local_notes)

            started = time.perf_counter()
            layout = self._engine.layout(document, settings, problems)
            timings["layout"] = (time.perf_counter() - started) * 1000.0
            problems.extend(note for note in layout.warnings if note not in problems)

            job = TypesetJob(
                settings=settings.copy(), document=document, layout=layout, problems=problems, timings_ms=timings, key=key
            )
            self._jobs[key] = job
            while len(self._jobs) > JOB_CACHE_SIZE:
                self._jobs.popitem(last=False)
            return job

    def analyse(self, markdown: str, settings: Settings) -> Document:
        """Return the parsed and analysed manuscript, without local changes applied.

        This is the document that paragraph numbers refer to; the editing
        tools use it to find a paragraph's lines in the manuscript.
        """
        with self._lock:
            return DocumentAnalyzer(AnalyzerOptions.from_settings(settings)).analyze(self._parse(markdown))

    def job(self, key: str) -> TypesetJob | None:
        """Return the cached job with the given key, or ``None`` if it was dropped."""
        with self._lock:
            return self._jobs.get(key)

    def render_pdf(self, markdown: str, settings: Settings) -> bytes:
        """Return the typeset book as PDF bytes."""
        with self._lock:
            job = self.typeset(markdown, settings)
            started = time.perf_counter()
            data = PdfRenderer(PdfOptions.from_settings(settings, job.document)).render(job.layout)
            job.timings_ms["pdf"] = (time.perf_counter() - started) * 1000.0
            return data

    def render_idml(self, markdown: str, settings: Settings) -> bytes:
        """Return the book as an InDesign IDML package (bytes of the zip file)."""
        # Imported on demand: the exporter is only needed when an IDML file is
        # asked for, and the preview path should not pay for loading it.
        from .render.idml.renderer import IdmlRenderer

        with self._lock:
            job = self.typeset(markdown, settings)
            started = time.perf_counter()
            data = IdmlRenderer().render(job.document, job.layout, settings)
            job.timings_ms["idml"] = (time.perf_counter() - started) * 1000.0
            return data

    def render_package(self, markdown: str, settings: Settings, basename: str | None = None) -> bytes:
        """Return a zip with everything a printer or designer needs.

        Contents: the PDF, the IDML file, the manuscript, the settings and a
        ``Document fonts`` folder with the fonts used (only those whose
        licence allows redistribution).  See :mod:`aksharamudra.packaging`.
        """
        with self._lock:
            job = self.typeset(markdown, settings)
            name = basename or self.suggest_basename(job.document)
            return PackageBuilder(name).build(
                pdf=self.render_pdf(markdown, settings),
                idml=self.render_idml(markdown, settings),
                markdown=markdown,
                settings=settings.to_dict(),
                faces=job.layout.faces_used(),
            )

    # ------------------------------------------------------------------- helpers

    def default_settings(self) -> Settings:
        """Return fresh default settings."""
        return Settings()

    def rescan_fonts(self) -> None:
        """Reload the fonts folder and forget everything derived from old fonts."""
        with self._lock:
            self.registry.scan()
            self.shaper.clear_cache()
            self._engine.clear_caches()
            self._jobs.clear()

    @staticmethod
    def suggest_basename(document: Document, fallback: str = "book") -> str:
        """Return a file-system-friendly base name derived from the title."""
        title = (document.title or "").strip()
        # Keep letters, combining marks (Telugu vowel signs are marks, which
        # the regular expression class \w leaves out) and digits of any
        # script; everything else becomes an underscore.
        kept = [
            char if char in "-_" or unicodedata.category(char)[0] in "LMN" else " "
            for char in title
        ]
        name = "_".join("".join(kept).split())
        return name or fallback

    def _parse(self, markdown: str) -> Document:
        """Parse Markdown, reusing the result for an unchanged manuscript."""
        digest = hashlib.sha256(markdown.encode("utf-8")).hexdigest()
        document = self._parsed.get(digest)
        if document is None:
            document = self._parser.parse(markdown)
            self._parsed[digest] = document
            while len(self._parsed) > JOB_CACHE_SIZE:
                self._parsed.popitem(last=False)
        return document

    @staticmethod
    def _job_key(markdown: str, settings: Settings) -> str:
        """Return the cache key of a manuscript + settings pair."""
        digest = hashlib.sha256(markdown.encode("utf-8")).hexdigest()
        return f"{digest}:{settings.fingerprint()}"
