"""A Pixelorama is running but has no bridge (for example the user's own, started from the
Start menu): launch fails fast with NO_BRIDGE, status and doctor say so, in both storage cases."""

import time
from pathlib import Path
from typing import Any

import doctor
import pytest

from conftest import call_tool, call_tool_error
from fake_bridge import FakeBridge
from pixelorama_mcp import launch as launcher
from pixelorama_mcp import paths, storage
from pixelorama_mcp.errors import BridgeError

STORE = Path("C:/Users/x/AppData/Local/Packages/Claude_abc/LocalCache/Roaming/pixelorama")


@pytest.fixture(params=["private_store", "normal"])
def kind(request, monkeypatch) -> str:
    monkeypatch.setattr(paths, "private_store", lambda: STORE if request.param == "private_store" else None)
    return request.param


@pytest.fixture
def installed(tmp_user_dir: Path, tmp_path: Path, monkeypatch) -> None:
    exe = tmp_path / "Pixelorama.exe"
    exe.write_bytes(b"stand-in")
    monkeypatch.setenv("PIXELORAMA_EXE", str(exe))
    (tmp_user_dir / "extensions").mkdir()
    (tmp_user_dir / "extensions" / "ClaudeBridge.zip").write_bytes(b"zip")
    (tmp_user_dir / "config.ini").write_text("[extensions]\nClaudeBridge=true\n")


@pytest.fixture
def other_pixelorama(monkeypatch) -> list[Any]:
    """A Pixelorama process exists (tasklist says so); records anything launch would start."""
    started: list[Any] = []
    monkeypatch.setattr(launcher, "pixelorama_process_running", lambda: True)
    monkeypatch.setattr(launcher.subprocess, "Popen", lambda *a, **k: started.append(a))
    return started


def test_launch_fails_with_no_bridge_within_the_grace_period(installed, other_pixelorama, kind, monkeypatch):
    monkeypatch.setattr(launcher, "OTHER_PROCESS_GRACE", 0.5)
    started = time.monotonic()
    with pytest.raises(BridgeError) as error:
        launcher.launch(timeout=45.0)
    assert time.monotonic() - started < 5.0, "waited for the full launch timeout"
    assert error.value.code == "NO_BRIDGE"
    assert other_pixelorama == [], "launch started a second Pixelorama"
    if kind == "private_store":
        assert error.value.message.startswith("A Pixelorama is already open, but it is not one Claude can control.")
        assert "Start menu" in error.value.message and "Claude will open its own Pixelorama" in error.value.message
    else:
        assert error.value.message.startswith("A Pixelorama is already open but its bridge did not answer.")
        assert "`doctor`" in error.value.message


def test_the_grace_period_is_about_ten_seconds():
    assert 5.0 <= launcher.OTHER_PROCESS_GRACE <= 15.0


def test_the_launch_tool_reports_no_bridge(installed, other_pixelorama, kind, monkeypatch):
    monkeypatch.setattr(launcher, "OTHER_PROCESS_GRACE", 0.2)
    text = call_tool_error("pixelorama_launch", {})
    assert text.startswith("NO_BRIDGE: ")
    assert "pixelorama_launch to start" not in text  # no launch hint for this one


def test_status_reports_another_pixelorama_without_a_bridge(tmp_user_dir, other_pixelorama, kind, monkeypatch):
    monkeypatch.setattr(launcher, "check_installed", lambda: None)
    out = call_tool("pixelorama_status", {})
    assert out["running"] is False and out["other_pixelorama_running"] is True
    assert out["note"] == storage.no_bridge_message()


def test_status_says_no_other_pixelorama_when_none_runs(tmp_user_dir, kind, monkeypatch):
    monkeypatch.setattr(launcher, "check_installed", lambda: None)
    monkeypatch.setattr(launcher, "pixelorama_process_running", lambda: False)
    out = call_tool("pixelorama_status", {})
    assert out["running"] is False and out["other_pixelorama_running"] is False and "note" not in out


def test_status_with_a_live_bridge_is_not_another_pixelorama(tmp_user_dir, other_pixelorama, kind, monkeypatch):
    monkeypatch.setattr(launcher, "check_installed", lambda: None)
    with FakeBridge(tmp_user_dir, {"app.info": lambda _p: {"projects": []}}):
        out = call_tool("pixelorama_status", {})
    assert out["running"] is True and out["other_pixelorama_running"] is False


def test_doctor_bridge_line_names_the_case_by_storage(tmp_user_dir, kind, monkeypatch):
    monkeypatch.setattr(doctor, "pixelorama_process_running", lambda: True)
    bridge = next(c for c in doctor.collect() if c.name == "bridge")
    assert bridge.status == "PROBLEM"
    if kind == "private_store":
        assert "Start menu" in bridge.detail and "normal profile" in bridge.detail
        assert "Claude will open its own Pixelorama" in bridge.detail
    else:
        assert "bridge did not answer" in bridge.detail and "restart Pixelorama" in bridge.detail
    assert storage.no_bridge_message() in bridge.detail  # one source for the text
