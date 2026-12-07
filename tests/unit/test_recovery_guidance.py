"""After a forced close: launch and status point at the dialogs that need an answer, doctor's
crash-marker advice depends on where the files are, and the integration preflight refuses to
consume a restore offer."""

import sys
from pathlib import Path

import doctor
import pytest

from conftest import call_tool
from fake_bridge import FakeBridge
from pixelorama_mcp import launch as launcher
from pixelorama_mcp import paths

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "integration"))
import user_files  # noqa: E402

STORE = Path("C:/Users/x/AppData/Local/Packages/Claude_abc/LocalCache/Roaming/pixelorama")
RESTORE = "RestoreSessionConfirmationDialog"


def _info(*dialogs: str) -> dict:
    return {"pixelorama_version": "v1.2.4-stable", "projects": [], "dialogs": list(dialogs)}


# --- dialogs_note on launch and status --------------------------------------------------------


@pytest.mark.parametrize("tool", ["pixelorama_status", "pixelorama_launch"])
def test_the_splash_alone_gives_no_note(tmp_user_dir, monkeypatch, tool):
    monkeypatch.setattr(launcher, "check_installed", lambda: None)
    monkeypatch.setattr(launcher, "start", lambda **_k: (_info("SplashDialog"), True))
    with FakeBridge(tmp_user_dir, {"app.info": lambda _p: _info("SplashDialog")}):
        assert "dialogs_note" not in call_tool(tool, {})


@pytest.mark.parametrize("tool", ["pixelorama_status", "pixelorama_launch"])
def test_an_error_dialog_is_named_and_left_to_the_user(tmp_user_dir, monkeypatch, tool):
    monkeypatch.setattr(launcher, "check_installed", lambda: None)
    monkeypatch.setattr(launcher, "start", lambda **_k: (_info("ErrorDialog", "SplashDialog"), True))
    with FakeBridge(tmp_user_dir, {"app.info": lambda _p: _info("ErrorDialog", "SplashDialog")}):
        note = call_tool(tool, {})["dialogs_note"]
    assert "ErrorDialog" in note and "SplashDialog" not in note
    assert "answer" in note and "Pixelorama window" in note
    assert "restore" not in note.lower()


@pytest.mark.parametrize("tool", ["pixelorama_status", "pixelorama_launch"])
def test_the_restore_question_gets_the_stronger_note(tmp_user_dir, monkeypatch, tool):
    monkeypatch.setattr(launcher, "check_installed", lambda: None)
    shown = _info("ErrorDialog", RESTORE, "SplashDialog")
    monkeypatch.setattr(launcher, "start", lambda **_k: (shown, True))
    with FakeBridge(tmp_user_dir, {"app.info": lambda _p: shown}):
        note = call_tool(tool, {})["dialogs_note"]
    assert RESTORE in note and "ErrorDialog" in note
    assert "before" in note and "quit" in note and "discards" in note


def test_the_quit_tool_says_to_answer_the_restore_question_first():
    import anyio
    from mcp import Client

    from pixelorama_mcp import server

    async def docs():
        async with Client(server.app) as client:
            return {t.name: " ".join((t.description or "").split()) for t in (await client.list_tools()).tools}

    doc = anyio.run(docs)["pixelorama_quit"]
    assert "restore" in doc and "dialogs_note" in doc


# --- doctor's crash-marker advice -------------------------------------------------------------


@pytest.fixture
def stale_marker(tmp_user_dir: Path, monkeypatch) -> Path:
    monkeypatch.setenv("PIXELORAMA_EXE", str(tmp_user_dir / "Pixelorama.exe"))
    (tmp_user_dir / ".running").write_text("1796682575\n")
    return tmp_user_dir / ".running"


def _marker_check() -> doctor.Check:
    return next(c for c in doctor.collect() if c.name == "crash marker")


def test_private_store_advice_is_to_ask_claude(stale_marker, monkeypatch):
    monkeypatch.setattr(paths, "private_store", lambda: STORE)
    monkeypatch.setattr(doctor, "pixelorama_process_running", lambda: False)
    check = _marker_check()
    assert check.status == "NOTE" and "Do not delete it" in check.detail
    assert "Ask Claude to launch Pixelorama" in check.detail
    assert "Start menu uses your normal profile and cannot see these backups" in check.detail
    assert "quit" in check.detail and check.detail.isascii()


def test_normal_storage_advice_allows_starting_it_yourself(stale_marker, monkeypatch):
    monkeypatch.setattr(paths, "private_store", lambda: None)
    monkeypatch.setattr(doctor, "pixelorama_process_running", lambda: False)
    check = _marker_check()
    assert check.status == "NOTE" and "Start Pixelorama yourself or ask Claude" in check.detail
    assert "cannot see these backups" not in check.detail


def test_a_marker_with_a_bridgeless_pixelorama_may_be_stale(stale_marker, monkeypatch):
    monkeypatch.setattr(paths, "private_store", lambda: STORE)
    monkeypatch.setattr(doctor, "pixelorama_process_running", lambda: True)
    check = _marker_check()
    assert check.status == "NOTE"
    assert "may be stale" in check.detail and "different profile" in check.detail


def test_a_marker_with_a_live_bridge_is_fine(stale_marker, monkeypatch):
    monkeypatch.setattr(doctor, "pixelorama_process_running", lambda: True)
    with FakeBridge(stale_marker.parent, {"app.info": lambda _p: _info()}):
        check = _marker_check()
    assert check.status == "OK" and "Pixelorama is running" in check.detail


# --- the integration preflight ---------------------------------------------------------------


def test_no_marker_no_problem(tmp_path):
    assert user_files.stale_marker_problem(tmp_path / ".running") is None


def test_a_stale_marker_stops_the_tests_with_what_to_do(tmp_path):
    folder = tmp_path / "it's here"
    folder.mkdir()
    marker = folder / ".running"
    marker.write_text("1796682575\n")
    message = user_files.stale_marker_problem(marker)
    assert message is not None
    assert "did not close cleanly" in message and "may be recoverable" in message
    assert "launch Pixelorama through Claude" in message and "restore question" in message
    assert f"Remove-Item -LiteralPath {user_files._ps(marker)}" in message
    assert "'" + str(marker).replace("'", "''") + "'" in message
    assert marker.read_text() == "1796682575\n"  # reads only
