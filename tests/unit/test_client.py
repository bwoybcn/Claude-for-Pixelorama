"""Unit tests for the bridge client, discovery and launch preconditions."""

import json
import socket
import threading
import time
from pathlib import Path

import pytest

from fake_bridge import DEAD_PID, DropConnection, FakeBridge, write_discovery
import os

from pixelorama_mcp import launch, paths
from pixelorama_mcp.client import BridgeClient, pid_alive
from pixelorama_mcp.errors import BridgeError


def test_call_roundtrip(fake):
    assert BridgeClient().call("ping") == {"pong": True}


def test_error_becomes_bridge_error(fake):
    with pytest.raises(BridgeError) as e:
        BridgeClient().call("boom")
    assert e.value.code == "BAD_PARAMS"
    assert e.value.message == "nope"
    assert e.value.data == {"field": "x"}


def test_reconnects_after_restart(fake):
    c = BridgeClient()
    c.call("ping")
    fake.restart()
    assert c.call("ping") == {"pong": True}


def test_not_running_when_no_discovery_file(tmp_user_dir):
    with pytest.raises(BridgeError) as e:
        BridgeClient().call("ping")
    assert e.value.code == "NOT_RUNNING"


def test_not_running_after_pixelorama_closes(fake):
    c = BridgeClient()
    c.call("ping")
    fake.stop()
    with pytest.raises(BridgeError) as e:
        c.call("ping")
    assert e.value.code == "NOT_RUNNING"


def test_stale_discovery_file_is_not_running(tmp_user_dir):
    write_discovery(tmp_user_dir, port=1, token="x", pid=DEAD_PID)
    assert BridgeClient().is_running() is False
    with pytest.raises(BridgeError) as e:
        BridgeClient().call("ping")
    assert e.value.code == "NOT_RUNNING"


def test_live_pid_but_nothing_listening_is_not_running(tmp_user_dir):
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    write_discovery(tmp_user_dir, port=port, token="x", pid=__import__("os").getpid())
    assert BridgeClient().is_running() is False
    with pytest.raises(BridgeError) as e:
        BridgeClient().call("ping")
    assert e.value.code == "NOT_RUNNING"


def test_is_running_true_with_fake(fake):
    assert BridgeClient().is_running() is True


def test_garbage_discovery_file_is_not_running(tmp_user_dir):
    (tmp_user_dir / "claude_bridge.json").write_text("{not json", encoding="utf-8")
    assert BridgeClient().is_running() is False


def test_wrong_protocol_is_version_mismatch(fake_protocol_2):
    with pytest.raises(BridgeError) as e:
        BridgeClient().call("ping")
    assert e.value.code == "VERSION_MISMATCH"
    assert e.value.data["extension_protocol"] == 2


def test_wrong_token_is_reported_as_not_running(fake):
    info = json.loads(paths.discovery_file().read_text(encoding="utf-8"))
    write_discovery(paths.user_dir(), fake.port, "wrong-token", info["pid"])
    with pytest.raises(BridgeError) as e:
        BridgeClient().call("ping")
    assert e.value.code == "NOT_RUNNING"


def test_reconnect_delivers_exactly_once(tmp_user_dir):
    old_runs: list[int] = []
    new_runs: list[int] = []
    current = old_runs

    def count(_params):
        current.append(1)
        return {"n": 1}

    with FakeBridge(tmp_user_dir, {"count": count}) as fake:
        c = BridgeClient()
        c.call("count")
        assert (len(old_runs), len(new_runs)) == (1, 0)
        fake.restart()
        current = new_runs
        assert c.call("count") == {"n": 1}
        assert (len(old_runs), len(new_runs)) == (1, 1)


def test_drop_after_send_is_not_resent(tmp_user_dir):
    runs: list[int] = []

    def drop(_params):
        runs.append(1)
        raise DropConnection

    with FakeBridge(tmp_user_dir, {"drop": drop, "ping": lambda _p: {"pong": True}}):
        c = BridgeClient()
        with pytest.raises(BridgeError) as e:
            c.call("drop")
        assert e.value.code == "IO_ERROR"
        assert e.value.data == {"method": "drop"}
        assert len(runs) == 1
        assert c.call("ping") == {"pong": True}
        assert len(runs) == 1


def test_timeout_raises_timeout_and_resets(tmp_user_dir):
    def slow(_params):
        time.sleep(0.6)
        return {"slow": True}

    with FakeBridge(tmp_user_dir, {"slow": slow, "ping": lambda _p: {"pong": True}}):
        c = BridgeClient()
        with pytest.raises(BridgeError) as e:
            c.call("slow", timeout=0.2)
        assert e.value.code == "TIMEOUT"
        assert e.value.data == {"method": "slow", "timeout": 0.2}
        time.sleep(0.8)  # the late reply is now in flight to a closed connection
        assert c.call("ping") == {"pong": True}


def test_mismatched_reply_id_is_io_error(tmp_user_dir):
    with FakeBridge(tmp_user_dir, {"ping": lambda _p: {"pong": True}}) as fake:
        fake.reply_id_offset = 5
        with pytest.raises(BridgeError) as e:
            BridgeClient().call("ping")
        assert e.value.code == "IO_ERROR"


def test_idle_connection_closed_by_server_reconnects_once(tmp_user_dir):
    runs: list[int] = []

    def count(_params):
        runs.append(1)
        return {"n": len(runs)}

    with FakeBridge(tmp_user_dir, {"count": count}) as fake:
        c = BridgeClient()
        c.call("count")
        fake.close_idle_connections()  # discovery file unchanged
        time.sleep(0.2)
        assert c.call("count") == {"n": 2}
        assert len(runs) == 2
        assert fake.connections_accepted == 2


def test_changed_discovery_goes_to_the_new_server(tmp_user_dir):
    with FakeBridge(tmp_user_dir, {"who": lambda _p: {"who": "a"}}):
        c = BridgeClient()
        assert c.call("who") == {"who": "a"}
        with FakeBridge(tmp_user_dir, {"who": lambda _p: {"who": "b"}}):
            # Server A is still alive and its connection is open; only the file changed.
            assert c.call("who") == {"who": "b"}


def test_params_are_sent(fake_recording):
    fake, calls = fake_recording
    BridgeClient().call("thing", {"a": 1, "b": [2]})
    assert calls == [("thing", {"a": 1, "b": [2]})]


def test_pid_alive():
    assert pid_alive(__import__("os").getpid()) is True
    assert pid_alive(DEAD_PID) is False
    assert pid_alive(0) is False


def test_launch_not_installed_without_exe(tmp_user_dir, monkeypatch):
    monkeypatch.setenv("PIXELORAMA_EXE", str(tmp_user_dir / "missing.exe"))
    with pytest.raises(BridgeError) as e:
        launch.launch()
    assert e.value.code == "NOT_INSTALLED"


def _fake_exe(tmp_user_dir: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    exe = tmp_user_dir / "Pixelorama.exe"
    exe.write_bytes(b"")
    monkeypatch.setenv("PIXELORAMA_EXE", str(exe))


def test_launch_not_installed_without_zip(tmp_user_dir, monkeypatch):
    _fake_exe(tmp_user_dir, monkeypatch)
    with pytest.raises(BridgeError) as e:
        launch.launch()
    assert e.value.code == "NOT_INSTALLED"
    assert "zip" in e.value.message


@pytest.mark.parametrize("config", ["", "[extensions]\n\nClaudeBridge=false\n", "[other]\nClaudeBridge=true\n"])
def test_launch_not_installed_without_config_key(tmp_user_dir, monkeypatch, config):
    _fake_exe(tmp_user_dir, monkeypatch)
    (tmp_user_dir / "extensions").mkdir()
    paths.extension_zip().write_bytes(b"zip")
    (tmp_user_dir / "config.ini").write_text(config, encoding="utf-8")
    with pytest.raises(BridgeError) as e:
        launch.launch()
    assert e.value.code == "NOT_INSTALLED"
    assert "enabled" in e.value.message


def test_launch_returns_info_when_already_running(fake, tmp_user_dir, monkeypatch):
    _fake_exe(tmp_user_dir, monkeypatch)
    (tmp_user_dir / "extensions").mkdir()
    paths.extension_zip().write_bytes(b"zip")
    (tmp_user_dir / "config.ini").write_text("[extensions]\n\nClaudeBridge=true\n", encoding="utf-8")
    assert launch.launch() == {"projects": []}


def test_wait_for_bridge_retries_a_dropped_connection(tmp_user_dir):
    calls: list[int] = []

    def info(_params):
        calls.append(1)
        if len(calls) == 1:
            raise DropConnection
        return {"projects": []}

    with FakeBridge(tmp_user_dir, {"app.info": info}):
        result = launch.wait_for_bridge(BridgeClient(), time.monotonic() + 10)
    assert result == {"projects": []}
    assert len(calls) == 2


def test_wait_for_bridge_retries_a_timeout(tmp_user_dir):
    calls: list[int] = []

    def info(_params):
        calls.append(1)
        if len(calls) == 1:
            time.sleep(1.0)
        return {"projects": []}

    with FakeBridge(tmp_user_dir, {"app.info": info}):
        # remaining time caps the per-call timeout, so the first call times out and is retried
        monkey_deadline = time.monotonic() + 1.5
        original = launch.POLL_CALL_TIMEOUT
        launch.POLL_CALL_TIMEOUT = 0.3
        try:
            assert launch.wait_for_bridge(BridgeClient(), monkey_deadline) == {"projects": []}
        finally:
            launch.POLL_CALL_TIMEOUT = original
    assert len(calls) == 2


def test_wait_for_bridge_raises_version_mismatch(fake_protocol_2):
    with pytest.raises(BridgeError) as e:
        launch.wait_for_bridge(BridgeClient(), time.monotonic() + 10)
    assert e.value.code == "VERSION_MISMATCH"


def test_wait_for_bridge_respects_deadline(tmp_user_dir):
    start = time.monotonic()
    with pytest.raises(BridgeError) as e:
        launch.wait_for_bridge(BridgeClient(), start + 0.5)
    assert e.value.code == "NOT_RUNNING"
    assert time.monotonic() - start < 2.0
