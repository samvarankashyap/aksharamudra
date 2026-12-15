"""Structural checks for an IDML package.

InDesign gives little help when an IDML file is wrong: it refuses to open
it, or silently drops what it does not understand.  :class:`IdmlValidator`
checks what can be checked without InDesign:

* the archive layout (``mimetype`` first, uncompressed, with the right text);
* that every XML file is well formed;
* that every file named in ``designmap.xml`` is in the package;
* that every reference resolves — frames to stories, pages to masters,
  text to paragraph and character styles, styles to their parents, fonts
  to the font list — and that ``Self`` identifiers are unique;
* that the chain of threaded text frames is consistent in both directions.

It cannot tell whether InDesign will *lay out* the text as intended; only
opening the file in InDesign can.
"""

from __future__ import annotations

import io
import zipfile
from xml.etree import ElementTree

from ...errors import IdmlError
from .resources import MIMETYPE

_PACKAGING = "{http://ns.adobe.com/AdobeInDesign/idml/1.0/packaging}"
#: Values that mean "no object" in a reference attribute.
_NOTHING = ("n", "", None)


class IdmlValidator:
    """Checks the structure of an IDML package."""

    def problems(self, data: bytes) -> list[str]:
        """Return everything that is wrong with the package (empty if nothing is)."""
        found: list[str] = []
        try:
            archive = zipfile.ZipFile(io.BytesIO(data))
        except zipfile.BadZipFile:
            return ["The file is not a zip archive."]
        with archive:
            self._check_container(archive, found)
            trees = self._parse_all(archive, found)
            if "designmap.xml" not in trees:
                found.append("designmap.xml is missing.")
                return found
            self._check_manifest(trees, found)
            self._check_references(trees, found)
        return found

    def check(self, data: bytes) -> None:
        """Raise :class:`~aksharamudra.errors.IdmlError` if the package has problems."""
        found = self.problems(data)
        if found:
            raise IdmlError("The IDML package failed its self-check: " + "; ".join(found[:8]))

    # ------------------------------------------------------------------ internal

    @staticmethod
    def _check_container(archive: zipfile.ZipFile, found: list[str]) -> None:
        """The archive must start with an uncompressed ``mimetype`` entry."""
        entries = archive.infolist()
        if not entries or entries[0].filename != "mimetype":
            found.append("The first entry of the archive must be 'mimetype'.")
            return
        if entries[0].compress_type != zipfile.ZIP_STORED:
            found.append("'mimetype' must be stored without compression.")
        if archive.read("mimetype") != MIMETYPE.encode("ascii"):
            found.append("'mimetype' does not hold the IDML media type.")
        names = [entry.filename for entry in entries]
        if len(names) != len(set(names)):
            found.append("The archive has two entries with the same name.")

    @staticmethod
    def _parse_all(archive: zipfile.ZipFile, found: list[str]) -> dict[str, ElementTree.Element]:
        """Parse every XML file; report the ones that are not well formed."""
        trees: dict[str, ElementTree.Element] = {}
        for name in archive.namelist():
            if not name.endswith(".xml"):
                continue
            try:
                trees[name] = ElementTree.fromstring(archive.read(name))
            except ElementTree.ParseError as error:
                found.append(f"{name} is not well-formed XML ({error}).")
        return trees

    @staticmethod
    def _check_manifest(trees: dict[str, ElementTree.Element], found: list[str]) -> None:
        """Every file named in the design map must exist, and nothing may be left over."""
        root = trees["designmap.xml"]
        named = set()
        for element in root:
            if element.tag.startswith(_PACKAGING):
                source = element.get("src")
                named.add(source)
                if source not in trees:
                    found.append(f"designmap.xml names {source}, which is not in the package.")
        for name in trees:
            if name.startswith(("Stories/", "Spreads/", "MasterSpreads/")) and name not in named:
                found.append(f"{name} is in the package but not in designmap.xml.")
        if not any(name.startswith("Spreads/") for name in named if name):
            found.append("The document has no spreads.")

    def _check_references(self, trees: dict[str, ElementTree.Element], found: list[str]) -> None:
        """Resolve every reference between the objects of the package."""
        selves: dict[str, str] = {}
        for name, root in trees.items():
            for element in root.iter():
                identifier = element.get("Self")
                if identifier is None:
                    continue
                if identifier in selves:
                    found.append(f"The identifier {identifier} is used twice ({selves[identifier]} and {name}).")
                selves[identifier] = name

        stories = {e.get("Self") for root in trees.values() for e in root.iter("Story")}
        masters = {e.get("Self") for root in trees.values() for e in root.iter("MasterSpread")}
        paragraph_styles = {e.get("Self") for root in trees.values() for e in root.iter("ParagraphStyle")}
        character_styles = {e.get("Self") for root in trees.values() for e in root.iter("CharacterStyle")}
        families = {e.get("Name") for root in trees.values() for e in root.iter("FontFamily")}
        pages = {e.get("Self") for root in trees.values() for e in root.iter("Page")}
        frames = {e.get("Self"): e for root in trees.values() for e in root.iter("TextFrame")}

        listed = set((trees["designmap.xml"].get("StoryList") or "").split())
        for story in stories:
            if story not in listed:
                found.append(f"Story {story} is missing from the StoryList of designmap.xml.")

        used_stories = set()
        for identifier, frame in frames.items():
            story = frame.get("ParentStory")
            used_stories.add(story)
            if story not in stories:
                found.append(f"Text frame {identifier} shows story {story}, which does not exist.")
            following = frame.get("NextTextFrame")
            if following not in _NOTHING:
                if following not in frames:
                    found.append(f"Text frame {identifier} continues in {following}, which does not exist.")
                elif frames[following].get("PreviousTextFrame") != identifier:
                    found.append(f"Text frames {identifier} and {following} disagree about their threading.")
                elif frames[following].get("ParentStory") != story:
                    found.append(f"Threaded text frames {identifier} and {following} show different stories.")
            previous = frame.get("PreviousTextFrame")
            if previous not in _NOTHING and (previous not in frames or frames[previous].get("NextTextFrame") != identifier):
                found.append(f"Text frame {identifier} names {previous} as its predecessor, which does not agree.")
        for story in stories - used_stories:
            found.append(f"Story {story} is not shown in any text frame.")

        for root in trees.values():
            for page in root.iter("Page"):
                master = page.get("AppliedMaster")
                if master not in _NOTHING and master not in masters:
                    found.append(f"Page {page.get('Name')} uses master {master}, which does not exist.")
            for element in root.iter("ParagraphStyleRange"):
                style = element.get("AppliedParagraphStyle")
                if style not in paragraph_styles:
                    found.append(f"Paragraph style {style} is used but not defined.")
            for element in root.iter("CharacterStyleRange"):
                style = element.get("AppliedCharacterStyle")
                if style not in character_styles:
                    found.append(f"Character style {style} is used but not defined.")
            for element in root.iter("AppliedFont"):
                if element.text and element.text not in families:
                    found.append(f"Font family {element.text} is used but not in Resources/Fonts.xml.")
            for element in root.iter("BasedOn"):
                if element.get("type") == "object" and element.text not in paragraph_styles | character_styles:
                    found.append(f"A style is based on {element.text}, which is not defined.")
            for element in root.iter("ParagraphStyle"):
                following = element.get("NextStyle")
                if following and following not in paragraph_styles:
                    found.append(f"Paragraph style {element.get('Name')} is followed by {following}, which is not defined.")
            for section in root.iter("Section"):
                if section.get("PageStart") not in pages:
                    found.append("The section starts on a page that does not exist.")
