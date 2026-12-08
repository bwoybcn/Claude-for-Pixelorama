"""MCP pixelorama_fill: reading the cel, the flood, the region and what it writes."""

import pytest
from conftest import call_tool, call_tool_error, image_reply
from draw_helpers import BLACK, CLEAR, RED, Canvas, opaque_positions, patch_of
from fake_bridge import FakeBridge


def boxed(canvas: Canvas) -> None:
    """A closed 3x3 black outline at (2,2)-(4,4): one empty pixel inside, at (3,3)."""
    for x in range(2, 5):
        for y in range(2, 5):
            if (x, y) != (3, 3):
                canvas.set(x, y, BLACK)


def test_fill_reads_the_whole_cel_then_writes_only_the_filled_bounding_box(canvas):
    boxed(canvas)
    call_tool("pixelorama_fill", {"x": 3, "y": 3, "color": "#f00", "frame": 1, "layer": 0})
    assert canvas.methods() == ["project.describe", "cel.get_image", "cel.put_image"]
    assert canvas.calls[1][1] == {"frame": 1, "layer": 0}  # no rect: the whole cel
    p = canvas.last[1]
    assert (p["x"], p["y"], p["width"], p["height"], p["mode"]) == (3, 3, 1, 1, "mask")
    assert patch_of(p).rgba == bytes(RED)
    assert p["undo_name"] == "Claude: fill"
    assert (p["frame"], p["layer"]) == (1, 0)


def test_fill_outside_the_box_sends_the_bounding_box_of_what_was_filled(canvas):
    boxed(canvas)
    call_tool("pixelorama_fill", {"x": 0, "y": 0, "color": "#f00"})
    p = canvas.last[1]
    assert (p["x"], p["y"], p["width"], p["height"]) == (0, 0, 8, 8)
    assert (3, 3) not in opaque_positions(p) and (2, 2) not in opaque_positions(p)
    assert len(opaque_positions(p)) == 64 - 9  # everything but the outline and its inside


def test_fill_tolerance_decides_what_counts_as_the_same_colour(canvas):
    canvas.fill_all((100, 100, 100, 255))
    canvas.set(1, 0, (110, 100, 100, 255))
    call_tool("pixelorama_fill", {"x": 0, "y": 0, "color": "#f00"})
    assert len(opaque_positions(canvas.last[1])) == 63
    call_tool("pixelorama_fill", {"x": 0, "y": 0, "color": "#f00", "tolerance": 10})
    assert len(opaque_positions(canvas.last[1])) == 64


def test_fill_with_a_translucent_colour_uses_mask(canvas):
    call_tool("pixelorama_fill", {"x": 0, "y": 0, "color": "#ff000080"})
    p = canvas.last[1]
    assert p["mode"] == "mask" and patch_of(p).rgba[:4] == bytes([255, 0, 0, 128])


def test_fill_with_a_transparent_colour_erases_with_an_opaque_marker(canvas):
    canvas.fill_all(RED)
    canvas.set(7, 7, BLACK)
    call_tool("pixelorama_fill", {"x": 0, "y": 0, "color": "#00000000"})
    p = canvas.last[1]
    assert p["mode"] == "erase"
    assert len(opaque_positions(p)) == 63 and (7, 7) not in opaque_positions(p)


def test_fill_erase_marker_still_works_when_the_start_pixel_is_opaque_black(canvas):
    canvas.fill_all(BLACK)
    call_tool("pixelorama_fill", {"x": 0, "y": 0, "color": "#00000000"})
    p = canvas.last[1]
    assert p["mode"] == "erase" and len(opaque_positions(p)) == 64


def test_fill_transparent_on_transparent_changes_nothing_and_writes_nothing(canvas):
    text = call_tool("pixelorama_fill", {"x": 0, "y": 0, "color": "#00000000"})
    assert canvas.methods() == ["project.describe", "cel.get_image"]
    assert "0 pixels changed" in text


def test_fill_with_the_colour_already_there_writes_nothing(canvas):
    canvas.fill_all(RED)
    text = call_tool("pixelorama_fill", {"x": 4, "y": 4, "color": "#f00"})
    assert "cel.put_image" not in canvas.methods()
    assert "0 pixels changed" in text and "already" in text


@pytest.mark.parametrize("point", [(8, 0), (0, 8), (-1, 0), (0, -1)])
def test_fill_start_outside_the_canvas_is_bad_params(canvas, point):
    message = call_tool_error("pixelorama_fill", {"x": point[0], "y": point[1], "color": "#f00"})
    assert message.startswith("BAD_PARAMS:") and "outside" in message
    assert "cel.put_image" not in canvas.methods()


@pytest.mark.parametrize("tolerance", [-1, 256])
def test_fill_tolerance_must_be_0_to_255(canvas, tolerance):
    message = call_tool_error(
        "pixelorama_fill", {"x": 0, "y": 0, "color": "#f00", "tolerance": tolerance}
    )
    assert message.startswith("BAD_PARAMS:") and "255" in message
    assert canvas.calls == []


def test_fill_bad_colour_sends_nothing(canvas):
    message = call_tool_error("pixelorama_fill", {"x": 0, "y": 0, "color": "#12"})
    assert message.startswith("BAD_PARAMS:") and "'#12'" in message
    assert canvas.calls == []


def test_fill_passes_flags_through(canvas):
    call_tool(
        "pixelorama_fill",
        {"x": 0, "y": 0, "color": "#f00", "clip_to_selection": False, "force": True},
    )
    p = canvas.last[1]
    assert p["clip_to_selection"] is False and p["force"] is True


def test_fill_text_reports_what_the_write_reported(canvas):
    canvas.put_result = {**canvas.put_result, "pixels_changed": 60, "pixels_clipped_by_selection": 4}
    text = call_tool("pixelorama_fill", {"x": 0, "y": 0, "color": "#f00"})
    assert "60 pixels changed" in text and "4 pixels" in text and "selection" in text


# --- fill with a region ------------------------------------------------------------


def test_fill_refuses_a_canvas_over_a_million_pixels_without_a_region(big_canvas):
    message = call_tool_error("pixelorama_fill", {"x": 5, "y": 5, "color": "#f00"})
    assert message.startswith("BAD_PARAMS:") and "region" in message and "1024" in message
    assert big_canvas.methods() == ["project.describe"]


def test_fill_region_reads_only_that_rectangle_and_treats_its_edges_as_walls(canvas):
    call_tool("pixelorama_fill", {"x": 3, "y": 3, "color": "#f00", "region": [2, 2, 3, 3]})
    assert canvas.calls[1] == ("cel.get_image", {"rect": [2, 2, 3, 3]})
    p = canvas.last[1]
    assert (p["x"], p["y"], p["width"], p["height"]) == (2, 2, 3, 3)
    assert len(opaque_positions(p)) == 9


def test_fill_region_on_a_big_canvas_works(big_canvas):
    call_tool("pixelorama_fill", {"x": 100, "y": 100, "color": "#f00", "region": [90, 90, 40, 30]})
    p = big_canvas.last[1]
    assert (p["x"], p["y"], p["width"], p["height"]) == (90, 90, 40, 30)


def test_fill_region_is_intersected_with_the_canvas(canvas):
    call_tool("pixelorama_fill", {"x": 1, "y": 1, "color": "#f00", "region": [-5, -5, 10, 10]})
    assert canvas.calls[1][1]["rect"] == [0, 0, 5, 5]
    p = canvas.last[1]
    assert (p["x"], p["y"], p["width"], p["height"]) == (0, 0, 5, 5)


def test_fill_region_must_contain_the_start_point(canvas):
    message = call_tool_error(
        "pixelorama_fill", {"x": 6, "y": 6, "color": "#f00", "region": [0, 0, 3, 3]}
    )
    assert message.startswith("BAD_PARAMS:") and "region" in message
    assert "cel.put_image" not in canvas.methods() and "cel.get_image" not in canvas.methods()


def test_fill_region_wholly_off_canvas_is_bad_params(canvas):
    message = call_tool_error(
        "pixelorama_fill", {"x": 1, "y": 1, "color": "#f00", "region": [20, 20, 3, 3]}
    )
    assert message.startswith("BAD_PARAMS:")


def test_fill_region_over_a_million_pixels_is_bad_params(big_canvas):
    message = call_tool_error(
        "pixelorama_fill", {"x": 5, "y": 5, "color": "#f00", "region": [0, 0, 1025, 1024]}
    )
    assert message.startswith("BAD_PARAMS:") and "1024" in message
    assert "cel.get_image" not in big_canvas.methods()


@pytest.mark.parametrize("region", [[1, 2, 3], [0, 0, 0, 2]])
def test_fill_bad_region_shape_is_bad_params(canvas, region):
    message = call_tool_error(
        "pixelorama_fill", {"x": 1, "y": 1, "color": "#f00", "region": region}
    )
    assert message.startswith("BAD_PARAMS:") and canvas.calls == []


def test_fill_uses_the_origin_the_read_reply_gives(tmp_user_dir):
    state = Canvas()
    handlers = state.handlers()
    handlers["cel.get_image"] = lambda _p: image_reply(4, 4, bytes(CLEAR) * 16, x=2, y=2)
    with FakeBridge(tmp_user_dir, handlers):
        call_tool("pixelorama_fill", {"x": 3, "y": 3, "color": "#f00", "region": [2, 2, 4, 4]})
    p = state.puts[0]
    assert (p["x"], p["y"], p["width"], p["height"]) == (2, 2, 4, 4)
    assert opaque_positions(p) == {(x, y) for x in range(2, 6) for y in range(2, 6)}
