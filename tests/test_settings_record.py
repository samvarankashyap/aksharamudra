"""Tests of :mod:`aksharamudra.settings_record`: settings as they are kept on disk."""

from __future__ import annotations

from aksharamudra.local import PARAGRAPH, LocalChange
from aksharamudra.settings import Settings
from aksharamudra.settings_record import MARK_CHANGES, MARK_KEY, RETIRED_DEFAULTS, SettingsRecord


def test_default_settings_pack_to_nothing_but_the_mark() -> None:
    assert SettingsRecord().pack(Settings()) == {MARK_KEY: MARK_CHANGES}


def test_only_changed_values_are_packed() -> None:
    settings = Settings()
    settings.body.size = 13.0
    settings.spacing.akshara_spacing = 25.0
    assert SettingsRecord().pack(settings) == {
        MARK_KEY: MARK_CHANGES,
        "body": {"size": 13.0},
        "spacing": {"akshara_spacing": 25.0},
    }


def test_local_changes_are_packed() -> None:
    settings = Settings()
    settings.local_changes = [LocalChange(PARAGRAPH, 2, anchor="పేరా", values={"alignment": "center"})]
    record = SettingsRecord().pack(settings)
    assert record[Settings.LOCAL_KEY] == [settings.local_changes[0].to_dict()]


def test_pack_then_unpack_gives_the_same_settings() -> None:
    settings = Settings()
    settings.body.size = 13.0
    settings.page.margin_top = 70.0
    settings.local_changes = [LocalChange(PARAGRAPH, 2, anchor="పేరా", values={"alignment": "center"})]
    record = SettingsRecord()
    assert record.unpack(record.pack(settings)).to_dict() == settings.to_dict()


def test_an_untouched_setting_follows_the_default_of_the_day() -> None:
    # A record made when 'body.size' was untouched says nothing about it,
    # whatever the default was then; reading it gives the default of today.
    stored = {MARK_KEY: MARK_CHANGES, "body": {"leading": 24.5}}
    settings = SettingsRecord().unpack(stored)
    assert settings.body.leading == 24.5
    assert settings.body.size == Settings().body.size
    assert settings.spacing.akshara_stretch == Settings().spacing.akshara_stretch


def test_a_value_chosen_equal_to_a_retired_default_is_kept_in_a_record() -> None:
    settings = Settings()
    settings.spacing.akshara_stretch = 0.0  # the user wants no stretch
    record = SettingsRecord()
    packed = record.pack(settings)
    assert packed["spacing"] == {"akshara_stretch": 0.0}
    assert record.unpack(packed).spacing.akshara_stretch == 0.0


def test_a_complete_snapshot_of_an_earlier_release_loses_its_retired_defaults() -> None:
    snapshot = Settings().to_dict()
    snapshot["spacing"]["akshara_stretch"] = 0.0  # the default when the snapshot was made
    snapshot["body"]["size"] = 13.0  # chosen by the user
    settings = SettingsRecord().unpack(snapshot)
    assert settings.spacing.akshara_stretch == Settings().spacing.akshara_stretch == 20.0
    assert settings.body.size == 13.0


def test_a_complete_snapshot_keeps_values_that_were_never_a_default() -> None:
    snapshot = Settings().to_dict()
    snapshot["spacing"]["akshara_stretch"] = 35.0
    assert SettingsRecord().unpack(snapshot).spacing.akshara_stretch == 35.0


def test_a_boolean_is_not_taken_for_a_retired_number() -> None:
    record = SettingsRecord({"spacing": {"akshara_stretch": (0.0,)}})
    assert record._is_one_of(False, (0.0,)) is False
    assert record._is_one_of(0, (0.0,)) is True


def test_no_record_unpacks_to_none() -> None:
    record = SettingsRecord()
    assert record.unpack(None) is None
    assert record.unpack("settings") is None


def test_bad_values_in_a_record_fall_back_to_defaults_and_are_reported() -> None:
    problems: list[str] = []
    settings = SettingsRecord().unpack({MARK_KEY: MARK_CHANGES, "body": {"size": "huge"}}, problems)
    assert settings.body.size == Settings().body.size
    assert problems


def test_retired_defaults_name_real_settings() -> None:
    defaults = Settings().to_dict()
    for group, fields in RETIRED_DEFAULTS.items():
        for key, old_values in fields.items():
            assert key in defaults[group]
            assert defaults[group][key] not in old_values, "a retired default must differ from the present one"


def test_retired_defaults_for_the_browser_are_plain_json() -> None:
    assert SettingsRecord().retired_for_browser() == {"spacing": {"akshara_stretch": [0.0]}}
