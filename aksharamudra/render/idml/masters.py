"""Master spreads: page numbers and running heads the InDesign way.

In the PDF every page number is simply drawn on its page.  In InDesign a
designer expects them on a *master spread*, as automatic page numbers, so
that they stay right when pages are added or removed.  This module builds
those masters.

Pages do not all carry the same furniture: the first page may have no
number, and a page that opens a chapter has no running head.  Each
combination that occurs gets its own master ("A-Head and Folio",
"B-Folio" …) and every page is given the master that matches what the
preview shows on it; a page with nothing gets InDesign's "[None]".
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from typing import Sequence

from ...layout.furniture import FurnitureOptions
from ...layout.geometry import PageGeometry, Rect
from ...layout.model import PageLayout
from ...styles import Alignment, ParagraphStyle, StyleSheet
from .context import IdAllocator
from .package import IdmlPackage
from .spreads import FrameSpec, PageSpec, SpreadWriter
from .story import PAGE_PLACEHOLDER, StoryWriter

#: How close a drawn line must be to the expected baseline to be recognised, in points.
_TOLERANCE = 0.05
#: Master used for pages that show nothing.
NO_MASTER = "n"


@dataclass(frozen=True)
class Furniture:
    """What a page shows besides its text."""

    head: bool = False
    folio: bool = False

    @property
    def name(self) -> str:
        """A designer-readable name for the master with this furniture."""
        if self.head and self.folio:
            return "Head and Folio"
        if self.head:
            return "Head"
        return "Folio" if self.folio else "Master"


@dataclass
class MasterPlan:
    """The masters that were written and which page uses which."""

    #: Paths of the master spread files, in order.
    files: list[str]
    #: Master ``Self`` for every page of the book, in order.
    page_masters: list[str]
    #: Stories created for the master frames.
    story_ids: list[str]
    story_files: list[str]


class MasterBuilder:
    """Builds the master spreads of a book."""

    def __init__(
        self,
        geometry: PageGeometry,
        stylesheet: StyleSheet,
        options: FurnitureOptions,
        stories: StoryWriter,
        spreads: SpreadWriter,
        ids: IdAllocator,
        title: str = "",
        author: str = "",
    ) -> None:
        """``title`` and ``author`` fill the running-head templates."""
        self.geometry = geometry
        self.stylesheet = stylesheet
        self.options = options
        self.stories = stories
        self.spreads = spreads
        self.ids = ids
        self.title = title
        self.author = author

    # -------------------------------------------------------------------- public

    def build(self, pages: Sequence[PageLayout], package: IdmlPackage) -> MasterPlan:
        """Write the masters into ``package`` and say which page uses which."""
        shown = [self.furniture_of(page) for page in pages]
        # The most common combination becomes master A.
        counts = Counter(item for item in shown if item != Furniture())
        combinations = [item for item, _ in counts.most_common()] or [Furniture()]
        plan = MasterPlan(files=[], page_masters=[], story_ids=[], story_files=[])
        master_ids: dict[Furniture, str] = {}
        for number, furniture in enumerate(combinations):
            master_id = self.ids.new()
            master_ids[furniture] = master_id
            prefix = chr(ord("A") + number)
            master_pages = self._master_pages(furniture, package, plan)
            path = f"MasterSpreads/MasterSpread_{master_id}.xml"
            package.add(path, self.spreads.master(master_id, prefix, furniture.name, master_pages))
            plan.files.append(path)
        nothing = master_ids.get(Furniture(), NO_MASTER)
        plan.page_masters = [master_ids.get(item, nothing) for item in shown]
        return plan

    def furniture_of(self, page: PageLayout) -> Furniture:
        """Work out what the preview drew on ``page`` besides the text."""
        baselines = [line.baseline for line in page.furniture]
        frame = self.geometry.frame(page.is_recto)

        def drawn(expected: float) -> bool:
            """True if a furniture line sits on the ``expected`` baseline."""
            return any(abs(baseline - expected) < _TOLERANCE for baseline in baselines)

        return Furniture(
            head=self.options.head_show and drawn(self._head_baseline(frame)),
            folio=self.options.folio_show and drawn(self._folio_baseline(frame)),
        )

    # ------------------------------------------------------------------ internal

    def _folio_baseline(self, frame: Rect) -> float:
        """Baseline of the page number (the rule of the layout's furniture builder)."""
        if self.options.folio_position.startswith("top"):
            return frame.y - self.options.folio_gap
        return frame.bottom + self.options.folio_gap

    def _head_baseline(self, frame: Rect) -> float:
        """Baseline of the running head."""
        return frame.y - self.options.head_gap

    @staticmethod
    def _alignment(position: str, is_recto: bool) -> Alignment:
        """Translate ``center`` / ``outside`` / ``inside`` into an alignment for one side."""
        if position == "outside":
            return Alignment.RIGHT if is_recto else Alignment.LEFT
        if position == "inside":
            return Alignment.LEFT if is_recto else Alignment.RIGHT
        return Alignment.CENTER

    def _master_pages(self, furniture: Furniture, package: IdmlPackage, plan: MasterPlan) -> list[PageSpec]:
        """Return the pages of one master, with their folio and head frames."""
        sides = [False, True] if self.geometry.facing_pages else [True]
        pages = []
        for is_recto in sides:
            page = PageSpec(page_id=self.ids.new(), name="A", is_recto=is_recto, master_id=NO_MASTER)
            frame = self.geometry.frame(is_recto)
            if furniture.folio:
                horizontal = self.options.folio_position.split("-")[-1]
                self._add_frame(
                    page, package, plan, self.stylesheet.folio, PAGE_PLACEHOLDER,
                    self._alignment(horizontal, is_recto), self._folio_baseline(frame), frame,
                )
            if furniture.head:
                template = self.options.head_recto_text if is_recto else self.options.head_verso_text
                text = template.replace("{title}", self.title).replace("{author}", self.author).strip()
                if text:
                    self._add_frame(
                        page, package, plan, self.stylesheet.running_head, text,
                        self._alignment(self.options.head_alignment, is_recto), self._head_baseline(frame), frame,
                    )
            pages.append(page)
        return pages

    def _add_frame(
        self,
        page: PageSpec,
        package: IdmlPackage,
        plan: MasterPlan,
        style: ParagraphStyle,
        template: str,
        alignment: Alignment,
        baseline: float,
        frame: Rect,
    ) -> None:
        """Add a one-line frame whose text sits on ``baseline``, and its story."""
        if style.alignment is not alignment:
            style = style.override(alignment=alignment)
        story_id = self.ids.new()
        path = f"Stories/Story_{story_id}.xml"
        package.add(path, self.stories.furniture_story(story_id, style, template))
        plan.story_ids.append(story_id)
        plan.story_files.append(path)
        # The frame's first baseline lies one leading below its top edge; the
        # extra height leaves room for descenders so the line is never overset.
        rect = Rect(frame.x, baseline - style.leading, frame.width, style.leading + style.char.size)
        page.frames.append(FrameSpec(frame_id=self.ids.new(), story_id=story_id, rect=rect))
