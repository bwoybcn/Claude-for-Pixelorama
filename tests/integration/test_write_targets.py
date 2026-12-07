"""cel.put_image on cels other than the startup one: other frames and layers, group, hidden
and linked cels, and the undo names it refuses."""

import pytest
from bridge_helpers import get, put, solid

from pixelorama_mcp.errors import BridgeError

pytestmark = pytest.mark.integration

RED = (255, 0, 0, 255)
GREEN = (0, 255, 0, 255)
PIXEL = [5, 6, 1, 1]


def _view(bridge):
    d = bridge.call("project.describe")
    return d["current_frame"], d["current_layer"], d["selected_cels"]


def _code(bridge, method, params):
    with pytest.raises(BridgeError) as error:
        bridge.call(method, params)
    return error.value


def test_write_to_a_cel_that_is_not_current(bridge, fresh_project):
    bridge.call("frame.add")
    bridge.call("layer.add")
    start = _view(bridge)
    assert start[:2] == (0, 0)
    current_before = get(bridge)
    r = put(bridge, 5, 6, solid(1, 1, GREEN), mode="replace", frame=1, layer=1)
    assert r["pixels_changed"] == 1
    assert get(bridge, frame=1, layer=1, rect=PIXEL).rgba == bytes(GREEN)
    assert get(bridge) == current_before  # the current cel is untouched
    assert _view(bridge) == start
    assert bridge.call("history.undo")["undone"] == "Claude: draw"
    assert get(bridge, frame=1, layer=1, rect=PIXEL).rgba == bytes(4)
    assert _view(bridge) == start
    assert bridge.call("history.redo")["redone"] == "Claude: draw"
    assert get(bridge, frame=1, layer=1, rect=PIXEL).rgba == bytes(GREEN)
    assert _view(bridge) == start


def test_draw_on_group_layer_refused(bridge, fresh_project):
    index = bridge.call("layer.add", {"type": "group"})["index"]
    error = _code(bridge, "cel.put_image", {
        "x": 0, "y": 0, "width": 1, "height": 1, "rgba": "/wAA/w==", "mode": "replace",
        "layer": index, "force": True,
    })  # fmt: skip
    assert error.code == "NOT_PIXEL_LAYER"
    assert bridge.call("history.undo")["undone"] == "Claude: add layer"


def test_hidden_layer_refused_unless_forced(bridge, fresh_project):
    bridge.call("layer.set_props", {"layer": 0, "visible": False})
    with pytest.raises(BridgeError) as e:
        put(bridge, 0, 0, solid(1, 1, RED), mode="replace")
    assert e.value.code == "LAYER_LOCKED" and "hidden" in e.value.message
    assert put(bridge, 0, 0, solid(1, 1, RED), mode="replace", force=True)["pixels_changed"] == 1


@pytest.mark.parametrize(
    "name",
    ["Draw", "Draw Shape", "Select", "Move Selection", "Scale", "Merge Layer", "Link Cel", "Unlink Cel"],
)
def test_pixelorama_special_undo_names_refused(bridge, fresh_project, name):
    before = get(bridge)
    with pytest.raises(BridgeError) as e:
        put(bridge, 0, 0, solid(1, 1, RED), mode="replace", undo_name=name)
    assert e.value.code == "BAD_PARAMS" and name in e.value.message
    assert get(bridge) == before
    assert bridge.call("history.undo")["undone"] is None


def test_linked_frames_reported(bridge, fresh_project):
    # Unlinked: a write reports no linked frames.
    assert put(bridge, 0, 0, solid(1, 1, RED), mode="replace")["linked_frames"] == []
    # Pixelorama links new cels of a layer whose "new cels linked" switch is on.
    bridge.call("layer.set_props", {"layer": 0, "new_cels_linked": True})
    assert bridge.call("frame.duplicate", {"frame": 0})["index"] == 1
    bridge.call("frame.add", {"after": 1})
    assert get(bridge, frame=2, rect=[0, 0, 1, 1]).rgba == bytes(RED)  # shares frame 1's image
    r = put(bridge, 5, 6, solid(1, 1, GREEN), mode="replace", frame=1)
    assert r["linked_frames"] == [0, 1, 2]
    for frame in range(3):
        assert get(bridge, frame=frame, rect=PIXEL).rgba == bytes(GREEN)
    bridge.call("history.undo")
    for frame in range(3):
        assert get(bridge, frame=frame, rect=PIXEL).rgba == bytes(4)
    # Undoing the frames unlinks the cel again.
    assert bridge.call("history.undo")["undone"] == "Claude: add frame"
    assert bridge.call("history.undo")["undone"] == "Claude: duplicate frame"
    assert put(bridge, 5, 6, solid(1, 1, GREEN), mode="replace")["linked_frames"] == []
