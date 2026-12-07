"""The whole path, as Claude Code uses it: MCP over stdio -> pixelorama-mcp -> the real Pixelorama.

Run on its own: ``uv run pytest -m integration_mcp -q -rP`` (``-rP`` shows the timings).
Pixelorama starts closed; only MCP tools are used for the actions under test (the bridge is
used afterwards only to check the process is gone). The ``own_session`` fixture quits a
Pixelorama a failing test leaves behind (through the bridge, never by killing it) and puts
config.ini back.
"""

import logging
import re
import time
from pathlib import Path

import anyio
import pytest
from mcp import Client
from mcp.types import ImageContent
from PIL import Image

from mcp_driver import Driver, grid_colors, png_size, readme_tools, server_params
from mcp_more_steps import frames_and_layers, palettes_and_pixels, projects_and_ids
from pixelorama_mcp import paths
from pixelorama_mcp.client import BridgeClient, pid_alive, read_discovery
from pixelorama_mcp.errors import BridgeError
from pixelorama_mcp.launch import pixelorama_process_running

pytestmark = pytest.mark.integration_mcp
logger = logging.getLogger(__name__)

EXIT_WAIT = 20.0
CALL_WAIT = 180.0
LEGEND = {"r": "#ff0000", "g": "#00ff00", "b": "#0000ff"}


def _sprite() -> list[str]:
    """A 16x16 sprite: red diagonal, green anti-diagonal, a blue 4x4 centre, "." elsewhere."""
    rows = []
    for y in range(16):
        row = ""
        for x in range(16):
            if 6 <= x < 10 and 6 <= y < 10:
                row += "b"
            elif x == y:
                row += "r"
            elif x + y == 15:
                row += "g"
            else:
                row += "."
        rows.append(row)
    return rows


def _full_size() -> tuple[list[str], dict[str, str]]:
    """A 64x64 grid with 24 colours (and "." gaps), plus its legend."""
    chars = "abcdefghijklmnopqrstuvwx"
    legend = {
        c: f"#{(k * 12) % 256:02x}{(k * 37 + 20) % 256:02x}{(k * 91 + 5) % 256:02x}"
        for k, c in enumerate(chars)
    }
    rows = []
    for y in range(64):
        rows.append(
            "".join("." if (x + y) % 17 == 0 else chars[(x // 4 + y // 4) % len(chars)] for x in range(64))
        )
    return rows, legend


def _wait_until_gone(pid: int) -> None:
    deadline = time.monotonic() + EXIT_WAIT
    while time.monotonic() < deadline and (pixelorama_process_running() or pid_alive(pid)):
        time.sleep(0.25)
    assert not pixelorama_process_running() and not pid_alive(pid), "Pixelorama did not exit"


async def _tools_and_status_while_closed(mcp: Driver) -> None:
    """Steps 1 and 2."""
    names = await mcp.tool_names()
    expected = readme_tools() - {"pixelorama_run_gdscript"}
    assert len(expected) >= 30
    assert names >= expected, f"missing from the server: {sorted(expected - names)}"
    assert "pixelorama_run_gdscript" not in names, "the escape hatch is listed; turn it off first"
    assert names == expected, f"listed but not in the README table: {sorted(names - expected)}"

    status = await mcp.data("pixelorama_status")
    assert status["running"] is False and status["installed"] is True, status


async def _start_and_draw(mcp: Driver) -> None:
    """Steps 3 to 5."""
    await mcp.data("pixelorama_launch")
    status = await mcp.data("pixelorama_status")
    assert status["running"] is True and status["version_tested"] is True, status

    await mcp.data("pixelorama_new_project", width=16, height=16, name="mcp_end_to_end")
    described = await mcp.data("pixelorama_describe_project")
    assert (described["width"], described["height"]) == (16, 16)
    assert len(described["layers"]) == 1 and len(described["frames"]) == 1

    said = await mcp.says("pixelorama_draw_pixels", rows=_sprite(), legend=LEGEND)
    assert "Drew pixels" in said and not re.search(r"blocked|dropped", said), said
    back = await mcp.pixels()
    assert (back["x"], back["y"], back["width"], back["height"]) == (0, 0, 16, 16)
    assert grid_colors(back["rows"], back["legend"]) == grid_colors(_sprite(), LEGEND)

    viewed = await mcp.call("pixelorama_view")
    images = [c for c in viewed.content if isinstance(c, ImageContent)]
    assert len(images) == 1
    scale = int(re.search(r"scale (\d+)x", mcp.text(viewed)).group(1))
    assert png_size(images[0]) == (16 * scale, 16 * scale) and scale > 1


async def _structure_and_selection(mcp: Driver) -> list[str]:
    """Steps 6 to 8; returns layer 0's rows after the blocked draw."""
    layer = await mcp.data("pixelorama_add_layer", name="Overlay")
    assert len(layer["layers"]) == 2, layer
    shaped = await mcp.says(
        "pixelorama_draw_shape", shape="rect", x=2, y=2, x2=5, y2=5, color="#ffff00", filled=True, layer=1
    )
    assert "16 pixels changed" in shaped, shaped
    await mcp.data("pixelorama_add_frame")
    tagged = await mcp.data("pixelorama_set_tag", action="add", name="walk", from_frame=0, to_frame=1)
    assert [t["name"] for t in tagged["tags"]] == ["walk"]
    described = await mcp.data("pixelorama_describe_project")
    assert len(described["layers"]) == 2 and len(described["frames"]) == 2

    before = (await mcp.pixels(frame=0, layer=0))["rows"]
    await mcp.data("pixelorama_select_region", action="set", x=0, y=0, width=8, height=8)
    blocked = await mcp.says(
        "pixelorama_draw_shape", shape="rect", x=4, y=4, x2=11, y2=11, color="#ff00ff", filled=True,
        frame=0, layer=0,
    )  # fmt: skip
    assert "16 pixels changed" in blocked and "48 pixels were blocked by the active selection" in blocked, blocked
    await mcp.data("pixelorama_select_region", action="clear")
    after = (await mcp.pixels(frame=0, layer=0))["rows"]
    assert after != before

    undone = [await mcp.says("pixelorama_undo"), await mcp.says("pixelorama_undo")]
    assert all(u.startswith("Undid: Claude: ") for u in undone), undone
    assert "draw" in undone[1], undone  # the clear-selection step first, then the rectangle
    assert (await mcp.pixels(frame=0, layer=0))["rows"] == before
    redone = [await mcp.says("pixelorama_redo"), await mcp.says("pixelorama_redo")]
    assert redone == [u.replace("Undid:", "Redid:") for u in reversed(undone)], redone
    assert (await mcp.pixels(frame=0, layer=0))["rows"] == after
    return after


async def _export(mcp: Driver, folder: Path) -> None:
    """Step 9."""
    single = await mcp.data("pixelorama_export", kind="frame", path=str(folder / "frame.png"), frame=0, scale=2)
    sheet = await mcp.data("pixelorama_export", kind="spritesheet", path=str(folder / "sheet.png"))
    for result, size in ((single, (32, 32)), (sheet, (32, 16))):
        assert (result["width"], result["height"]) == size, result
        (written,) = result["paths"]
        with Image.open(written) as image:
            assert image.size == size, (written, image.size)
    refused = await mcp.error("pixelorama_export", kind="frame", path=str(folder / "frame.png"), frame=0)
    assert refused.startswith("FILE_EXISTS"), refused
    replaced = await mcp.data(
        "pixelorama_export", kind="frame", path=str(folder / "frame.png"), frame=0, overwrite=True
    )
    assert (replaced["width"], replaced["height"]) == (16, 16)


async def _save_close_reopen(mcp: Driver, folder: Path, expected_rows: list[str]) -> None:
    """Step 10."""
    layers = {n: (await mcp.pixels(frame=0, layer=n)) for n in (0, 1)}
    path = folder / "sprite.pxo"
    saved = await mcp.data("pixelorama_save_project", path=str(path))
    assert saved["has_changed"] is False and path.is_file()
    await mcp.data("pixelorama_close_project")
    opened = await mcp.data("pixelorama_open_file", path=str(path))
    assert opened["already_open"] is False
    described = await mcp.data("pixelorama_describe_project")
    assert (described["width"], described["height"]) == (16, 16)
    assert len(described["layers"]) == 2 and len(described["frames"]) == 2
    assert [t["name"] for t in described["tags"]] == ["walk"]
    for n, wrote in layers.items():
        again = await mcp.pixels(frame=0, layer=n)
        assert grid_colors(again["rows"], again["legend"]) == grid_colors(wrote["rows"], wrote["legend"]), n
    assert (await mcp.pixels(frame=0, layer=0))["rows"] == expected_rows


async def _full_size_sprite(mcp: Driver) -> dict[str, float]:
    """Step 4b: 24 colours in one 64x64 draw, read back in four 32x32 quadrants."""
    await mcp.data("pixelorama_new_project", width=64, height=64, name="mcp_full_size")
    rows, legend = _full_size()
    timings: dict[str, float] = {}
    started = time.perf_counter()
    said = await mcp.says("pixelorama_draw_pixels", rows=rows, legend=legend)
    timings["draw 64x64, 24 colours"] = time.perf_counter() - started
    assert "dropped" not in said and "blocked" not in said, said
    expected = grid_colors(rows, legend)
    for name, (qx, qy) in {"top-left": (0, 0), "top-right": (32, 0), "bottom-left": (0, 32), "bottom-right": (32, 32)}.items():
        started = time.perf_counter()
        quadrant = await mcp.pixels(region=[qx, qy, 32, 32])
        timings[f"read {name} 32x32"] = time.perf_counter() - started
        assert (quadrant["x"], quadrant["y"], quadrant["width"], quadrant["height"]) == (qx, qy, 32, 32)
        got = grid_colors(quadrant["rows"], quadrant["legend"])
        for y in range(32):
            assert got[y] == expected[qy + y][qx : qx + 32], f"{name}: row {y} differs"
    for what, seconds in timings.items():
        print(f"TIMING {what}: {seconds:.3f} s")  # shown with -rP
    return timings


async def _quit(mcp: Driver) -> int:
    """Step 11; returns the pid that was running."""
    pid = read_discovery()["pid"]
    refused = await mcp.error("pixelorama_quit")
    assert refused.startswith("UNSAVED_CHANGES"), refused
    quit_result = await mcp.data("pixelorama_quit", discard_unsaved=True)
    assert quit_result["quitting"] is True
    return pid


def _quit_through_the_bridge() -> None:
    """Quit a Pixelorama that is still running, through the bridge, and wait until it is gone.

    Raises:
        AssertionError: when the quit fails, saying that Pixelorama may still be running and may
            be closed (killed) by the MCP client's exit.
    """
    info = read_discovery()
    if info is None:
        return
    quitter = BridgeClient()
    try:
        quitter.call("app.quit", {"discard_unsaved": True}, timeout=10.0)
        _wait_until_gone(info["pid"])
    except (BridgeError, AssertionError) as error:
        raise AssertionError(
            f"Quitting Pixelorama through the bridge failed ({error}). Pixelorama may still be "
            "running, and leaving the MCP client may now close it without saving (the client ends "
            "the server's whole process tree); check for a .running marker afterwards."
        ) from error
    finally:
        quitter.close()


async def _scenario(folder: Path) -> int:
    async with Client(server_params(), read_timeout_seconds=CALL_WAIT) as client:
        mcp = Driver(client)
        try:
            await _tools_and_status_while_closed(mcp)
            await _start_and_draw(mcp)
            after_draw = await _structure_and_selection(mcp)
            await _export(mcp, folder)
            await _save_close_reopen(mcp, folder, after_draw)
            await _full_size_sprite(mcp)
            pid = await frames_and_layers(mcp)
            await palettes_and_pixels(mcp, folder, pid)
            await projects_and_ids(mcp, pid)
            quit_pid = await _quit(mcp)
            expected = await mcp.tool_names() - {"pixelorama_run_gdscript"}
            assert mcp.called == expected, f"never called through MCP: {sorted(expected - mcp.called)}"
            return quit_pid
        finally:
            # Leaving the Client block ends the server with a Windows Job Object termination,
            # a hard kill of its whole process tree, Pixelorama (which the server started)
            # included. A killed Pixelorama leaves a crash marker, so on any failure above it is
            # quit through the bridge here first. Shielded, so that a cancellation (Ctrl+C under
            # anyio.run) cannot skip the clean quit.
            with anyio.CancelScope(shield=True):
                await anyio.to_thread.run_sync(_quit_through_the_bridge)


def test_the_whole_path_through_mcp(own_session: BridgeClient, tmp_path: Path) -> None:
    assert not paths.running_marker().exists(), "a stale .running marker is in Pixelorama's folder"
    pid = anyio.run(_scenario, tmp_path)
    _wait_until_gone(pid)
    assert not paths.running_marker().exists(), ".running left behind after pixelorama_quit"
    assert not paths.discovery_file().exists(), "claude_bridge.json left behind after pixelorama_quit"
