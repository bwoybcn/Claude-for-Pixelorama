"""MCP drawing tools: the reply text, extension errors and the tool docs."""

from typing import Any

import anyio
import pytest
from mcp import Client

from conftest import call_tool, call_tool_error
from draw_helpers import Canvas, canvas
from fake_bridge import FakeBridge, FakeError
from pixelorama_mcp import server


# --- the result text -------------------------------------------------------------------


def draw_one(canvas: Canvas, **result: Any) -> str:
    """Draw one pixel while the bridge replies with ``result`` fields."""
    canvas.put_result = {**canvas.put_result, **result}
    return call_tool("pixelorama_draw_pixels", {"rows": ["#"], "legend": {"#": "#000"}})


def test_text_reports_dropped_pixels_outside_the_canvas(canvas):
    text = draw_one(canvas, pixels_changed=4, pixels_outside_canvas=12)
    assert "4 pixels changed" in text and "12 pixels" in text and "outside the canvas" in text


def test_text_reports_selection_blocked_pixels_and_the_override(canvas):
    text = draw_one(canvas, pixels_changed=2, pixels_clipped_by_selection=9)
    assert "9 pixels" in text and "selection" in text and "clip_to_selection=False" in text


def test_text_reports_palette_remapping(canvas):
    text = draw_one(
        canvas,
        pixels_remapped=3,
        remapped=[{"from": "#123456ff", "to": "#112233ff", "count": 3}],
    )
    assert "3 pixels" in text and "palette" in text
    assert "#123456ff" in text and "#112233ff" in text


def test_text_says_plainly_when_nothing_changed(canvas):
    text = draw_one(canvas, pixels_changed=0, bounds=None)
    assert text.startswith("Drew pixels: No pixels changed.") and "Changed area: none" in text


def test_text_explains_a_zero_result_with_the_counts(canvas):
    text = draw_one(canvas, pixels_changed=0, pixels_outside_canvas=5, bounds=None)
    assert "No pixels changed" in text and "5 pixels" in text and "outside the canvas" in text
    text = draw_one(canvas, pixels_changed=0, pixels_clipped_by_selection=5, bounds=None)
    assert "No pixels changed" in text and "selection" in text
    text = draw_one(
        canvas,
        pixels_changed=0,
        pixels_outside_canvas=0,
        pixels_clipped_by_selection=0,
        bounds=None,
    )
    assert "already had that colour" in text


def test_text_singular_and_bounds(canvas):
    text = draw_one(canvas, pixels_changed=1, bounds=[3, 4, 1, 2])
    assert "1 pixel changed" in text and "1 pixels" not in text
    assert "x=3" in text and "y=4" in text and "width=1" in text and "height=2" in text


# --- errors from the extension ---------------------------------------------------------


@pytest.mark.parametrize("code", ["LAYER_LOCKED", "BUSY", "NOT_PIXEL_LAYER", "OUT_OF_RANGE"])
def test_extension_errors_come_back_as_code_and_message(tmp_user_dir, code):
    state = Canvas()
    handlers = state.handlers()

    def refuse(_params: dict[str, Any]) -> dict[str, Any]:
        raise FakeError(code, "Not now.")

    handlers["cel.put_image"] = refuse
    with FakeBridge(tmp_user_dir, handlers):
        message = call_tool_error(
            "pixelorama_draw_pixels", {"rows": ["#"], "legend": {"#": "#000"}}
        )
    assert message == f"{code}: Not now."


def test_drawing_when_pixelorama_is_closed_says_to_launch(tmp_user_dir):
    message = call_tool_error("pixelorama_draw_pixels", {"rows": ["#"], "legend": {"#": "#000"}})
    assert message.startswith("NOT_RUNNING:") and "pixelorama_launch" in message


# --- docstrings are the interface ------------------------------------------------------

DRAWING_TOOLS = [
    "pixelorama_draw_pixels",
    "pixelorama_draw_shape",
    "pixelorama_fill",
    "pixelorama_erase",
    "pixelorama_paste_image",
]


async def _tools() -> dict[str, Any]:
    async with Client(server.app) as mcp_client:
        return {t.name: t for t in (await mcp_client.list_tools()).tools}


@pytest.mark.parametrize("name", DRAWING_TOOLS)
def test_drawing_tool_docs_state_the_shared_rules(name):
    doc = anyio.run(_tools)[name].description
    for needle in (
        "0-based",
        "top left",
        "Ctrl+Z",
        "selection",
        "clip_to_selection=False",
        "force=True",
        "linked",
        "currently has selected",
    ):
        assert needle in doc, f"{name} docs do not mention {needle!r}"


def test_draw_pixels_docs_have_a_worked_example_and_the_translucency_note():
    doc = anyio.run(_tools)["pixelorama_draw_pixels"].description
    assert "rows" in doc and "legend" in doc and '"#"' in doc and "erase_dots" in doc
    assert "translucent" in doc and "256" in doc and "pixelorama_paste_image" in doc


def test_fill_docs_say_the_selection_clips_the_result_not_the_spread():
    doc = anyio.run(_tools)["pixelorama_fill"].description
    assert "tolerance" in doc and "whole" in doc
    assert "region" in doc and "wall" in doc


def test_each_tool_doc_has_a_single_args_section():
    for name, tool in anyio.run(_tools).items():
        assert tool.description.count("Args:") <= 1, name


def test_ellipse_doc_admits_the_tall_narrow_exception():
    doc = anyio.run(_tools)["pixelorama_draw_shape"].description
    assert "narrow" in doc and "sideways" in doc


def test_undo_and_redo_are_listed_with_docs():
    tools = anyio.run(_tools)
    for name in ("pixelorama_undo", "pixelorama_redo"):
        assert len(tools[name].description) > 80


# --- linked cels ---------------------------------------------------------------------


def test_reply_names_linked_frames(canvas):
    canvas.put_result = {**canvas.put_result, "linked_frames": [0, 2, 3]}
    text = call_tool("pixelorama_draw_pixels", {"rows": ["#"], "legend": {"#": "#f00"}})
    assert "linked" in text and "frames 0, 2, 3" in text


def test_reply_quiet_about_unlinked_cel(canvas):
    canvas.put_result = {**canvas.put_result, "linked_frames": []}
    text = call_tool("pixelorama_draw_pixels", {"rows": ["#"], "legend": {"#": "#f00"}})
    assert "linked" not in text
