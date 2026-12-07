"""Detecting that Pixelorama's user folder is redirected into a packaged app's private store."""

import os
import sys
from pathlib import Path

import pytest

from pixelorama_mcp import paths

windows_only = pytest.mark.skipif(sys.platform != "win32", reason="junctions are a Windows feature")


def _layout(tmp_path: Path, monkeypatch) -> tuple[Path, Path]:
    """APPDATA and LOCALAPPDATA in a temp folder; returns (Roaming, Local)."""
    roaming, local = tmp_path / "Roaming", tmp_path / "Local"
    roaming.mkdir()
    local.mkdir()
    monkeypatch.setenv("APPDATA", str(roaming))
    monkeypatch.setenv("LOCALAPPDATA", str(local))
    monkeypatch.delenv("PIXELORAMA_USER_DIR", raising=False)
    return roaming, local


def _store(local: Path) -> Path:
    return local / "Packages" / "Claude_abc123" / "LocalCache" / "Roaming" / "pixelorama"


def test_not_redirected_without_localappdata(tmp_path, monkeypatch):
    roaming, _ = _layout(tmp_path, monkeypatch)
    monkeypatch.delenv("LOCALAPPDATA")
    (roaming / "pixelorama").mkdir()
    assert paths.private_store() is None


def test_not_redirected_without_a_packages_folder(tmp_path, monkeypatch):
    roaming, _ = _layout(tmp_path, monkeypatch)
    (roaming / "pixelorama").mkdir()
    assert paths.private_store() is None


def test_not_redirected_when_the_store_copy_is_a_different_folder(tmp_path, monkeypatch):
    roaming, local = _layout(tmp_path, monkeypatch)
    (roaming / "pixelorama").mkdir()
    _store(local).mkdir(parents=True)  # a separate install by the desktop app, not this view
    assert paths.private_store() is None


def test_not_redirected_when_the_user_folder_does_not_exist(tmp_path, monkeypatch):
    _, local = _layout(tmp_path, monkeypatch)
    _store(local).mkdir(parents=True)
    assert paths.private_store() is None


def test_not_redirected_when_the_user_folder_is_overridden_outside_appdata(tmp_path, monkeypatch):
    _, local = _layout(tmp_path, monkeypatch)
    _store(local).mkdir(parents=True)
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    monkeypatch.setenv("PIXELORAMA_USER_DIR", str(elsewhere))
    assert paths.private_store() is None


@windows_only
def test_redirected_when_the_normal_path_is_the_store(tmp_path, monkeypatch):
    import _winapi

    roaming, local = _layout(tmp_path, monkeypatch)
    store = _store(local)
    store.mkdir(parents=True)
    _winapi.CreateJunction(str(store), str(roaming / "pixelorama"))
    assert paths.private_store() == store


@windows_only
def test_a_package_that_is_not_claude_is_ignored(tmp_path, monkeypatch):
    import _winapi

    roaming, local = _layout(tmp_path, monkeypatch)
    other = local / "Packages" / "Other_xyz" / "LocalCache" / "Roaming" / "pixelorama"
    other.mkdir(parents=True)
    _winapi.CreateJunction(str(other), str(roaming / "pixelorama"))
    assert paths.private_store() is None


def test_an_unreadable_packages_folder_means_not_redirected(tmp_path, monkeypatch):
    roaming, local = _layout(tmp_path, monkeypatch)
    (roaming / "pixelorama").mkdir()
    (local / "Packages").write_text("a file, not a folder")
    assert paths.private_store() is None
    assert os.path.exists(local / "Packages")
