"""cel.put_image with an active selection: only selected pixels change, and the reply says so."""

from collections.abc import Callable
from pathlib import Path

import pytest
from bridge_helpers import get, placement, put, solid

from pixelorama_mcp.client import BridgeClient
from pixelorama_mcp.codec import Patch

pytestmark = pytest.mark.integration

SIZE = 32
RED = (255, 0, 0, 255)


def base_pattern() -> Patch:
    """Opaque blue, half-transparent green and clear pixels, so every mode changes something."""
    data = bytearray()
    for y in range(SIZE):
        for x in range(SIZE):
            data += bytes([(0, 0, 255, 255), (0, 200, 0, 128), (0, 0, 0, 0)][(x + y) % 3])
    return Patch(SIZE, SIZE, bytes(data))


def mixed_patch(w: int, h: int) -> Patch:
    """Opaque red, half-transparent yellow and clear pixels."""
    data = bytearray()
    for y in range(h):
        for x in range(w):
            data += bytes([(255, 0, 0, 255), (255, 255, 0, 100), (0, 0, 0, 0)][(x * 2 + y) % 3])
    return Patch(w, h, bytes(data))


def px(patch: Patch, x: int, y: int) -> bytes:
    i = (y * patch.width + x) * 4
    return patch.rgba[i : i + 4]


def changed(a: Patch, b: Patch) -> set[tuple[int, int]]:
    """Canvas pixels that differ (two fully transparent pixels are equal)."""
    return {
        (x, y)
        for y in range(a.height)
        for x in range(a.width)
        if px(a, x, y) != px(b, x, y) and (px(a, x, y)[3] or px(b, x, y)[3])
    }


def select(bridge: BridgeClient, x: int, y: int, w: int, h: int, op: str = "replace") -> dict:
    return bridge.call(
        "selection.set_rect", {"x": x, "y": y, "width": w, "height": h, "operation": op}
    )


def check_clipped_write(
    bridge: BridgeClient, x: int, y: int, patch: Patch, mode: str, selected: Callable[[int, int], bool]
) -> dict:
    """Write once ignoring the selection (then undo), once clipped; compare pixel by pixel."""
    before = get(bridge)
    free = put(bridge, x, y, patch, mode=mode, clip_to_selection=False)
    unclipped = get(bridge)
    bridge.call("history.undo")
    assert get(bridge).rgba == before.rgba
    selection = bridge.call("selection.get")
    result = put(bridge, x, y, patch, mode=mode)
    after = get(bridge)
    would = changed(before, unclipped)
    did = changed(before, after)
    assert did == {p for p in would if selected(*p)}
    for yy in range(SIZE):
        for xx in range(SIZE):
            want = unclipped if selected(xx, yy) else before
            assert px(after, xx, yy) == px(want, xx, yy), (mode, xx, yy)
    assert result["pixels_changed"] == len(did)
    assert result["pixels_clipped_by_selection"] == free["pixels_changed"] - len(did)
    assert bridge.call("selection.get") == selection
    return result


@pytest.fixture
def patterned(bridge, fresh_project):
    put(bridge, 0, 0, base_pattern(), mode="replace")


@pytest.mark.parametrize("mode", ["replace", "blend", "mask", "erase"])
def test_every_mode_changes_only_selected_pixels(bridge, patterned, mode):
    select(bridge, 6, 5, 7, 4)
    result = check_clipped_write(
        bridge, 3, 3, mixed_patch(12, 10), mode, lambda x, y: 6 <= x < 13 and 5 <= y < 9
    )
    assert result["pixels_clipped_by_selection"] > 0 and result["pixels_changed"] > 0


def test_undo_of_a_clipped_write_restores_exactly(bridge, patterned):
    select(bridge, 2, 2, 5, 5)
    before = get(bridge).rgba
    selection = bridge.call("selection.get")
    put(bridge, 0, 0, solid(10, 10, RED), mode="replace")
    assert bridge.call("history.undo")["undone"] == "Claude: draw"
    assert get(bridge).rgba == before
    assert bridge.call("selection.get") == selection
    bridge.call("history.redo")
    assert bridge.call("selection.get") == selection


def test_patch_wholly_outside_the_selection_changes_nothing(bridge, fresh_project, tmp_path: Path):
    put(bridge, 0, 0, base_pattern(), mode="replace")
    select(bridge, 0, 0, 4, 4)
    bridge.call("project.save", {"path": str(tmp_path / "clip.pxo")})
    assert bridge.call("project.describe")["has_changed"] is False
    before = get(bridge).rgba
    cel_before = placement(bridge)
    result = put(bridge, 10, 10, solid(5, 5, RED), mode="replace")
    assert result["pixels_changed"] == 0 and result["pixels_clipped_by_selection"] == 25
    assert result["bounds"] is None
    assert get(bridge).rgba == before
    assert placement(bridge) == cel_before  # the cel's offset and size
    assert bridge.call("project.describe")["has_changed"] is False
    assert bridge.call("history.undo")["undone"] == "Claude: select"


def in_l(x: int, y: int) -> bool:
    """An L: the square 4..11 x 4..11 without its top-right quarter (8..11 x 4..7)."""
    return 4 <= x < 12 and 4 <= y < 12 and not (x >= 8 and y < 8)


@pytest.mark.parametrize("built_with", ["subtract", "add"])
def test_l_shaped_selection(bridge, patterned, built_with):
    if built_with == "subtract":
        select(bridge, 4, 4, 8, 8)
        select(bridge, 8, 4, 4, 4, "subtract")
    else:  # two overlapping rectangles
        select(bridge, 4, 4, 4, 8)
        select(bridge, 4, 8, 8, 4, "add")
    assert bridge.call("selection.get") == {"active": True, "rect": [4, 4, 8, 8]}
    result = check_clipped_write(bridge, 2, 2, solid(12, 12, RED), "replace", in_l)
    assert result["pixels_changed"] == 48  # the base has no red, so every L pixel changes


def test_inverted_selection(bridge, patterned):
    select(bridge, 4, 4, 4, 4)
    bridge.call("selection.invert")
    check_clipped_write(
        bridge, 2, 2, solid(8, 8, RED), "replace", lambda x, y: not (4 <= x < 8 and 4 <= y < 8)
    )


@pytest.mark.parametrize(
    ("rect", "at", "inside"),
    [
        ([-4, -4, 8, 8], (-2, -2), lambda x, y: x < 4 and y < 4),
        ([28, 28, 8, 8], (26, 26), lambda x, y: x >= 28 and y >= 28),
    ],
)
def test_selection_reaching_past_the_canvas_edge(bridge, patterned, rect, at, inside):
    select(bridge, *rect)
    result = check_clipped_write(bridge, at[0], at[1], solid(8, 8, RED), "replace", inside)
    assert result["pixels_outside_canvas"] == 64 - 36
