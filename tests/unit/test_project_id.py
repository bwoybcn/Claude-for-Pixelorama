"""The wrong-project guard: every tool that acts on a project forwards an optional project_id.

Given, the id goes to every wire call the tool makes (follow-up reads included), so the
extension answers NOT_CURRENT_PROJECT instead of acting on whatever tab is now in front.
Omitted, no call carries it.
"""

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import anyio
import pytest
from conftest import _run, call_tool_error, read_handlers
from fake_bridge import FakeBridge
from mcp import Client
from PIL import Image

from pixelorama_mcp import server
from pixelorama_mcp.client import BridgeClient

# Tools that do not act on one project, and so take no project_id.
NO_PROJECT_ID = {
    "pixelorama_status",
    "pixelorama_launch",
    "pixelorama_quit",
    "pixelorama_new_project",
    "pixelorama_open_file",
    "pixelorama_run_gdscript",
}


def _png(folder: Path) -> str:
    path = folder / "dot.png"
    Image.new("RGBA", (1, 1), (255, 0, 0, 255)).save(path)
    return str(path)


CASES: list[tuple[str, Any]] = [
    ("pixelorama_describe_project", {}),
    ("pixelorama_view", {}),
    ("pixelorama_read_pixels", {}),
    ("pixelorama_draw_pixels", {"rows": ["#"], "legend": {"#": "#ff0000"}}),
    ("pixelorama_draw_shape", {"shape": "line", "x": 0, "y": 0, "x2": 1, "y2": 1, "color": "#ff0000"}),
    ("pixelorama_fill", {"x": 0, "y": 0, "color": "#00ff00"}),
    ("pixelorama_erase", {}),
    ("pixelorama_paste_image", lambda tmp: {"path": _png(tmp)}),
    ("pixelorama_undo", {}),
    ("pixelorama_redo", {}),
    ("pixelorama_add_layer", {}),
    ("pixelorama_remove_layer", {"layer": 0}),
    ("pixelorama_update_layer", {"layer": 0, "name": "ink"}),
    ("pixelorama_move_layer", {"layer": 0, "to": 0}),
    ("pixelorama_select_cel", {"frame": 0}),
    ("pixelorama_add_frame", {}),
    ("pixelorama_remove_frame", {"frames": [0]}),
    ("pixelorama_duplicate_frame", {"frame": 0}),
    ("pixelorama_move_frame", {"frame": 0, "to": 0}),
    ("pixelorama_set_frame_duration", {"frame": 0, "duration": 2.0}),
    ("pixelorama_set_tag", {"action": "add", "name": "t", "from_frame": 0, "to_frame": 0}),
    ("pixelorama_set_tag", {"action": "remove", "index": 0}),
    ("pixelorama_list_palettes", {}),
    ("pixelorama_get_palette", {}),
    ("pixelorama_set_palette", {"name": "p"}),
    ("pixelorama_set_palette", {"name": "p", "colors": ["#000000"]}),
    ("pixelorama_set_color_mode", {"mode": "indexed"}),
    ("pixelorama_select_region", {"action": "clear"}),
    ("pixelorama_select_region", {"action": "set", "x": 0, "y": 0, "width": 1, "height": 1}),
    ("pixelorama_save_project", lambda tmp: {"path": str(tmp / "a.pxo")}),
    ("pixelorama_export", lambda tmp: {"kind": "frame", "path": str(tmp / "a.png")}),
    ("pixelorama_close_project", {}),
    ("pixelorama_close_project", {"discard_unsaved": True}),
]


@pytest.fixture
def recorded(tmp_user_dir: Path) -> Iterator[list[tuple[str, dict]]]:
    """A fake bridge with an 8x8 canvas that records every call; other methods answer {}."""
    calls: list[tuple[str, dict]] = []
    reads = read_handlers(8, 8)

    class Recording(dict):
        def get(self, method: str, default: Any = None) -> Any:
            def handler(params: dict[str, Any]) -> dict[str, Any]:
                calls.append((method, params))
                return reads[method](params) if method in reads else {}

            return handler

    with FakeBridge(tmp_user_dir, Recording()):
        yield calls


def _args(args: Any, tmp_path: Path) -> dict[str, Any]:
    return dict(args(tmp_path) if callable(args) else args)


@pytest.mark.parametrize(("tool", "args"), CASES)
def test_project_id_goes_to_every_wire_call(recorded, tmp_path, tool, args):
    result = _run(tool, {**_args(args, tmp_path), "project_id": "P1"})
    assert not result.is_error, result.content
    assert recorded, "no wire call was made"
    missing = [(method, params) for method, params in recorded if params.get("project_id") != "P1"]
    assert missing == [], f"calls without the project id: {missing}"


@pytest.mark.parametrize(("tool", "args"), [c for c in CASES if c[1] != {"discard_unsaved": True}])
def test_no_project_id_is_sent_when_none_is_given(recorded, tmp_path, tool, args):
    result = _run(tool, _args(args, tmp_path))
    assert not result.is_error, result.content
    assert all("project_id" not in params for _, params in recorded), recorded


def test_closing_with_discard_needs_the_project_id_and_sends_nothing(recorded):
    said = call_tool_error("pixelorama_close_project", {"discard_unsaved": True})
    assert said.startswith("BAD_PARAMS")
    assert "pixelorama_describe_project" in said and "pixelorama_status" in said
    assert recorded == []


async def _schemas() -> dict[str, dict[str, Any]]:
    async with Client(server.create_app(BridgeClient(), allow_eval=True)) as mcp_client:
        return {t.name: t.input_schema for t in (await mcp_client.list_tools()).tools}


def test_every_project_tool_has_the_parameter_and_only_those():
    schemas = anyio.run(_schemas)
    without = {name for name, schema in schemas.items() if "project_id" not in schema.get("properties", {})}
    assert without == NO_PROJECT_ID
    assert {tool for tool, _ in CASES} | {"pixelorama_switch_project"} == set(schemas) - NO_PROJECT_ID


async def _descriptions() -> dict[str, str]:
    async with Client(server.create_app(BridgeClient(), allow_eval=True)) as mcp_client:
        return {t.name: t.description or "" for t in (await mcp_client.list_tools()).tools}


def test_every_project_tool_explains_the_parameter():
    docs = anyio.run(_descriptions)
    for name, doc in docs.items():
        if name in NO_PROJECT_ID or name == "pixelorama_switch_project":
            continue  # switch's project_id names the tab to bring to the front
        assert "NOT_CURRENT_PROJECT" in doc, name
    for name in ("pixelorama_save_project", "pixelorama_export", "pixelorama_close_project"):
        assert "Pass project_id" in docs[name], name
