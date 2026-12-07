"""launch() and check_installed() fail with messages the assistant can act on, never a traceback."""

from pathlib import Path
from typing import Any

import pytest

from conftest import call_tool, call_tool_error
from pixelorama_mcp import launch
from pixelorama_mcp.errors import BridgeError


def _install_stand_ins(user_dir: Path, tmp_path: Path, monkeypatch, config: bytes) -> None:
    """An exe, a zip and a config.ini (given as bytes) in the temporary user folder."""
    exe = tmp_path / "Pixelorama.exe"
    exe.write_bytes(b"stand-in")
    monkeypatch.setenv("PIXELORAMA_EXE", str(exe))
    (user_dir / "extensions").mkdir()
    (user_dir / "extensions" / "ClaudeBridge.zip").write_bytes(b"zip")
    (user_dir / "config.ini").write_bytes(config)


def _tasklist_missing(*_args: Any, **_kwargs: Any) -> Any:
    raise FileNotFoundError("tasklist")


def test_launch_explains_what_to_do_when_the_process_check_cannot_run(tmp_user_dir, tmp_path, monkeypatch):
    _install_stand_ins(tmp_user_dir, tmp_path, monkeypatch, b"[extensions]\n\nClaudeBridge=true\n")
    started: list[Any] = []
    monkeypatch.setattr(launch.subprocess, "run", _tasklist_missing)
    monkeypatch.setattr(launch.subprocess, "Popen", lambda *a, **k: started.append(a))
    with pytest.raises(BridgeError) as error:
        launch.launch(timeout=1.0)
    message = error.value.message
    assert "tasklist" in message and "not started" in message.lower()
    assert "start Pixelorama themselves" in message and "pixelorama_status" in message
    assert started == []


def test_the_launch_tool_passes_that_explanation_on(tmp_user_dir, tmp_path, monkeypatch):
    _install_stand_ins(tmp_user_dir, tmp_path, monkeypatch, b"[extensions]\n\nClaudeBridge=true\n")
    monkeypatch.setattr(launch.subprocess, "run", _tasklist_missing)
    text = call_tool_error("pixelorama_launch", {})
    assert text.startswith("INTERNAL:")
    assert "start Pixelorama themselves" in text and "tasklist" in text


def test_the_process_check_itself_still_raises_its_short_error(monkeypatch):
    monkeypatch.setattr(launch.subprocess, "run", _tasklist_missing)
    with pytest.raises(BridgeError) as error:
        launch.pixelorama_process_running()
    assert error.value.code == "INTERNAL" and "start Pixelorama themselves" not in error.value.message


def test_a_config_ini_that_is_not_utf8_is_not_installed_with_a_clear_message(tmp_user_dir, tmp_path, monkeypatch):
    _install_stand_ins(tmp_user_dir, tmp_path, monkeypatch, b"[extensions]\nClaudeBridge=true\n\xff\xfe\x80\n")
    with pytest.raises(BridgeError) as error:
        launch.check_installed()
    assert error.value.code == "NOT_INSTALLED"
    assert "config.ini" in error.value.message and "UTF-8" in error.value.message
    assert str(tmp_user_dir) in error.value.message


def test_the_tools_report_a_non_utf8_config_ini_without_a_traceback(tmp_user_dir, tmp_path, monkeypatch):
    _install_stand_ins(tmp_user_dir, tmp_path, monkeypatch, b"\xff\xfe\x80")
    text = call_tool_error("pixelorama_launch", {})
    assert text.startswith("NOT_INSTALLED:") and "UTF-8" in text
    assert "Traceback" not in text
    status = call_tool("pixelorama_status", {})
    assert status["installed"] is False and "UTF-8" in status["warning"]


def test_an_unreadable_config_ini_still_counts_as_not_enabled(tmp_user_dir, tmp_path, monkeypatch):
    _install_stand_ins(tmp_user_dir, tmp_path, monkeypatch, b"")
    (tmp_user_dir / "config.ini").unlink()
    (tmp_user_dir / "config.ini").mkdir()  # reading a folder raises OSError
    with pytest.raises(BridgeError) as error:
        launch.check_installed()
    assert error.value.code == "NOT_INSTALLED" and "not enabled" in error.value.message

