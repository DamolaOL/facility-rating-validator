"""Storage resolution must never depend on a bundle or launch directory."""
from pathlib import Path

import pytest

from facility_rating_app.config import settings
from facility_rating_app.cli import main


@pytest.mark.parametrize("platform,relative", [
    ("darwin", "Library/Application Support/FacilityRatingValidator"),
    ("win32", "AppData/Local/FacilityRatingValidator"),
    ("linux", ".local/share/FacilityRatingValidator"),
])
def test_default_storage_is_per_user(platform, relative, tmp_path, monkeypatch):
    monkeypatch.setattr(settings.sys, "platform", platform)
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    for key in ("FACILITY_RATING_DB", "LOCALAPPDATA", "XDG_DATA_HOME"):
        monkeypatch.delenv(key, raising=False)
    expected = tmp_path / relative / "facility_ratings.sqlite3"
    assert settings.database_path() == expected
    monkeypatch.chdir(tmp_path)
    assert settings.database_path() == expected
    assert not expected.parent.exists()


@pytest.mark.parametrize("platform,key", [("win32", "LOCALAPPDATA"), ("linux", "XDG_DATA_HOME")])
def test_platform_environment_directory(platform, key, tmp_path, monkeypatch):
    monkeypatch.setattr(settings.sys, "platform", platform)
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.setenv(key, str(tmp_path / "custom"))
    assert settings.application_data_directory() == tmp_path / "custom/FacilityRatingValidator"
    monkeypatch.setenv(key, "relative")
    assert settings.application_data_directory().is_absolute()
    assert "relative" not in settings.application_data_directory().parts


def test_override_precedence_and_expansion(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    monkeypatch.setenv("FACILITY_RATING_DB", "~/environment.sqlite3")
    assert settings.database_path() == tmp_path / "environment.sqlite3"
    assert settings.database_path("~/explicit.sqlite3") == tmp_path / "explicit.sqlite3"
    monkeypatch.chdir(tmp_path)
    assert settings.database_path("relative.sqlite3") == tmp_path / "relative.sqlite3"
    assert settings.database_path(":memory:") == Path(":memory:")
    monkeypatch.setenv("FACILITY_RATING_DB", "   ")
    assert settings.database_path().name == "facility_ratings.sqlite3"


def test_cli_default_persists_across_launch_directories(tmp_path, monkeypatch, capsys):
    monkeypatch.delenv("FACILITY_RATING_DB", raising=False)
    monkeypatch.setattr(settings, "application_data_directory", lambda: tmp_path / "user-data")
    first, second = tmp_path / "first", tmp_path / "second"
    first.mkdir()
    second.mkdir()
    monkeypatch.chdir(first)
    assert main(["--seed-demo"]) == 0
    capsys.readouterr()
    monkeypatch.chdir(second)
    assert main(["--seed-demo"]) == 0
    assert "seed skipped" in capsys.readouterr().out
    assert list(first.iterdir()) == list(second.iterdir()) == []
    assert (tmp_path / "user-data/facility_ratings.sqlite3").exists()


def test_cli_explicit_path_overrides_environment(tmp_path, monkeypatch):
    monkeypatch.setenv("FACILITY_RATING_DB", str(tmp_path / "unused.sqlite3"))
    assert main(["--db", str(tmp_path / "chosen.sqlite3")]) == 0
    assert (tmp_path / "chosen.sqlite3").exists()
    assert not (tmp_path / "unused.sqlite3").exists()
