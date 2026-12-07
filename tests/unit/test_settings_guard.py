"""The integration sessions' guard for the bridge settings file the eval session changes.

The guard lives in tests/integration/user_files.py; it is loaded by file path so these tests
need no Pixelorama.
"""

import importlib.util
import json
import os
from pathlib import Path
from types import ModuleType

import pytest

MODULE = Path(__file__).resolve().parents[1] / "integration" / "user_files.py"
ON = json.dumps({"allow_eval": True}).encode()
OFF = json.dumps({"allow_eval": False}).encode()


def _user_files() -> ModuleType:
    spec = importlib.util.spec_from_file_location("user_files", MODULE)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def files(tmp_path: Path) -> tuple[Path, Path]:
    settings = tmp_path / "claude_bridge_settings.json"
    return settings, settings.with_name("claude_bridge_settings.json.pytest-backup")


def test_no_backup_lets_the_session_proceed(files):
    settings, backup = files
    settings.write_bytes(OFF)
    assert _user_files().leftover_settings_backup_problem(settings, backup) is None


def test_a_leftover_backup_stops_the_session_and_says_what_each_file_means(files):
    settings, backup = files
    settings.write_bytes(ON)  # what the interrupted eval run left behind
    backup.write_bytes(OFF)
    os.utime(backup, (1_700_000_000, 1_700_000_000))
    message = _user_files().leftover_settings_backup_problem(settings, backup)
    assert message is not None and "interrupted" in message
    assert str(settings) in message and str(backup) in message
    assert f"{len(ON)} bytes" in message and f"{len(OFF)} bytes" in message
    assert "2023-11-14" in message
    assert "escape hatch ON" in message and "escape hatch off" in message
    assert f"Copy-Item -LiteralPath '{backup}' -Destination '{settings}' -Force" in message
    assert f"Remove-Item -LiteralPath '{backup}'" in message
    assert settings.read_bytes() == ON and backup.read_bytes() == OFF  # touches nothing


def test_a_leftover_absent_marker_says_to_delete_the_settings_file(files):
    settings, backup = files
    module = _user_files()
    settings.write_bytes(ON)
    backup.write_bytes(module.SETTINGS_ABSENT_MARKER)
    message = module.leftover_settings_backup_problem(settings, backup)
    assert message is not None and "there was no settings file" in message
    # The settings file may already be missing; the printed command must not fail on that.
    assert (
        f"Remove-Item -LiteralPath '{settings}' -ErrorAction SilentlyContinue; "
        f"Remove-Item -LiteralPath '{backup}'"
    ) in message


def test_paths_with_apostrophes_are_quoted_for_powershell(tmp_path):
    folder = tmp_path / "O'Brien"
    folder.mkdir()
    settings = folder / "claude_bridge_settings.json"
    backup = folder / "claude_bridge_settings.json.pytest-backup"
    backup.write_bytes(OFF)
    message = _user_files().leftover_settings_backup_problem(settings, backup)
    assert message is not None and "O''Brien" in message


@pytest.mark.parametrize("before", [None, OFF, b"not json"])
def test_protect_then_restore_puts_the_file_back_and_removes_the_backup(files, before):
    settings, backup = files
    module = _user_files()
    if before is not None:
        settings.write_bytes(before)
    saved = module.protect_settings(settings)
    assert saved == before
    assert backup.read_bytes() == (module.SETTINGS_ABSENT_MARKER if before is None else before)
    settings.write_bytes(ON)
    assert module.leftover_settings_backup_problem(settings, backup) is not None  # mid-run
    module.restore_settings(settings, saved)
    assert (settings.read_bytes() if settings.exists() else None) == before
    assert not backup.exists()
