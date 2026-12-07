"""MCP palette, colour-mode and selection tools: the wire calls they make and what they refuse."""

from typing import Any

import anyio
import pytest

from conftest import call_tool, call_tool_error, describe_reply, read_handlers
from fake_bridge import FakeBridge, FakeError


@pytest.mark.parametrize(
    ("tool", "args", "wire"),
    [
        ("pixelorama_list_palettes", {}, [("palette.list", {})]),
        ("pixelorama_get_palette", {}, [("palette.get", {})]),
        ("pixelorama_get_palette", {"name": "Warm"}, [("palette.get", {"name": "Warm"})]),
        (
            "pixelorama_set_palette",
            {"name": "Warm"},
            [("palette.select", {"name": "Warm"}), ("project.describe", {})],
        ),
        (
            "pixelorama_set_palette",
            {"name": "Warm", "colors": ["#f00", "#00ff00"]},
            [
                ("palette.create", {"name": "Warm", "colors": ["#f00", "#00ff00"], "scope": "project"}),
                ("project.describe", {}),
            ],
        ),
        (
            "pixelorama_set_palette",
            {"name": "Mine", "colors": ["#000000ff"], "width": 4, "scope": "global"},
            [
                ("palette.create", {"name": "Mine", "colors": ["#000000ff"], "scope": "global", "width": 4}),
                ("project.describe", {}),
            ],
        ),
        ("pixelorama_set_color_mode", {"mode": "indexed"}, [("project.set_color_mode", {"mode": "indexed"})]),
        ("pixelorama_set_color_mode", {"mode": "rgba"}, [("project.set_color_mode", {"mode": "rgba"})]),
        (
            "pixelorama_select_region",
            {"action": "set", "x": 1, "y": 2, "width": 3, "height": 4},
            [("selection.set_rect", {"x": 1, "y": 2, "width": 3, "height": 4, "operation": "replace"})],
        ),
        (
            "pixelorama_select_region",
            {"action": "set", "x": -1, "y": 0, "width": 3, "height": 4, "operation": "subtract"},
            [("selection.set_rect", {"x": -1, "y": 0, "width": 3, "height": 4, "operation": "subtract"})],
        ),
        ("pixelorama_select_region", {"action": "clear"}, [("selection.clear", {})]),
        ("pixelorama_select_region", {"action": "invert"}, [("selection.invert", {})]),
    ],
)
def test_tool_wire_calls(fake_recording, tool, args, wire):
    _, calls = fake_recording
    call_tool(tool, args)
    assert calls == wire


@pytest.mark.parametrize(
    ("tool", "args", "needle"),
    [
        ("pixelorama_set_palette", {"name": "x", "colors": []}, "1 to 256"),
        ("pixelorama_set_palette", {"name": "x", "colors": ["#000"] * 257}, "1 to 256"),
        ("pixelorama_set_palette", {"name": "x", "colors": ["#000", "blue"]}, "colors[1]"),
        ("pixelorama_set_palette", {"name": "x", "colors": ["#000"], "width": 0}, "width"),
        ("pixelorama_set_palette", {"name": "x", "colors": ["#000"], "width": 65}, "width"),
        ("pixelorama_set_palette", {"name": "  ", "colors": ["#000"]}, "blank"),
        ("pixelorama_set_palette", {"name": "x", "width": 3}, "only apply when creating"),
        ("pixelorama_set_palette", {"name": "x", "scope": "global"}, "only apply when creating"),
        ("pixelorama_select_region", {"action": "set", "x": 0, "y": 0, "width": 2}, "missing: height"),
        ("pixelorama_select_region", {"action": "set", "x": 0, "y": 0, "width": 0, "height": 2}, "at least 1"),
        ("pixelorama_select_region", {"action": "clear", "x": 0}, "only apply to action 'set'"),
        ("pixelorama_select_region", {"action": "invert", "operation": "add"}, "only apply to action 'set'"),
    ],
)
def test_tool_refusals_send_nothing(fake_recording, tool, args, needle):
    _, calls = fake_recording
    text = call_tool_error(tool, args)
    assert text.startswith("BAD_PARAMS:") and needle in text
    assert calls == []


def _palette_bridge(tmp_user_dir, color_mode: str, describe_fails: bool = False) -> FakeBridge:
    def describe(_p: dict[str, Any]) -> dict[str, Any]:
        if describe_fails:
            raise FakeError("NO_PROJECT", "gone")
        return {**describe_reply(4, 4), "color_mode": color_mode}

    reply = {"name": "Warm", "width": 1, "height": 1, "scope": "project", "colors": []}
    return FakeBridge(
        tmp_user_dir,
        {"palette.select": lambda _p: reply, "palette.create": lambda _p: reply, "project.describe": describe},
    )


def test_set_palette_notes_an_indexed_project(tmp_user_dir):
    with _palette_bridge(tmp_user_dir, "indexed"):
        result = call_tool("pixelorama_set_palette", {"name": "Warm"})
    assert result["created"] is False and "indexed colour mode" in result["note"]
    assert "every open indexed project" in result["note"] and "not an undo step" in result["note"]


def test_creating_a_project_palette_in_an_indexed_project_notes_that_undo_restores(tmp_user_dir):
    with _palette_bridge(tmp_user_dir, "indexed"):
        result = call_tool("pixelorama_set_palette", {"name": "Warm", "colors": ["#000"]})
    assert result["created"] is True and "every open indexed project" in result["note"]
    assert "not an undo step" not in result["note"]
    assert "part of the palette's undo step" in result["note"] and "pixelorama_undo" in result["note"]


def test_creating_a_global_palette_in_an_indexed_project_notes_no_undo(tmp_user_dir):
    reply = {"name": "G", "width": 1, "height": 1, "scope": "global", "colors": []}
    handlers = {
        "palette.create": lambda _p: reply,
        "project.describe": lambda _p: {**describe_reply(4, 4), "color_mode": "indexed"},
    }
    with FakeBridge(tmp_user_dir, handlers):
        result = call_tool("pixelorama_set_palette", {"name": "G", "colors": ["#000"], "scope": "global"})
    assert "not an undo step" in result["note"]


def test_set_palette_has_no_note_for_rgba(tmp_user_dir):
    with _palette_bridge(tmp_user_dir, "rgba"):
        result = call_tool("pixelorama_set_palette", {"name": "Warm", "colors": ["#000"]})
    assert result["created"] is True and "note" not in result


def test_set_palette_reports_success_when_the_follow_up_read_fails(tmp_user_dir):
    with _palette_bridge(tmp_user_dir, "rgba", describe_fails=True):
        result = call_tool("pixelorama_set_palette", {"name": "Warm", "colors": ["#000"]})
    assert result["created"] is True and "was applied" in result["note"]


def test_extension_errors_come_back_as_tool_errors(tmp_user_dir):
    def refuse(_p: dict[str, Any]) -> dict[str, Any]:
        raise FakeError("UNSUPPORTED", "Global palettes are read-only")

    with FakeBridge(tmp_user_dir, {"palette.create": refuse}):
        text = call_tool_error("pixelorama_set_palette", {"name": "G", "colors": ["#000"], "scope": "global"})
    assert text == "UNSUPPORTED: Global palettes are read-only"


@pytest.mark.parametrize(
    ("selection", "needle"),
    [
        (None, "no selection"),
        ({"active": False, "rect": None}, "no selection"),
        ({"active": True, "rect": [1, 0, 1, 2]}, "selection x=1 y=0 1x2"),
    ],
)
def test_view_text_names_the_selection(tmp_user_dir, selection, needle):
    handlers = read_handlers()
    described = {**describe_reply(2, 2), "selection": selection}
    handlers["project.describe"] = lambda _p: described
    with FakeBridge(tmp_user_dir, handlers):
        _, text = call_tool("pixelorama_view", {})
    assert needle in text


async def _tool_docs() -> dict[str, str]:
    from mcp import Client

    from pixelorama_mcp import server

    async with Client(server.app) as mcp_client:
        return {t.name: t.description or "" for t in (await mcp_client.list_tools()).tools}


def test_tool_docs_explain_selection_indexed_and_global_palettes():
    docs = anyio.run(_tool_docs)
    assert "only changes pixels inside it" in docs["pixelorama_select_region"]
    assert "user's own Pixelorama palette folder" in docs["pixelorama_set_palette"]
    assert "inside the project's .pxo file" in docs["pixelorama_set_palette"]
    assert "recolours the whole picture by index" in docs["pixelorama_set_palette"]
    assert "every open indexed project" in docs["pixelorama_set_palette"]
    assert "not an undo step" in docs["pixelorama_set_palette"]
    assert "part of that palette's undo step" in " ".join(docs["pixelorama_set_palette"].split())
    assert "snaps every pixel" in docs["pixelorama_set_color_mode"]
