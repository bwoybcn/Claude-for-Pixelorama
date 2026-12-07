"""The "is Pixelorama running" check fails closed, and launch() starts nothing when it fails."""

import subprocess
from pathlib import Path
from typing import Any

import pytest

from pixelorama_mcp import launch
from pixelorama_mcp.errors import BridgeError


def _tasklist(returncode: int = 0, stdout: str = "", stderr: str = "") -> Any:
    def run(command: list[str], **_kwargs: Any) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(command, returncode, stdout, stderr)

    return run


def _raises(error: BaseException) -> Any:
    def run(*_args: Any, **_kwargs: Any) -> Any:
        raise error

    return run


def test_reports_a_running_pixelorama(monkeypatch):
    monkeypatch.setattr(launch.subprocess, "run", _tasklist(stdout='"Pixelorama.exe","1234","Console"\n'))
    assert launch.pixelorama_process_running() is True


def test_reports_none_running(monkeypatch):
    monkeypatch.setattr(launch.subprocess, "run", _tasklist(stdout="INFO: No tasks are running.\n"))
    assert launch.pixelorama_process_running() is False


@pytest.mark.parametrize(
    "run",
    [
        _tasklist(returncode=1, stderr="ERROR: Invalid query"),
        _raises(FileNotFoundError("tasklist")),
        _raises(subprocess.TimeoutExpired(["tasklist"], 30)),
    ],
)
def test_a_check_that_cannot_be_made_raises_instead_of_saying_not_running(monkeypatch, run):
    monkeypatch.setattr(launch.subprocess, "run", run)
    with pytest.raises(BridgeError) as error:
        launch.pixelorama_process_running()
    assert "Could not check whether Pixelorama is running" in error.value.message


def test_launch_starts_nothing_when_it_cannot_tell(tmp_user_dir: Path, tmp_path: Path, monkeypatch):
    exe = tmp_path / "Pixelorama.exe"
    exe.write_bytes(b"stand-in")
    monkeypatch.setenv("PIXELORAMA_EXE", str(exe))
    (tmp_user_dir / "extensions").mkdir()
    (tmp_user_dir / "extensions" / "ClaudeBridge.zip").write_bytes(b"zip")
    (tmp_user_dir / "config.ini").write_text("[extensions]\n\nClaudeBridge=true\n")
    started: list[Any] = []
    monkeypatch.setattr(launch.subprocess, "run", _tasklist(returncode=1, stderr="broken"))
    monkeypatch.setattr(launch.subprocess, "Popen", lambda *a, **k: started.append(a))
    with pytest.raises(BridgeError) as error:
        launch.launch(timeout=1.0)
    assert "Could not check" in error.value.message
    assert started == []
