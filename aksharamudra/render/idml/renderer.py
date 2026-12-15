"""The IDML exporter: a finished layout in, an InDesign file out.

IDML ("InDesign Markup Language") is a zip archive of XML files that
InDesign CS4 and later opens like a native document.  This exporter writes
a document a designer can keep working on:

* the text is **live and editable**, in one story that flows through a
  chain of threaded text frames, one per page;
* formatting comes from **paragraph and character styles** ("Body",
  "Title", "Bold" …) with the same values as the settings, so changing a
  style in InDesign changes the whole book;
* akshara spacing is written as **tracking**; the paragraphs use the
  World-Ready composer, which is what shapes Telugu correctly;
* page numbers and running heads sit on **master spreads** as automatic
  page numbers.

Parts of the package and who writes them
    ==========================  =====================================
    ``designmap.xml``           :class:`.resources.ResourceWriter`
    ``Resources/*.xml``         :class:`.resources.ResourceWriter`,
                                :class:`.styles.StylesWriter`
    ``MasterSpreads/*.xml``     :class:`.masters.MasterBuilder`
    ``Spreads/*.xml``           :class:`.spreads.SpreadWriter`
    ``Stories/*.xml``           :class:`.story.StoryWriter`
    the zip archive             :class:`.package.IdmlPackage`
    ==========================  =====================================

What cannot be promised
    InDesign composes text with its own engine.  In ``reflow`` mode its
    line breaks will differ here and there from the preview's; ``locked``
    mode forces the preview's line breaks.  The package is checked for
    structural soundness by :class:`.validator.IdmlValidator`, but only
    InDesign itself can confirm the final appearance.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from ...layout.furniture import FurnitureOptions
from ...layout.model import LayoutResult, PageLayout
from .context import IdAllocator, IdmlOptions
from .masters import MasterBuilder
from .package import IdmlPackage
from .resources import ResourceWriter
from .spreads import PageSpec, SpreadGeometry, SpreadWriter, body_frames
from .story import StoryWriter
from .styles import StyleMapper, StylesWriter
from .validator import IdmlValidator
from .xml import document

if TYPE_CHECKING:  # for type hints only
    from ...document.model import Document
    from ...settings import Settings


class IdmlRenderer:
    """Renders a layout to an IDML package."""

    def __init__(self, validate: bool = True) -> None:
        """``validate`` runs the structural self-check on every export."""
        self.validate = validate

    def render(self, document_: "Document", layout: LayoutResult, settings: "Settings") -> bytes:
        """Return the IDML file (the bytes of the zip archive)."""
        options = IdmlOptions.from_settings(settings)
        geometry, stylesheet = layout.geometry, layout.stylesheet
        ids = IdAllocator()
        package = IdmlPackage()
        resources = ResourceWriter(geometry, options)
        mapper = StyleMapper(options, geometry.text_width, stylesheet)
        stories = StoryWriter(mapper, options)
        spreads = SpreadWriter(geometry, ids)
        pages = layout.pages or [self._blank_page(layout)]

        # The text: one story through one threaded frame per page.
        main_story = ids.new()
        main_path = f"Stories/Story_{main_story}.xml"
        main_data = stories.main_story(main_story, layout.blocks)

        # Page numbers and running heads live on master spreads.
        masters = MasterBuilder(
            geometry, stylesheet, FurnitureOptions.from_settings(settings), stories, spreads, ids,
            title=document_.title or "", author=document_.author or "",
        ).build(pages, package)

        frames = body_frames(pages, main_story, ids)
        first_number = options.first_page_number
        page_specs = [
            PageSpec(
                page_id=ids.new(),
                name=str(first_number + index),
                is_recto=page.is_recto,
                master_id=masters.page_masters[index],
                frames=[frames[index]],
            )
            for index, page in enumerate(pages)
        ]
        spread_files = []
        for index, group in enumerate(SpreadGeometry(geometry).group(page_specs)):
            spread_id = ids.new()
            spread_files.append(package.add(f"Spreads/Spread_{spread_id}.xml", spreads.spread(spread_id, index, group)))

        package.add(main_path, main_data)
        faces = {id(face): face for face in [*stylesheet.faces(), *layout.faces_used()]}
        package.add("Resources/Graphic.xml", resources.graphic())
        package.add("Resources/Fonts.xml", resources.fonts(list(faces.values())))
        package.add("Resources/Styles.xml", document("Styles", *StylesWriter(mapper).build()))
        package.add("Resources/Preferences.xml", resources.preferences(len(pages)))
        package.add("XML/Tags.xml", resources.tags())
        package.add("XML/BackingStory.xml", resources.backing_story())
        package.add("META-INF/container.xml", resources.container())
        package.add(
            "designmap.xml",
            resources.designmap(
                story_ids=[main_story, *masters.story_ids],
                master_files=masters.files,
                spread_files=spread_files,
                story_files=[main_path, *masters.story_files],
                first_page_id=page_specs[0].page_id,
                page_count=len(page_specs),
            ),
        )
        data = package.to_bytes()
        if self.validate:
            IdmlValidator().check(data)
        return data

    @staticmethod
    def _blank_page(layout: LayoutResult) -> PageLayout:
        """Return an empty first page, for a manuscript without any text."""
        geometry = layout.geometry
        return PageLayout(
            index=0, label="", is_recto=True, width=geometry.width, height=geometry.height, frame=geometry.frame(True)
        )
