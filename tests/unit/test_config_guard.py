"""The integration session's guard against a config.ini backup left by an interrupted run.

The guard lives in tests/integration/user_files.py (used by that folder's conftest); it is
loaded here by file path so this test needs no Pixelorama.
"""

import importlib.util
import os
from pathlib import Path
from types import ModuleType

MODULE = Path(__file__).resolve().parents[1] / "integration" / "user_files.py"


def _user_files() -> ModuleType:
    spec = importlib.util.spec_from_file_location("user_files", MODULE)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _files(tmp_path: Path) -> tuple[Path, Path]:
    config = tmp_path / "config.ini"
    return config, config.with_name("config.ini.pytest-backup")


def test_no_leftover_backup_lets_the_session_proceed(tmp_path):
    config, backup = _files(tmp_path)
    config.write_text("[data]\n")
    assert _user_files().leftover_backup_problem(config, backup) is None
    assert config.read_text() == "[data]\n" and not backup.exists()


def test_a_leftover_backup_stops_the_session_and_touches_nothing(tmp_path):
    config, backup = _files(tmp_path)
    config.write_bytes(b"newer settings")
    backup.write_bytes(b"old settings, from before the interrupted run")
    os.utime(backup, (1_700_000_000, 1_700_000_000))
    message = _user_files().leftover_backup_problem(config, backup)
    assert message is not None
    assert str(config) in message and str(backup) in message
    assert "interrupted" in message
    assert "14 bytes" in message and "45 bytes" in message  # each file's size
    assert "2023-11-14" in message  # the backup's last-modified date
    assert f"Remove-Item -LiteralPath '{backup}'" in message  # keep the current settings
    assert f"Copy-Item -LiteralPath '{backup}' -Destination '{config}' -Force" in message
    assert config.read_bytes() == b"newer settings"
    assert backup.read_bytes() == b"old settings, from before the interrupted run"


def test_a_leftover_marker_for_a_missing_config_says_to_delete_it(tmp_path):
    config, backup = _files(tmp_path)
    module = _user_files()
    config.write_bytes(b"created by Pixelorama")
    backup.write_bytes(module.ABSENT_MARKER)
    message = module.leftover_backup_problem(config, backup)
    assert message is not None and "did not exist" in message
    assert f"Remove-Item -LiteralPath '{config}' -ErrorAction SilentlyContinue; " in message
    assert config.read_bytes() == b"created by Pixelorama"
