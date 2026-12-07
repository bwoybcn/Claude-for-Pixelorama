"""Selection commands against the real Pixelorama: shapes, undo steps, no-ops, the view."""

from typing import Any

import pytest

from pixelorama_mcp.client import BridgeClient
from pixelorama_mcp.errors import BridgeError

pytestmark = pytest.mark.integration

NONE = {"active": False, "rect": None}


def select(bridge: BridgeClient, x: int, y: int, w: int, h: int, op: str | None = None) -> dict:
    params: dict[str, Any] = {"x": x, "y": y, "width": w, "height": h}
    if op is not None:
        params["operation"] = op
    return bridge.call("selection.set_rect", params)


def active(rect: list[int]) -> dict:
    return {"active": True, "rect": rect}


def view(bridge: BridgeClient) -> tuple:
    d = bridge.call("project.describe")
    return d["current_frame"], d["current_layer"], d["selected_cels"]


def test_set_rect_is_reported_everywhere(bridge, fresh_project):
    assert bridge.call("selection.get") == NONE
    assert select(bridge, 2, 3, 4, 5) == active([2, 3, 4, 5])
    assert bridge.call("selection.get") == active([2, 3, 4, 5])
    assert bridge.call("project.describe")["selection"] == active([2, 3, 4, 5])


def test_each_command_is_one_named_step_and_undo_restores(bridge, fresh_project):
    select(bridge, 0, 0, 4, 4)
    select(bridge, 8, 8, 2, 2)  # replace: one step, not a clear and an add
    bridge.call("selection.invert")
    bridge.call("selection.clear")
    assert bridge.call("selection.get") == NONE
    expected = [
        ("Claude: clear selection", active([0, 0, 32, 32])),
        ("Claude: invert selection", active([8, 8, 2, 2])),
        ("Claude: select", active([0, 0, 4, 4])),
        ("Claude: select", NONE),
    ]
    for name, state in expected:
        assert bridge.call("history.undo")["undone"] == name
        assert bridge.call("selection.get") == state
    assert bridge.call("history.undo")["undone"] is None
    after_each = [active([0, 0, 4, 4]), active([8, 8, 2, 2]), active([0, 0, 32, 32]), NONE]
    for (name, _), state in zip(reversed(expected), after_each, strict=True):
        assert bridge.call("history.redo")["redone"] == name
        assert bridge.call("selection.get") == state


def test_operations(bridge, fresh_project):
    select(bridge, 0, 0, 4, 4)
    assert select(bridge, 6, 6, 2, 2, "add") == active([0, 0, 8, 8])
    assert select(bridge, 6, 6, 2, 2, "subtract") == active([0, 0, 4, 4])
    assert select(bridge, 2, 2, 10, 10, "intersect") == active([2, 2, 2, 2])
    assert select(bridge, 20, 20, 3, 3, "intersect") == NONE
    assert select(bridge, 1, 1, 3, 3, "replace") == active([1, 1, 3, 3])


def test_rect_off_the_canvas_is_clipped_to_it(bridge, fresh_project):
    assert select(bridge, -3, -4, 6, 6) == active([0, 0, 3, 2])
    assert select(bridge, 30, 29, 10, 10) == active([30, 29, 2, 3])
    assert select(bridge, -100, -100, 1000, 1000) == active([0, 0, 32, 32])


@pytest.mark.parametrize(
    "params",
    [
        {"x": 40, "y": 0, "width": 2, "height": 2},
        {"x": -5, "y": -5, "width": 5, "height": 5},
        {"x": 0, "y": 0, "width": 0, "height": 2},
        {"x": 0, "y": 0, "width": 2},
        {"x": 0.5, "y": 0, "width": 2, "height": 2},
        {"x": 0, "y": 0, "width": 2, "height": 2, "operation": "xor"},
    ],
)
def test_bad_rects_are_refused_without_a_step(bridge, fresh_project, params):
    with pytest.raises(BridgeError) as error:
        bridge.call("selection.set_rect", params)
    assert error.value.code == "BAD_PARAMS"
    assert bridge.call("history.undo")["undone"] is None


def test_no_ops_make_no_step(bridge, fresh_project):
    assert bridge.call("selection.clear") == NONE
    assert bridge.call("history.undo")["undone"] is None
    select(bridge, 1, 2, 3, 4)
    assert select(bridge, 1, 2, 3, 4) == active([1, 2, 3, 4])
    assert select(bridge, 1, 2, 3, 4, "add") == active([1, 2, 3, 4])
    assert bridge.call("history.undo")["undone"] == "Claude: select"
    assert bridge.call("history.undo")["undone"] is None


def test_invert_round_trip(bridge, fresh_project):
    assert bridge.call("selection.invert") == active([0, 0, 32, 32])
    assert bridge.call("selection.invert") == NONE
    select(bridge, 0, 0, 32, 16)
    assert bridge.call("selection.invert") == active([0, 16, 32, 16])


def test_selection_never_moves_the_view(bridge, fresh_project):
    bridge.call("frame.add", {"after": 0})
    bridge.call("layer.add", {})
    bridge.call("cel.select", {"frame": 0, "layer": 0})
    before = view(bridge)
    for call in (
        lambda: select(bridge, 0, 0, 5, 5),
        lambda: select(bridge, 3, 3, 5, 5, "subtract"),
        lambda: bridge.call("selection.invert"),
        lambda: bridge.call("selection.clear"),
    ):
        call()
        assert view(bridge) == before
        bridge.call("history.undo")
        assert view(bridge) == before
        bridge.call("history.redo")
        assert view(bridge) == before
