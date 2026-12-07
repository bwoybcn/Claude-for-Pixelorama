"""Palette, colour mode and selection together: undo/redo fidelity over a mixed sequence, the
view never moving, and the MCP tools end to end."""

from collections.abc import Callable, Iterator
from typing import Any

import anyio
import pytest
from bridge_helpers import get, put, snapshot, solid
from mcp import Client
from mcp.types import TextContent

from pixelorama_mcp import server
from pixelorama_mcp.client import BridgeClient
from pixelorama_mcp.errors import BridgeError

pytestmark = pytest.mark.integration

RED = (255, 0, 0, 255)


@pytest.fixture(autouse=True, scope="module")
def _drop_tool_connection() -> Iterator[None]:
    """Close the MCP server's own bridge connection when this module is done."""
    yield
    server.client.close()


async def _call(name: str, args: dict[str, Any]) -> Any:
    async with Client(server.app) as client:
        return await client.call_tool(name, args)


def tool(tool_name: str, /, **args: Any) -> Any:
    """Call an MCP tool for real; return its text (or data) and fail on a tool error."""
    result = anyio.run(_call, tool_name, args)
    text = "".join(c.text for c in result.content if isinstance(c, TextContent))
    assert not result.is_error, f"{tool_name} failed: {text}"
    structured = result.structured_content
    if isinstance(structured, dict) and set(structured) == {"result"}:
        return structured["result"]
    return structured if structured is not None else text


def view(bridge: BridgeClient) -> tuple:
    d = bridge.call("project.describe")
    return d["current_frame"], d["current_layer"], d["selected_cels"]


def test_mixed_sequence_undoes_and_redoes_exactly(bridge, fresh_project):
    bridge.call("frame.add", {"after": 0})
    bridge.call("layer.add", {})
    bridge.call("cel.select", {"frame": 1, "layer": 0})
    put(bridge, 0, 0, solid(32, 32, (10, 200, 30, 255)), mode="replace", frame=0, layer=1)
    # Start with a current palette: undoing a palette creation re-selects the palette that was
    # current, and with none current Pixelorama selects its first global one instead (see
    # test_no_current_palette_after_closing_its_project).
    first_global = next(p["name"] for p in bridge.call("palette.list")["palettes"] if p["scope"] == "global")
    bridge.call("palette.select", {"name": first_global})
    pid = fresh_project["id"]
    steps: list[Callable[[], Any]] = [
        lambda: bridge.call("palette.create", {"name": f"pytest mix {pid}", "colors": ["#000", "#fff", "#f00", "#0f0"]}),
        lambda: bridge.call("project.set_color_mode", {"mode": "indexed"}),
        lambda: put(bridge, 2, 2, solid(6, 6, (250, 5, 5, 255)), mode="replace", frame=0, layer=0),
        lambda: bridge.call("selection.set_rect", {"x": 4, "y": 4, "width": 10, "height": 10}),
        lambda: put(bridge, 0, 0, solid(16, 16, (255, 255, 250, 255)), mode="replace", frame=1, layer=1),
        lambda: bridge.call("selection.invert"),
        lambda: bridge.call("selection.clear"),
        lambda: bridge.call("project.set_color_mode", {"mode": "rgba"}),
    ]
    the_view = view(bridge)
    states = [snapshot(bridge)]
    for step in steps:
        step()
        states.append(snapshot(bridge))
        assert view(bridge) == the_view
    assert states[-1]["describe"]["color_mode"] == "rgba"
    for expected in reversed(states[:-1]):
        assert bridge.call("history.undo")["undone"] is not None
        assert snapshot(bridge) == expected
        assert view(bridge) == the_view
    for expected in states[1:]:
        assert bridge.call("history.redo")["redone"] is not None
        assert snapshot(bridge) == expected
        assert view(bridge) == the_view


def test_no_current_palette_after_closing_its_project(bridge, fresh_project, cleanup):
    """Closing the project whose palette was current leaves Pixelorama 1.2.4 with no current
    palette (it falls back to a "Default" palette it does not ship). Indexed mode then needs one."""
    _leave_no_current_palette(bridge, fresh_project["id"])
    assert bridge.call("project.describe")["palette"] is None
    for method, params in (("project.set_color_mode", {"mode": "indexed"}), ("palette.get", {})):
        with pytest.raises(BridgeError) as error:
            bridge.call(method, params)
        assert error.value.code == "BAD_PARAMS"
    assert bridge.call("project.describe")["color_mode"] == "rgba"
    assert bridge.call("history.undo")["undone"] is None
    # With no current palette, Pixelorama makes an added palette current whatever `select` says;
    # the reply says so.
    made = bridge.call("palette.create", {"name": "pytest unselected", "colors": ["#fff"], "select": False})
    assert made["selected"] is True
    assert bridge.call("palette.list")["current"] == "pytest unselected"


def _leave_no_current_palette(bridge: BridgeClient, front_id: str) -> None:
    """Open a project, give it a current project palette, close it, come back to `front_id`."""
    bridge.call("project.new", {"name": "pytest palette owner", "width": 8, "height": 8})
    bridge.call("palette.create", {"name": "pytest owner palette", "colors": ["#123"]})
    bridge.call("project.close", {"discard_unsaved": True})
    bridge.call("project.switch", {"project_id": front_id})
    assert bridge.call("palette.list")["current"] is None


def test_indexed_write_with_no_current_palette_is_refused(bridge, fresh_project, cleanup):
    """Without a palette the index image would not take the write, and the pixels would revert
    when a palette is selected later; so the write is refused before anything changes."""
    bridge.call("palette.create", {"name": "pytest np", "colors": ["#000", "#fff"]})
    bridge.call("project.set_color_mode", {"mode": "indexed"})
    first_global = next(p["name"] for p in bridge.call("palette.list")["palettes"] if p["scope"] == "global")
    bridge.call("palette.select", {"name": first_global})  # else switching back reselects "pytest np"
    _leave_no_current_palette(bridge, fresh_project["id"])
    before = get(bridge).rgba
    with pytest.raises(BridgeError) as error:
        put(bridge, 0, 0, solid(2, 2, (255, 255, 255, 255)), mode="replace")
    assert error.value.code == "BAD_PARAMS"
    assert "no current palette" in error.value.message and "pixelorama_set_palette" in error.value.message
    assert get(bridge).rgba == before
    assert bridge.call("history.undo")["undone"] == "Claude: colour mode"  # no step was added


def test_indexed_to_rgba_with_no_current_palette_keeps_pixels_and_history(bridge, fresh_project, cleanup):
    bridge.call("palette.create", {"name": "pytest pb", "colors": ["#000", "#fff"]})
    put(bridge, 0, 0, solid(2, 1, (255, 255, 255, 255)), mode="replace")
    bridge.call("project.set_color_mode", {"mode": "indexed"})
    first_global = next(p["name"] for p in bridge.call("palette.list")["palettes"] if p["scope"] == "global")
    bridge.call("palette.select", {"name": first_global})  # recolours the indexed pixels by index
    _leave_no_current_palette(bridge, fresh_project["id"])
    shown = get(bridge).rgba
    assert bridge.call("project.set_color_mode", {"mode": "rgba"}) == {"color_mode": "rgba", "palette": None}
    assert get(bridge).rgba == shown  # the displayed colours are what RGBA keeps
    put(bridge, 5, 5, solid(1, 1, RED), mode="replace")
    assert bridge.call("history.undo")["undone"] == "Claude: draw"
    assert bridge.call("history.undo")["undone"] == "Claude: colour mode"
    assert bridge.call("project.describe")["color_mode"] == "indexed"
    assert get(bridge).rgba == shown
    assert bridge.call("history.redo")["redone"] == "Claude: colour mode"
    assert bridge.call("project.describe")["color_mode"] == "rgba"
    assert get(bridge).rgba == shown


def test_palette_commands_never_move_the_view(bridge, fresh_project):
    bridge.call("frame.add", {"after": 0})
    bridge.call("cel.select", {"frame": 0, "layer": 0})
    before = view(bridge)
    bridge.call("palette.create", {"name": f"pytest view {fresh_project['id']}", "colors": ["#123"]})
    bridge.call("project.set_color_mode", {"mode": "indexed"})
    for _ in range(2):
        bridge.call("history.undo")
        assert view(bridge) == before
    for _ in range(2):
        bridge.call("history.redo")
        assert view(bridge) == before


def test_select_region_and_describe_through_mcp(bridge, fresh_project):
    reply = tool("pixelorama_select_region", action="set", x=2, y=2, width=4, height=3)
    assert reply == {"active": True, "rect": [2, 2, 4, 3]}
    assert tool("pixelorama_describe_project")["selection"] == reply
    assert tool("pixelorama_select_region", action="set", x=4, y=2, width=2, height=3, operation="subtract") == {
        "active": True,
        "rect": [2, 2, 2, 3],
    }
    assert "selection x=2 y=2 2x3" in view_text()
    assert tool("pixelorama_select_region", action="invert")["active"] is True
    assert tool("pixelorama_select_region", action="clear") == {"active": False, "rect": None}
    assert "no selection" in view_text()


def view_text() -> str:
    """The text line pixelorama_view returns beside its image."""
    result = anyio.run(_call, "pixelorama_view", {})
    return "".join(c.text for c in result.content if isinstance(c, TextContent))


def test_draw_shape_reports_what_the_selection_blocked(bridge, fresh_project):
    tool("pixelorama_select_region", action="set", x=0, y=0, width=4, height=4)
    text = tool("pixelorama_draw_shape", shape="rect", x=0, y=0, x2=7, y2=7, color="#ff0000", filled=True)
    assert "16 pixels changed" in text
    assert "48 pixels were blocked by the active selection" in text
    assert "clip_to_selection=False" in text
    text = tool(
        "pixelorama_draw_shape", shape="rect", x=0, y=0, x2=7, y2=7, color="#ff0000", filled=True, clip_to_selection=False
    )
    assert "48 pixels changed" in text and "blocked" not in text


def test_fill_spreads_by_colour_then_is_clipped(bridge, fresh_project):
    tool("pixelorama_select_region", action="set", x=0, y=0, width=4, height=4)
    text = tool("pixelorama_fill", x=1, y=1, color="#00ff00")
    assert "16 pixels changed" in text
    assert f"{32 * 32 - 16} pixels were blocked by the active selection" in text
    patch = get(bridge)
    for y in range(32):
        for x in range(32):
            i = (y * 32 + x) * 4
            want = bytes([0, 255, 0, 255]) if x < 4 and y < 4 else bytes(4)
            got = patch.rgba[i : i + 4]
            assert got == want or (want == bytes(4) and got[3] == 0), (x, y)


def test_drawing_tool_reports_the_indexed_remap(bridge, indexed_project):
    text = tool("pixelorama_draw_shape", shape="line", x=0, y=0, x2=2, y2=0, color="#fa0505")
    assert "3 pixels were remapped to the nearest palette colour" in text
    assert "#fa0505ff -> #ff0000ff (3)" in text
    palette = tool("pixelorama_get_palette")
    assert [c["color"] for c in palette["colors"]] == ["#000000ff", "#ffffffff", "#ff0000ff"]


def test_set_palette_and_color_mode_through_mcp(bridge, fresh_project):
    put(bridge, 0, 0, solid(2, 1, (240, 240, 240, 255)), mode="replace")
    name = f"pytest mcp {fresh_project['id']}"
    made = tool("pixelorama_set_palette", name=name, colors=["#000000", "#ff0000"])
    assert made["created"] is True and made["scope"] == "project" and "note" not in made
    assert tool("pixelorama_set_color_mode", mode="indexed") == {"color_mode": "indexed", "palette": name}
    assert get(bridge, rect=[0, 0, 1, 1]).rgba == bytes(RED)
    listing = tool("pixelorama_list_palettes")
    assert listing["current"] == name
    first_global = next(p["name"] for p in listing["palettes"] if p["scope"] == "global")
    chosen = tool("pixelorama_set_palette", name=first_global)
    assert chosen["created"] is False and "indexed colour mode" in chosen["note"]
    tool("pixelorama_set_palette", name=name)
    assert get(bridge, rect=[0, 0, 1, 1]).rgba == bytes(RED)
