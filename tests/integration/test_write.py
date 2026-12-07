"""Write path against the real Pixelorama: cel.put_image, history.undo, history.redo."""

import logging
import time

import pytest
from bridge_helpers import b64, get, placement, put, solid

from pixelorama_mcp.codec import Patch
from pixelorama_mcp.errors import BridgeError

pytestmark = pytest.mark.integration
logger = logging.getLogger(__name__)

RED = (255, 0, 0, 255)
GREEN = (0, 255, 0, 255)
CLEAR = (0, 0, 0, 0)


def _view(bridge):
    d = bridge.call("project.describe")
    return d["current_frame"], d["current_layer"], d["selected_cels"]


def _code(bridge, params):
    with pytest.raises(BridgeError) as error:
        bridge.call("cel.put_image", params)
    return error.value.code


def test_noops_create_no_undo_step_and_do_not_mark_changed(bridge, fresh_project):
    # The fresh project starts unchanged; a no-op must not mark it changed.
    changed = fresh_project["has_changed"]
    assert changed is False
    start = placement(bridge)
    for r in (
        put(bridge, 10_000, 10_000, solid(2, 2, RED), mode="replace"),  # wholly outside
        put(bridge, -5, -5, solid(5, 5, RED), mode="replace"),  # touches nothing on canvas
        put(bridge, 0, 0, solid(3, 3, CLEAR), mode="replace"),  # same as what is there
        put(bridge, 0, 0, solid(3, 3, (9, 9, 9, 0)), mode="replace"),  # transparent, any RGB
        put(bridge, 0, 0, solid(3, 3, RED), mode="erase"),  # erasing nothing
        put(bridge, 0, 0, solid(3, 3, CLEAR), mode="blend"),
        put(bridge, 0, 0, solid(3, 3, CLEAR), mode="mask"),
    ):
        assert r["pixels_changed"] == 0 and r["bounds"] is None
        assert r["pixels_remapped"] == 0 and r["remapped"] == []
    assert bridge.call("history.undo")["undone"] is None
    assert bridge.call("project.describe")["has_changed"] == changed
    assert placement(bridge) == start


def test_draw_then_read_back_exactly(bridge, fresh_project):
    r = put(bridge, 3, 4, solid(2, 2, RED), mode="replace")
    assert r["pixels_changed"] == 4 and r["bounds"] == [3, 4, 2, 2]
    assert r["pixels_outside_canvas"] == 0 and r["pixels_clipped_by_selection"] == 0
    region = get(bridge, rect=[3, 4, 2, 2])
    assert region.rgba == bytes(RED) * 4
    assert bridge.call("project.describe")["has_changed"] is True


def test_undo_restores_exact_pixels_and_redo_reapplies(bridge, fresh_project):
    before = get(bridge)
    put(bridge, 0, 0, solid(5, 5, RED), mode="replace")
    after = get(bridge)
    assert after != before
    assert bridge.call("history.undo")["undone"] == "Claude: draw"
    assert get(bridge).rgba == before.rgba
    assert bridge.call("history.redo")["redone"] == "Claude: draw"
    assert get(bridge).rgba == after.rgba


def test_composite_shows_the_write(bridge, fresh_project):
    """frame.get_image is what the canvas shows: it reflects do, undo and redo."""
    put(bridge, 6, 2, solid(3, 1, GREEN), mode="replace")
    assert Patch.from_wire(bridge.call("frame.get_image", {"rect": [6, 2, 3, 1]})).rgba == bytes(GREEN) * 3
    bridge.call("history.undo")
    assert Patch.from_wire(bridge.call("frame.get_image", {"rect": [6, 2, 3, 1]})).rgba == bytes(12)
    bridge.call("history.redo")
    assert Patch.from_wire(bridge.call("frame.get_image", {"rect": [6, 2, 3, 1]})).rgba == bytes(GREEN) * 3


def test_custom_undo_name(bridge, fresh_project):
    put(bridge, 0, 0, solid(1, 1, RED), mode="replace", undo_name="Claude: eyes")
    assert bridge.call("history.undo")["undone"] == "Claude: eyes"


def test_write_undo_redo_do_not_move_view(bridge, fresh_project):
    # Writing to a cel other than the current one is covered in test_write_targets.py.
    start = _view(bridge)
    put(bridge, 0, 0, solid(1, 1, RED), mode="replace", frame=0, layer=0)
    assert _view(bridge) == start
    bridge.call("history.undo")
    assert _view(bridge) == start
    bridge.call("history.redo")
    assert _view(bridge) == start


def test_partly_outside_canvas_is_clipped_and_counted(bridge, fresh_project):
    w, h = fresh_project["width"], fresh_project["height"]
    r = put(bridge, w - 2, h - 2, solid(4, 4, RED), mode="replace")
    assert r["pixels_changed"] == 4 and r["pixels_outside_canvas"] == 12
    assert r["bounds"] == [w - 2, h - 2, 2, 2]
    r = put(bridge, -1, -1, solid(2, 2, RED), mode="replace")
    assert r["pixels_changed"] == 1 and r["pixels_outside_canvas"] == 3 and r["bounds"] == [0, 0, 1, 1]


def test_wholly_outside_is_a_noop_without_undo_step(bridge, fresh_project):
    r = put(bridge, 100_000, 100_000, solid(2, 2, RED), mode="replace")
    assert r["pixels_changed"] == 0 and r["bounds"] is None and r["pixels_outside_canvas"] == 4
    assert bridge.call("history.undo")["undone"] is None


def test_bad_length_rejected(bridge, fresh_project):
    with pytest.raises(BridgeError) as e:
        bridge.call(
            "cel.put_image",
            {"x": 0, "y": 0, "width": 2, "height": 2, "rgba": b64(b"\x00" * 15), "mode": "replace"},
        )
    assert e.value.code == "BAD_PARAMS"


GOOD = {"x": 0, "y": 0, "width": 1, "height": 1, "rgba": b64(bytes(RED)), "mode": "replace"}


@pytest.mark.parametrize(
    "change",
    [
        {"mode": "paint"},
        {"mode": None},
        {"mode": "REPLACE"},
        {"x": None},
        {"x": 1.5},
        {"x": "0"},
        {"y": True},
        {"y": [0]},
        {"width": 0},
        {"height": -1},
        {"width": 2},  # data now too short
        {"rgba": "!!!!"},
        {"rgba": "AAA"},
        {"rgba": "A===", "width": 1},
        {"rgba": 12345},
        {"rgba": b64(bytes(RED) + b"\x00")},
        {"undo_name": ""},
        {"undo_name": "   "},
        {"undo_name": "x" * 100},
        {"undo_name": 7},
        {"clip_to_selection": "yes"},
        {"force": 1},
    ],
)
def test_invalid_params_are_bad_params_and_draw_nothing(bridge, fresh_project, change):
    params = {k: v for k, v in {**GOOD, **change}.items() if v is not None}
    before = get(bridge)
    assert _code(bridge, params) == "BAD_PARAMS"
    assert get(bridge) == before
    assert bridge.call("history.undo")["undone"] is None


def test_missing_rgba_is_bad_params(bridge, fresh_project):
    params = {k: v for k, v in GOOD.items() if k != "rgba"}
    assert _code(bridge, params) == "BAD_PARAMS"


def test_bad_target_draws_nothing(bridge, fresh_project):
    assert _code(bridge, {**GOOD, "frame": 7}) == "OUT_OF_RANGE"
    assert _code(bridge, {**GOOD, "layer": -1}) == "OUT_OF_RANGE"
    assert _code(bridge, {**GOOD, "project_id": "1"}) == "NOT_CURRENT_PROJECT"
    assert bridge.call("history.undo")["undone"] is None


def test_modes(bridge, fresh_project):
    put(bridge, 0, 0, solid(2, 1, RED), mode="replace")
    half = Patch(2, 1, bytes([0, 0, 255, 255, 0, 0, 0, 0]))  # blue, transparent
    put(bridge, 0, 0, half, mode="mask")
    assert get(bridge, rect=[0, 0, 2, 1]).rgba == bytes([0, 0, 255, 255, 255, 0, 0, 255])
    put(bridge, 0, 0, half, mode="erase")
    assert get(bridge, rect=[0, 0, 2, 1]).rgba == bytes([0, 0, 0, 0, 255, 0, 0, 255])
    put(bridge, 0, 0, half, mode="replace")
    assert get(bridge, rect=[0, 0, 2, 1]).rgba == bytes([0, 0, 255, 255, 0, 0, 0, 0])


def test_replace_never_stores_rgb_in_transparent_pixels(bridge, fresh_project):
    put(bridge, 0, 0, solid(2, 1, RED), mode="replace")
    r = put(bridge, 0, 0, Patch(2, 1, bytes([7, 8, 9, 0, 0, 255, 0, 255])), mode="replace")
    assert r["pixels_changed"] == 2
    assert get(bridge, rect=[0, 0, 2, 1]).rgba == bytes([0, 0, 0, 0, 0, 255, 0, 255])


def test_blend_is_source_over(bridge, fresh_project):
    dst, src = (10, 200, 30, 255), (200, 40, 100, 128)
    put(bridge, 0, 0, solid(1, 1, dst), mode="replace")
    r = put(bridge, 0, 0, Patch(2, 1, bytes(src) * 2), mode="blend")  # second pixel over empty
    assert r["pixels_changed"] == 2
    got = get(bridge, rect=[0, 0, 2, 1]).rgba
    a = src[3] / 255
    expected_over_opaque = [dst[i] * (1 - a) + src[i] * a for i in range(3)] + [255]
    for channel, want in enumerate(expected_over_opaque):
        assert abs(got[channel] - want) <= 1, (channel, got[:4], expected_over_opaque)
    for channel in range(4):  # over a transparent pixel the source comes through unchanged
        assert abs(got[4 + channel] - src[channel]) <= 1, (channel, got[4:], src)


def test_erasing_everything_leaves_a_valid_cel(bridge, fresh_project):
    w, h = fresh_project["width"], fresh_project["height"]
    put(bridge, 0, 0, solid(w, h, RED), mode="replace")
    assert put(bridge, 0, 0, solid(w, h, RED), mode="erase")["pixels_changed"] == w * h
    assert get(bridge).rgba == bytes(w * h * 4)
    assert placement(bridge)[1] == [1, 1]  # shrunk to Pixelorama's 1x1 empty image
    # The cel still takes writes after being emptied.
    assert put(bridge, 2, 2, solid(1, 1, RED), mode="replace")["pixels_changed"] == 1


def _only_pixels(bridge, w, h, pixels):
    """Assert the full-canvas read has exactly `pixels` ({(x, y): rgba}) and nothing else."""
    expected = bytearray(w * h * 4)
    for (x, y), rgba in pixels.items():
        expected[(y * w + x) * 4 : (y * w + x) * 4 + 4] = bytes(rgba)
    assert get(bridge).rgba == bytes(expected)


def test_cel_offset_and_size_follow_the_content(bridge, fresh_project):
    """Placement when the cel image is not at the canvas origin, through do, undo and redo."""
    w, h = fresh_project["width"], fresh_project["height"]
    first = {(5, 3): RED, (6, 3): RED, (5, 4): RED, (6, 4): RED}
    both = {**first, (1, 9): GREEN}
    states = [(placement(bridge), {})]

    put(bridge, 5, 3, solid(2, 2, RED), mode="replace")
    assert placement(bridge) == ([5, 3], [2, 2])
    _only_pixels(bridge, w, h, first)
    states.append((([5, 3], [2, 2]), first))

    put(bridge, 1, 9, solid(1, 1, GREEN), mode="replace")
    assert placement(bridge) == ([1, 3], [6, 7])
    _only_pixels(bridge, w, h, both)
    states.append((([1, 3], [6, 7]), both))

    put(bridge, 5, 3, solid(2, 2, RED), mode="erase")
    assert placement(bridge) == ([1, 9], [1, 1])
    _only_pixels(bridge, w, h, {(1, 9): GREEN})
    states.append((([1, 9], [1, 1]), {(1, 9): GREEN}))

    for place, pixels in reversed(states[:-1]):  # back to the startup placement exactly
        assert bridge.call("history.undo")["undone"] == "Claude: draw"
        assert placement(bridge) == place
        _only_pixels(bridge, w, h, pixels)
    for place, pixels in states[1:]:
        assert bridge.call("history.redo")["redone"] == "Claude: draw"
        assert placement(bridge) == place
        _only_pixels(bridge, w, h, pixels)


def test_undo_and_redo_past_the_ends(bridge, fresh_project):
    put(bridge, 0, 0, solid(1, 1, RED), mode="replace")
    assert bridge.call("history.undo")["undone"] == "Claude: draw"
    for _ in range(3):
        assert bridge.call("history.undo")["undone"] is None
    assert bridge.call("history.redo")["redone"] == "Claude: draw"
    for _ in range(3):
        assert bridge.call("history.redo")["redone"] is None


def test_full_canvas_write_timings(bridge, fresh_project):
    """Performance sanity: a full-canvas replace and a full-canvas blend on a fresh project."""
    w, h = fresh_project["width"], fresh_project["height"]
    pattern = bytes(i % 251 for i in range(w * h * 4))
    opaque = Patch(w, h, bytes(b | 1 if i % 4 == 3 else b for i, b in enumerate(pattern)))
    started = time.perf_counter()
    assert put(bridge, 0, 0, opaque, mode="replace")["pixels_changed"] > 0
    replace_s = time.perf_counter() - started
    started = time.perf_counter()
    put(bridge, 0, 0, solid(w, h, (0, 0, 255, 100)), mode="blend")
    blend_s = time.perf_counter() - started
    logger.info("Full-canvas %dx%d: replace %.3fs, blend %.3fs", w, h, replace_s, blend_s)
    assert replace_s < 5 and blend_s < 5


def test_selection_clips_and_reports(bridge, fresh_project):
    bridge.call("selection.set_rect", {"x": 0, "y": 0, "width": 2, "height": 2})
    r = put(bridge, 0, 0, solid(4, 4, RED), mode="replace")
    assert r["pixels_changed"] == 4 and r["pixels_clipped_by_selection"] == 12
    r = put(bridge, 0, 0, solid(4, 4, (0, 255, 0, 255)), mode="replace", clip_to_selection=False)
    assert r["pixels_changed"] == 16 and r["pixels_clipped_by_selection"] == 0


def test_locked_layer_refused_unless_forced(bridge, fresh_project):
    bridge.call("layer.set_props", {"layer": 0, "locked": True})
    with pytest.raises(BridgeError) as e:
        put(bridge, 0, 0, solid(1, 1, RED), mode="replace")
    assert e.value.code == "LAYER_LOCKED"
    assert put(bridge, 0, 0, solid(1, 1, RED), mode="replace", force=True)["pixels_changed"] == 1


def test_indexed_mode_snaps_and_reports(bridge, indexed_project):  # palette: black, white, red
    r = put(bridge, 0, 0, solid(1, 1, (250, 250, 250, 255)), mode="replace")
    assert r["pixels_remapped"] == 1
    assert r["remapped"][0] == {"from": "#fafafaff", "to": "#ffffffff", "count": 1}
    assert get(bridge, rect=[0, 0, 1, 1]).rgba == bytes([255, 255, 255, 255])
