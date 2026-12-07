"""Indexed colour mode against the real Pixelorama: switching modes, and cel.put_image in an
indexed project (palette black, white, red from the indexed_project fixture)."""

import pytest
from bridge_helpers import get, put, snapshot, solid

from pixelorama_mcp.client import BridgeClient
from pixelorama_mcp.codec import Patch
from pixelorama_mcp.errors import BridgeError

pytestmark = pytest.mark.integration

BLACK = (0, 0, 0, 255)
WHITE = (255, 255, 255, 255)
RED = (255, 0, 0, 255)
CLEAR = (0, 0, 0, 0)
# Same number of colours, different values: index 0 -> blue, 1 -> green, 2 -> yellow.
OTHER = ["#0000ff", "#00ff00", "#ffff00"]


def row(*colors: tuple[int, int, int, int]) -> Patch:
    return Patch(len(colors), 1, b"".join(bytes(c) for c in colors))


def pixels(bridge: BridgeClient, n: int) -> list[tuple[int, ...]]:
    data = get(bridge, rect=[0, 0, n, 1]).rgba
    return [tuple(data[i : i + 4]) for i in range(0, n * 4, 4)]


def test_off_palette_colours_snap_and_are_reported(bridge, indexed_project):
    patch = row((250, 10, 10, 255), (20, 20, 20, 255), (250, 10, 10, 255), (240, 240, 240, 255))
    r = put(bridge, 0, 0, patch, mode="replace")
    assert r["pixels_changed"] == 4 and r["pixels_remapped"] == 4
    assert r["remapped"][0] == {"from": "#fa0a0aff", "to": "#ff0000ff", "count": 2}
    assert sorted(r["remapped"][1:], key=lambda m: m["from"]) == [
        {"from": "#141414ff", "to": "#000000ff", "count": 1},
        {"from": "#f0f0f0ff", "to": "#ffffffff", "count": 1},
    ]
    assert pixels(bridge, 4) == [RED, BLACK, RED, WHITE]


def test_at_most_16_remap_entries(bridge, indexed_project):
    patch = row(*[(i * 10 + 5, 0, 0, 255) for i in range(20)])
    r = put(bridge, 0, 0, patch, mode="replace")
    assert r["pixels_remapped"] == 20 and len(r["remapped"]) == 16


def test_exact_palette_colours_are_not_remapped(bridge, indexed_project):
    r = put(bridge, 0, 0, row(BLACK, WHITE, RED), mode="replace")
    assert r["pixels_changed"] == 3 and r["pixels_remapped"] == 0 and r["remapped"] == []
    assert pixels(bridge, 3) == [BLACK, WHITE, RED]


def test_erase_and_transparency(bridge, indexed_project):
    put(bridge, 0, 0, row(RED, WHITE, BLACK), mode="replace")
    r = put(bridge, 0, 0, solid(1, 1, RED), mode="erase")
    assert r["pixels_changed"] == 1 and r["pixels_remapped"] == 0
    r = put(bridge, 1, 0, row(CLEAR), mode="replace")
    assert r["pixels_changed"] == 1 and r["pixels_remapped"] == 0
    assert pixels(bridge, 3) == [CLEAR, CLEAR, BLACK]


def test_undo_and_redo_restore_pixels_and_indices(bridge, indexed_project):
    put(bridge, 0, 0, row(BLACK, WHITE, RED, BLACK), mode="replace")
    first = snapshot(bridge)
    put(bridge, 1, 0, row((250, 0, 0, 255), (10, 10, 10, 255), CLEAR), mode="replace")
    second = snapshot(bridge)
    assert pixels(bridge, 4) == [BLACK, RED, BLACK, CLEAR]
    assert bridge.call("history.undo")["undone"] == "Claude: draw"
    assert snapshot(bridge) == first
    assert pixels(bridge, 4) == [BLACK, WHITE, RED, BLACK]
    # The pixels follow the palette by index: show them through another palette of the same
    # size, which proves the index image was restored too, then go back.
    original = bridge.call("palette.list")["current"]
    bridge.call("palette.create", {"name": f"pytest other {indexed_project['id']}", "colors": OTHER})
    assert pixels(bridge, 4) == [(0, 0, 255, 255), (0, 255, 0, 255), (255, 255, 0, 255), (0, 0, 255, 255)]
    bridge.call("palette.select", {"name": original})
    assert pixels(bridge, 4) == [BLACK, WHITE, RED, BLACK]
    assert bridge.call("history.redo")["redone"] is None  # the undone write is gone from redo


def test_redo_of_an_indexed_write(bridge, indexed_project):
    put(bridge, 0, 0, row(BLACK, WHITE), mode="replace")
    put(bridge, 0, 0, row((200, 0, 0, 255), RED), mode="replace")
    after = snapshot(bridge)
    bridge.call("history.undo")
    assert bridge.call("history.redo")["redone"] == "Claude: draw"
    assert snapshot(bridge) == after
    assert pixels(bridge, 2) == [RED, RED]


def test_frame_image_shows_the_displayed_colours(bridge, indexed_project):
    put(bridge, 0, 0, row((240, 30, 30, 255), (5, 5, 5, 255)), mode="replace")
    frame = bridge.call("frame.get_image", {"rect": [0, 0, 2, 1]})
    cel = bridge.call("cel.get_image", {"rect": [0, 0, 2, 1]})
    assert frame["rgba"] == cel["rgba"]
    assert pixels(bridge, 2) == [RED, BLACK]


def test_switching_rgba_art_to_indexed_is_one_step_and_undoes_exactly(bridge, fresh_project):
    art = row((250, 10, 10, 255), (30, 30, 30, 255), (0, 0, 0, 0), (200, 200, 210, 128))
    put(bridge, 0, 0, art, mode="replace")
    bridge.call("palette.create", {"name": f"pytest bwr {fresh_project['id']}", "colors": ["#000", "#fff", "#f00"]})
    before = snapshot(bridge)
    assert bridge.call("project.set_color_mode", {"mode": "indexed"})["color_mode"] == "indexed"
    snapped = pixels(bridge, 4)
    assert snapped[:3] == [RED, BLACK, CLEAR]
    after = snapshot(bridge)
    assert bridge.call("history.undo")["undone"] == "Claude: colour mode"
    assert snapshot(bridge) == before
    assert get(bridge, rect=[0, 0, 4, 1]).rgba == art.rgba
    assert bridge.call("history.redo")["redone"] == "Claude: colour mode"
    assert snapshot(bridge) == after
    # Already indexed: nothing to do, no step.
    assert bridge.call("project.set_color_mode", {"mode": "indexed"})["color_mode"] == "indexed"
    assert bridge.call("history.undo")["undone"] == "Claude: colour mode"
    assert bridge.call("project.describe")["color_mode"] == "rgba"


def test_back_to_rgba_keeps_the_colours(bridge, indexed_project):
    put(bridge, 0, 0, row(RED, (10, 10, 10, 255)), mode="replace")
    before = pixels(bridge, 2)
    assert bridge.call("project.set_color_mode", {"mode": "rgba"})["color_mode"] == "rgba"
    assert pixels(bridge, 2) == before == [RED, BLACK]
    r = put(bridge, 0, 0, solid(1, 1, (250, 10, 10, 255)), mode="replace")
    assert r["pixels_remapped"] == 0  # RGBA again: colours are written as given
    bridge.call("history.undo")
    bridge.call("history.undo")
    assert bridge.call("project.describe")["color_mode"] == "indexed"


def test_indexed_from_a_global_palette_follows_the_app(bridge, fresh_project):
    """With global palettes read-only (Pixelorama's default) the app gives the project its
    own copy of the palette in the same step; otherwise it uses the global one directly."""
    first_global = next(
        p["name"] for p in bridge.call("palette.list")["palettes"] if p["scope"] == "global"
    )
    bridge.call("palette.select", {"name": first_global})
    project_palettes = {p["name"] for p in bridge.call("palette.list")["palettes"] if p["scope"] == "project"}
    reply = bridge.call("project.set_color_mode", {"mode": "indexed"})
    now = {p["name"] for p in bridge.call("palette.list")["palettes"] if p["scope"] == "project"}
    if reply["palette"] != first_global:
        assert now - project_palettes == {reply["palette"]}
    assert bridge.call("history.undo")["undone"] == "Claude: colour mode"
    assert {p["name"] for p in bridge.call("palette.list")["palettes"] if p["scope"] == "project"} == project_palettes
    assert bridge.call("project.describe")["color_mode"] == "rgba"


def test_bad_mode_is_refused(bridge, fresh_project):
    with pytest.raises(BridgeError) as error:
        bridge.call("project.set_color_mode", {"mode": "grayscale"})
    assert error.value.code == "BAD_PARAMS"
    assert bridge.call("history.undo")["undone"] is None
