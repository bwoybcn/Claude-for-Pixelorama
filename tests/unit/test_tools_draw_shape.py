"""MCP pixelorama_draw_shape: the wire calls it makes and what it refuses."""

import pytest

from conftest import call_tool, call_tool_error
from draw_helpers import big_canvas, canvas, opaque_positions, patch_of
from pixelorama_mcp import raster


def test_shape_rect_normalises_corners(canvas):
    call_tool(
        "pixelorama_draw_shape",
        {"shape": "rect", "x": 5, "y": 5, "x2": 2, "y2": 3, "color": "#f00"},
    )
    p = canvas.last[1]
    assert (p["x"], p["y"], p["width"], p["height"], p["mode"]) == (2, 3, 4, 3, "mask")
    assert p["undo_name"] == "Claude: draw rectangle"


def test_shape_rect_corners_in_the_other_order_give_the_same_box(canvas):
    call_tool(
        "pixelorama_draw_shape",
        {"shape": "rect", "x": 2, "y": 3, "x2": 5, "y2": 5, "color": "#f00"},
    )
    p = canvas.last[1]
    assert (p["x"], p["y"], p["width"], p["height"]) == (2, 3, 4, 3)


def test_shape_rect_outline_and_filled_pixel_counts(canvas):
    args = {"shape": "rect", "x": 0, "y": 0, "x2": 3, "y2": 2, "color": "#f00"}
    call_tool("pixelorama_draw_shape", args)
    assert len(opaque_positions(canvas.last[1])) == 10  # 4x3 minus the 2 interior pixels
    call_tool("pixelorama_draw_shape", {**args, "filled": True})
    assert len(opaque_positions(canvas.last[1])) == 12


def test_shape_line_uses_the_endpoints_inclusive(canvas):
    call_tool(
        "pixelorama_draw_shape",
        {"shape": "line", "x": 3, "y": 3, "x2": 0, "y2": 0, "color": "#0f0"},
    )
    p = canvas.last[1]
    assert (p["x"], p["y"], p["width"], p["height"]) == (0, 0, 4, 4)
    assert opaque_positions(p) == {(0, 0), (1, 1), (2, 2), (3, 3)}
    assert p["undo_name"] == "Claude: draw line"


def test_shape_line_ignores_filled(canvas):
    args = {"shape": "line", "x": 0, "y": 0, "x2": 4, "y2": 2, "color": "#0f0"}
    call_tool("pixelorama_draw_shape", args)
    first = canvas.last[1]
    call_tool("pixelorama_draw_shape", {**args, "filled": True})
    assert canvas.last[1] == first


@pytest.mark.parametrize("filled", [False, True])
def test_shape_ellipse_matches_raster_for_the_same_box(canvas, filled):
    call_tool(
        "pixelorama_draw_shape",
        {"shape": "ellipse", "x": 6, "y": 2, "x2": 1, "y2": 5, "color": "#f00", "filled": filled},
    )
    p = canvas.last[1]
    assert opaque_positions(p) == set(raster.ellipse(1, 2, 6, 4, filled))
    assert p["undo_name"] == "Claude: draw ellipse"


def test_transparent_colour_erases(canvas):
    call_tool(
        "pixelorama_draw_shape",
        {"shape": "rect", "x": 0, "y": 0, "x2": 2, "y2": 2, "color": "#00000000", "filled": True},
    )
    p = canvas.last[1]
    assert p["mode"] == "erase"
    assert all(patch_of(p).rgba[i + 3] == 255 for i in range(0, 9 * 4, 4))  # opaque marker


def test_translucent_colour_is_drawn_in_mask_mode_exactly(canvas):
    call_tool(
        "pixelorama_draw_shape",
        {"shape": "line", "x": 0, "y": 0, "x2": 0, "y2": 0, "color": "#ff000040"},
    )
    p = canvas.last[1]
    assert p["mode"] == "mask" and patch_of(p).rgba == bytes([255, 0, 0, 0x40])


def test_shape_wholly_outside_the_canvas_sends_nothing_and_says_why(canvas):
    text = call_tool(
        "pixelorama_draw_shape",
        {"shape": "rect", "x": -9, "y": -9, "x2": -5, "y2": -5, "color": "#f00"},
    )
    assert "cel.put_image" not in canvas.methods()
    assert "No pixels changed" in text and "25 pixels fell outside the canvas" in text


def test_shape_partly_outside_is_cropped_to_the_canvas_and_counts_the_rest(canvas):
    text = call_tool(
        "pixelorama_draw_shape",
        {"shape": "rect", "x": -3, "y": -3, "x2": 2, "y2": 2, "color": "#f00", "filled": True},
    )
    p = canvas.last[1]
    assert (p["x"], p["y"], p["width"], p["height"]) == (0, 0, 3, 3)
    assert "27 pixels fell outside the canvas" in text


def test_shape_that_fills_a_huge_canvas_box_is_refused_not_sent(big_canvas):
    message = call_tool_error(
        "pixelorama_draw_shape",
        {"shape": "line", "x": 0, "y": 0, "x2": 2099, "y2": 2099, "color": "#f00"},
    )
    assert message.startswith("BAD_PARAMS:") and "1024x1024" in message
    assert "cel.put_image" not in big_canvas.methods()


@pytest.mark.parametrize("shape", ["line", "rect", "ellipse"])
def test_shape_over_4096_a_side_is_refused_before_computing(canvas, shape):
    message = call_tool_error(
        "pixelorama_draw_shape",
        {"shape": shape, "x": 0, "y": 0, "x2": 4096, "y2": 3, "color": "#f00"},
    )
    assert message.startswith("BAD_PARAMS:") and "4096" in message
    assert canvas.calls == []


def test_shape_bad_colour_sends_nothing(canvas):
    message = call_tool_error(
        "pixelorama_draw_shape",
        {"shape": "line", "x": 0, "y": 0, "x2": 1, "y2": 1, "color": "reddish"},
    )
    assert message.startswith("BAD_PARAMS:") and "'reddish'" in message
    assert canvas.calls == []


def test_shape_unknown_name_is_a_tool_error(canvas):
    call_tool_error(
        "pixelorama_draw_shape",
        {"shape": "star", "x": 0, "y": 0, "x2": 1, "y2": 1, "color": "#f00"},
    )
    assert canvas.calls == []


def test_shape_passes_target_and_flags_through(canvas):
    call_tool(
        "pixelorama_draw_shape",
        {
            "shape": "line",
            "x": 0,
            "y": 0,
            "x2": 1,
            "y2": 1,
            "color": "#f00",
            "frame": 1,
            "layer": 2,
            "clip_to_selection": False,
            "force": True,
        },
    )
    p = canvas.last[1]
    assert (p["frame"], p["layer"], p["clip_to_selection"], p["force"]) == (1, 2, False, True)
