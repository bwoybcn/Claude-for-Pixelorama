"""Version constants in step, the warning when the running extension differs, the launch note,
the process name, and the handshake timeout message."""

import json
import re
import socket
import threading
from pathlib import Path

import doctor
import pytest
from conftest import call_tool
from fake_bridge import EXTENSION_VERSION, FakeBridge, write_discovery

import pixelorama_mcp
from pixelorama_mcp import client as client_module
from pixelorama_mcp import launch as launcher
from pixelorama_mcp import paths, storage
from pixelorama_mcp.client import BridgeClient
from pixelorama_mcp.errors import BridgeError

ROOT = Path(__file__).resolve().parents[2]
EXTENSION = ROOT / "extension" / "src" / "Extensions" / "ClaudeBridge"


def test_the_three_version_numbers_agree():
    gd = re.search(r'^const EXTENSION_VERSION := "([^"]+)"', (EXTENSION / "util.gd").read_text(), re.MULTILINE)
    manifest = json.loads((EXTENSION / "extension.json").read_text(encoding="utf-8"))
    project = re.search(r'^version = "([^"]+)"', (ROOT / "pyproject.toml").read_text(), re.MULTILINE)
    assert gd and project
    assert pixelorama_mcp.__version__ == gd.group(1) == manifest["version"] == project.group(1)


def test_status_warns_when_the_running_extension_is_another_version(tmp_user_dir, monkeypatch):
    monkeypatch.setattr(launcher, "check_installed", lambda: None)
    monkeypatch.setattr(pixelorama_mcp, "__version__", "9.9.9")
    with FakeBridge(tmp_user_dir, {"app.info": lambda _p: {"projects": [], "pixelorama_version": "v1.2.4-stable"}}):
        out = call_tool("pixelorama_status", {})
    assert "extension" in out["warning"] and EXTENSION_VERSION in out["warning"] and "9.9.9" in out["warning"]
    assert "install" in out["warning"] and "restart Pixelorama" in out["warning"]


def test_status_is_quiet_when_the_versions_match(tmp_user_dir, monkeypatch):
    monkeypatch.setattr(launcher, "check_installed", lambda: None)
    with FakeBridge(tmp_user_dir, {"app.info": lambda _p: {"projects": [], "pixelorama_version": "v1.2.4-stable"}}):
        out = call_tool("pixelorama_status", {})
    assert "warning" not in out


def test_doctor_bridge_line_warns_about_another_extension_version(tmp_user_dir, monkeypatch):
    monkeypatch.setattr(doctor, "pixelorama_process_running", lambda: True)
    monkeypatch.setattr(pixelorama_mcp, "__version__", "9.9.9")
    with FakeBridge(tmp_user_dir, {"app.info": lambda _p: {"pixelorama_version": "v1.2.4-stable"}}):
        bridge = next(c for c in doctor.collect() if c.name == "bridge")
    assert bridge.status == "PROBLEM" and "9.9.9" in bridge.detail and "install" in bridge.detail


# --- the launch note: only when this call started Pixelorama, worded with "may" ------------------


def test_launch_note_says_may_and_asks_to_save():
    assert storage.LAUNCH_NOTE.count("may be closed without asking if the Claude session that launched it ends") == 1
    assert "save before ending the session" in storage.LAUNCH_NOTE
    assert " will be closed" not in storage.LAUNCH_NOTE


def test_launch_note_only_when_this_call_started_pixelorama(tmp_user_dir, monkeypatch):
    monkeypatch.setattr(paths, "private_store", lambda: Path("C:/store"))
    monkeypatch.setattr(launcher, "start", lambda **_k: ({"projects": []}, False))
    assert "note" not in call_tool("pixelorama_launch", {})
    monkeypatch.setattr(launcher, "start", lambda **_k: ({"projects": []}, True))
    assert call_tool("pixelorama_launch", {})["note"] == storage.LAUNCH_NOTE


@pytest.mark.parametrize(
    "note",
    [storage.STATUS_NOTE, storage.doctor_detail(Path("C:/s")), storage.install_note(Path("C:/s"))],
)
def test_every_storage_note_states_both_limits(note):
    assert "normal profile" in note or "Start menu" in note
    assert "may be closed" in note and "autosave" in note


# --- the process check follows the configured executable's name ----------------------------------


def test_the_process_name_comes_from_the_executable(tmp_path, monkeypatch):
    monkeypatch.setenv("PIXELORAMA_EXE", str(tmp_path / "PixeloramaDev.exe"))
    seen: list[list[str]] = []

    def run(command, **_kwargs):
        seen.append(command)
        import subprocess

        return subprocess.CompletedProcess(command, 0, '"PixeloramaDev.exe","1","Console"\n', "")

    monkeypatch.setattr(launcher.subprocess, "run", run)
    assert launcher.pixelorama_process_running() is True
    assert "IMAGENAME eq PixeloramaDev.exe" in seen[0]


# --- a handshake that times out says nothing was sent ---------------------------------------------


def test_a_hello_timeout_says_nothing_was_sent(tmp_user_dir, monkeypatch):
    monkeypatch.setattr(client_module, "HELLO_TIMEOUT", 0.3)
    server = socket.socket()
    server.bind(("127.0.0.1", 0))
    server.listen(1)
    held: list[socket.socket] = []
    threading.Thread(target=lambda: held.append(server.accept()[0]), daemon=True).start()
    import os

    write_discovery(tmp_user_dir, server.getsockname()[1], "t", os.getpid())
    try:
        with pytest.raises(BridgeError) as error:
            BridgeClient().call("project.save", timeout=5.0)
    finally:
        server.close()
        for conn in held:
            conn.close()
    assert error.value.code == "TIMEOUT"
    assert "handshake" in error.value.message and "'project.save' was not sent" in error.value.message
    assert "may or may not" not in error.value.message
