"""Tests of the manuscript on disk: safe file writing, the version store,
and the workspace that joins them.  Everything runs in a temporary folder
with a clock the test controls."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from aksharamudra.errors import FileConflictError, VersionNotFoundError, WorkspaceError
from aksharamudra.workspace.files import ManuscriptFile, revision_of
from aksharamudra.workspace.versions import AUTO, EXTERNAL, MANUAL, ORIGINAL, RESTORE, VersionStore
from aksharamudra.workspace.workspace import STATE_FOLDER, Workspace

FIRST = "# కథ\n\nమొదటి పాఠం.\n"
SECOND = "# కథ\n\nరెండో పాఠం.\n"
THIRD = "# కథ\n\nమూడో పాఠం.\nకొత్త లైన్.\n"


class Clock:
    """A clock that only moves when told to."""

    def __init__(self, now: float = 1_000_000.0) -> None:
        """Start at ``now`` seconds."""
        self.now = now

    def __call__(self) -> float:
        """Return the current time."""
        return self.now

    def advance(self, seconds: float) -> None:
        """Let ``seconds`` pass."""
        self.now += seconds


@pytest.fixture
def clock() -> Clock:
    """A fresh clock."""
    return Clock()


@pytest.fixture
def book(tmp_path: Path) -> Path:
    """A manuscript file holding :data:`FIRST`."""
    path = tmp_path / "book.md"
    path.write_text(FIRST, encoding="utf-8")
    return path


# ---------------------------------------------------------------------- files


def test_read_gives_text_and_revision(book: Path) -> None:
    state = ManuscriptFile(book).read()
    assert state.text == FIRST and state.exists
    assert state.revision == revision_of(FIRST)


def test_missing_file_reads_as_empty_and_is_created_on_write(tmp_path: Path) -> None:
    file = ManuscriptFile(tmp_path / "new" / "book.md")
    state = file.read()
    assert (state.text, state.exists) == ("", False)
    file.write(FIRST, base=state.revision)
    assert file.read().text == FIRST


def test_write_refuses_a_stale_revision(book: Path) -> None:
    file = ManuscriptFile(book)
    base = file.read().revision
    book.write_text("another program wrote this\n", encoding="utf-8")
    with pytest.raises(FileConflictError):
        file.write(SECOND, base=base)
    assert book.read_text(encoding="utf-8") == "another program wrote this\n"
    file.write(SECOND)  # without a base the write is forced
    assert book.read_text(encoding="utf-8") == SECOND


def test_writing_what_is_already_there_is_not_a_conflict(book: Path) -> None:
    file = ManuscriptFile(book)
    assert file.write(FIRST, base="not-the-revision").revision == revision_of(FIRST)


def test_line_endings_and_byte_order_mark_are_kept(tmp_path: Path) -> None:
    path = tmp_path / "windows.md"
    path.write_bytes(b"\xef\xbb\xbf" + FIRST.replace("\n", "\r\n").encode("utf-8"))
    file = ManuscriptFile(path)
    state = file.read()
    assert state.text == FIRST, "the editor always sees plain \\n and no mark"
    file.write(SECOND, base=state.revision)
    assert path.read_bytes() == b"\xef\xbb\xbf" + SECOND.replace("\n", "\r\n").encode("utf-8")


def test_write_leaves_no_temporary_files_and_keeps_the_mode(book: Path) -> None:
    book.chmod(0o640)
    ManuscriptFile(book).write(SECOND)
    assert [path.name for path in book.parent.iterdir()] == ["book.md"]
    assert book.stat().st_mode & 0o777 == 0o640


def test_a_file_that_is_not_text_is_reported(tmp_path: Path) -> None:
    path = tmp_path / "bad.md"
    path.write_bytes(b"\xff\xfe\x00bad")
    with pytest.raises(WorkspaceError):
        ManuscriptFile(path).read()


# ------------------------------------------------------------------- versions


def test_commit_and_load(tmp_path: Path, clock: Clock) -> None:
    store = VersionStore(tmp_path / "history", clock=clock)
    assert store.versions() == [] and store.latest() is None
    first = store.commit(FIRST, {"body": {"size": 11}}, note="  first\n draft  ")
    clock.advance(60)
    second = store.commit(SECOND, None, kind=AUTO)
    assert (first.number, second.number) == (1, 2)
    assert first.note == "first draft" and first.kind == MANUAL
    assert (first.words, first.lines, first.characters) == (4, 3, len(FIRST))
    assert store.load(1) == (FIRST, {"body": {"size": 11}})
    assert store.load(2) == (SECOND, None)
    assert [version.number for version in store.versions()] == [1, 2]
    assert store.latest().time == clock.now


def test_history_survives_reopening(tmp_path: Path, clock: Clock) -> None:
    VersionStore(tmp_path / "history", clock=clock).commit(FIRST, {"a": 1})
    reopened = VersionStore(tmp_path / "history", clock=clock)
    assert reopened.load(1) == (FIRST, {"a": 1})
    assert reopened.commit(SECOND, None).number == 2


def test_unknown_version(tmp_path: Path) -> None:
    store = VersionStore(tmp_path / "history")
    with pytest.raises(VersionNotFoundError):
        store.get(7)
    with pytest.raises(VersionNotFoundError):
        store.set_note(7, "x")
    with pytest.raises(WorkspaceError):
        store.commit(FIRST, None, kind="nonsense")


def test_autosave_updates_the_running_version_within_the_window(tmp_path: Path, clock: Clock) -> None:
    store = VersionStore(tmp_path / "history", clock=clock, autosave_window=600)
    one = store.autosave(FIRST, {"a": 1})
    clock.advance(200)
    two = store.autosave(SECOND, {"a": 1})
    assert one.number == two.number == 1
    assert store.load(1)[0] == SECOND
    assert two.started == one.time and two.time == clock.now
    clock.advance(500)  # 700 s after the version was started
    three = store.autosave(THIRD, {"a": 1})
    assert three.number == 2
    assert [store.load(number)[0] for number in (1, 2)] == [SECOND, THIRD]


def test_autosave_of_an_unchanged_state_does_nothing(tmp_path: Path, clock: Clock) -> None:
    store = VersionStore(tmp_path / "history", clock=clock)
    store.commit(FIRST, {"a": 1})
    clock.advance(5000)
    assert store.autosave(FIRST, {"a": 1}).number == 1
    assert len(store.versions()) == 1
    assert store.autosave(FIRST, {"a": 2}).number == 2, "changed settings are a change"


def test_autosave_never_touches_a_kept_version(tmp_path: Path, clock: Clock) -> None:
    store = VersionStore(tmp_path / "history", clock=clock)
    store.commit(FIRST, None, note="keep me")
    store.autosave(SECOND, None)
    assert store.load(1)[0] == FIRST
    assert [version.kind for version in store.versions()] == [MANUAL, AUTO]


def test_a_note_keeps_an_automatic_version(tmp_path: Path, clock: Clock) -> None:
    store = VersionStore(tmp_path / "history", clock=clock)
    store.autosave(FIRST, None)
    assert store.set_note(1, "worth keeping").kind == MANUAL
    store.autosave(SECOND, None)
    assert store.load(1)[0] == FIRST and len(store.versions()) == 2


def test_old_automatic_versions_are_pruned_but_kept_ones_stay(tmp_path: Path, clock: Clock) -> None:
    store = VersionStore(tmp_path / "history", clock=clock, autosave_window=1, max_auto_versions=3)
    store.commit(FIRST, None, kind=ORIGINAL)
    for round_ in range(6):
        clock.advance(10)
        store.autosave(f"పాఠం {round_}\n", None)
    kinds = [version.kind for version in store.versions()]
    assert kinds == [ORIGINAL, AUTO, AUTO, AUTO]
    assert store.load(store.latest().number)[0] == "పాఠం 5\n"
    stored = {path.stem for path in (tmp_path / "history" / "objects").iterdir()}
    assert stored == {version.markdown for version in store.versions()}, "texts of pruned versions are removed"


def test_identical_texts_are_stored_once(tmp_path: Path, clock: Clock) -> None:
    store = VersionStore(tmp_path / "history", clock=clock)
    store.commit(FIRST, {"a": 1})
    store.commit(FIRST, {"a": 1}, note="again")
    assert len(list((tmp_path / "history" / "objects").iterdir())) == 2  # one text, one settings


def test_diff_reports_lines_added_and_removed(tmp_path: Path, clock: Clock) -> None:
    store = VersionStore(tmp_path / "history", clock=clock)
    store.commit(FIRST, None)
    same = store.diff(1, FIRST)
    assert (same["added"], same["removed"], same["hunks"]) == (0, 0, [])
    changed = store.diff(1, THIRD)
    assert (changed["added"], changed["removed"]) == (2, 1)
    (hunk,) = changed["hunks"]
    assert hunk["new_start"] == 2
    assert [(line["op"], line["text"]) for line in hunk["lines"] if line["op"] != " "] == [
        ("-", "మొదటి పాఠం."),
        ("+", "మూడో పాఠం."),
        ("+", "కొత్త లైన్."),
    ]


def test_a_damaged_index_is_reported(tmp_path: Path) -> None:
    folder = tmp_path / "history"
    folder.mkdir()
    (folder / "versions.json").write_text("{not json", encoding="utf-8")
    with pytest.raises(WorkspaceError):
        VersionStore(folder).versions()


# ------------------------------------------------------------------ workspace


def test_opening_a_workspace_writes_nothing(book: Path, clock: Clock) -> None:
    workspace = Workspace(book, clock=clock)
    state = workspace.state()
    assert state["name"] == "book.md" and state["markdown"] == FIRST
    assert state["settings"] is None and state["versions"] == 0
    assert workspace.versions() == []
    assert not (book.parent / STATE_FOLDER).exists()


def test_first_save_keeps_the_original_file_as_version_one(book: Path, clock: Clock) -> None:
    workspace = Workspace(book, clock=clock)
    base = workspace.state()["revision"]
    saved = workspace.save(SECOND, {"body": {"size": 12}}, base)
    assert book.read_text(encoding="utf-8") == SECOND
    assert saved["revision"] == revision_of(SECOND) and saved["versions"] == 2
    kinds = [version["kind"] for version in workspace.versions()]
    assert kinds == [AUTO, ORIGINAL], "newest first"
    assert workspace.version(1)["markdown"] == FIRST
    assert workspace.state()["settings"] == {"body": {"size": 12}}
    assert (book.parent / STATE_FOLDER / "book.md" / "versions.json").is_file()


def test_saving_only_settings_does_not_rewrite_the_manuscript(book: Path, clock: Clock) -> None:
    workspace = Workspace(book, clock=clock)
    before = book.stat().st_mtime_ns
    workspace.save(FIRST, {"body": {"size": 13}}, workspace.state()["revision"])
    assert book.stat().st_mtime_ns == before
    assert workspace.state()["settings"] == {"body": {"size": 13}}
    assert [version["kind"] for version in workspace.versions()] == [AUTO]


def test_save_conflict_reports_the_file_as_it_is(book: Path, clock: Clock) -> None:
    workspace = Workspace(book, clock=clock)
    base = workspace.state()["revision"]
    book.write_text(THIRD, encoding="utf-8")
    with pytest.raises(FileConflictError) as caught:
        workspace.save(SECOND, None, base)
    assert caught.value.state["markdown"] == THIRD
    assert caught.value.state["revision"] == revision_of(THIRD)
    assert book.read_text(encoding="utf-8") == THIRD and workspace.versions() == []


def test_overwriting_after_a_conflict_keeps_the_other_text_in_the_history(book: Path, clock: Clock) -> None:
    workspace = Workspace(book, clock=clock)
    workspace.save(SECOND, None, workspace.state()["revision"])
    book.write_text(THIRD, encoding="utf-8")
    clock.advance(30)
    workspace.save("# నాది\n", None, None)
    kinds = [version["kind"] for version in workspace.versions()]
    assert kinds == [AUTO, EXTERNAL, AUTO, ORIGINAL]
    external = next(version for version in workspace.versions() if version["kind"] == EXTERNAL)
    assert workspace.version(external["id"])["markdown"] == THIRD


def test_save_version_keeps_a_named_state(book: Path, clock: Clock) -> None:
    workspace = Workspace(book, clock=clock)
    saved = workspace.save_version(SECOND, {"a": 1}, "ముగింపు ముందు", workspace.state()["revision"])
    assert saved["version"]["kind"] == MANUAL and saved["version"]["note"] == "ముగింపు ముందు"
    clock.advance(5)
    workspace.save(THIRD, {"a": 1}, saved["revision"])
    assert workspace.version(saved["version"]["id"])["markdown"] == SECOND, "later saves leave it alone"
    assert workspace.set_note(saved["version"]["id"], "కొత్త పేరు")["note"] == "కొత్త పేరు"


def test_restore_brings_back_text_and_settings_and_can_be_undone(book: Path, clock: Clock) -> None:
    workspace = Workspace(book, clock=clock)
    kept = workspace.save_version(SECOND, {"a": 1}, "good", workspace.state()["revision"])["version"]["id"]
    clock.advance(1000)
    workspace.save(THIRD, {"a": 2}, None)

    unsaved = "# ఇంకా సేవ్ కానిది\n"
    state = workspace.restore(kept, unsaved, {"a": 3})
    assert state["markdown"] == SECOND and state["settings"] == {"a": 1}
    assert book.read_text(encoding="utf-8") == SECOND
    assert workspace.state()["settings"] == {"a": 1}

    history = workspace.versions()
    assert [version["kind"] for version in history[:2]] == [RESTORE, RESTORE]
    before = workspace.version(history[1]["id"])
    assert (before["markdown"], before["settings"]) == (unsaved, {"a": 3}), "what was on screen is not lost"
    assert workspace.restore(history[1]["id"])["markdown"] == unsaved


def test_restoring_the_original_keeps_the_present_settings(book: Path, clock: Clock) -> None:
    workspace = Workspace(book, clock=clock)
    workspace.save(SECOND, {"a": 1}, None)
    state = workspace.restore(1, SECOND, {"a": 1})
    assert state["markdown"] == FIRST
    assert state["settings"] is None, "the original file had no settings: the editor keeps its own"
    assert workspace.state()["settings"] == {"a": 1}


def test_restore_of_an_unknown_version(book: Path, clock: Clock) -> None:
    with pytest.raises(VersionNotFoundError):
        Workspace(book, clock=clock).restore(5)
    assert book.read_text(encoding="utf-8") == FIRST


def test_diff_against_the_editor_text(book: Path, clock: Clock) -> None:
    workspace = Workspace(book, clock=clock)
    workspace.save(SECOND, None, None)
    result = workspace.diff(1, SECOND)
    assert (result["added"], result["removed"]) == (1, 1)
    assert result["version"]["id"] == 1


def test_history_files_are_plain_and_readable(book: Path, clock: Clock) -> None:
    workspace = Workspace(book, clock=clock)
    workspace.save(SECOND, {"a": 1}, None)
    folder = book.parent / STATE_FOLDER / "book.md"
    index = json.loads((folder / "versions.json").read_text(encoding="utf-8"))
    original = index["versions"][0]
    assert (folder / "objects" / f"{original['markdown']}.txt").read_text(encoding="utf-8") == FIRST
    assert json.loads((folder / "settings.json").read_text(encoding="utf-8")) == {"a": 1}
