"""MCP structure tools: the wire calls they make, what they return, what they refuse."""

from typing import Any

import anyio
import pytest
from mcp import Client

from conftest import call_tool, call_tool_error
from fake_bridge import FakeBridge, FakeError
from pixelorama_mcp import server

DESCRIBE = {
    "current_frame": 1,
    "current_layer": 0,
    "frames": [{"index": 0, "duration": 1.0}, {"index": 1, "duration": 2.0}],
    "layers": [{"index": 0, "name": "Layer 1", "type": "pixel"}],
    "tags": [{"index": 0, "name": "run", "color": "#ff0000ff", "from": 0, "to": 1}],
}


@pytest.mark.parametrize(
    ("tool", "args", "wire"),
    [
        ("pixelorama_add_layer", {}, ("layer.add", {"type": "pixel"})),
        (
            "pixelorama_add_layer",
            {"name": "ink", "above": 2, "type": "group"},
            ("layer.add", {"type": "group", "name": "ink", "above": 2}),
        ),
        ("pixelorama_remove_layer", {"layer": 3}, ("layer.remove", {"layer": 3})),
        ("pixelorama_move_layer", {"layer": 0, "to": 2}, ("layer.move", {"from": 0, "to": 2})),
        (
            "pixelorama_move_layer",
            {"layer": 0, "to": 0, "parent": 1},
            ("layer.move", {"from": 0, "to": 0, "parent": 1}),
        ),
        (
            "pixelorama_move_layer",
            {"layer": 1, "to": 2, "parent": -1},
            ("layer.move", {"from": 1, "to": 2, "parent": -1}),
        ),
        ("pixelorama_update_layer", {"layer": 1, "visible": False}, ("layer.set_props", {"layer": 1, "visible": False})),
        (
            "pixelorama_update_layer",
            {"layer": 0, "name": "ink", "locked": True, "opacity": 0.5, "blend_mode": "multiply", "new_cels_linked": True},
            (
                "layer.set_props",
                {"layer": 0, "name": "ink", "locked": True, "opacity": 0.5, "blend_mode": "multiply", "new_cels_linked": True},
            ),
        ),
        ("pixelorama_add_frame", {}, ("frame.add", {})),
        ("pixelorama_add_frame", {"after": -1}, ("frame.add", {"after": -1})),
        ("pixelorama_remove_frame", {"frames": [2, 0]}, ("frame.remove", {"frames": [2, 0]})),
        ("pixelorama_duplicate_frame", {"frame": 1}, ("frame.duplicate", {"frame": 1})),
        ("pixelorama_move_frame", {"frame": 0, "to": 3}, ("frame.move", {"from": 0, "to": 3})),
        (
            "pixelorama_set_frame_duration",
            {"frame": 2, "duration": 1.5},
            ("frame.set_duration", {"frame": 2, "duration": 1.5}),
        ),
        ("pixelorama_select_cel", {"frame": 1, "layer": 2}, ("cel.select", {"frame": 1, "layer": 2})),
        ("pixelorama_select_cel", {"layer": 2}, ("cel.select", {"layer": 2})),
        (
            "pixelorama_set_tag",
            {"action": "add", "name": "walk", "from_frame": 0, "to_frame": 3},
            ("tag.add", {"name": "walk", "from": 0, "to": 3}),
        ),
        (
            "pixelorama_set_tag",
            {"action": "add", "name": "walk", "from_frame": 1, "to_frame": 1, "color": "#00ff00"},
            ("tag.add", {"name": "walk", "from": 1, "to": 1, "color": "#00ff00"}),
        ),
        ("pixelorama_set_tag", {"action": "remove", "index": 2}, ("tag.remove", {"index": 2})),
    ],
)
def test_tool_sends_one_command_then_refreshes(fake_recording, tool, args, wire):
    _, calls = fake_recording
    call_tool(tool, args)
    assert calls == [wire, ("project.describe", {})]


def _replying(tmp_user_dir: Any, reply: dict[str, Any]) -> FakeBridge:
    return FakeBridge(
        tmp_user_dir,
        {
            "project.describe": lambda _p: DESCRIBE,
            "layer.add": lambda _p: reply,
            "frame.add": lambda _p: reply,
            "cel.select": lambda _p: reply,
            "tag.remove": lambda _p: reply,
        },
    )


def test_layer_tool_returns_refreshed_layers(tmp_user_dir):
    with _replying(tmp_user_dir, {"index": 1}):
        result = call_tool("pixelorama_add_layer", {"name": "ink"})
    assert result == {"index": 1, "layers": DESCRIBE["layers"], "current_frame": 1, "current_layer": 0}


def test_frame_tool_returns_refreshed_frames_and_tags(tmp_user_dir):
    with _replying(tmp_user_dir, {"index": 2}):
        result = call_tool("pixelorama_add_frame", {})
    assert result == {
        "index": 2,
        "frames": DESCRIBE["frames"],
        "tags": DESCRIBE["tags"],
        "current_frame": 1,
        "current_layer": 0,
    }


def test_select_cel_returns_the_view(tmp_user_dir):
    with _replying(tmp_user_dir, {"current_frame": 1, "current_layer": 0}):
        result = call_tool("pixelorama_select_cel", {"frame": 1})
    assert result["current_frame"] == 1 and result["layers"] == DESCRIBE["layers"]
    assert result["frames"] == DESCRIBE["frames"]


def test_tag_tool_returns_tags(tmp_user_dir):
    with _replying(tmp_user_dir, {"removed": 0}):
        result = call_tool("pixelorama_set_tag", {"action": "remove", "index": 0})
    assert result["removed"] == 0 and result["tags"] == DESCRIBE["tags"]


@pytest.mark.parametrize(
    ("tool", "args", "says"),
    [
        ("pixelorama_remove_frame", {"frames": []}, "at least one"),
        ("pixelorama_set_frame_duration", {"frame": 0, "duration": 0}, "greater than 0"),
        ("pixelorama_set_frame_duration", {"frame": 0, "duration": -1}, "greater than 0"),
        ("pixelorama_set_frame_duration", {"frame": 0, "duration": 100.5}, "at most 100"),
        ("pixelorama_update_layer", {"layer": 0}, "nothing to change"),
        ("pixelorama_update_layer", {"layer": 0, "opacity": 1.2}, "0 to 1"),
        ("pixelorama_update_layer", {"layer": 0, "opacity": -0.2}, "0 to 1"),
        ("pixelorama_update_layer", {"layer": 0, "name": "  "}, "name"),
        ("pixelorama_add_layer", {"name": ""}, "name"),
        ("pixelorama_set_tag", {"action": "add", "from_frame": 0, "to_frame": 1}, "name"),
        ("pixelorama_set_tag", {"action": "add", "name": "x", "to_frame": 1}, "from_frame"),
        ("pixelorama_set_tag", {"action": "add", "name": "x", "from_frame": 2, "to_frame": 1}, "from_frame"),
        ("pixelorama_set_tag", {"action": "remove"}, "index"),
    ],
)
def test_bad_arguments_are_refused_before_sending(fake_recording, tool, args, says):
    _, calls = fake_recording
    text = call_tool_error(tool, args)
    assert text.startswith("BAD_PARAMS: ") and says in text, text
    assert calls == []


@pytest.mark.parametrize(
    ("tool", "args"),
    [
        ("pixelorama_add_layer", {"type": "audio"}),
        ("pixelorama_set_tag", {"action": "rename", "index": 0}),
    ],
)
def test_schema_refuses_unknown_choices(fake_recording, tool, args):
    _, calls = fake_recording
    call_tool_error(tool, args)
    assert calls == []


def test_extension_errors_come_back_as_text(tmp_user_dir):
    def refuse(_params: dict[str, Any]) -> dict[str, Any]:
        raise FakeError("BAD_PARAMS", "Removing it would leave the project without layers.")

    with FakeBridge(tmp_user_dir, {"layer.remove": refuse}):
        text = call_tool_error("pixelorama_remove_layer", {"layer": 0})
    assert text == "BAD_PARAMS: Removing it would leave the project without layers."


async def _tools() -> dict[str, Any]:
    async with Client(server.app) as mcp_client:
        return {t.name: t for t in (await mcp_client.list_tools()).tools}


def test_docstrings_state_the_rules():
    tools = anyio.run(_tools)
    structure = [
        "pixelorama_add_layer", "pixelorama_remove_layer", "pixelorama_update_layer",
        "pixelorama_move_layer", "pixelorama_add_frame", "pixelorama_remove_frame",
        "pixelorama_duplicate_frame", "pixelorama_move_frame", "pixelorama_set_frame_duration",
        "pixelorama_set_tag",
    ]  # fmt: skip
    for name in structure:
        doc = tools[name].description
        assert "0-based" in doc and "one undo step" in doc and "does not move" in doc, name
    select = tools["pixelorama_select_cel"].description
    assert "0-based" in select and "not an undo step" in select
