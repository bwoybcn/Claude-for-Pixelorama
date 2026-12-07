"""MCP pixelorama_erase, pixelorama_paste_image, undo and redo: their wire calls."""

from pathlib import Path

import pytest
from PIL import Image

from conftest import call_tool, call_tool_error
from draw_helpers import RED, big_canvas, canvas, opaque_positions, patch_of


# --- erase -----------------------------------------------------------------------------


def test_erase_without_a_region_clears_the_whole_canvas_sized_area(canvas):
    call_tool("pixelorama_erase", {})
    p = canvas.last[1]
    assert (p["x"], p["y"], p["width"], p["height"], p["mode"]) == (0, 0, 8, 8, "erase")
    assert len(opaque_positions(p)) == 64
    assert p["undo_name"] == "Claude: erase"


def test_erase_region_sends_an_opaque_marker_of_that_size(canvas):
    call_tool("pixelorama_erase", {"region": [2, 3, 4, 2], "frame": 0, "layer": 1})
    p = canvas.last[1]
    assert (p["x"], p["y"], p["width"], p["height"], p["mode"]) == (2, 3, 4, 2, "erase")
    assert len(opaque_positions(p)) == 8 and (p["frame"], p["layer"]) == (0, 1)
    assert canvas.methods() == ["project.describe", "cel.put_image"]


@pytest.mark.parametrize("region", [[1, 2, 3], [0, 0, 0, 2], [0, 0, 2, -1]])
def test_erase_rejects_a_bad_region(canvas, region):
    assert call_tool_error("pixelorama_erase", {"region": region}).startswith("BAD_PARAMS:")
    assert "cel.put_image" not in canvas.methods()


def test_erase_passes_flags_through(canvas):
    call_tool("pixelorama_erase", {"clip_to_selection": False, "force": True})
    p = canvas.last[1]
    assert p["clip_to_selection"] is False and p["force"] is True


def test_erase_with_a_huge_region_sends_only_the_canvas_part_and_counts_the_rest(canvas):
    text = call_tool("pixelorama_erase", {"region": [0, 0, 4096, 4096]})
    p = canvas.last[1]
    assert (p["x"], p["y"], p["width"], p["height"]) == (0, 0, 8, 8)
    assert f"{4096 * 4096 - 64} pixels fell outside the canvas" in text


def test_erase_region_wholly_off_canvas_sends_nothing(canvas):
    text = call_tool("pixelorama_erase", {"region": [20, 20, 3, 3]})
    assert "cel.put_image" not in canvas.methods()
    assert "9 pixels fell outside the canvas" in text


def test_erase_whole_cel_of_an_over_budget_canvas_asks_for_a_region(big_canvas):
    message = call_tool_error("pixelorama_erase", {})
    assert message.startswith("BAD_PARAMS:") and "1024x1024" in message and "region" in message
    assert "cel.put_image" not in big_canvas.methods()


def test_erase_a_region_of_an_over_budget_canvas_works(big_canvas):
    call_tool("pixelorama_erase", {"region": [10, 10, 500, 500]})
    p = big_canvas.last[1]
    assert (p["x"], p["y"], p["width"], p["height"]) == (10, 10, 500, 500)


# --- paste_image -----------------------------------------------------------------------


def write_png(path: Path, width: int, height: int, color: tuple[int, int, int, int]) -> Path:
    """Write a solid PNG and return its path."""
    Image.new("RGBA", (width, height), color).save(path, format="PNG")
    return path


def test_paste_rejects_relative_path(canvas):
    message = call_tool_error("pixelorama_paste_image", {"path": "a.png"})
    assert "BAD_PARAMS" in message and "absolute" in message
    assert canvas.calls == []


def test_paste_sends_the_pixels_with_blend_by_default(canvas, tmp_path):
    path = write_png(tmp_path / "s.png", 3, 2, (10, 20, 30, 255))
    call_tool("pixelorama_paste_image", {"path": str(path), "x": 4, "y": 5})
    p = canvas.last[1]
    assert (p["x"], p["y"], p["width"], p["height"], p["mode"]) == (4, 5, 3, 2, "blend")
    assert patch_of(p).rgba == bytes([10, 20, 30, 255]) * 6
    assert p["undo_name"] == "Claude: paste image"


@pytest.mark.parametrize("mode", ["blend", "replace", "mask"])
def test_paste_passes_the_mode_through(canvas, tmp_path, mode):
    path = write_png(tmp_path / "s.png", 1, 1, RED)
    call_tool("pixelorama_paste_image", {"path": str(path), "mode": mode})
    assert canvas.last[1]["mode"] == mode


def test_paste_rejects_an_unknown_mode(canvas, tmp_path):
    path = write_png(tmp_path / "s.png", 1, 1, RED)
    call_tool_error("pixelorama_paste_image", {"path": str(path), "mode": "erase"})
    assert canvas.calls == []


def test_paste_missing_file_is_io_error(canvas, tmp_path):
    message = call_tool_error("pixelorama_paste_image", {"path": str(tmp_path / "nope.png")})
    assert message.startswith("IO_ERROR:") and "nope.png" in message
    assert canvas.calls == []


def test_paste_a_folder_is_io_error(canvas, tmp_path):
    assert call_tool_error("pixelorama_paste_image", {"path": str(tmp_path)}).startswith("IO_ERROR:")


def test_paste_a_file_that_is_not_an_image_is_io_error_with_the_reason(canvas, tmp_path):
    path = tmp_path / "fake.png"
    path.write_text("this is not a picture", encoding="utf-8")
    message = call_tool_error("pixelorama_paste_image", {"path": str(path)})
    assert message.startswith("IO_ERROR:") and "fake.png" in message and len(message) > 40
    assert canvas.calls == []


def test_paste_a_jpeg_is_refused_as_not_a_png(canvas, tmp_path):
    path = tmp_path / "photo.png"
    Image.new("RGB", (2, 2), (1, 2, 3)).save(path, format="JPEG")
    message = call_tool_error("pixelorama_paste_image", {"path": str(path)})
    assert message.startswith("IO_ERROR:") and "PNG" in message and "JPEG" in message


def test_paste_over_4096_a_side_is_bad_params(canvas, tmp_path):
    path = write_png(tmp_path / "wide.png", 4097, 1, RED)
    message = call_tool_error("pixelorama_paste_image", {"path": str(path)})
    assert message.startswith("BAD_PARAMS:") and "4096" in message
    assert canvas.calls == []


def test_paste_passes_target_and_flags_through(canvas, tmp_path):
    path = write_png(tmp_path / "s.png", 1, 1, RED)
    call_tool(
        "pixelorama_paste_image",
        {"path": str(path), "frame": 3, "layer": 0, "clip_to_selection": False, "force": True},
    )
    p = canvas.last[1]
    assert (p["frame"], p["layer"], p["clip_to_selection"], p["force"]) == (3, 0, False, True)


# --- undo / redo -----------------------------------------------------------------------


def test_undo_says_what_was_undone(canvas):
    text = call_tool("pixelorama_undo", {})
    assert canvas.last == ("history.undo", {})
    assert "Claude: draw line" in text and "ndid" in text


def test_undo_with_nothing_to_undo(canvas):
    canvas.undo_result = {"undone": None}
    assert "Nothing to undo" in call_tool("pixelorama_undo", {})


def test_redo_says_what_was_redone(canvas):
    text = call_tool("pixelorama_redo", {})
    assert canvas.last == ("history.redo", {})
    assert "Claude: draw line" in text and "edid" in text


def test_redo_with_nothing_to_redo(canvas):
    canvas.redo_result = {"redone": None}
    assert "Nothing to redo" in call_tool("pixelorama_redo", {})


def test_erase_at_the_write_budget_is_sent_and_one_more_column_is_refused(big_canvas):
    call_tool("pixelorama_erase", {"region": [0, 0, 1024, 1024]})
    p = big_canvas.last[1]
    assert (p["width"], p["height"]) == (1024, 1024)
    message = call_tool_error("pixelorama_erase", {"region": [0, 0, 1025, 1024]})
    assert message.startswith("BAD_PARAMS:") and "1025x1024" in message
