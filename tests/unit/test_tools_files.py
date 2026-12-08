"""MCP project and file tools: wire calls, early refusals, timeouts, docstrings; and the
read-after-write and view size-budget rules."""

from typing import Any

import anyio
import pytest
from conftest import call_tool, call_tool_error, describe_reply, image_reply
from fake_bridge import FakeBridge, FakeError
from mcp import Client

from pixelorama_mcp import server
from pixelorama_mcp.tools import files
from pixelorama_mcp.tools.files import FILE_TIMEOUT

ABS = "C:/art"


@pytest.mark.parametrize(
    ("tool", "args", "wire"),
    [
        ("pixelorama_new_project", {"width": 16, "height": 8}, ("project.new", {"width": 16, "height": 8})),
        (
            "pixelorama_new_project",
            {"width": 1, "height": 8192, "name": "hero", "fill_color": "#fff"},
            ("project.new", {"width": 1, "height": 8192, "name": "hero", "fill_color": "#fff"}),
        ),
        ("pixelorama_open_file", {"path": f"{ABS}/a.pxo"}, ("project.open", {"path": f"{ABS}/a.pxo"})),
        ("pixelorama_open_file", {"path": f"{ABS}/A.PNG"}, ("project.open", {"path": f"{ABS}/A.PNG"})),
        ("pixelorama_open_file", {"path": f"{ABS}/a.jpeg"}, ("project.open", {"path": f"{ABS}/a.jpeg"})),
        ("pixelorama_save_project", {}, ("project.save", {})),
        ("pixelorama_save_project", {"path": f"{ABS}/a.pxo"}, ("project.save", {"path": f"{ABS}/a.pxo"})),
        (
            "pixelorama_save_project",
            {"path": f"{ABS}/a.pxo", "overwrite": True},
            ("project.save", {"path": f"{ABS}/a.pxo", "overwrite": True}),
        ),
        ("pixelorama_switch_project", {"project_id": "77"}, ("project.switch", {"project_id": "77"})),
        ("pixelorama_switch_project", {"index": 0}, ("project.switch", {"index": 0})),
        ("pixelorama_close_project", {}, ("project.close", {})),
        (
            "pixelorama_close_project",
            {"discard_unsaved": True, "project_id": "7"},
            ("project.close", {"discard_unsaved": True, "project_id": "7"}),
        ),
        (
            "pixelorama_export",
            {"kind": "frame", "path": f"{ABS}/f.png"},
            ("export.run", {"kind": "frame", "path": f"{ABS}/f.png"}),
        ),
        (
            "pixelorama_export",
            {"kind": "frame", "path": f"{ABS}/f.png", "frame": 2, "scale": 4, "overwrite": True},
            ("export.run", {"kind": "frame", "path": f"{ABS}/f.png", "frame": 2, "scale": 4, "overwrite": True}),
        ),
        (
            "pixelorama_export",
            {"kind": "spritesheet", "path": f"{ABS}/s.png", "columns": 3},
            ("export.run", {"kind": "spritesheet", "path": f"{ABS}/s.png", "columns": 3}),
        ),
        (
            "pixelorama_export",
            {"kind": "animation", "path": f"{ABS}/a.gif", "scale": 16},
            ("export.run", {"kind": "animation", "path": f"{ABS}/a.gif", "scale": 16}),
        ),
        (
            "pixelorama_export",
            {"kind": "animation", "path": f"{ABS}/a.apng"},
            ("export.run", {"kind": "animation", "path": f"{ABS}/a.apng"}),
        ),
        (
            "pixelorama_export",
            {"kind": "frames", "path": f"{ABS}/walk.png"},
            ("export.run", {"kind": "frames", "path": f"{ABS}/walk.png"}),
        ),
    ],
)
def test_tool_sends_one_command(fake_recording, tool, args, wire):
    _, calls = fake_recording
    call_tool(tool, args)
    assert calls == [wire]


@pytest.mark.parametrize(
    ("tool", "args", "code", "says"),
    [
        ("pixelorama_new_project", {"width": 0, "height": 8}, "BAD_PARAMS", "1 to 8192"),
        ("pixelorama_new_project", {"width": 8, "height": 8193}, "BAD_PARAMS", "1 to 8192"),
        ("pixelorama_open_file", {"path": "a.pxo"}, "BAD_PARAMS", "absolute"),
        ("pixelorama_open_file", {"path": ""}, "BAD_PARAMS", "absolute"),
        ("pixelorama_open_file", {"path": f"{ABS}/notes.txt"}, "UNSUPPORTED", ".pxo"),
        ("pixelorama_save_project", {"path": "a.pxo"}, "BAD_PARAMS", "absolute"),
        ("pixelorama_save_project", {"path": f"{ABS}/a.png"}, "BAD_PARAMS", ".pxo"),
        ("pixelorama_save_project", {"path": f"{ABS}/a.PXO"}, "BAD_PARAMS", "lowercase"),
        ("pixelorama_switch_project", {}, "BAD_PARAMS", "exactly one"),
        ("pixelorama_switch_project", {"project_id": "1", "index": 0}, "BAD_PARAMS", "exactly one"),
        ("pixelorama_export", {"kind": "frame", "path": "f.png"}, "BAD_PARAMS", "absolute"),
        ("pixelorama_export", {"kind": "frame", "path": f"{ABS}/f.gif"}, "BAD_PARAMS", ".png"),
        ("pixelorama_export", {"kind": "animation", "path": f"{ABS}/a.png"}, "BAD_PARAMS", ".gif"),
        ("pixelorama_export", {"kind": "frame", "path": f"{ABS}/f.png", "scale": 0}, "BAD_PARAMS", "1 to 16"),
        ("pixelorama_export", {"kind": "frame", "path": f"{ABS}/f.png", "scale": 17}, "BAD_PARAMS", "1 to 16"),
    ],
)
def test_bad_arguments_are_refused_before_sending(fake_recording, tool, args, code, says):
    _, calls = fake_recording
    text = call_tool_error(tool, args)
    assert text.startswith(f"{code}: ") and says in text, text
    assert calls == []


def test_schema_refuses_an_unknown_export_kind(fake_recording):
    _, calls = fake_recording
    call_tool_error("pixelorama_export", {"kind": "movie", "path": f"{ABS}/a.png"})
    assert calls == []


@pytest.mark.parametrize(
    ("tool", "args", "method", "timeout"),
    [
        ("pixelorama_save_project", {}, "project.save", FILE_TIMEOUT),
        ("pixelorama_export", {"kind": "frame", "path": f"{ABS}/f.png"}, "export.run", FILE_TIMEOUT),
        ("pixelorama_open_file", {"path": f"{ABS}/a.pxo"}, "project.open", FILE_TIMEOUT),
        ("pixelorama_new_project", {"width": 1, "height": 1}, "project.new", None),
    ],
)
def test_save_and_export_wait_longer(monkeypatch, tool, args, method, timeout):
    seen: list[tuple[str, Any]] = []

    def fake_call(name: str, params: dict | None = None, timeout: float | None = None) -> dict:
        seen.append((name, timeout))
        return {}

    monkeypatch.setattr(server.client, "call", fake_call)
    call_tool(tool, args)
    assert seen == [(method, timeout)]
    assert FILE_TIMEOUT == 120.0


def test_extension_refusals_come_back_as_text(tmp_user_dir):
    def exists(_params: dict[str, Any]) -> dict[str, Any]:
        raise FakeError("FILE_EXISTS", "'C:/art/a.pxo' already exists. Pass overwrite to replace it.")

    def unsaved(_params: dict[str, Any]) -> dict[str, Any]:
        raise FakeError("UNSAVED_CHANGES", "'hero' has unsaved changes.", {"projects": ["hero"]})

    with FakeBridge(tmp_user_dir, {"project.save": exists, "project.close": unsaved}):
        assert call_tool_error("pixelorama_save_project", {"path": f"{ABS}/a.pxo"}).startswith("FILE_EXISTS: ")
        assert call_tool_error("pixelorama_close_project", {}) == "UNSAVED_CHANGES: 'hero' has unsaved changes."


def test_results_are_passed_through(tmp_user_dir):
    summary = {"id": "5", "index": 1, "name": "hero", "width": 8, "height": 8, "has_changed": False, "save_path": ""}
    with FakeBridge(tmp_user_dir, {"project.new": lambda _p: summary}):
        assert call_tool("pixelorama_new_project", {"width": 8, "height": 8}) == summary


async def _tools() -> dict[str, Any]:
    async with Client(server.app) as mcp_client:
        return {t.name: t for t in (await mcp_client.list_tools()).tools}


def test_docstrings_state_the_rules():
    tools = anyio.run(_tools)
    for name in ("pixelorama_save_project", "pixelorama_export"):
        doc = tools[name].description
        assert "Overwrite rule" in doc and "FILE_EXISTS" in doc and "Absolute" in doc, name
    assert "Unsaved-changes rule" in tools["pixelorama_close_project"].description
    assert "Absolute" in tools["pixelorama_open_file"].description
    assert "8192" in tools["pixelorama_new_project"].description
    export = tools["pixelorama_export"].description
    assert "1 to 16" in export and "16384" in export
    assert str(files.MAX_EXPORT_IMAGE_PIXELS) in export and str(files.MAX_FRAMES_EXPORT_PIXELS) in export
    assert "16777216" in export and "134217728" in export and "unresponsive" in export
    assert "2097152" in export and "per frame" in export
    assert ".PXO" in tools["pixelorama_save_project"].description
    open_doc = tools["pixelorama_open_file"].description
    assert "Nothing is ever written" not in open_doc and "recent" in open_doc


# --- read-after-write: a failed refresh does not hide an applied change ---------------------


def test_structure_tool_reports_the_change_when_the_refresh_fails(tmp_user_dir):
    def describe(_params: dict[str, Any]) -> dict[str, Any]:
        raise FakeError("INTERNAL", "describe broke")

    with FakeBridge(tmp_user_dir, {"layer.add": lambda _p: {"index": 1}, "frame.add": lambda _p: {"index": 2}, "project.describe": describe}):
        layer = call_tool("pixelorama_add_layer", {})
        frame = call_tool("pixelorama_add_frame", {})
    assert layer["index"] == 1 and "was applied" in layer["note"] and "Do not repeat" in layer["note"]
    assert frame["index"] == 2 and "was applied" in frame["note"]


def test_select_cel_reports_the_move_when_the_refresh_fails(tmp_user_dir):
    def describe(_params: dict[str, Any]) -> dict[str, Any]:
        raise FakeError("INTERNAL", "describe broke")

    moved = {"current_frame": 1, "current_layer": 0}
    with FakeBridge(tmp_user_dir, {"cel.select": lambda _p: moved, "project.describe": describe}):
        result = call_tool("pixelorama_select_cel", {"frame": 1})
    assert result["current_frame"] == 1 and "was applied" in result["note"] and "Do not repeat" in result["note"]


# --- view: areas over the read budget are refused with advice -------------------------------


def test_view_refuses_an_area_over_the_read_budget(tmp_user_dir):
    handlers = {
        "project.describe": lambda _p: describe_reply(2100, 2100),
        "frame.get_image": lambda _p: image_reply(1, 1, bytes(4)),
    }
    with FakeBridge(tmp_user_dir, handlers):
        text = call_tool_error("pixelorama_view", {})
        assert text.startswith("BAD_PARAMS: ") and "2100x2100" in text and "2048x2048" in text
        assert "2049x2048" in call_tool_error("pixelorama_view", {"region": [0, 0, 2049, 2048]})
        call_tool("pixelorama_view", {"region": [100, 100, 4000, 4000], "scale": 1})  # 2000x2000 after clipping
