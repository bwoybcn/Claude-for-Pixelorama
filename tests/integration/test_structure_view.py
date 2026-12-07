"""Structure commands keep the user's view, and undo/redo restore every state exactly.

The view rule: after a structure command, and after any later undo or redo of it, the view
is on the same frame and layer objects it was on just before, wherever they still exist.
When the step removes the frame or layer the user is on, the view moves to the nearest
survivor (frames: the next one, else the previous; layers: the one below, else above), and
undoing the step puts it back on the restored original.

Every cel of a 3-frame, 2-layer grid gets a unique marker pixel, so "the same object" is
checked by content: the current cel (cel.get_image with no frame or layer) must show the
expected marker, and project.describe's current_frame/current_layer must be the expected
indices.
"""

import pytest
from bridge_helpers import get, put, snapshot, solid

pytestmark = pytest.mark.integration

MARK = [1, 1, 1, 1]


def _marker(frame: int, layer: int) -> tuple[int, int, int, int]:
    return (40 + 50 * frame, 40 + 100 * layer, 200, 255)


@pytest.fixture
def grid(bridge, fresh_project):
    """Frames F0..F2 and layers L0, L1, each cel marked at (1, 1) with _marker(f, l)."""
    bridge.call("frame.add", {"after": 0})
    bridge.call("frame.add", {"after": 1})
    bridge.call("layer.add", {"above": 0})
    for f in range(3):
        for layer in range(2):
            put(bridge, 1, 1, solid(1, 1, _marker(f, layer)), mode="replace", frame=f, layer=layer)
    return bridge


def _assert_view(bridge, at: tuple[int, int], marker_of: tuple[int, int], when: str) -> None:
    d = bridge.call("project.describe")
    view = (d["current_frame"], d["current_layer"])
    assert view == at, f"{when}: view at {view}, expected {at}"
    assert d["selected_cels"] == [list(at)], f"{when}: selected_cels {d['selected_cels']}"
    got = get(bridge, rect=MARK).rgba
    assert got == bytes(_marker(*marker_of)), f"{when}: current cel shows {tuple(got)}, not cel {marker_of}"


# (select, method, params, view after do (index, marker of original cel), view after undo)
CASES = {
    "frame added before current": ((1, 0), "frame.add", {"after": -1}, ((2, 0), (1, 0))),
    "frame added just before current": ((1, 0), "frame.add", {"after": 0}, ((2, 0), (1, 0))),
    "frame added after current": ((1, 0), "frame.add", {"after": 1}, ((1, 0), (1, 0))),
    "frame removed before current": ((2, 0), "frame.remove", {"frames": [0]}, ((1, 0), (2, 0))),
    "current frame removed": ((1, 0), "frame.remove", {"frames": [1]}, ((1, 0), (2, 0))),
    "current last frame removed": ((2, 0), "frame.remove", {"frames": [2]}, ((1, 0), (1, 0))),
    "current and next removed": ((1, 0), "frame.remove", {"frames": [2, 1]}, ((0, 0), (0, 0))),
    "current frame duplicated": ((1, 0), "frame.duplicate", {"frame": 1}, ((1, 0), (1, 0))),
    "earlier frame duplicated": ((1, 0), "frame.duplicate", {"frame": 0}, ((2, 0), (1, 0))),
    "current frame moved": ((0, 0), "frame.move", {"from": 0, "to": 2}, ((2, 0), (0, 0))),
    "other frame moved across": ((1, 0), "frame.move", {"from": 0, "to": 2}, ((0, 0), (1, 0))),
    "other frame moved, current unmoved": ((0, 0), "frame.move", {"from": 1, "to": 2}, ((0, 0), (0, 0))),
    "layer added below current": ((0, 1), "layer.add", {"above": 0}, ((0, 2), (0, 1))),
    "layer added above current": ((0, 1), "layer.add", {"above": 1}, ((0, 1), (0, 1))),
    "layer added by default": ((2, 1), "layer.add", {}, ((2, 1), (2, 1))),
    "layer removed below current": ((0, 1), "layer.remove", {"layer": 0}, ((0, 0), (0, 1))),
    "current layer removed": ((0, 1), "layer.remove", {"layer": 1}, ((0, 0), (0, 0))),
    "current bottom layer removed": ((0, 0), "layer.remove", {"layer": 0}, ((0, 0), (0, 1))),
    "current layer moved": ((0, 0), "layer.move", {"from": 0, "to": 1}, ((0, 1), (0, 0))),
    "other layer moved across": ((0, 1), "layer.move", {"from": 0, "to": 1}, ((0, 0), (0, 1))),
    "layer properties": ((1, 1), "layer.set_props", {"layer": 0, "visible": False}, ((1, 1), (1, 1))),
    "frame duration": ((1, 1), "frame.set_duration", {"frame": 2, "duration": 4}, ((1, 1), (1, 1))),
    "tag added": ((2, 0), "tag.add", {"name": "t", "from": 0, "to": 2}, ((2, 0), (2, 0))),
}


@pytest.mark.parametrize("case", list(CASES), ids=list(CASES))
def test_view_and_state_through_do_undo_redo(grid, case):
    bridge = grid
    select, method, params, (after_do, after_do_marker) = CASES[case]
    bridge.call("cel.select", {"frame": select[0], "layer": select[1]})
    _assert_view(bridge, select, select, "before")
    before = snapshot(bridge)

    bridge.call(method, params)
    _assert_view(bridge, after_do, after_do_marker, "after do")
    after = snapshot(bridge)
    assert after != before

    assert bridge.call("history.undo")["undone"].startswith("Claude: ")
    _assert_view(bridge, select, select, "after undo")
    assert snapshot(bridge) == before

    assert bridge.call("history.redo")["redone"].startswith("Claude: ")
    _assert_view(bridge, after_do, after_do_marker, "after redo")
    assert snapshot(bridge) == after
    bridge.call("cel.select", {"frame": 0, "layer": 0})


def test_undo_respects_a_view_the_user_moved(grid):
    """If the user moves after a removal, undo leaves the view where the user put it."""
    bridge = grid
    bridge.call("cel.select", {"frame": 1, "layer": 0})
    bridge.call("frame.remove", {"frames": [1]})  # view falls to old F2, now index 1
    bridge.call("cel.select", {"frame": 0, "layer": 1})
    bridge.call("history.undo")
    _assert_view(bridge, (0, 1), (0, 1), "after undo")
    bridge.call("cel.select", {"frame": 0, "layer": 0})


def test_undo_of_add_while_on_the_new_frame(grid):
    """Standing on a frame the step created, undo moves to the neighbour and redo returns."""
    bridge = grid
    bridge.call("cel.select", {"frame": 0, "layer": 0})
    assert bridge.call("frame.add", {"after": 2})["index"] == 3
    bridge.call("cel.select", {"frame": 3, "layer": 0})
    bridge.call("history.undo")
    _assert_view(bridge, (2, 0), (2, 0), "after undo")
    bridge.call("history.redo")
    d = bridge.call("project.describe")
    assert (d["current_frame"], d["current_layer"]) == (3, 0)
    assert get(bridge, rect=MARK).rgba == bytes(4)  # the new, empty frame
    bridge.call("cel.select", {"frame": 0, "layer": 0})


def test_long_mixed_sequence_undoes_and_redoes_exactly(bridge, fresh_project):
    steps = [
        ("layer.add", {"name": "ink"}),
        ("cel.put_image", {"x": 2, "y": 3, **solid(2, 2, (9, 99, 199, 255)).to_wire(), "mode": "replace", "layer": 1}),
        ("frame.add", {}),
        ("frame.duplicate", {"frame": 0}),
        ("frame.move", {"from": 0, "to": 2}),
        ("layer.set_props", {"layer": 1, "opacity": 0.5, "blend_mode": "overlay", "name": "glaze"}),
        ("tag.add", {"name": "loop", "from": 0, "to": 1, "color": "#123456"}),
        ("frame.remove", {"frames": [1]}),
        ("layer.remove", {"layer": 0}),
    ]
    states = [snapshot(bridge)]
    for method, params in steps:
        bridge.call(method, params)
        states.append(snapshot(bridge))
    assert len(states[-1]["describe"]["frames"]) == 2 and len(states[-1]["describe"]["layers"]) == 1
    for index in range(len(steps), 0, -1):
        assert bridge.call("history.undo")["undone"] is not None
        assert snapshot(bridge) == states[index - 1], f"undo back to state {index - 1}"
    assert bridge.call("history.undo")["undone"] is None
    for index in range(1, len(steps) + 1):
        assert bridge.call("history.redo")["redone"] is not None
        assert snapshot(bridge) == states[index], f"redo to state {index}"
