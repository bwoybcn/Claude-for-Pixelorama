"""Session-level behaviour against the real Pixelorama."""

import json
import socket
import time

import pytest
import win32
from bridge_helpers import get, put, solid

from pixelorama_mcp import paths
from pixelorama_mcp.errors import BridgeError

pytestmark = pytest.mark.integration


def _raw_exchange(payload: bytes) -> bytes:
    """Send `payload` to the bridge on a raw socket and return all bytes received."""
    info = json.loads(paths.discovery_file().read_text(encoding="utf-8"))
    received = b""
    with socket.create_connection(("127.0.0.1", info["port"]), timeout=5) as sock:
        sock.sendall(payload)
        sock.settimeout(5)
        try:
            while True:
                chunk = sock.recv(65536)
                if not chunk:
                    break
                received += chunk
        except ConnectionResetError:
            pass
    return received


def _discovery() -> dict:
    return json.loads(paths.discovery_file().read_text(encoding="utf-8"))


def _line(**message) -> bytes:
    return json.dumps(message).encode("utf-8") + b"\n"


def test_info_reports_versions(bridge):
    info = bridge.call("app.info")
    assert info["pixelorama_version"] == "v1.2.4-stable"
    assert info["api_version"] == 10
    assert len(info["projects"]) >= 1


def test_ping_shape(bridge):
    pong = bridge.call("ping")
    assert pong["pong"] is True
    assert isinstance(pong["frames"], int)
    assert isinstance(pong["paused"], bool)


def test_unknown_method_is_an_error_with_data(bridge):
    with pytest.raises(BridgeError) as e:
        bridge.call("no.such.method")
    assert e.value.code == "UNSUPPORTED"
    assert isinstance(e.value.data, dict)


def test_eval_is_refused_when_not_enabled(bridge):
    """With the escape hatch off (the default), debug.eval compiles and runs nothing."""
    if bridge.hello_info["eval_enabled"]:
        pytest.skip("this machine's claude_bridge_settings.json turns eval on")
    assert bridge.call("app.info")["eval_enabled"] is False
    marker = "user://pytest-eval-must-not-run.txt"
    code = f'FileAccess.open("{marker}", FileAccess.WRITE).store_string("ran")\nreturn 1'
    with pytest.raises(BridgeError) as e:
        bridge.call("debug.eval", {"code": code})
    assert e.value.code == "UNSUPPORTED"
    assert "--allow-eval" in e.value.message
    assert not (paths.user_dir() / "pytest-eval-must-not-run.txt").exists()


def test_wrong_token_closes_without_reply(bridge):
    reply = _raw_exchange(_line(id=1, method="hello", params={"token": "nope", "protocol": 1}))
    assert reply == b""
    assert bridge.call("ping")["pong"] is True


def test_wrong_protocol_gets_unsupported_error(bridge):
    token = _discovery()["token"]
    reply = _raw_exchange(_line(id=1, method="hello", params={"token": token, "protocol": 99}))
    message = json.loads(reply.splitlines()[0])
    assert message["ok"] is False
    assert message["error"]["code"] == "UNSUPPORTED"
    assert message["error"]["data"]["protocol"] == 1


def test_pipelined_lines_after_bad_first_line_are_ignored(bridge):
    token = _discovery()["token"]
    payload = (
        _line(id=1, method="ping", params={})
        + _line(id=2, method="hello", params={"token": token, "protocol": 1})
        + _line(id=3, method="app.info", params={})
    )
    assert _raw_exchange(payload) == b""
    assert bridge.call("ping")["pong"] is True


def test_answers_while_paused(bridge):
    hwnd = win32.find_main_window(_discovery()["pid"])
    try:
        assert win32.bring_to_front(hwnd), "could not give Pixelorama the foreground"
        time.sleep(0.5)
        win32.minimize(hwnd)
        time.sleep(3)
        pong = bridge.call("ping")
        assert pong["pong"] is True
        assert pong["paused"] is True
    finally:
        win32.restore(hwnd)
        time.sleep(0.5)


def _wait_until_paused(bridge, timeout: float = 15.0) -> None:
    """Poll ping until Pixelorama reports that it has paused itself, or fail."""
    deadline = time.monotonic() + timeout
    while not bridge.call("ping")["paused"]:
        assert time.monotonic() < deadline, "Pixelorama did not pause itself after being minimised"
        time.sleep(0.25)


def test_write_while_paused(bridge, fresh_project):
    """Spec goal 5: editing works while the app has paused itself, not only ping."""
    hwnd = win32.find_main_window(_discovery()["pid"])
    red = solid(2, 2, (255, 0, 0, 255))
    try:
        assert win32.bring_to_front(hwnd), "could not give Pixelorama the foreground"
        time.sleep(0.5)
        win32.minimize(hwnd)
        _wait_until_paused(bridge)

        written = put(bridge, 3, 4, red, mode="replace")
        assert written["pixels_changed"] == 4 and written["bounds"] == [3, 4, 2, 2]
        assert get(bridge, rect=[3, 4, 2, 2]).rgba == red.rgba
        assert bridge.call("ping")["paused"] is True, "the window came back; the test proved nothing"

        assert bridge.call("frame.add", {"after": 0})["index"] == 1
        assert len(bridge.call("project.describe")["frames"]) == 2

        assert bridge.call("history.undo")["undone"] == "Claude: add frame"
        assert len(bridge.call("project.describe")["frames"]) == 1
        assert get(bridge, rect=[3, 4, 2, 2]).rgba == red.rgba  # the draw is still there
        assert bridge.call("history.undo")["undone"] == "Claude: draw"
        assert get(bridge, rect=[3, 4, 2, 2]).rgba == bytes(16)
        assert bridge.call("ping")["paused"] is True
    finally:
        win32.restore(hwnd)
        time.sleep(0.5)
