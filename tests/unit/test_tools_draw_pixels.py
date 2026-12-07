"""MCP pixelorama_draw_pixels: the wire call it makes and what it refuses."""

import pytest

from conftest import call_tool, call_tool_error
from draw_helpers import CLEAR, RED, big_canvas, canvas, patch_of


def test_draw_pixels_sends_mask_patch(canvas):
    call_tool("pixelorama_draw_pixels", {"rows": ["#."], "legend": {"#": "#f00"}, "x": 5, "y": 6})
    m, p = canvas.last
    assert m == "cel.put_image"
    assert (p["x"], p["y"], p["width"], p["height"], p["mode"]) == (5, 6, 2, 1, "mask")
    assert patch_of(p).rgba == bytes(RED) + bytes(CLEAR)
    assert p["undo_name"] == "Claude: draw pixels"
    assert p["clip_to_selection"] is True and p["force"] is False
    assert "frame" not in p and "layer" not in p


def test_draw_pixels_erase_dots_uses_replace(canvas):
    call_tool(
        "pixelorama_draw_pixels",
        {"rows": ["#."], "legend": {"#": "#f00"}, "erase_dots": True},
    )
    _, p = canvas.last
    assert p["mode"] == "replace"
    assert patch_of(p).rgba == bytes(RED) + bytes(CLEAR)


def test_draw_pixels_passes_target_and_flags_through(canvas):
    call_tool(
        "pixelorama_draw_pixels",
        {
            "rows": ["#"],
            "legend": {"#": "#00f"},
            "frame": 2,
            "layer": 1,
            "clip_to_selection": False,
            "force": True,
        },
    )
    _, p = canvas.last
    assert (p["frame"], p["layer"], p["clip_to_selection"], p["force"]) == (2, 1, False, True)


def test_draw_pixels_translucent_legend_colour_is_sent_exactly(canvas):
    call_tool("pixelorama_draw_pixels", {"rows": ["#"], "legend": {"#": "#11223380"}})
    assert patch_of(canvas.last[1]).rgba == bytes([0x11, 0x22, 0x33, 0x80])


def test_draw_pixels_bad_grid_is_tool_error(canvas):
    message = call_tool_error(
        "pixelorama_draw_pixels", {"rows": ["##", "#"], "legend": {"#": "#000"}}
    )
    assert message.startswith("BAD_PARAMS:") and "row 1" in message
    assert canvas.calls == []


def test_draw_pixels_character_missing_from_legend_names_row_and_column(canvas):
    message = call_tool_error("pixelorama_draw_pixels", {"rows": ["#?"], "legend": {"#": "#000"}})
    assert "row 0, column 1" in message and canvas.calls == []


def test_draw_pixels_bad_colour_names_the_text_and_sends_nothing(canvas):
    message = call_tool_error("pixelorama_draw_pixels", {"rows": ["#"], "legend": {"#": "red"}})
    assert message.startswith("BAD_PARAMS:") and "'red'" in message
    assert canvas.calls == []


@pytest.mark.parametrize("rows", [["#" * 257], ["#"] * 257])
def test_draw_pixels_refuses_more_than_256_a_side(canvas, rows):
    message = call_tool_error("pixelorama_draw_pixels", {"rows": rows, "legend": {"#": "#000"}})
    assert message.startswith("BAD_PARAMS:") and "pixelorama_paste_image" in message
    assert canvas.calls == []


def test_draw_pixels_accepts_exactly_256_by_256(canvas):
    text = call_tool(
        "pixelorama_draw_pixels", {"rows": ["#" * 256] * 256, "legend": {"#": "#000"}}
    )
    assert (canvas.last[1]["width"], canvas.last[1]["height"]) == (8, 8)  # cropped to the canvas
    assert f"{256 * 256 - 64} pixels fell outside the canvas" in text


def test_draw_pixels_returns_the_result_text(canvas):
    canvas.put_result = {**canvas.put_result, "pixels_changed": 7, "bounds": [5, 6, 2, 3]}
    text = call_tool("pixelorama_draw_pixels", {"rows": ["#"], "legend": {"#": "#000"}})
    assert "7 pixels changed" in text and "x=5" in text and "y=6" in text


# --- transparent legend colours -----------------------------------------------------


@pytest.mark.parametrize("erase_dots", [False, True])
@pytest.mark.parametrize("colour", ["#00000000", "#ff000000"])
def test_draw_pixels_rejects_a_transparent_legend_colour_in_both_modes(canvas, erase_dots, colour):
    message = call_tool_error(
        "pixelorama_draw_pixels",
        {"rows": ["#x"], "legend": {"#": "#f00", "x": colour}, "erase_dots": erase_dots},
    )
    assert message.startswith("BAD_PARAMS:") and "'x'" in message
    assert "erase_dots=True" in message and "pixelorama_erase" in message
    assert canvas.calls == []


# --- cropping to the canvas and the pixel budget --------------------------------------


def test_draw_pixels_partly_off_canvas_is_cropped_and_counted(canvas):
    text = call_tool(
        "pixelorama_draw_pixels",
        {"rows": ["#.", ".#"], "legend": {"#": "#f00"}, "x": 7, "y": -1},
    )
    p = canvas.last[1]
    assert (p["x"], p["y"], p["width"], p["height"]) == (7, 0, 1, 1)
    assert patch_of(p).rgba == bytes(CLEAR)  # the one pixel left inside is a "."
    assert "3 pixels fell outside the canvas" in text


def test_draw_pixels_wholly_off_canvas_sends_nothing(canvas):
    text = call_tool(
        "pixelorama_draw_pixels", {"rows": ["##"], "legend": {"#": "#f00"}, "x": 50, "y": 50}
    )
    assert "cel.put_image" not in canvas.methods()
    assert "No pixels changed" in text and "2 pixels fell outside the canvas" in text


def test_draw_pixels_at_the_budget_edge_on_a_big_canvas_is_fine(big_canvas):
    call_tool("pixelorama_draw_pixels", {"rows": ["#" * 256] * 256, "legend": {"#": "#000"}})
    assert (big_canvas.last[1]["width"], big_canvas.last[1]["height"]) == (256, 256)
