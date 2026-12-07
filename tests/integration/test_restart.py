"""Restart survival: after a clean quit, the next launch loads the extension without complaint.

Run on its own: ``uv run pytest -m integration_restart -q``. Each test starts and stops the
real Pixelorama itself (through the ``own_session`` fixture, which protects config.ini and
quits any instance a failing test leaves behind).
"""

import logging
import time
from pathlib import Path

import pytest

from pixelorama_mcp import paths
from pixelorama_mcp.client import BridgeClient, pid_alive, read_discovery
from pixelorama_mcp.errors import BridgeError
from pixelorama_mcp.launch import launch, pixelorama_process_running

pytestmark = pytest.mark.integration_restart
logger = logging.getLogger(__name__)

EXIT_WAIT = 20.0
LOG_COMPLAINTS = ("Faulty extension", "EXTENSION ERROR", "SCRIPT ERROR")
NORMAL_DIALOGS = {"SplashDialog"}  # Pixelorama's own start-up splash, not an error popup


def _godot_log() -> Path:
    return paths.user_dir() / "logs" / "godot.log"


def _wait_until_gone(pid: int) -> None:
    """Wait for Pixelorama to exit after app.quit; fail (never kill) if it does not."""
    deadline = time.monotonic() + EXIT_WAIT
    while time.monotonic() < deadline and (pixelorama_process_running() or pid_alive(pid)):
        time.sleep(0.25)
    assert not pixelorama_process_running() and not pid_alive(pid), "Pixelorama did not exit after app.quit"
    assert not paths.running_marker().exists(), ".running marker left behind after a clean quit"
    assert not paths.discovery_file().exists(), "claude_bridge.json left behind after a clean quit"


def _quit(client: BridgeClient) -> None:
    """app.quit through the bridge, then wait for the process and its files to be gone."""
    pid = read_discovery()["pid"]
    client.call("app.quit")
    _wait_until_gone(pid)


def _assert_no_error_dialog(client: BridgeClient) -> None:
    """No dialog is showing except Pixelorama's own splash (so no extension or crash popup)."""
    shown = set(client.call("app.info")["dialogs"])
    assert shown <= NORMAL_DIALOGS, f"a dialog is showing that is not the splash: {sorted(shown)}"


def _assert_clean_launch(launched_at: float) -> None:
    """The log of the launch that just ended shows no extension trouble, and no zip was moved."""
    log = _godot_log()
    assert log.is_file(), f"no {log}"
    assert log.stat().st_mtime >= launched_at - 2, "godot.log was not written by this launch"
    text = log.read_text(encoding="utf-8", errors="replace")
    assert text.strip(), "godot.log is empty"
    found = [line for line in text.splitlines() if any(word in line for word in LOG_COMPLAINTS)]
    assert not found, f"godot.log complains about the extension: {found[:5]}"
    assert paths.extension_zip().is_file(), "the extension zip is gone from extensions\\"
    quarantine = paths.quarantined_zip().parent
    moved = sorted(p.name for p in quarantine.iterdir() if p.name.startswith(paths.EXTENSION_NAME)) if quarantine.is_dir() else []
    assert moved == [], f"Pixelorama moved the extension to give_in_bug_report: {moved}"


def test_the_extension_loads_cleanly_again_after_a_clean_quit(own_session: BridgeClient) -> None:
    client = own_session
    started = time.time()
    launch(client=client)
    first = read_discovery()
    assert first is not None
    _assert_no_error_dialog(client)
    _quit(client)
    _assert_clean_launch(started)

    started = time.time()
    info = launch(client=client)
    second = read_discovery()
    assert second is not None and second["pid"] != first["pid"]
    assert second["token"] != first["token"], "the token was reused across a restart"
    logger.info("port %s -> %s", first["port"], second["port"])
    assert client.call("app.info")["pixelorama_version"] == info["pixelorama_version"]
    assert client.hello_info["protocol"] == 1
    _assert_no_error_dialog(client)
    _quit(client)
    _assert_clean_launch(started)


def test_a_client_connected_before_the_restart_reconnects_by_itself(own_session: BridgeClient) -> None:
    """One BridgeClient used across a restart it never saw happen (another client did the quit)."""
    client = own_session
    launch(client=client)
    before = read_discovery()
    assert before is not None
    assert client.call("ping")["pong"] is True  # connected, with the old token

    other = BridgeClient()  # the quit and the relaunch are done by someone else
    try:
        _quit(other)
        launch(client=other)
    finally:
        other.close()
    after = read_discovery()
    assert after is not None and after["token"] != before["token"]

    assert client.call("ping")["pong"] is True  # first call after the restart: new connection
    assert client.hello_info["pixelorama_version"] == client.call("app.info")["pixelorama_version"]
    _quit(client)


def test_a_client_says_not_running_while_closed_then_reconnects(own_session: BridgeClient) -> None:
    client = own_session
    launch(client=client)
    before = read_discovery()
    assert before is not None
    _quit(client)
    with pytest.raises(BridgeError) as closed:
        client.call("ping")
    assert closed.value.code == "NOT_RUNNING"

    other = BridgeClient()
    try:
        launch(client=other)
    finally:
        other.close()
    after = read_discovery()
    assert after is not None and after["token"] != before["token"]
    assert client.call("ping")["pong"] is True
    _quit(client)
