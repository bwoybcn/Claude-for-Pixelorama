"""MCP tools for status, launching, describing, viewing and reading pixels."""

import os
import sys
from pathlib import Path
from typing import Any

import anyio
import pytest
from conftest import (
    call_tool,
    call_tool_error,
    describe_reply,
    image_reply,
    read_handlers,
)
from fake_bridge import FakeBridge, FakeError
from mcp import Client, StdioServerParameters
from mcp.server.mcpserver import MCPServer

from pixelorama_mcp import launch as launcher
from pixelorama_mcp import server
from pixelorama_mcp.codec import png_to_patch
from pixelorama_mcp.errors import BridgeError
from pixelorama_mcp.tools.common import bridge_tool


def recording(tmp_user_dir: Path, calls: list[tuple[str, dict]], **overrides: Any) -> FakeBridge:
    """A fake bridge with the read handlers, recording (method, params) for each read."""
    handlers = read_handlers()
    handlers.update(overrides)

    class Spy(dict):
        def get(self, method: str, default: Any = None) -> Any:
            handler = handlers.get(method)
            if handler is None:
                return None

            def wrapped(params: dict[str, Any]) -> dict[str, Any]:
                calls.append((method, params))
                return handler(params)

            return wrapped

    return FakeBridge(tmp_user_dir, Spy())


# --- view ----------------------------------------------------------------------------


def test_view_upscales_and_returns_png(fake):
    img, _ = call_tool("pixelorama_view", {})
    patch = png_to_patch(img.data)
    assert (patch.width, patch.height) == (32, 32)  # auto_scale(2, 2) == 16
    assert patch.rgba[(0 * 32 + 0) * 4 : 4] == bytes([255, 0, 0, 255])
    assert patch.rgba[(31 * 32 + 31) * 4 : (31 * 32 + 31) * 4 + 4] == bytes([255, 0, 0, 255])
    assert patch.rgba[(0 * 32 + 31) * 4 : (0 * 32 + 31) * 4 + 4] == bytes(4)


def test_view_large_canvas_is_not_upscaled(fake_2048):
    img, _ = call_tool("pixelorama_view", {})
    assert png_to_patch(img.data).width == 2048


def test_view_text_line_states_everything(fake):
    _, text = call_tool("pixelorama_view", {})
    for part in ("Canvas 2x2", "region x=0 y=0 2x2", "scale 16x", "frame 0", "all layers"):
        assert part in text


def test_view_of_one_layer_reads_that_cel_and_names_it(tmp_user_dir):
    calls: list[tuple[str, dict]] = []
    with recording(tmp_user_dir, calls):
        _, text = call_tool("pixelorama_view", {"layer": 0, "frame": 0, "region": [0, 0, 2, 2]})
    assert ("cel.get_image", {"frame": 0, "layer": 0, "rect": [0, 0, 2, 2]}) in calls
    assert "layer 0 ('Layer 1')" in text
    assert "frame.get_image" not in [m for m, _ in calls]


def test_view_without_layer_reads_the_blended_frame(tmp_user_dir):
    calls: list[tuple[str, dict]] = []
    with recording(tmp_user_dir, calls):
        call_tool("pixelorama_view", {})
    methods = [m for m, _ in calls]
    assert "frame.get_image" in methods and "cel.get_image" not in methods
    assert ("frame.get_image", {}) in calls


def test_view_explicit_scale(fake):
    img, text = call_tool("pixelorama_view", {"scale": 3})
    assert png_to_patch(img.data).width == 6
    assert "scale 3x" in text


@pytest.mark.parametrize("scale", [0, 33, -1])
def test_view_rejects_scale_outside_1_to_32(fake, scale):
    assert call_tool_error("pixelorama_view", {"scale": scale}).startswith("BAD_PARAMS:")


def test_view_grid_drawn_when_scale_is_4_or_more(fake):
    plain, _ = call_tool("pixelorama_view", {"scale": 8})
    gridded, text = call_tool("pixelorama_view", {"scale": 8, "grid": True})
    assert plain.data != gridded.data
    assert "Grid drawn" in text


def test_view_grid_skipped_below_scale_4_and_says_so(fake):
    plain, _ = call_tool("pixelorama_view", {"scale": 2})
    gridded, text = call_tool("pixelorama_view", {"scale": 2, "grid": True})
    assert plain.data == gridded.data
    assert "Grid skipped" in text


def test_view_refuses_an_output_over_4096_pixels(fake_2048):
    message = call_tool_error("pixelorama_view", {"scale": 3})
    assert message.startswith("BAD_PARAMS:") and "smaller" in message


@pytest.mark.parametrize("region", [[0, 0, 2], [0, 0, 0, 2], [0, 0, 2, -1]])
def test_view_rejects_a_malformed_region(fake, region):
    assert call_tool_error("pixelorama_view", {"region": region}).startswith("BAD_PARAMS:")


def test_view_reports_extension_errors_as_code_and_message(tmp_user_dir):
    def too_far(_params: dict[str, Any]) -> dict[str, Any]:
        raise FakeError("OUT_OF_RANGE", "Frame 9 does not exist.")

    with FakeBridge(tmp_user_dir, {**read_handlers(), "frame.get_image": too_far}):
        message = call_tool_error("pixelorama_view", {"frame": 9})
    assert message == "OUT_OF_RANGE: Frame 9 does not exist."


# --- read_pixels ---------------------------------------------------------------------


def test_read_pixels_returns_grid(fake):
    out = call_tool("pixelorama_read_pixels", {"frame": 0, "layer": 0})
    assert out["rows"] == ["#.", ".#"] and out["legend"] == {"#": "#ff0000ff"}
    assert (out["x"], out["y"], out["width"], out["height"]) == (0, 0, 2, 2)


def test_read_pixels_without_layer_reads_the_blended_frame(tmp_user_dir):
    calls: list[tuple[str, dict]] = []
    with recording(tmp_user_dir, calls):
        call_tool("pixelorama_read_pixels", {"region": [0, 0, 2, 2]})
    assert ("frame.get_image", {"rect": [0, 0, 2, 2]}) in calls


def test_read_pixels_reports_the_clipped_region(tmp_user_dir):
    clipped = {"frame.get_image": lambda _p: image_reply(1, 1, bytes(4), x=1, y=1)}
    with FakeBridge(tmp_user_dir, {**read_handlers(), **clipped}):
        out = call_tool("pixelorama_read_pixels", {"region": [1, 1, 50, 50]})
    assert (out["x"], out["y"], out["width"], out["height"]) == (1, 1, 1, 1)
    assert out["rows"] == ["."]


def test_read_pixels_refuses_a_region_over_128(fake):
    message = call_tool_error("pixelorama_read_pixels", {"region": [0, 0, 129, 10]})
    assert message.startswith("BAD_PARAMS:") and "pixelorama_view" in message


def test_read_pixels_refuses_a_big_canvas_without_a_region(fake_2048):
    message = call_tool_error("pixelorama_read_pixels", {})
    assert message.startswith("BAD_PARAMS:")
    assert "pixelorama_view" in message and "region" in message


def test_read_pixels_accepts_exactly_128(tmp_user_dir):
    with FakeBridge(tmp_user_dir, read_handlers(128, 128)):
        out = call_tool("pixelorama_read_pixels", {})
    assert out["width"] == 128 and len(out["rows"]) == 128


def test_read_pixels_with_too_many_colours_suggests_view(tmp_user_dir):
    pixels = b"".join(bytes([i, 1, 2, 255]) for i in range(80))
    handlers = {**read_handlers(), "frame.get_image": lambda _p: image_reply(80, 1, pixels)}
    with FakeBridge(tmp_user_dir, handlers):
        message = call_tool_error("pixelorama_read_pixels", {"region": [0, 0, 80, 1]})
    assert message.startswith("UNSUPPORTED:") and "view" in message


# --- describe ------------------------------------------------------------------------


def test_describe_project_returns_the_extension_reply(tmp_user_dir):
    with FakeBridge(tmp_user_dir, read_handlers(3, 5)):
        out = call_tool("pixelorama_describe_project", {})
    assert out == describe_reply(3, 5)


# --- status / launch / quit ----------------------------------------------------------


def test_status_when_closed(tmp_user_dir):
    out = call_tool("pixelorama_status", {})
    assert out["running"] is False
    assert out["info"] is None and out["version_tested"] is None
    assert "warning" in out  # not installed: the only warning
    assert out["installed"] is False  # nothing installed in the temporary user folder


def test_status_reports_installed(tmp_user_dir, monkeypatch):
    monkeypatch.setattr(launcher, "check_installed", lambda: None)
    assert call_tool("pixelorama_status", {})["installed"] is True


def test_status_running_with_tested_version(tmp_user_dir, monkeypatch):
    monkeypatch.setattr(launcher, "check_installed", lambda: None)
    info = {"pixelorama_version": "v1.2.4-stable", "projects": []}
    with FakeBridge(tmp_user_dir, {"app.info": lambda _p: info}):
        out = call_tool("pixelorama_status", {})
    assert out["running"] is True and out["version_tested"] is True
    assert out["info"] == info and "warning" not in out


def test_status_warns_about_an_untested_version(tmp_user_dir, monkeypatch):
    monkeypatch.setattr(launcher, "check_installed", lambda: None)
    info = {"pixelorama_version": "v9.9.9", "projects": []}
    with FakeBridge(tmp_user_dir, {"app.info": lambda _p: info}):
        out = call_tool("pixelorama_status", {})
    assert out["running"] is True and out["version_tested"] is False
    assert "v9.9.9" in out["warning"] and "v1.2.4-stable" in out["warning"]


def test_status_never_raises_when_the_bridge_is_unusable(tmp_user_dir):
    def boom(_params: dict[str, Any]) -> dict[str, Any]:
        raise FakeError("INTERNAL", "it broke")

    with FakeBridge(tmp_user_dir, {"app.info": boom}):
        out = call_tool("pixelorama_status", {})
    assert out["running"] is True and "it broke" in out["warning"]


def test_launch_uses_the_shared_client_and_reports_the_version(tmp_user_dir, monkeypatch):
    seen: list[Any] = []

    def fake_start(**kwargs: Any) -> tuple[dict[str, Any], bool]:
        seen.append(kwargs["client"])
        return {"pixelorama_version": "v1.2.4-stable", "projects": []}, True

    monkeypatch.setattr(launcher, "start", fake_start)
    out = call_tool("pixelorama_launch", {})
    assert seen == [server.client]
    assert out["running"] is True and out["version_tested"] is True


def test_launch_failure_is_a_tool_error_without_the_launch_hint(tmp_user_dir, monkeypatch):
    def fail_start(**_kwargs: Any) -> tuple[dict[str, Any], bool]:
        raise BridgeError("NOT_INSTALLED", "The extension is not installed.")

    monkeypatch.setattr(launcher, "start", fail_start)
    assert call_tool_error("pixelorama_launch", {}) == "NOT_INSTALLED: The extension is not installed."


def test_quit_sends_app_quit(tmp_user_dir, monkeypatch):
    calls: list[tuple[str, dict]] = []
    with recording(tmp_user_dir, calls, **{"app.quit": lambda _p: {"quitting": True}}):
        monkeypatch.setattr("pixelorama_mcp.tools.session.read_discovery", lambda: None)
        out = call_tool("pixelorama_quit", {"discard_unsaved": True})
    assert ("app.quit", {"discard_unsaved": True}) in calls
    assert out == {"quitting": True, "closed": True}


def test_quit_refused_for_unsaved_changes(tmp_user_dir):
    def refuse(_params: dict[str, Any]) -> dict[str, Any]:
        raise FakeError("UNSAVED_CHANGES", "Unsaved changes in: a.", {"projects": ["a"]})

    with FakeBridge(tmp_user_dir, {"app.quit": refuse}):
        assert call_tool_error("pixelorama_quit", {}).startswith("UNSAVED_CHANGES:")


# --- error mapping -------------------------------------------------------------------


@pytest.mark.parametrize(
    "name", ["pixelorama_describe_project", "pixelorama_view", "pixelorama_read_pixels", "pixelorama_quit"]
)
def test_not_running_is_a_tool_error_that_says_to_launch(tmp_user_dir, name):
    message = call_tool_error(name, {})
    assert message.startswith("NOT_RUNNING:")
    assert "pixelorama_launch" in message
    assert "Traceback" not in message


def test_unexpected_exception_is_an_error_result_and_the_server_keeps_answering():
    scratch = MCPServer("scratch")

    @bridge_tool(scratch)
    def explode() -> str:
        """Raise something that is not a BridgeError."""
        raise KeyError("secret-internal-key")

    @bridge_tool(scratch)
    def fine() -> str:
        """Answer normally."""
        return "still here"

    async def scenario() -> tuple[Any, Any]:
        async with Client(scratch) as mcp_client:
            first = await mcp_client.call_tool("explode", {})
            second = await mcp_client.call_tool("fine", {})
            return first, second

    first, second = anyio.run(scenario)
    assert first.is_error
    text = " ".join(c.text for c in first.content)
    assert "Traceback" not in text and 'File "' not in text
    assert not second.is_error and second.content[0].text == "still here"


def test_bad_arguments_are_a_tool_error_not_a_crash(fake):
    message = call_tool_error("pixelorama_view", {"scale": "big"})
    assert "Traceback" not in message and "scale" in message


def test_every_tool_has_a_docstring_for_the_assistant():
    tools = anyio.run(_list_tools)
    assert {t.name for t in tools} == {
        "pixelorama_status",
        "pixelorama_launch",
        "pixelorama_quit",
        "pixelorama_describe_project",
        "pixelorama_new_project",
        "pixelorama_open_file",
        "pixelorama_save_project",
        "pixelorama_switch_project",
        "pixelorama_close_project",
        "pixelorama_export",
        "pixelorama_view",
        "pixelorama_read_pixels",
        "pixelorama_draw_pixels",
        "pixelorama_draw_shape",
        "pixelorama_fill",
        "pixelorama_erase",
        "pixelorama_paste_image",
        "pixelorama_undo",
        "pixelorama_redo",
        "pixelorama_add_layer",
        "pixelorama_remove_layer",
        "pixelorama_update_layer",
        "pixelorama_move_layer",
        "pixelorama_select_cel",
        "pixelorama_add_frame",
        "pixelorama_remove_frame",
        "pixelorama_duplicate_frame",
        "pixelorama_move_frame",
        "pixelorama_set_frame_duration",
        "pixelorama_set_tag",
        "pixelorama_list_palettes",
        "pixelorama_get_palette",
        "pixelorama_set_palette",
        "pixelorama_set_color_mode",
        "pixelorama_select_region",
    }
    for tool in tools:
        assert tool.description and len(tool.description) > 80, tool.name


async def _list_tools() -> list[Any]:
    async with Client(server.app) as mcp_client:
        return list((await mcp_client.list_tools()).tools)


# --- the console script --------------------------------------------------------------


def test_server_starts_over_stdio_without_launching_pixelorama(tmp_path):
    """Spawn the real entry point: it must list its tools and answer status with Pixelorama closed."""
    user_dir = tmp_path / "pixelorama"
    user_dir.mkdir()
    env = {
        **os.environ,
        "PIXELORAMA_USER_DIR": str(user_dir),
        "PIXELORAMA_EXE": str(tmp_path / "does-not-exist.exe"),
        "PYTHONPATH": str(Path(__file__).resolve().parents[2] / "src"),
    }
    params = StdioServerParameters(command=sys.executable, args=["-m", "pixelorama_mcp"], env=env)

    async def scenario() -> tuple[list[str], Any]:
        async with Client(params) as mcp_client:
            names = [t.name for t in (await mcp_client.list_tools()).tools]
            status = await mcp_client.call_tool("pixelorama_status", {})
            return names, status

    names, status = anyio.run(scenario)
    assert "pixelorama_launch" in names and len(names) == 35
    assert status.structured_content["running"] is False
    assert status.structured_content["installed"] is False
