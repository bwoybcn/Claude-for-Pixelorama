"""The wrong-project guard through the MCP tools: with two projects open, a tool given the id of
the project that is not in front refuses with NOT_CURRENT_PROJECT and changes nothing."""

from pathlib import Path
from typing import Any

import anyio
import pytest
from bridge_helpers import snapshot
from mcp import Client
from mcp.types import TextContent

from pixelorama_mcp import server
from pixelorama_mcp.client import BridgeClient

pytestmark = pytest.mark.integration


def _call(tool: str, args: dict[str, Any]) -> tuple[bool, str]:
    client = BridgeClient()

    async def scenario() -> Any:
        async with Client(server.create_app(client)) as mcp_client:
            return await mcp_client.call_tool(tool, args)

    try:
        result = anyio.run(scenario)
    finally:
        client.close()
    return result.is_error, "\n".join(c.text for c in result.content if isinstance(c, TextContent))


def _state(bridge: BridgeClient, front: str, back: str, folder: Path) -> dict[str, Any]:
    """Snapshots of both projects (switching tabs only to read, then back), app.info, files."""
    front_snap = snapshot(bridge)
    bridge.call("project.switch", {"project_id": back})
    back_snap = snapshot(bridge)
    bridge.call("project.switch", {"project_id": front})
    return {
        "front": front_snap,
        "back": back_snap,
        "projects": bridge.call("app.info")["projects"],
        "files": sorted(p.name for p in folder.iterdir()),
    }


@pytest.mark.parametrize(
    ("tool", "args"),
    [
        ("pixelorama_draw_pixels", {"rows": ["##"], "legend": {"#": "#ff0000"}}),
        ("pixelorama_draw_shape", {"shape": "rect", "x": 0, "y": 0, "x2": 3, "y2": 3, "color": "#00ff00"}),
        ("pixelorama_fill", {"x": 0, "y": 0, "color": "#0000ff"}),
        ("pixelorama_add_layer", {"name": "nope"}),
        ("pixelorama_add_frame", {}),
        ("pixelorama_select_region", {"action": "set", "x": 0, "y": 0, "width": 2, "height": 2}),
        ("pixelorama_undo", {}),
        ("pixelorama_save_project", {"path": "{folder}/wrong.pxo"}),
        ("pixelorama_export", {"kind": "frame", "path": "{folder}/wrong.png"}),
        ("pixelorama_close_project", {"discard_unsaved": True}),
        ("pixelorama_close_project", {}),
    ],
)
def test_a_tool_given_the_other_projects_id_changes_nothing(bridge, cleanup, tmp_path, tool, args):
    back = bridge.call("project.new", {"name": "back_project", "width": 8, "height": 8})["id"]
    bridge.call("cel.put_image", {"x": 0, "y": 0, "width": 1, "height": 1, "rgba": "AAD/fw==", "mode": "replace"})  # changed
    front = bridge.call("project.new", {"name": "front_project", "width": 8, "height": 8})["id"]
    assert bridge.call("project.describe")["id"] == front
    before = _state(bridge, front, back, tmp_path)
    filled = {k: v.replace("{folder}", tmp_path.as_posix()) if isinstance(v, str) else v for k, v in args.items()}
    is_error, text = _call(tool, {**filled, "project_id": back})
    assert is_error and text.startswith("NOT_CURRENT_PROJECT"), text
    assert _state(bridge, front, back, tmp_path) == before
    # The same call with the right id works (the guard is not refusing everything).
    if tool not in ("pixelorama_close_project", "pixelorama_undo"):
        is_error, text = _call(tool, {**filled, "project_id": front})
        assert not is_error, text
