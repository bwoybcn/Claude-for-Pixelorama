"""The run-GDScript escape hatch: the settings file, conditional registration, the tool."""

import json
import os
import sys
from pathlib import Path
from typing import Any

import anyio
import pytest
from fake_bridge import FakeBridge, FakeError
from mcp import Client, StdioServerParameters
from mcp.types import TextContent

from pixelorama_mcp import server, settings
from pixelorama_mcp.client import BridgeClient

TOOL = "pixelorama_run_gdscript"


def _write_settings(user_dir: Path, value: Any) -> None:
    (user_dir / "claude_bridge_settings.json").write_text(json.dumps(value), encoding="utf-8")


# --- the settings file ------------------------------------------------------------------


def test_eval_is_off_without_a_settings_file(tmp_user_dir):
    assert settings.eval_allowed() is False


@pytest.mark.parametrize(
    ("content", "allowed"),
    [
        ({"allow_eval": True}, True),
        ({"allow_eval": False}, False),
        ({"allow_eval": "yes"}, False),
        ({"allow_eval": 1}, False),
        ([True], False),
        ({}, False),
    ],
)
def test_only_a_literal_true_turns_eval_on(tmp_user_dir, content, allowed):
    _write_settings(tmp_user_dir, content)
    assert settings.eval_allowed() is allowed


def test_an_unreadable_settings_file_means_off(tmp_user_dir):
    (tmp_user_dir / "claude_bridge_settings.json").write_bytes(b"{not json")
    assert settings.eval_allowed() is False


def test_write_settings_is_atomic_and_round_trips(tmp_user_dir):
    settings.write_settings(allow_eval=True)
    assert settings.eval_allowed() is True
    settings.write_settings(allow_eval=False)
    assert json.loads((tmp_user_dir / "claude_bridge_settings.json").read_text()) == {"allow_eval": False}
    assert [p.name for p in tmp_user_dir.iterdir()] == ["claude_bridge_settings.json"]


# --- registration -----------------------------------------------------------------------


async def _tools(app: Any) -> dict[str, str]:
    async with Client(app) as mcp_client:
        return {t.name: t.description or "" for t in (await mcp_client.list_tools()).tools}


def test_the_default_app_does_not_list_the_tool(tmp_user_dir):
    _write_settings(tmp_user_dir, {"allow_eval": True})  # read at server start only, not here
    assert TOOL not in anyio.run(_tools, server.app)
    assert TOOL not in anyio.run(_tools, server.create_app(BridgeClient()))


def test_an_eval_app_lists_the_tool_with_its_warnings():
    docs = anyio.run(_tools, server.create_app(BridgeClient(), allow_eval=True))
    text = " ".join(docs[TOOL].split())
    assert "bypasses" in text and "undo" in text and "overwrite" in text and "dialog" in text
    assert "only when no other pixelorama_ tool" in text
    assert "runtime errors" in text and "log" in text
    assert len(docs) == len(anyio.run(_tools, server.app)) + 1


async def _call(app: Any, args: dict[str, Any]) -> Any:
    async with Client(app) as mcp_client:
        return await mcp_client.call_tool(TOOL, args)


def _text(result: Any) -> str:
    return "\n".join(c.text for c in result.content if isinstance(c, TextContent))


def test_the_tool_sends_the_code_and_returns_the_result(tmp_user_dir):
    seen: list[dict[str, Any]] = []

    def evaluate(params: dict[str, Any]) -> dict[str, Any]:
        seen.append(params)
        return {"result": "2"}

    client = BridgeClient()
    with FakeBridge(tmp_user_dir, {"debug.eval": evaluate}):
        result = anyio.run(_call, server.create_app(client, allow_eval=True), {"code": "return 1 + 1"})
    client.close()
    assert not result.is_error
    assert result.structured_content == {"result": "2"}
    assert seen == [{"code": "return 1 + 1"}]


def _refused(tmp_user_dir: Path, message: str) -> str:
    def refuse(_params: dict[str, Any]) -> dict[str, Any]:
        raise FakeError("UNSUPPORTED", message)

    client = BridgeClient()
    with FakeBridge(tmp_user_dir, {"debug.eval": refuse}):
        result = anyio.run(_call, server.create_app(client, allow_eval=True), {"code": "return 1"})
    client.close()
    assert result.is_error
    text = _text(result)
    assert text.startswith("UNSUPPORTED:")
    return text


OFF_REPLY = "Running GDScript is turned off. To turn it on, close Pixelorama, run ..."


def test_a_pixelorama_started_with_eval_off_says_to_restart(tmp_user_dir):
    _write_settings(tmp_user_dir, {"allow_eval": True})  # on now, but not when Pixelorama started
    text = _refused(tmp_user_dir, OFF_REPLY)
    assert "restart" in text.lower() and "pixelorama_quit" in text and "pixelorama_launch" in text


def test_eval_turned_off_since_the_server_started_says_so(tmp_user_dir):
    _write_settings(tmp_user_dir, {"allow_eval": False})
    text = _refused(tmp_user_dir, OFF_REPLY)
    assert "turned off now" in text and "--allow-eval" in text
    assert "pixelorama_quit" not in text


def test_an_old_extension_without_debug_eval_says_to_reinstall(tmp_user_dir):
    _write_settings(tmp_user_dir, {"allow_eval": True})
    text = _refused(tmp_user_dir, "Unknown method 'debug.eval'.")
    assert "older than this server" in text and "install.py install --allow-eval" in text
    assert "restart Pixelorama:" not in text


def test_a_compile_error_comes_back_with_the_log_tail(tmp_user_dir):
    def bad(_params: dict[str, Any]) -> dict[str, Any]:
        raise FakeError("BAD_PARAMS", "The script did not compile.", {"log_tail": "Parse Error: x"})

    client = BridgeClient()
    with FakeBridge(tmp_user_dir, {"debug.eval": bad}):
        result = anyio.run(_call, server.create_app(client, allow_eval=True), {"code": "return )"})
    client.close()
    assert result.is_error
    assert "did not compile" in _text(result) and "Parse Error: x" in _text(result)


# --- the console script decides at start-up ---------------------------------------------


@pytest.mark.parametrize(("content", "listed"), [({"allow_eval": True}, True), ({"allow_eval": False}, False)])
def test_stdio_server_lists_the_tool_only_when_the_settings_file_allows_it(tmp_path, content, listed):
    user_dir = tmp_path / "pixelorama"
    user_dir.mkdir()
    _write_settings(user_dir, content)
    env = {
        **os.environ,
        "PIXELORAMA_USER_DIR": str(user_dir),
        "PIXELORAMA_EXE": str(tmp_path / "does-not-exist.exe"),
        "PYTHONPATH": str(Path(__file__).resolve().parents[2] / "src"),
    }
    params = StdioServerParameters(command=sys.executable, args=["-m", "pixelorama_mcp"], env=env)

    async def scenario() -> list[str]:
        async with Client(params) as mcp_client:
            return [t.name for t in (await mcp_client.list_tools()).tools]

    assert (TOOL in anyio.run(scenario)) is listed
