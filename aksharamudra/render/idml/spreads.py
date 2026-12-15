"""Spreads, pages and text frames: the geometry of the IDML document.

Coordinates
    IDML places everything on a *spread*, whose origin is the middle of its
    spine: x grows to the right, y grows downwards, units are points.

    * Facing pages: a left-hand (verso) page lies at x = −width … 0, a
      right-hand (recto) page at x = 0 … width.  The first page of a book is
      a recto, alone on its spread.
    * Single pages: the page is centred on the origin.

    Every page and frame has its own inner coordinate system starting at its
    top-left corner; ``ItemTransform`` (a matrix ``a b c d tx ty``) moves it
    onto the spread.  The typesetter's page coordinates also start at the
    top-left corner of the page, so a frame only needs the page origin added.

Text frames
    One frame per page, threaded into a chain that the main story flows
    through.  ``FirstBaselineOffset="LeadingOffset"`` puts the first baseline
    one leading below the top of the frame, which is the rule the typesetter
    used, so InDesign's baselines land where the preview's do.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Sequence

from ...layout.geometry import PageGeometry, Rect
from ...layout.model import PageLayout
from .context import LAYER_ID, TEXT_FRAME_STYLE, IdAllocator
from .xml import Element, boolean, document, number, prop

#: Vertical distance between the tops of consecutive spreads is the page
#: height plus this (InDesign's own pasteboard spacing).
SPREAD_GAP = 180.0


def matrix(tx: float, ty: float) -> str:
    """Return a translation as an IDML transform matrix."""
    return f"1 0 0 1 {number(tx)} {number(ty)}"


@dataclass(frozen=True)
class FrameSpec:
    """A text frame to be written: where it is and which story it shows."""

    frame_id: str
    story_id: str
    #: Position and size in page coordinates.
    rect: Rect
    previous_id: str = "n"
    next_id: str = "n"
    #: ``LeadingOffset`` for body text.
    first_baseline: str = "LeadingOffset"


@dataclass
class PageSpec:
    """A page to be written."""

    page_id: str
    name: str
    is_recto: bool
    master_id: str = "n"
    frames: list[FrameSpec] = field(default_factory=list)


class SpreadGeometry:
    """Knows where pages sit on a spread."""

    def __init__(self, geometry: PageGeometry) -> None:
        """Remember the page size and whether the book has facing pages."""
        self.geometry = geometry

    def page_origin(self, is_recto: bool) -> tuple[float, float]:
        """Return the top-left corner of a page in spread coordinates."""
        width, height = self.geometry.width, self.geometry.height
        if not self.geometry.facing_pages:
            return -width / 2.0, -height / 2.0
        return (0.0 if is_recto else -width), -height / 2.0

    def binding_location(self, pages: Sequence[PageSpec]) -> int:
        """Return how many pages of the spread lie left of the spine."""
        if not self.geometry.facing_pages:
            return 0
        return sum(1 for page in pages if not page.is_recto)

    def group(self, pages: Sequence[PageSpec]) -> list[list[PageSpec]]:
        """Split the pages of the book into spreads."""
        if not self.geometry.facing_pages:
            return [[page] for page in pages]
        spreads: list[list[PageSpec]] = []
        for page in pages:
            # A verso opens a spread; a recto joins the verso before it.
            if spreads and not page.is_recto is False and len(spreads[-1]) == 1 and not spreads[-1][0].is_recto:
                spreads[-1].append(page)
            else:
                spreads.append([page])
        return spreads


class SpreadWriter:
    """Writes ``Spread`` and ``MasterSpread`` files."""

    def __init__(self, geometry: PageGeometry, ids: IdAllocator) -> None:
        """Create a writer for pages of the given geometry."""
        self.geometry = geometry
        self.layout = SpreadGeometry(geometry)
        self.ids = ids

    # -------------------------------------------------------------------- spreads

    def spread(self, spread_id: str, index: int, pages: Sequence[PageSpec]) -> bytes:
        """Return one document spread with its pages and frames."""
        spread = Element(
            "Spread",
            {
                "Self": spread_id,
                "FlattenerOverride": "Default",
                "AllowPageShuffle": "true",
                "ItemTransform": matrix(0.0, index * (self.geometry.height + SPREAD_GAP)),
                "ShowMasterItems": "true",
                "PageCount": str(len(pages)),
                "BindingLocation": str(self.layout.binding_location(pages)),
                "PageTransitionType": "None",
                "PageTransitionDirection": "NotApplicable",
                "PageTransitionDuration": "Medium",
            },
        )
        for page in pages:
            spread.add(self._page(page))
        for page in pages:
            for frame in page.frames:
                spread.add(self._frame(frame, page.is_recto))
        return document("Spread", spread)

    def master(self, master_id: str, prefix: str, base_name: str, pages: Sequence[PageSpec]) -> bytes:
        """Return a master spread; its frames hold folios and running heads."""
        master = Element(
            "MasterSpread",
            {
                "Self": master_id,
                "ItemTransform": matrix(0.0, 0.0),
                "OverriddenPageItemProps": "",
                "Name": f"{prefix}-{base_name}",
                "NamePrefix": prefix,
                "BaseName": base_name,
                "ShowMasterItems": "true",
                "PageCount": str(len(pages)),
                "PrimaryTextFrame": "n",
            },
        )
        master.add(Element("Properties", children=[prop("PageColor", "enumeration", "UseMasterColor")]))
        for page in pages:
            master.add(self._page(page))
        for page in pages:
            for frame in page.frames:
                master.add(self._frame(frame, page.is_recto, on_master=True))
        return document("MasterSpread", master)

    # ------------------------------------------------------------------ elements

    def _page(self, page: PageSpec) -> Element:
        """Return a ``Page`` element with its margins."""
        geometry = self.geometry
        origin = self.layout.page_origin(page.is_recto)
        element = Element(
            "Page",
            {
                "Self": page.page_id,
                # Top, left, bottom, right in the page's own coordinates.
                "GeometricBounds": f"0 0 {number(geometry.height)} {number(geometry.width)}",
                "ItemTransform": matrix(*origin),
                "Name": page.name,
                "OverrideList": "",
                "AppliedMaster": page.master_id,
                "MasterPageTransform": matrix(0.0, 0.0),
                "TabOrder": "",
                "GridStartingPoint": "TopOutside",
                "UseMasterGrid": "true",
            },
        )
        element.add(
            Element("Properties", children=[prop("PageColor", "enumeration", "UseMasterColor")]),
            Element(
                "MarginPreference",
                {
                    "ColumnCount": "1",
                    "ColumnGutter": "12",
                    "Top": number(geometry.margin_top),
                    "Bottom": number(geometry.margin_bottom),
                    # With facing pages InDesign reads Left as "inside" and Right as "outside".
                    "Left": number(geometry.margin_inside),
                    "Right": number(geometry.margin_outside),
                    "ColumnDirection": "Horizontal",
                    "ColumnsPositions": f"0 {number(geometry.text_width)}",
                },
            ),
        )
        return element

    def _frame(self, frame: FrameSpec, is_recto: bool, on_master: bool = False) -> Element:
        """Return a rectangular ``TextFrame``."""
        origin_x, origin_y = self.layout.page_origin(is_recto)
        rect = frame.rect
        width, height = number(rect.width), number(rect.height)
        corners = [("0", "0"), ("0", height), (width, height), (width, "0")]
        points = [
            Element("PathPointType", {"Anchor": f"{x} {y}", "LeftDirection": f"{x} {y}", "RightDirection": f"{x} {y}"})
            for x, y in corners
        ]
        attributes = {
            "Self": frame.frame_id,
            "ParentStory": frame.story_id,
            "PreviousTextFrame": frame.previous_id,
            "NextTextFrame": frame.next_id,
            "ContentType": "TextType",
        }
        if on_master:
            attributes["AllowOverrides"] = "true"
        attributes.update(
            {
                "ItemLayer": LAYER_ID,
                "Locked": "false",
                "AppliedObjectStyle": TEXT_FRAME_STYLE,
                "Visible": "true",
                "Name": "$ID/",
                "ItemTransform": matrix(origin_x + rect.x, origin_y + rect.y),
            }
        )
        element = Element("TextFrame", attributes)
        element.add(
            Element(
                "Properties",
                children=[
                    Element(
                        "PathGeometry",
                        children=[
                            Element(
                                "GeometryPathType",
                                {"PathOpen": boolean(False)},
                                [Element("PathPointArray", children=list(points))],
                            )
                        ],
                    )
                ],
            ),
            Element(
                "TextFramePreference",
                {
                    "TextColumnCount": "1",
                    "TextColumnFixedWidth": width,
                    "TextColumnMaxWidth": "0",
                    "FirstBaselineOffset": frame.first_baseline,
                    "MinimumFirstBaselineOffset": "0",
                    "VerticalJustification": "TopAlign",
                },
                [
                    Element(
                        "Properties",
                        children=[
                            Element(
                                "InsetSpacing",
                                {"type": "list"},
                                [prop("ListItem", "unit", "0") for _ in range(4)],
                            )
                        ],
                    )
                ],
            ),
        )
        return element


def body_frames(pages: Sequence[PageLayout], story_id: str, ids: IdAllocator) -> list[FrameSpec]:
    """Return one threaded text frame per page for the main story."""
    frame_ids = [ids.new() for _ in pages]
    frames = []
    for index, page in enumerate(pages):
        frames.append(
            FrameSpec(
                frame_id=frame_ids[index],
                story_id=story_id,
                rect=page.frame,
                previous_id=frame_ids[index - 1] if index > 0 else "n",
                next_id=frame_ids[index + 1] if index + 1 < len(pages) else "n",
            )
        )
    return frames
