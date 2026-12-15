"""The fixed parts of an IDML package: colours, fonts, preferences, the manifest.

These files change little from book to book.  They are modelled on what
InDesign 2020 itself writes when it saves an empty document as IDML, cut
down to what a text-only book needs (InDesign fills in every missing
preference with its default).
"""

from __future__ import annotations

from typing import Sequence

from ...fonts.face import FontFace
from ...layout.geometry import PageGeometry
from .context import BLACK, LAYER_ID, NO_SWATCH, IdmlOptions
from .styles import font_style_name
from .xml import DOM_VERSION, Element, boolean, document, number, prop, raw_document

#: Media type stored in the ``mimetype`` entry of the package.
MIMETYPE = "application/vnd.adobe.indesign-idml-package"
#: Processing instruction InDesign looks for at the top of ``designmap.xml``.
AID_HEADER = '<?aid style="50" type="document" readerVersion="6.0" featureSet="257" product="15.0(209)" ?>'
#: Identifier of the story InDesign keeps for XML structure (required, unused here).
BACKING_STORY_ID = "ub8"


class ResourceWriter:
    """Writes the resource files and the manifest of the package."""

    def __init__(self, geometry: PageGeometry, options: IdmlOptions) -> None:
        """Remember the page geometry and export options."""
        self.geometry = geometry
        self.options = options

    # ------------------------------------------------------------------- graphic

    @staticmethod
    def graphic() -> bytes:
        """``Resources/Graphic.xml``: the colours and inks a black-only book needs."""

        def colour(name: str, values: str, override: str, model: str = "Process", visible: bool = True) -> Element:
            """Return one CMYK swatch."""
            return Element(
                "Color",
                {
                    "Self": f"Color/{name}", "Model": model, "Space": "CMYK", "ColorValue": values,
                    "ColorOverride": override, "AlternateSpace": "NoAlternateColor", "AlternateColorValue": "",
                    "Name": name, "ColorEditable": boolean(name == "Paper"), "ColorRemovable": "false",
                    "Visible": boolean(visible), "SwatchCreatorID": "7937",
                },
            )

        def ink(name: str, angle: str, density: str, order: str) -> Element:
            """Return one process ink."""
            return Element(
                "Ink",
                {
                    "Self": f"Ink/$ID/Process {name}", "Name": f"$ID/Process {name}", "Angle": angle,
                    "ConvertToProcess": "false", "Frequency": "70", "NeutralDensity": density,
                    "PrintInk": "true", "TrapOrder": order, "InkType": "Normal",
                },
            )

        return document(
            "Graphic",
            colour("Black", "0 0 0 100", "Specialblack"),
            colour("Cyan", "100 0 0 0", "Hiddenreserved", visible=False),
            colour("Magenta", "0 100 0 0", "Hiddenreserved", visible=False),
            colour("Paper", "0 0 0 0", "Specialpaper"),
            colour("Registration", "100 100 100 100", "Specialregistration", model="Registration"),
            colour("Yellow", "0 0 100 0", "Hiddenreserved", visible=False),
            ink("Cyan", "75", "0.61", "1"),
            ink("Magenta", "15", "0.76", "2"),
            ink("Yellow", "0", "0.16", "3"),
            ink("Black", "45", "1.7", "4"),
            Element(
                "Swatch",
                {"Self": NO_SWATCH, "Name": "None", "ColorEditable": "false", "ColorRemovable": "false", "Visible": "true", "SwatchCreatorID": "7937"},
            ),
            Element("StrokeStyle", {"Self": "StrokeStyle/$ID/Solid", "Name": "$ID/Solid"}),
        )

    # --------------------------------------------------------------------- fonts

    @staticmethod
    def fonts(faces: Sequence[FontFace]) -> bytes:
        """``Resources/Fonts.xml``: the fonts the book uses, grouped by family.

        InDesign finds fonts by family and style name among the fonts
        installed on the computer (or in a "Document fonts" folder next to
        the file); the IDML only names them.
        """
        families: dict[str, list[FontFace]] = {}
        for face in faces:
            families.setdefault(face.family, []).append(face)
        elements = []
        for number_, (family, members) in enumerate(sorted(families.items())):
            family_id = f"di{0x100 + number_:x}"
            element = Element("FontFamily", {"Self": family_id, "Name": family})
            for face in sorted(members, key=lambda item: font_style_name(item)):
                style = font_style_name(face)
                element.add(
                    Element(
                        "Font",
                        {
                            "Self": f"{family_id}Fontn{family} {style}",
                            "FontFamily": family,
                            "Name": f"{family} {style}",
                            "PostScriptName": face.postscript_name,
                            "Status": "Installed",
                            "FontStyleName": style,
                            "FontType": "OpenTypeCFF" if face.is_cff else "TrueType",
                            "WritingScript": "0",
                            "FullName": face.full_name or f"{family} {style}",
                            "FullNameNative": face.full_name or f"{family} {style}",
                            "FontStyleNameNative": style,
                            "PlatformName": "$ID/",
                            "Version": "",
                            "TypekitID": "$ID/",
                        },
                    )
                )
            elements.append(element)
        return document("Fonts", *elements)

    # --------------------------------------------------------------- preferences

    def preferences(self, page_count: int) -> bytes:
        """``Resources/Preferences.xml``: page size, margins and text behaviour."""
        geometry = self.geometry
        bleed = number(geometry.bleed)
        frame_preference = Element(
            "TextFramePreference",
            {
                "TextColumnCount": "1", "TextColumnGutter": "12", "TextColumnFixedWidth": "144",
                "UseFixedColumnWidth": "false", "FirstBaselineOffset": "AscentOffset",
                "MinimumFirstBaselineOffset": "0", "VerticalJustification": "TopAlign", "VerticalThreshold": "0",
                "IgnoreWrap": "false", "AutoSizingType": "Off",
            },
            [Element("Properties", children=[Element("InsetSpacing", {"type": "list"}, [prop("ListItem", "unit", "0") for _ in range(4)])])],
        )
        text_preference = Element(
            "TextPreference",
            {
                "TypographersQuotes": "true", "HighlightHjViolations": "false", "HighlightKeeps": "false",
                "HighlightSubstitutedGlyphs": "false", "HighlightCustomSpacing": "false",
                "HighlightSubstitutedFonts": "true", "UseOpticalSize": "true", "UseParagraphLeading": "false",
                "SuperscriptSize": "58.3", "SuperscriptPosition": "33.3", "SubscriptSize": "58.3",
                "SubscriptPosition": "33.3", "SmallCap": "70", "LeadingKeyIncrement": "2",
                "BaselineShiftKeyIncrement": "2", "KerningKeyIncrement": "20", "ShowInvisibles": "false",
                "JustifyTextWraps": "false", "AbutTextToTextWrap": "true", "ZOrderTextWrap": "false",
                "LinkTextFilesWhenImporting": "false",
                # Smart text reflow: InDesign adds pages when the text runs longer
                # there than here (its composer never agrees exactly with ours).
                "SmartTextReflow": boolean(self.options.smart_reflow),
                "AddPages": "EndOfStory",
                "LimitToMasterTextFrames": "false",
                "PreserveFacingPageSpreads": "false",
                "DeleteEmptyPages": "false",
            },
        )
        document_preference = Element(
            "DocumentPreference",
            {
                "PageHeight": number(geometry.height), "PageWidth": number(geometry.width),
                "PagesPerDocument": str(max(1, page_count)), "FacingPages": boolean(geometry.facing_pages),
                "DocumentBleedTopOffset": bleed, "DocumentBleedBottomOffset": bleed,
                "DocumentBleedInsideOrLeftOffset": bleed, "DocumentBleedOutsideOrRightOffset": bleed,
                "DocumentBleedUniformSize": "true", "SlugTopOffset": "0", "SlugBottomOffset": "0",
                "SlugInsideOrLeftOffset": "0", "SlugRightOrOutsideOffset": "0", "DocumentSlugUniformSize": "false",
                "PreserveLayoutWhenShuffling": "true", "AllowPageShuffle": "true", "OverprintBlack": "true",
                "PageBinding": "LeftToRight", "ColumnDirection": "Horizontal", "Intent": "PrintIntent",
                "CreatePrimaryTextFrame": "false", "ColumnGuideLocked": "true", "MasterTextFrame": "false",
                "SnippetImportUsesOriginalLocation": "false",
            },
            [Element("Properties", children=[prop("ColumnGuideColor", "enumeration", "Violet"), prop("MarginGuideColor", "enumeration", "Magenta")])],
        )
        margins = Element(
            "MarginPreference",
            {
                "ColumnCount": "1", "ColumnGutter": "12", "Top": number(geometry.margin_top),
                "Bottom": number(geometry.margin_bottom), "Left": number(geometry.margin_inside),
                "Right": number(geometry.margin_outside), "ColumnDirection": "Horizontal",
            },
        )
        return document(
            "Preferences",
            frame_preference,
            text_preference,
            Element(
                "StoryPreference",
                {
                    "OpticalMarginAlignment": "false", "OpticalMarginSize": "12", "FrameType": "TextFrameType",
                    "StoryOrientation": "Horizontal", "StoryDirection": "LeftToRightDirection",
                },
            ),
            document_preference,
            margins,
            Element("PasteboardPreference", {"PasteboardMargins": "-1 72", "MinimumSpaceAboveAndBelow": "72"}),
            Element(
                "ViewPreference",
                {
                    "PointsPerInch": "72", "HorizontalCustomPoints": "12", "VerticalCustomPoints": "12",
                    "StrokeMeasurementUnits": "Points", "GuideSnaptoZone": "4", "CursorKeyIncrement": "1",
                    "HorizontalMeasurementUnits": "Points", "VerticalMeasurementUnits": "Points",
                    "RulerOrigin": "SpreadOrigin", "ShowRulers": "true", "ShowFrameEdges": "true",
                    "LineMeasurementUnits": "Points", "TypographicMeasurementUnits": "Points",
                    "TextSizeMeasurementUnits": "Points", "PrintDialogMeasurementUnits": "Points",
                },
            ),
            Element(
                "PageItemDefault",
                {
                    "AppliedGraphicObjectStyle": "ObjectStyle/$ID/[Normal Graphics Frame]",
                    "AppliedTextObjectStyle": "ObjectStyle/$ID/[Normal Text Frame]",
                    "AppliedGridObjectStyle": "ObjectStyle/$ID/[Normal Grid]",
                    "FillColor": NO_SWATCH, "StrokeWeight": "1", "StrokeColor": NO_SWATCH,
                },
            ),
        )

    # ----------------------------------------------------------------- structure

    @staticmethod
    def tags() -> bytes:
        """``XML/Tags.xml``: the single tag InDesign expects for XML structure."""
        return document(
            "Tags",
            Element("XMLTag", {"Self": "XMLTag/Root", "Name": "Root"}, [Element("Properties", children=[prop("TagColor", "enumeration", "LightBlue")])]),
        )

    @staticmethod
    def backing_story() -> bytes:
        """``XML/BackingStory.xml``: the (empty) story behind the XML structure."""
        story = Element(
            "XmlStory",
            {
                "Self": BACKING_STORY_ID, "AppliedTOCStyle": "n", "UserText": "true", "IsEndnoteStory": "false",
                "TrackChanges": "false", "StoryTitle": "$ID/", "AppliedNamedGrid": "n",
            },
            [
                Element(
                    "ParagraphStyleRange",
                    {"AppliedParagraphStyle": "ParagraphStyle/$ID/NormalParagraphStyle"},
                    [
                        Element(
                            "CharacterStyleRange",
                            {"AppliedCharacterStyle": "CharacterStyle/$ID/[No character style]"},
                            [
                                Element("XMLElement", {"Self": "di2", "MarkupTag": "XMLTag/Root"}),
                                # InDesign anchors the root element on a zero-width no-break space.
                                Element("Content", children=[chr(0xFEFF)]),
                            ],
                        )
                    ],
                )
            ],
        )
        return document("BackingStory", story)

    @staticmethod
    def container() -> bytes:
        """``META-INF/container.xml``: says that ``designmap.xml`` is the root file."""
        root = Element(
            "container",
            {"version": "1.0", "xmlns": "urn:oasis:names:tc:opendocument:xmlns:container"},
            [Element("rootfiles", children=[Element("rootfile", {"full-path": "designmap.xml", "media-type": "text/xml"})])],
        )
        return raw_document(root)

    # ------------------------------------------------------------------ manifest

    def designmap(
        self,
        *,
        story_ids: Sequence[str],
        master_files: Sequence[str],
        spread_files: Sequence[str],
        story_files: Sequence[str],
        first_page_id: str,
        page_count: int,
    ) -> bytes:
        """``designmap.xml``: the table of contents that ties the package together."""
        language = self.options.language
        root = Element(
            "Document",
            {
                "xmlns:idPkg": "http://ns.adobe.com/AdobeInDesign/idml/1.0/packaging",
                "DOMVersion": DOM_VERSION,
                "Self": "d",
                "StoryList": " ".join([*story_ids, BACKING_STORY_ID]),
                "ZeroPoint": "0 0",
                "ActiveLayer": LAYER_ID,
            },
        )
        root.add(
            Element(
                "Language",
                {
                    "Self": "Language/$ID/English%3a USA", "Name": "$ID/English: USA",
                    "SingleQuotes": "\N{LEFT SINGLE QUOTATION MARK}\N{RIGHT SINGLE QUOTATION MARK}",
                    "DoubleQuotes": "\N{LEFT DOUBLE QUOTATION MARK}\N{RIGHT DOUBLE QUOTATION MARK}",
                    "PrimaryLanguageName": "$ID/English", "SublanguageName": "$ID/USA", "Id": "269",
                    "HyphenationVendor": "Hunspell", "SpellingVendor": "Hunspell",
                },
            ),
            Element(
                "Language",
                {
                    "Self": f"Language/$ID/{language}", "Name": f"$ID/{language}", "SingleQuotes": "''",
                    "DoubleQuotes": '""', "PrimaryLanguageName": "$ID/", "SublanguageName": "$ID/", "Id": "348",
                    "HyphenationVendor": "Hunspell", "SpellingVendor": "Hunspell",
                },
            ),
            Element("idPkg:Graphic", {"src": "Resources/Graphic.xml"}),
            Element("idPkg:Fonts", {"src": "Resources/Fonts.xml"}),
            Element("idPkg:Styles", {"src": "Resources/Styles.xml"}),
            Element("idPkg:Preferences", {"src": "Resources/Preferences.xml"}),
            Element("idPkg:Tags", {"src": "XML/Tags.xml"}),
            Element(
                "Layer",
                {
                    "Self": LAYER_ID, "Name": "Layer 1", "Visible": "true", "Locked": "false", "IgnoreWrap": "false",
                    "ShowGuides": "true", "LockGuides": "false", "UI": "true", "Expendable": "true", "Printable": "true",
                },
                [Element("Properties", children=[prop("LayerColor", "enumeration", "LightBlue")])],
            ),
        )
        for path in master_files:
            root.add(Element("idPkg:MasterSpread", {"src": path}))
        for path in spread_files:
            root.add(Element("idPkg:Spread", {"src": path}))
        start = self.options.first_page_number
        section = {
            "Self": "ub5", "Length": str(page_count), "Name": "", "ContinueNumbering": boolean(start == 1),
            "IncludeSectionPrefix": "false", "Marker": "", "PageStart": first_page_id, "SectionPrefix": "",
        }
        if start != 1:
            section["PageNumberStart"] = str(start)
        root.add(
            Element("Section", section, [Element("Properties", children=[prop("PageNumberStyle", "enumeration", "Arabic")])]),
            Element("idPkg:BackingStory", {"src": "XML/BackingStory.xml"}),
        )
        for path in story_files:
            root.add(Element("idPkg:Story", {"src": path}))
        return raw_document(root, AID_HEADER)
