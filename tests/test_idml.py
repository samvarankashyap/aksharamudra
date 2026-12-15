"""Tests of the IDML export.

InDesign itself is not available to the test suite, so these tests check
what can be checked without it: that the package is a well-formed IDML
archive, that every reference inside it resolves, that it carries the whole
text with the right styles, and that the page geometry follows the IDML
conventions (spread coordinates with the origin at the spine).
"""

from __future__ import annotations

import io
import zipfile
from xml.etree import ElementTree

import pytest

from aksharamudra.errors import IdmlError
from aksharamudra.pipeline import Typesetter
from aksharamudra.presets import default_catalog
from aksharamudra.render.idml.resources import MIMETYPE
from aksharamudra.render.idml.validator import IdmlValidator
from aksharamudra.settings import Settings

#: InDesign's forced line break (Shift+Enter).
LINE_SEPARATOR = "\N{LINE SEPARATOR}"


@pytest.fixture(scope="module")
def typesetter() -> Typesetter:
    """One typesetter for the module (it loads the fonts once)."""
    return Typesetter()


class Package:
    """An exported IDML package, opened for inspection."""

    def __init__(self, data: bytes) -> None:
        """Read every part of the package into memory."""
        self.data = data
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            self.infos = archive.infolist()
            self.parts = {info.filename: archive.read(info.filename) for info in self.infos}

    def names(self, prefix: str = "") -> list[str]:
        """Return the part names starting with ``prefix``, in archive order."""
        return [info.filename for info in self.infos if info.filename.startswith(prefix)]

    def xml(self, name: str) -> ElementTree.Element:
        """Return the parsed root element of one part."""
        return ElementTree.fromstring(self.parts[name])

    def text(self, name: str) -> str:
        """Return one part as text."""
        return self.parts[name].decode("utf-8")

    def stories(self) -> list[ElementTree.Element]:
        """Return the ``Story`` element of every story part."""
        return [self.xml(name).find("Story") for name in self.names("Stories/")]

    def main_story(self) -> ElementTree.Element:
        """Return the story that holds the book's text (the one no master page shows)."""
        on_masters = {
            frame.get("ParentStory") for name in self.names("MasterSpreads/") for frame in self.xml(name).iter("TextFrame")
        }
        return next(story for story in self.stories() if story.get("Self") not in on_masters)

    def story_text(self, story: ElementTree.Element) -> str:
        """Return the raw XML of ``story``'s part (processing instructions included)."""
        return next(self.text(name) for name in self.names("Stories/") if f'Self="{story.get("Self")}"' in self.text(name))

    def pages(self) -> list[tuple[ElementTree.Element, ElementTree.Element]]:
        """Return ``(spread, page)`` for every document page, in order."""
        found = []
        for name in self.spread_names():
            spread = self.xml(name).find("Spread")
            found.extend((spread, page) for page in spread.findall("Page"))
        return found

    def spread_names(self) -> list[str]:
        """Return the spread parts in document order (as the designmap lists them)."""
        designmap = self.xml("designmap.xml")
        tag = "{http://ns.adobe.com/AdobeInDesign/idml/1.0/packaging}Spread"
        return [element.get("src") for element in designmap.iter(tag)]


def paragraphs_of(story: ElementTree.Element) -> list[str]:
    """Return the text of each paragraph of a story (forced line breaks kept)."""
    paragraphs: list[str] = []
    current: list[str] = []
    for paragraph_range in story.findall("ParagraphStyleRange"):
        for character_range in paragraph_range.findall("CharacterStyleRange"):
            for node in character_range:
                if node.tag == "Content":
                    current.append(node.text or "")
                elif node.tag == "Br":
                    paragraphs.append("".join(current))
                    current = []
    if current:
        paragraphs.append("".join(current))
    return paragraphs


def numbers(value: str) -> list[float]:
    """Parse a space-separated list of numbers, as IDML writes them."""
    return [float(part) for part in value.split()]


@pytest.fixture(scope="module")
def package(typesetter: Typesetter, story_text: str) -> Package:
    """The story exported with default settings."""
    return Package(typesetter.render_idml(story_text, Settings()))


# ------------------------------------------------------------------- package


def test_mimetype_comes_first_and_uncompressed(package: Package) -> None:
    first = package.infos[0]
    assert first.filename == "mimetype"
    assert first.compress_type == zipfile.ZIP_STORED
    assert package.parts["mimetype"] == MIMETYPE.encode("ascii")
    assert package.data[30:38] == b"mimetype", "the name must sit right after the first local header"


def test_package_has_every_required_part(package: Package) -> None:
    names = set(package.names())
    assert {
        "mimetype",
        "designmap.xml",
        "META-INF/container.xml",
        "Resources/Graphic.xml",
        "Resources/Fonts.xml",
        "Resources/Styles.xml",
        "Resources/Preferences.xml",
        "XML/Tags.xml",
        "XML/BackingStory.xml",
    } <= names
    assert package.names("Stories/") and package.names("Spreads/") and package.names("MasterSpreads/")


def test_every_part_is_well_formed_xml(package: Package) -> None:
    for name in package.names():
        if name != "mimetype":
            ElementTree.fromstring(package.parts[name])


def test_designmap_lists_exactly_the_parts_in_the_package(package: Package) -> None:
    designmap = package.xml("designmap.xml")
    listed = {element.get("src") for element in designmap.iter() if element.get("src")}
    present = {name for name in package.names() if name not in ("mimetype", "designmap.xml", "META-INF/container.xml")}
    assert listed == present
    assert package.text("designmap.xml").startswith('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n<?aid ')
    story_ids = set(designmap.get("StoryList").split())
    assert {story.get("Self") for story in package.stories()} <= story_ids


def test_validator_accepts_the_export(package: Package) -> None:
    assert IdmlValidator().problems(package.data) == []
    IdmlValidator().check(package.data)


def test_export_is_deterministic(typesetter: Typesetter, story_text: str, package: Package) -> None:
    assert typesetter.render_idml(story_text, Settings()) == package.data
    assert Typesetter().render_idml(story_text, Settings()) == package.data
    assert all(info.date_time == (1980, 1, 1, 0, 0, 0) for info in package.infos)


@pytest.mark.parametrize("preset", [preset.id for preset in default_catalog()])
def test_export_for_every_publication_size(typesetter: Typesetter, story_text: str, preset: str) -> None:
    settings = Settings()
    settings.apply_page_preset(typesetter.catalog.get(preset), margins=True, type_size=True)
    job = typesetter.typeset(story_text, settings)
    exported = Package(typesetter.render_idml(story_text, settings))
    assert IdmlValidator().problems(exported.data) == []
    pages = exported.pages()
    assert len(pages) == len(job.layout.pages)
    for _, page in pages:
        top, left, bottom, right = numbers(page.get("GeometricBounds"))
        assert (top, left) == (0, 0)
        assert right == pytest.approx(job.layout.geometry.width, abs=0.01)
        assert bottom == pytest.approx(job.layout.geometry.height, abs=0.01)


# ----------------------------------------------------------------- validator


def rebuilt(package: Package, *, drop: str | None = None, replace: dict[str, bytes] | None = None) -> bytes:
    """Return a copy of ``package`` with one part removed or some parts replaced."""
    target = io.BytesIO()
    with zipfile.ZipFile(target, "w") as archive:
        for info in package.infos:
            if info.filename == drop:
                continue
            data = (replace or {}).get(info.filename, package.parts[info.filename])
            archive.writestr(info, data)
    return target.getvalue()


def test_validator_rejects_what_is_not_a_zip() -> None:
    assert IdmlValidator().problems(b"not a zip") == ["The file is not a zip archive."]
    with pytest.raises(IdmlError):
        IdmlValidator().check(b"not a zip")


def test_validator_notices_a_missing_story(package: Package) -> None:
    story = package.names("Stories/")[0]
    assert IdmlValidator().problems(rebuilt(package, drop=story))


def test_validator_notices_a_missing_designmap(package: Package) -> None:
    assert "designmap.xml is missing." in IdmlValidator().problems(rebuilt(package, drop="designmap.xml"))


def test_validator_notices_broken_xml(package: Package) -> None:
    broken = rebuilt(package, replace={"Resources/Styles.xml": b"<idPkg:Styles><unclosed>"})
    assert IdmlValidator().problems(broken)


def test_validator_notices_a_dangling_style_reference(package: Package) -> None:
    name = max(package.names("Stories/"), key=lambda part: len(package.parts[part]))
    story = package.text(name).replace("ParagraphStyle/Body", "ParagraphStyle/No Such Style")
    problems = IdmlValidator().problems(rebuilt(package, replace={name: story.encode("utf-8")}))
    assert any("No Such Style" in problem for problem in problems)


# ---------------------------------------------------------------------- text


def test_main_story_carries_the_whole_manuscript(typesetter: Typesetter, story_text: str, package: Package) -> None:
    document = typesetter.typeset(story_text, Settings()).document
    assert paragraphs_of(package.main_story()) == [block.text for block in document.blocks]


def test_paragraphs_use_the_styles_of_their_roles(package: Package) -> None:
    applied = [paragraph.get("AppliedParagraphStyle") for paragraph in package.main_story().findall("ParagraphStyleRange")]
    assert applied[0] == "ParagraphStyle/Title"
    assert applied[1] == "ParagraphStyle/Byline"
    assert "ParagraphStyle/Body" in applied and "ParagraphStyle/Body First" in applied
    styles = package.xml("Resources/Styles.xml")
    defined = {style.get("Self") for style in styles.iter("ParagraphStyle")}
    assert set(applied) <= defined


@pytest.mark.needs_jims
def test_styles_describe_the_settings(typesetter: Typesetter, story_text: str) -> None:
    settings = Settings()
    settings.body.size = 13.0
    settings.body.leading = 19.5
    settings.spacing.akshara_spacing = 25.0
    settings.spacing.word_spacing_max = 180.0
    exported = Package(typesetter.render_idml(story_text, settings))
    styles = exported.xml("Resources/Styles.xml")
    body = next(style for style in styles.iter("ParagraphStyle") if style.get("Self") == "ParagraphStyle/Body")
    assert float(body.get("PointSize")) == 13.0
    assert float(body.get("Tracking")) == 25.0
    assert float(body.get("MaximumWordSpacing")) == 180.0
    assert body.get("Justification") == "LeftJustified"
    assert body.get("Composer") == "HL Composer Optyca"
    assert body.get("AppliedLanguage") == "$ID/te_IN"
    leading = body.find("Properties/Leading")
    assert leading is not None and float(leading.text) == 19.5
    font = body.find("Properties/AppliedFont")
    assert font is not None and font.text == "JIMS"


def test_reflow_mode_writes_no_forced_line_breaks(package: Package) -> None:
    assert LINE_SEPARATOR not in "".join(paragraphs_of(package.main_story()))


def test_locked_mode_writes_the_preview_line_breaks(typesetter: Typesetter, story_text: str) -> None:
    settings = Settings()
    settings.idml.line_breaks = "locked"
    job = typesetter.typeset(story_text, settings)
    paragraphs = paragraphs_of(Package(typesetter.render_idml(story_text, settings)).main_story())
    assert len(paragraphs) == len(job.layout.blocks)
    for composed, paragraph in zip(job.layout.blocks, paragraphs):
        lines = paragraph.split(LINE_SEPARATOR)
        assert len(lines) == max(1, len(composed.lines))
        assert [line.strip() for line in lines] == [line.text.strip() for line in composed.lines] or not composed.lines
        # A space before a forced break would be justified as a word space.
        assert all(not line.endswith(" ") for line in lines[:-1])


def test_single_line_composer_can_be_chosen(typesetter: Typesetter, story_text: str) -> None:
    settings = Settings()
    settings.idml.composer = "single-line"
    styles = Package(typesetter.render_idml(story_text, settings)).text("Resources/Styles.xml")
    assert "HL Single Optyca" in styles and "HL Composer Optyca" not in styles


def test_bold_and_italic_become_character_styles(typesetter: Typesetter) -> None:
    exported = Package(typesetter.render_idml("సాధారణ **బలమైన** మరియు *వాలు* మాటలు.\n", Settings()))
    ranges = {
        (character_range.findtext("Content") or "").strip(): character_range.get("AppliedCharacterStyle")
        for character_range in exported.main_story().iter("CharacterStyleRange")
    }
    assert ranges["బలమైన"] == "CharacterStyle/Bold"
    assert ranges["వాలు"] == "CharacterStyle/Italic"
    defined = {style.get("Self") for style in exported.xml("Resources/Styles.xml").iter("CharacterStyle")}
    assert {"CharacterStyle/Bold", "CharacterStyle/Italic"} <= defined


@pytest.mark.needs_jims
def test_fonts_used_are_declared(package: Package) -> None:
    families = {family.get("Name") for family in package.xml("Resources/Fonts.xml").iter("FontFamily")}
    assert "JIMS" in families and "Ramabhadra" in families


# ------------------------------------------------------------------ geometry


def test_facing_pages_sit_either_side_of_the_spine(typesetter: Typesetter, story_text: str, package: Package) -> None:
    geometry = typesetter.typeset(story_text, Settings()).layout.geometry
    width, height = geometry.width, geometry.height
    pages = package.pages()
    assert [page.get("Name") for _, page in pages] == [str(number) for number in range(1, len(pages) + 1)]
    for number, (spread, page) in enumerate(pages, start=1):
        x, y = numbers(page.get("ItemTransform"))[4:]
        assert y == pytest.approx(-height / 2)
        # Odd pages are rectos (right of the spine), even pages versos.
        assert x == pytest.approx(0 if number % 2 else -width)
    first_spread, second_spread = pages[0][0], pages[1][0]
    assert first_spread.get("PageCount") == "1" and first_spread.get("BindingLocation") == "0"
    assert second_spread.get("PageCount") == "2" and second_spread.get("BindingLocation") == "1"


def test_spreads_are_stacked_without_overlap(package: Package) -> None:
    offsets = [numbers(package.xml(name).find("Spread").get("ItemTransform"))[5] for name in package.spread_names()]
    height = numbers(package.pages()[0][1].get("GeometricBounds"))[2]
    assert offsets == sorted(offsets)
    assert all(later - earlier > height for earlier, later in zip(offsets, offsets[1:]))


def test_single_pages_when_not_facing(typesetter: Typesetter, story_text: str) -> None:
    settings = Settings()
    settings.page.facing_pages = False
    geometry = typesetter.typeset(story_text, settings).layout.geometry
    exported = Package(typesetter.render_idml(story_text, settings))
    for spread, page in exported.pages():
        assert spread.get("PageCount") == "1"
        x, y = numbers(page.get("ItemTransform"))[4:]
        assert (x, y) == (pytest.approx(-geometry.width / 2), pytest.approx(-geometry.height / 2))
    assert 'FacingPages="false"' in exported.text("Resources/Preferences.xml")


def test_text_frames_match_the_type_area_and_are_threaded(typesetter: Typesetter, story_text: str, package: Package) -> None:
    job = typesetter.typeset(story_text, Settings())
    main = package.main_story().get("Self")
    frames = []
    for name in package.spread_names():
        frames.extend(frame for frame in package.xml(name).iter("TextFrame") if frame.get("ParentStory") == main)
    assert len(frames) == len(job.layout.pages)
    for index, frame in enumerate(frames):
        assert frame.get("PreviousTextFrame") == (frames[index - 1].get("Self") if index else "n")
        assert frame.get("NextTextFrame") == (frames[index + 1].get("Self") if index + 1 < len(frames) else "n")
        anchors = [numbers(point.get("Anchor")) for point in frame.iter("PathPointType")]
        xs, ys = [x for x, _ in anchors], [y for _, y in anchors]
        assert max(xs) - min(xs) == pytest.approx(job.layout.geometry.text_width, abs=0.01)
        # The first frame is shorter: it starts below the title's sink.
        assert max(ys) - min(ys) == pytest.approx(job.layout.pages[index].frame.height, abs=0.01)
    assert job.layout.pages[0].frame.height < job.layout.pages[1].frame.height == pytest.approx(job.layout.geometry.text_height)


def test_page_numbers_live_on_the_master(package: Package) -> None:
    masters = package.names("MasterSpreads/")
    assert len(masters) == 1
    master = package.xml(masters[0]).find("MasterSpread")
    folio_stories = [story for story in package.stories() if "<?ACE 18?>" in package.story_text(story)]
    assert len(folio_stories) == 2, "one automatic page number per master page"
    framed = {frame.get("ParentStory") for frame in master.iter("TextFrame")}
    assert {story.get("Self") for story in folio_stories} == framed
    assert all(page.get("AppliedMaster") == master.get("Self") for _, page in package.pages())


def test_no_folio_means_no_master_frames(typesetter: Typesetter, story_text: str) -> None:
    settings = Settings()
    settings.folio.show = False
    exported = Package(typesetter.render_idml(story_text, settings))
    assert IdmlValidator().problems(exported.data) == []
    assert all("<?ACE 18?>" not in exported.text(name) for name in exported.names("Stories/"))


def test_telugu_page_numbers(typesetter: Typesetter, story_text: str) -> None:
    settings = Settings()
    settings.folio.numerals = "telugu"
    exported = Package(typesetter.render_idml(story_text, settings))
    assert IdmlValidator().problems(exported.data) == []
    assert 'DigitsType="TeluguDigits"' in exported.text("Resources/Styles.xml")


def test_empty_manuscript_exports_one_blank_page(typesetter: Typesetter) -> None:
    exported = Package(typesetter.render_idml("", Settings()))
    assert IdmlValidator().problems(exported.data) == []
    assert len(exported.pages()) == 1
