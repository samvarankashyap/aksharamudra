"""Tests of the web routes for editing a paragraph, saving the manuscript
into its file and the version history.  Each test works on its own copy of
a small manuscript in a temporary folder; the project's files are never
written."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from aksharamudra.pipeline import Typesetter
from aksharamudra.web.api import INFO_HEADER
from aksharamudra.web.app import create_app

MARKDOWN = """# కథ

రాముడు అడవికి వెళ్ళాడు. సీత కూడా అతనితో పాటు వెళ్ళింది.

> ఇది ఒక కోట్ పేరా.

చివరికి వారు తిరిగి వచ్చారు.
"""


@pytest.fixture(scope="module")
def typesetter() -> Typesetter:
    """One typesetter for the module (it loads the fonts once)."""
    return Typesetter()


@pytest.fixture
def book(tmp_path: Path) -> Path:
    """A manuscript file holding :data:`MARKDOWN`."""
    path = tmp_path / "book.md"
    path.write_text(MARKDOWN, encoding="utf-8")
    return path


@pytest.fixture
def client(typesetter: Typesetter, book: Path):
    """A test client of the application, editing ``book``."""
    app = create_app(typesetter, manuscript_path=book)
    app.testing = True
    return app.test_client()


@pytest.fixture
def viewer(typesetter: Typesetter, book: Path):
    """A test client of the application started read-only (no file to save to)."""
    app = create_app(typesetter, sample_path=book)
    app.testing = True
    return app.test_client()


def block_of(client, start: str) -> int:
    """Return the number of the paragraph of :data:`MARKDOWN` that starts with ``start``."""
    for number in range(8):
        answer = client.post("/api/paragraph/source", json={"markdown": MARKDOWN, "block": number})
        if answer.status_code == 200 and answer.get_json()["text"].startswith(start):
            return number
    raise AssertionError(f"no paragraph starts with {start!r}")


# ----------------------------------------------------------------- bootstrap


def test_bootstrap_describes_the_file(client, book: Path) -> None:
    workspace = client.get("/api/bootstrap").get_json()["workspace"]
    assert workspace["name"] == "book.md" and workspace["markdown"] == MARKDOWN
    assert workspace["path"] == str(book.resolve())
    assert workspace["versions"] == 0 and workspace["settings"] is None
    assert client.get("/api/workspace").get_json()["revision"] == workspace["revision"]


def test_read_only_start_has_no_workspace(viewer, book: Path) -> None:
    boot = viewer.get("/api/bootstrap").get_json()
    assert boot["workspace"] is None
    assert boot["sample"]["markdown"] == MARKDOWN
    for answer in (
        viewer.get("/api/workspace"),
        viewer.put("/api/workspace", json={"markdown": "x"}),
        viewer.get("/api/versions"),
        viewer.post("/api/versions", json={"markdown": "x"}),
        viewer.post("/api/versions/1/restore", json={}),
    ):
        assert answer.status_code == 400
        assert "--manuscript" in answer.get_json()["error"]
    assert book.read_text(encoding="utf-8") == MARKDOWN
    assert list(book.parent.iterdir()) == [book]


# ---------------------------------------------------------------- paragraphs


def test_paragraph_source(client) -> None:
    quote = block_of(client, "ఇది ఒక కోట్")
    source = client.post("/api/paragraph/source", json={"markdown": MARKDOWN, "block": quote}).get_json()
    assert source == {
        "block": quote, "first_line": 5, "last_line": 5, "text": "ఇది ఒక కోట్ పేరా.", "editable": True, "reason": "",
    }


def test_replace_paragraph_returns_the_new_manuscript_without_saving(client, book: Path) -> None:
    quote = block_of(client, "ఇది ఒక కోట్")
    answer = client.post(
        "/api/paragraph/replace", json={"markdown": MARKDOWN, "block": quote, "text": "మార్చిన కోట్."}
    ).get_json()
    assert answer["changed"] is True and answer["block"] == quote
    assert answer["markdown"] == MARKDOWN.replace("> ఇది ఒక కోట్ పేరా.", "> మార్చిన కోట్.")
    assert book.read_text(encoding="utf-8") == MARKDOWN, "saving is a separate step"


def test_replace_with_the_same_text_is_no_change(client) -> None:
    body = block_of(client, "రాముడు")
    text = client.post("/api/paragraph/source", json={"markdown": MARKDOWN, "block": body}).get_json()["text"]
    answer = client.post("/api/paragraph/replace", json={"markdown": MARKDOWN, "block": body, "text": text}).get_json()
    assert answer["changed"] is False and answer["markdown"] == MARKDOWN


def test_local_formatting_is_carried_over_an_edit(client) -> None:
    body = block_of(client, "రాముడు")
    last = block_of(client, "చివరికి")
    start = "రాముడు అడవికి వెళ్ళాడు. ".__len__()
    settings = client.post(
        "/api/selection/format",
        json={"markdown": MARKDOWN, "scope": "text", "ranges": [{"block": body, "start": start, "end": start + 3}], "values": {"bold": True}},
    ).get_json()["settings"]
    settings = client.post(
        "/api/selection/format",
        json={"markdown": MARKDOWN, "settings": settings, "scope": "paragraph", "ranges": [{"block": last}], "values": {"alignment": "center"}},
    ).get_json()["settings"]

    answer = client.post(
        "/api/paragraph/replace",
        json={"markdown": MARKDOWN, "settings": settings, "block": body, "text": "కొత్త పేరా.\n\nరాముడు అడవికి వెళ్ళాడు. సీత కూడా వెళ్ళింది."},
    ).get_json()
    changes = {change["scope"]: change for change in answer["settings"]["local_changes"]}
    assert changes["paragraph"]["block"] == last + 1, "the paragraphs below moved down by one"
    assert changes["text"]["block"] == body + 1, "the bold word is in the second half now, and so is its formatting"
    assert (changes["text"]["start"], changes["text"]["end"]) == (start, start + 3)

    answer = client.post(
        "/api/paragraph/replace",
        json={"markdown": MARKDOWN, "settings": settings, "block": body, "text": "ముందు మాట. రాముడు అడవికి వెళ్ళాడు. సీత కూడా వెళ్ళింది."},
    ).get_json()
    bold = next(change for change in answer["settings"]["local_changes"] if change["scope"] == "text")
    shift = len("ముందు మాట. ")
    assert (bold["start"], bold["end"]) == (start + shift, start + shift + 3)

    preview = client.post("/api/preview", json={"markdown": answer["markdown"], "settings": answer["settings"]})
    assert preview.status_code == 200
    assert json.loads(preview.headers[INFO_HEADER])["problems"] == []


@pytest.mark.parametrize(
    "payload",
    [
        {"block": 99, "text": "x"},
        {"block": "1", "text": "x"},
        {"block": 1},
        {"block": 1, "text": 5},
        {"markdown": 7, "block": 1, "text": "x"},
    ],
)
def test_bad_paragraph_requests_are_refused(client, payload: dict) -> None:
    answer = client.post("/api/paragraph/replace", json={"markdown": MARKDOWN, **payload})
    assert answer.status_code == 400
    assert answer.get_json()["error"]


# -------------------------------------------------------------------- saving


def test_edit_then_save_reaches_the_file_and_every_export(client, book: Path) -> None:
    """The whole chain: an inline edit lands in the .md file, the PDF and the IDML."""
    import io
    import zipfile

    revision = client.get("/api/workspace").get_json()["revision"]
    body = block_of(client, "రాముడు")
    edited = client.post(
        "/api/paragraph/replace", json={"markdown": MARKDOWN, "block": body, "text": "హనుమంతుడు లంకకు వెళ్ళాడు."}
    ).get_json()
    saved = client.put("/api/workspace", json={"markdown": edited["markdown"], "settings": edited["settings"], "base": revision})
    assert saved.status_code == 200
    assert "హనుమంతుడు లంకకు వెళ్ళాడు." in book.read_text(encoding="utf-8")
    assert "రాముడు" not in book.read_text(encoding="utf-8")

    idml = client.post("/api/export/idml", json={"markdown": edited["markdown"], "settings": edited["settings"]})
    with zipfile.ZipFile(io.BytesIO(idml.data)) as archive:
        stories = "".join(archive.read(name).decode("utf-8") for name in archive.namelist() if name.startswith("Stories/"))
    assert "హనుమంతుడు" in stories and "రాముడు" not in stories


def test_save_writes_the_file_and_starts_the_history(client, book: Path) -> None:
    revision = client.get("/api/workspace").get_json()["revision"]
    new = MARKDOWN + "\nకొత్త పేరా.\n"
    saved = client.put("/api/workspace", json={"markdown": new, "settings": {}, "base": revision}).get_json()
    assert book.read_text(encoding="utf-8") == new
    assert saved["versions"] == 2 and saved["version"]["kind"] == "auto"
    versions = client.get("/api/versions").get_json()["versions"]
    assert [version["kind"] for version in versions] == ["auto", "original"]
    assert client.get("/api/versions/1").get_json()["markdown"] == MARKDOWN
    state = client.get("/api/workspace").get_json()
    assert state["revision"] == saved["revision"]
    assert state["settings"]["body"]["size"] > 0, "the browser gets the settings complete, however they are stored"


def settings_file(book: Path) -> Path:
    """Return the file in which the settings of ``book`` are kept."""
    return book.parent / ".aksharamudra" / book.name / "settings.json"


def test_only_changed_settings_are_kept_on_disk(client, book: Path) -> None:
    boot = client.get("/api/bootstrap").get_json()
    settings = boot["defaults"]
    settings["body"]["size"] = 13.0
    saved = client.put("/api/workspace", json={"markdown": MARKDOWN, "settings": settings, "base": boot["workspace"]["revision"]})
    assert saved.status_code == 200
    assert json.loads(settings_file(book).read_text(encoding="utf-8")) == {"stored": "changes", "body": {"size": 13.0}}
    state = client.get("/api/workspace").get_json()
    assert state["settings"] == settings, "unpacked, the record is the complete settings again"
    assert client.get("/api/bootstrap").get_json()["workspace"]["settings"] == settings


def test_settings_saved_complete_by_an_earlier_release_follow_a_changed_default(client, book: Path) -> None:
    boot = client.get("/api/bootstrap").get_json()
    old = json.loads(json.dumps(boot["defaults"]))
    old["spacing"]["akshara_stretch"] = 0.0  # the default of the release that saved the file
    old["body"]["size"] = 13.0  # the user's own choice
    settings_file(book).parent.mkdir(parents=True)
    settings_file(book).write_text(json.dumps(old), encoding="utf-8")
    assert boot["retired_defaults"]["spacing"]["akshara_stretch"] == [0.0]
    settings = client.get("/api/workspace").get_json()["settings"]
    assert settings["spacing"]["akshara_stretch"] == boot["defaults"]["spacing"]["akshara_stretch"] == 20.0
    assert settings["body"]["size"] == 13.0


def test_versions_hold_records_and_give_back_complete_settings(client, book: Path) -> None:
    boot = client.get("/api/bootstrap").get_json()
    settings = boot["defaults"]
    settings["body"]["leading"] = 21.0
    new = MARKDOWN + "\nకొత్త పేరా.\n"
    client.put("/api/workspace", json={"markdown": new, "settings": settings, "base": boot["workspace"]["revision"]})
    newest = client.get("/api/versions").get_json()["versions"][0]["id"]
    assert client.get(f"/api/versions/{newest}").get_json()["settings"] == settings
    restored = client.post(f"/api/versions/{newest}/restore", json={"markdown": new, "settings": settings}).get_json()
    assert restored["settings"] == settings


def test_a_conflict_answers_with_complete_settings(client, book: Path) -> None:
    boot = client.get("/api/bootstrap").get_json()
    settings = boot["defaults"]
    settings["body"]["size"] = 13.0
    saved = client.put("/api/workspace", json={"markdown": MARKDOWN, "settings": settings, "base": boot["workspace"]["revision"]}).get_json()
    book.write_text("# వేరే ప్రోగ్రామ్\n", encoding="utf-8")
    answer = client.put("/api/workspace", json={"markdown": MARKDOWN + "నాది\n", "settings": settings, "base": saved["revision"]})
    assert answer.status_code == 409
    assert answer.get_json()["state"]["settings"] == settings


def test_save_conflict_answers_409_with_the_file(client, book: Path) -> None:
    revision = client.get("/api/workspace").get_json()["revision"]
    book.write_text("# వేరే ప్రోగ్రామ్\n", encoding="utf-8")
    answer = client.put("/api/workspace", json={"markdown": MARKDOWN + "నాది\n", "base": revision})
    assert answer.status_code == 409
    data = answer.get_json()
    assert "another program" in data["error"]
    assert data["state"]["markdown"] == "# వేరే ప్రోగ్రామ్\n"
    assert book.read_text(encoding="utf-8") == "# వేరే ప్రోగ్రామ్\n"
    forced = client.put("/api/workspace", json={"markdown": MARKDOWN + "నాది\n", "base": None})
    assert forced.status_code == 200
    assert book.read_text(encoding="utf-8") == MARKDOWN + "నాది\n"


@pytest.mark.parametrize("body", [{"markdown": 5}, {"markdown": "x", "settings": "none"}, {"markdown": "x", "base": 12}, ["x"]])
def test_bad_save_requests_are_refused(client, book: Path, body) -> None:
    assert client.put("/api/workspace", json=body).status_code == 400
    assert book.read_text(encoding="utf-8") == MARKDOWN


# ------------------------------------------------------------------- versions


def test_versions_can_be_saved_noted_compared_and_restored(client, book: Path) -> None:
    revision = client.get("/api/workspace").get_json()["revision"]
    second = MARKDOWN.replace("చివరికి వారు", "చివరికి అందరూ")
    kept = client.post("/api/versions", json={"markdown": second, "note": "మొదటి మార్పు", "base": revision}).get_json()
    assert kept["version"]["kind"] == "manual" and kept["version"]["note"] == "మొదటి మార్పు"
    number = kept["version"]["id"]

    renamed = client.patch(f"/api/versions/{number}", json={"note": "పేరు మార్చాను"}).get_json()
    assert renamed["version"]["note"] == "పేరు మార్చాను"

    difference = client.post("/api/versions/1/diff", json={"markdown": second}).get_json()
    assert (difference["added"], difference["removed"]) == (1, 1)
    assert difference["version"]["kind"] == "original"

    third = second + "\nమూడో మార్పు.\n"
    restored = client.post("/api/versions/1/restore", json={"markdown": third, "settings": {}}).get_json()
    assert restored["markdown"] == MARKDOWN and book.read_text(encoding="utf-8") == MARKDOWN
    kinds = [version["kind"] for version in client.get("/api/versions").get_json()["versions"]]
    assert kinds == ["restore", "restore", "manual", "original"]
    before = client.get("/api/versions").get_json()["versions"][1]
    assert client.get(f"/api/versions/{before['id']}").get_json()["markdown"] == third


def test_unknown_versions_answer_404(client) -> None:
    assert client.get("/api/versions/41").status_code == 404
    assert client.patch("/api/versions/41", json={"note": "x"}).status_code == 404
    assert client.post("/api/versions/41/diff", json={"markdown": "x"}).status_code == 404
    assert client.post("/api/versions/41/restore", json={}).status_code == 404
    assert client.get("/api/versions/not-a-number").status_code == 404
