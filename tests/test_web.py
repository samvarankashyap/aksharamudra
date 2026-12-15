"""Tests of the web application: every route, through Flask's test client."""

from __future__ import annotations

import io
import json
import zipfile
from pathlib import Path
from urllib.parse import unquote

import pikepdf
import pytest

from aksharamudra.pipeline import Typesetter
from aksharamudra.render.idml.validator import IdmlValidator
from aksharamudra.settings import Settings
from aksharamudra.web.api import INFO_HEADER
from aksharamudra.web.app import create_app

#: The guinea-pig manuscript, shown as the editor's sample.
STORY_PATH = Path(__file__).resolve().parent / "data" / "chivari_adugu.md"

MARKDOWN = "# కథ\n\nరాముడు అడవికి వెళ్ళాడు. సీత కూడా అతనితో పాటు వెళ్ళింది.\n\nచివరికి వారు తిరిగి వచ్చారు.\n"


@pytest.fixture(scope="module")
def client():
    """A test client of the application, with the story as its sample."""
    app = create_app(Typesetter(), sample_path=STORY_PATH)
    app.testing = True
    return app.test_client()


def info_of(response) -> dict:
    """Return the typesetting report sent in the preview's header."""
    return json.loads(response.headers[INFO_HEADER])


def first_body_block(client) -> tuple[str, int]:
    """Preview :data:`MARKDOWN`; return the job key and the first body paragraph's number."""
    key = info_of(client.post("/api/preview", json={"markdown": MARKDOWN}))["job"]
    page = client.get(f"/api/jobs/{key}/pages/0").get_json()
    return key, sorted({line["b"] for line in page["lines"]})[1]


# ---------------------------------------------------------------------- page


def test_index_serves_the_application(client) -> None:
    response = client.get("/")
    assert response.status_code == 200
    page = response.get_data(as_text=True)
    assert "<!doctype html>" in page.lower()
    assert "js/app.js" in page


@pytest.mark.parametrize(
    "path",
    [
        "css/app.css",
        "js/app.js",
        "js/api.js",
        "js/dom.js",
        "js/store.js",
        "js/settings-panel.js",
        "js/pdf-view.js",
        "js/selection.js",
        "js/local-panel.js",
        "js/inspector.js",
        "vendor/pdfjs/pdf.min.mjs",
        "vendor/pdfjs/pdf.worker.min.mjs",
    ],
)
def test_static_files_are_served(client, path: str) -> None:
    response = client.get(f"/static/{path}")
    assert response.status_code == 200
    assert len(response.data) > 200


def test_bootstrap_describes_the_application(client) -> None:
    data = client.get("/api/bootstrap").get_json()
    assert {"version", "schema", "defaults", "presets", "fonts", "sample", "exports", "local_schema"} <= set(data)
    assert data["exports"] == ["idml", "package", "pdf"]
    assert data["defaults"] == Settings().to_dict()
    assert "చివరి అడుగు" in data["sample"]["markdown"]
    assert {preset["id"] for preset in data["presets"]} >= {"demy-1-8", "crown-1-8", "royal-1-8", "a5"}
    families = {font["family"] for font in data["fonts"]}
    assert "Ramabhadra" in families
    assert set(data["local_schema"]) == {"paragraph", "text"}


# ------------------------------------------------------------------- preview


def test_preview_returns_a_pdf_and_a_report(client) -> None:
    response = client.post("/api/preview", json={"markdown": MARKDOWN, "settings": Settings().to_dict()})
    assert response.status_code == 200
    assert response.mimetype == "application/pdf"
    assert response.headers["Cache-Control"] == "no-store"
    info = info_of(response)
    assert info["pages"] == 1 and info["stats"]["lines"] >= 3
    assert info["bytes"] == len(response.data)
    assert info["basename"] == "కథ"
    assert info["problems"] == []
    with pikepdf.open(io.BytesIO(response.data)) as pdf:
        assert len(pdf.pages) == info["pages"]


def test_preview_header_is_plain_ascii(client) -> None:
    """HTTP headers cannot carry Telugu; the report is escaped JSON."""
    response = client.post("/api/preview", json={"markdown": MARKDOWN})
    assert response.headers[INFO_HEADER].isascii()


def test_preview_follows_the_settings(client) -> None:
    settings = Settings().to_dict()
    small = info_of(client.post("/api/preview", json={"markdown": STORY_PATH.read_text(encoding="utf-8"), "settings": settings}))
    settings["body"]["size"] = 16
    settings["body"]["leading"] = 24
    large = info_of(client.post("/api/preview", json={"markdown": STORY_PATH.read_text(encoding="utf-8"), "settings": settings}))
    assert large["pages"] > small["pages"]
    assert large["job"] != small["job"]


def test_preview_repairs_bad_settings_and_says_so(client) -> None:
    settings = Settings().to_dict()
    settings["body"]["size"] = "huge"
    response = client.post("/api/preview", json={"markdown": MARKDOWN, "settings": settings})
    assert response.status_code == 200
    assert any("body.size" in note for note in info_of(response)["problems"])


@pytest.mark.parametrize(
    "body",
    [
        None,
        ["not", "an", "object"],
        {"markdown": 42},
        {"markdown": MARKDOWN, "settings": "none"},
    ],
)
def test_preview_rejects_malformed_requests(client, body) -> None:
    response = client.post("/api/preview", json=body) if body is not None else client.post("/api/preview", data="x")
    assert response.status_code == 400
    assert response.get_json()["error"]


def test_empty_manuscript_still_gives_a_page(client) -> None:
    response = client.post("/api/preview", json={"markdown": ""})
    assert response.status_code == 200
    assert info_of(response)["pages"] >= 1


# ------------------------------------------------------------------- exports


def test_export_pdf(client) -> None:
    response = client.post("/api/export/pdf", json={"markdown": MARKDOWN})
    assert response.status_code == 200
    assert response.mimetype == "application/pdf"
    assert response.data.startswith(b"%PDF-")
    disposition = unquote(response.headers["Content-Disposition"])
    assert disposition.startswith("attachment") and "కథ.pdf" in disposition


def test_export_idml(client) -> None:
    response = client.post("/api/export/idml", json={"markdown": MARKDOWN, "name": "my-book"})
    assert response.status_code == 200
    assert "my-book.idml" in response.headers["Content-Disposition"]
    assert IdmlValidator().problems(response.data) == []


@pytest.mark.needs_jims
def test_export_package_holds_the_book_and_only_free_fonts(client) -> None:
    response = client.post("/api/export/package", json={"markdown": MARKDOWN, "name": "book"})
    assert response.status_code == 200
    with zipfile.ZipFile(io.BytesIO(response.data)) as archive:
        names = archive.namelist()
        assert {"book/book.pdf", "book/book.idml", "book/book.md", "book/book.settings.json", "book/README.txt"} <= set(names)
        assert archive.read("book/book.md").decode("utf-8") == MARKDOWN
        assert json.loads(archive.read("book/book.settings.json")) == Settings().to_dict()
        fonts = [name for name in names if name.startswith("book/Document fonts/")]
        # JIMS is free to use but not to redistribute: it must never be bundled.
        assert not any("jims" in name.lower() for name in fonts)
        assert "JIMS" in archive.read("book/README.txt").decode("utf-8")


def test_export_of_unknown_kind_is_refused(client) -> None:
    response = client.post("/api/export/docx", json={"markdown": MARKDOWN})
    assert response.status_code == 400
    assert "docx" in response.get_json()["error"]


# ------------------------------------------------------------------ settings


def test_preset_switches_the_page_size(client) -> None:
    response = client.post("/api/settings/preset", json={"settings": Settings().to_dict(), "preset": "crown-1-8", "type_size": True})
    data = response.get_json()
    assert response.status_code == 200
    assert data["settings"]["page"]["preset"] == "crown-1-8"
    assert data["settings"]["page"]["width"] == 360.0 and data["settings"]["page"]["height"] == 540.0
    assert data["settings"]["body"]["size"] == 11.0


def test_preset_accepts_a_name_or_alias(client) -> None:
    data = client.post("/api/settings/preset", json={"preset": "1/8 Demy"}).get_json()
    assert data["settings"]["page"]["preset"] == "demy-1-8"


def test_preset_errors(client) -> None:
    assert client.post("/api/settings/preset", json={}).status_code == 400
    assert client.post("/api/settings/preset", json={"preset": "no-such-size"}).status_code == 400


def test_custom_preset_keeps_the_size(client) -> None:
    data = client.post("/api/settings/preset", json={"preset": "custom"}).get_json()
    assert data["settings"]["page"]["preset"] == "custom"


def test_fonts_can_be_rescanned(client) -> None:
    data = client.post("/api/fonts/rescan", json={}).get_json()
    assert any(font["family"] == "Ramabhadra" for font in data["fonts"])


# ----------------------------------------------------------------- inspector


def test_aksharas_are_cut(client) -> None:
    data = client.post("/api/aksharas", json={"text": "స్వర్గారోహణం"}).get_json()
    assert [unit["text"] for unit in data["units"]] == ["స్వ", "ర్గా", "రో", "హ", "ణం"]
    assert data["aksharas"] == 5


def test_aksharas_rejects_a_bad_option(client) -> None:
    assert client.post("/api/aksharas", json={"text": "క", "final_virama": "sideways"}).status_code == 400


# ----------------------------------------------------------------- selection


def test_page_map_of_a_previewed_job(client) -> None:
    key, block = first_body_block(client)
    page = client.get(f"/api/jobs/{key}/pages/0").get_json()
    assert page["lines"] and page["width"] > 0
    assert any(line["b"] == block for line in page["lines"])
    assert client.get(f"/api/jobs/{key}/pages/99").status_code == 404
    assert client.get("/api/jobs/not-a-job/pages/0").status_code == 404


def test_selection_can_be_formatted_described_listed_and_cleared(client) -> None:
    _, block = first_body_block(client)
    ranges = [{"block": block, "start": 0, "end": 6}]

    formatted = client.post(
        "/api/selection/format",
        json={"markdown": MARKDOWN, "settings": Settings().to_dict(), "scope": "text", "ranges": ranges, "values": {"bold": True}},
    )
    assert formatted.status_code == 200
    settings = formatted.get_json()["settings"]
    assert len(settings["local_changes"]) == 1
    assert settings["local_changes"][0]["values"] == {"bold": True}

    described = client.post("/api/selection/describe", json={"markdown": MARKDOWN, "settings": settings, "ranges": ranges}).get_json()
    assert described["text"]["values"]["bold"] is True
    assert described["text"]["local"] == ["bold"]

    listed = client.post("/api/local-changes", json={"markdown": MARKDOWN, "settings": settings}).get_json()["changes"]
    assert len(listed) == 1
    assert listed[0]["placed"] is True and listed[0]["excerpt"] == "రాముడు"

    plain = client.post("/api/preview", json={"markdown": MARKDOWN}).data
    assert client.post("/api/preview", json={"markdown": MARKDOWN, "settings": settings}).data != plain

    cleared = client.post(
        "/api/selection/format",
        json={"markdown": MARKDOWN, "settings": settings, "scope": "text", "ranges": ranges, "values": {"bold": None}},
    ).get_json()
    assert cleared["settings"]["local_changes"] == []


def test_paragraph_formatting_through_the_api(client) -> None:
    _, block = first_body_block(client)
    formatted = client.post(
        "/api/selection/format",
        json={"markdown": MARKDOWN, "scope": "paragraph", "ranges": [{"block": block}], "values": {"alignment": "center", "size": 14}},
    ).get_json()
    (change,) = formatted["settings"]["local_changes"]
    assert change["scope"] == "paragraph" and change["values"] == {"alignment": "center", "size": 14.0}
    assert change["anchor"].startswith("రాముడు")


@pytest.mark.parametrize(
    "payload",
    [
        {"scope": "text", "ranges": [{"block": 1, "start": 0, "end": 4}], "values": {"colour": "red"}},
        {"scope": "text", "ranges": [{"block": 1, "start": 0, "end": 4}], "values": "bold"},
        {"scope": "page", "ranges": [{"block": 1}], "values": {"bold": True}},
        {"scope": "paragraph", "ranges": [{"block": 999}], "values": {"alignment": "center"}},
        {"scope": "paragraph", "ranges": "all", "values": {"alignment": "center"}},
    ],
)
def test_bad_formatting_requests_are_refused(client, payload: dict) -> None:
    response = client.post("/api/selection/format", json={"markdown": MARKDOWN, **payload})
    assert response.status_code == 400
    assert response.get_json()["error"]


def test_unknown_route_answers_in_json(client) -> None:
    response = client.get("/api/nothing-here")
    assert response.status_code == 404
    assert "error" in response.get_json()
    wrong_method = client.get("/api/preview")
    assert wrong_method.status_code == 405 and "error" in wrong_method.get_json()
    assert client.get("/nothing-here").status_code == 404
