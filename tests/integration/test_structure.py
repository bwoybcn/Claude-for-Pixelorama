"""Structure commands against the real Pixelorama: frames, layers, tags, cel.select.

View-keeping and undo fidelity have their own file, test_structure_view.py.
"""

import pytest
from bridge_helpers import get, put, solid

from pixelorama_mcp.codec import Patch
from pixelorama_mcp.errors import BridgeError

pytestmark = pytest.mark.integration

RED = (255, 0, 0, 255)
HALF_BLUE = (0, 0, 255, 128)


def _d(bridge):
    return bridge.call("project.describe")


def _error(bridge, method, params=None):
    with pytest.raises(BridgeError) as error:
        bridge.call(method, params or {})
    return error.value


def _composite(bridge, x=0, y=0):
    return Patch.from_wire(bridge.call("frame.get_image", {"rect": [x, y, 1, 1]})).rgba


def _close(got, want, tolerance):
    return all(abs(g - w) <= tolerance for g, w in zip(got, want, strict=True))


def test_add_layer_named_and_undo(bridge, fresh_project):
    n = len(_d(bridge)["layers"])
    r = bridge.call("layer.add", {"name": "ink"})
    d = _d(bridge)
    assert len(d["layers"]) == n + 1 and d["layers"][r["index"]]["name"] == "ink"
    assert bridge.call("history.undo")["undone"] == "Claude: add layer"
    assert len(_d(bridge)["layers"]) == n


def test_add_layer_default_name_and_place(bridge, fresh_project):
    r = bridge.call("layer.add")
    d = _d(bridge)
    assert r["index"] == 1 and d["layers"][1]["type"] == "pixel"
    assert d["layers"][1]["name"] == "Layer 2"  # Pixelorama's own default naming
    assert d["layers"][1]["parent"] is None


def test_structure_ops_keep_the_view(bridge, fresh_project):
    bridge.call("frame.add")
    bridge.call("layer.add")
    d = _d(bridge)
    assert (d["current_frame"], d["current_layer"]) == (0, 0)
    assert d["selected_cels"] == [[0, 0]]


def test_hidden_layer_leaves_composite(bridge, fresh_project):
    put(bridge, 0, 0, solid(1, 1, RED), mode="replace")
    bridge.call("layer.set_props", {"layer": 0, "visible": False})
    assert _composite(bridge) == bytes(4)
    bridge.call("history.undo")
    assert _composite(bridge) == bytes(RED)


def test_frame_add_duplicate_move_remove(bridge, fresh_project):
    put(bridge, 0, 0, solid(1, 1, RED), mode="replace")
    i = bridge.call("frame.duplicate", {"frame": 0})["index"]
    assert i == 1
    assert get(bridge, frame=i, rect=[0, 0, 1, 1]).rgba == bytes(RED)
    assert bridge.call("frame.add")["index"] == 1  # empty frame after the current one (0)
    assert get(bridge, frame=1, rect=[0, 0, 1, 1]).rgba == bytes(4)
    assert len(_d(bridge)["frames"]) == 3
    assert bridge.call("frame.move", {"from": 2, "to": 0})["index"] == 0
    assert get(bridge, frame=0, rect=[0, 0, 1, 1]).rgba == bytes(RED)
    assert bridge.call("frame.remove", {"frames": [2, 1, 2]}) == {"removed": [1, 2]}
    assert len(_d(bridge)["frames"]) == 1


def test_frame_add_at_start_and_duration(bridge, fresh_project):
    assert bridge.call("frame.add", {"after": -1})["index"] == 0
    r = bridge.call("frame.set_duration", {"frame": 0, "duration": 2.5})
    assert r == {"index": 0, "duration": 2.5}
    assert [f["duration"] for f in _d(bridge)["frames"]] == [2.5, 1.0]
    assert bridge.call("history.undo")["undone"] == "Claude: frame duration"
    assert [f["duration"] for f in _d(bridge)["frames"]] == [1.0, 1.0]


def test_cannot_remove_last_frame_or_layer(bridge, fresh_project):
    assert _error(bridge, "frame.remove", {"frames": [0]}).code == "BAD_PARAMS"
    assert _error(bridge, "layer.remove", {"layer": 0}).code == "BAD_PARAMS"
    bridge.call("frame.add")
    assert _error(bridge, "frame.remove", {"frames": [1, 0, 1]}).code == "BAD_PARAMS"
    group = bridge.call("layer.add", {"type": "group"})["index"]
    bridge.call("layer.move", {"from": 0, "to": 0, "parent": group})
    # Removing the group would remove its child too: every layer.
    assert _error(bridge, "layer.remove", {"layer": group}).code == "BAD_PARAMS"
    assert len(_d(bridge)["layers"]) == 2


def test_tag_roundtrip_is_zero_based(bridge, fresh_project):
    r = bridge.call("tag.add", {"name": "idle", "from": 0, "to": 0, "color": "#ff8000"})
    assert r == {"index": 0}
    tags = _d(bridge)["tags"]
    assert tags == [{"index": 0, "name": "idle", "color": "#ff8000ff", "from": 0, "to": 0}]
    assert bridge.call("history.undo")["undone"] == "Claude: add tag"
    assert _d(bridge)["tags"] == []
    bridge.call("history.redo")
    assert bridge.call("tag.remove", {"index": 0}) == {"removed": 0}
    assert _d(bridge)["tags"] == []
    assert bridge.call("history.undo")["undone"] == "Claude: remove tag"
    assert len(_d(bridge)["tags"]) == 1


def test_tag_default_colour_is_opaque(bridge, fresh_project):
    bridge.call("frame.add")
    bridge.call("tag.add", {"name": "walk", "from": 0, "to": 1})
    tag = _d(bridge)["tags"][0]
    assert (tag["from"], tag["to"]) == (0, 1) and tag["color"].endswith("ff")


def _tag_range(bridge):
    tags = _d(bridge)["tags"]
    return [(t["from"], t["to"]) for t in tags]


@pytest.mark.parametrize(
    ("command", "params", "expected"),
    [
        ("frame.add", {"after": -1}, [(2, 3)]),  # before the tag: shifts
        ("frame.add", {"after": 1}, [(1, 3)]),  # inside: grows
        ("frame.add", {"after": 2}, [(1, 3)]),  # just after the last frame: grows (as the app)
        ("frame.add", {"after": 3}, [(1, 2)]),  # well after: unchanged
        ("frame.duplicate", {"frame": 0}, [(2, 3)]),
        ("frame.duplicate", {"frame": 1}, [(1, 3)]),
        ("frame.remove", {"frames": [0]}, [(0, 1)]),
        ("frame.remove", {"frames": [1]}, [(1, 1)]),
        ("frame.remove", {"frames": [1, 2]}, []),  # every frame of the tag: the tag goes
        ("frame.move", {"from": 0, "to": 3}, [(0, 1)]),
        ("frame.move", {"from": 3, "to": 0}, [(2, 3)]),
    ],
)
def test_tags_shift_like_the_app(bridge, fresh_project, command, params, expected):
    for after in (0, 1, 2):
        bridge.call("frame.add", {"after": after})
    bridge.call("tag.add", {"name": "t", "from": 1, "to": 2})
    bridge.call(command, params)
    assert _tag_range(bridge) == expected
    bridge.call("history.undo")
    assert _tag_range(bridge) == [(1, 2)]


def test_cel_select_moves_view_without_undo_step(bridge, fresh_project):
    r = bridge.call("cel.select", {"frame": 0, "layer": 0})
    assert r == {"current_frame": 0, "current_layer": 0}
    assert bridge.call("history.undo")["undone"] is None
    bridge.call("frame.add")
    bridge.call("layer.add")
    assert bridge.call("cel.select", {"frame": 1, "layer": 1}) == {"current_frame": 1, "current_layer": 1}
    d = _d(bridge)
    assert (d["current_frame"], d["current_layer"], d["selected_cels"]) == (1, 1, [[1, 1]])
    assert bridge.call("history.undo")["undone"] == "Claude: add layer"


def test_undo_names(bridge, fresh_project):
    steps = [
        ("frame.add", {}, "Claude: add frame"),
        ("frame.duplicate", {"frame": 0}, "Claude: duplicate frame"),
        ("frame.move", {"from": 0, "to": 2}, "Claude: move frame"),
        ("frame.set_duration", {"frame": 0, "duration": 3}, "Claude: frame duration"),
        ("frame.remove", {"frames": [1]}, "Claude: remove frame"),
        ("layer.add", {}, "Claude: add layer"),
        ("layer.move", {"from": 1, "to": 0}, "Claude: move layer"),
        ("layer.set_props", {"layer": 0, "name": "x", "opacity": 0.5}, "Claude: layer properties"),
        ("layer.remove", {"layer": 1}, "Claude: remove layer"),
        ("tag.add", {"name": "t", "from": 0, "to": 0}, "Claude: add tag"),
        ("tag.remove", {"index": 0}, "Claude: remove tag"),
    ]
    for method, params, _ in steps:
        bridge.call(method, params)
    for _, _, name in reversed(steps):
        assert bridge.call("history.undo")["undone"] == name


def test_set_props_all_in_one_step(bridge, fresh_project):
    r = bridge.call(
        "layer.set_props",
        {"layer": 0, "name": "ink", "visible": False, "locked": True, "opacity": 0.25, "blend_mode": "multiply"},
    )
    assert r == {
        "index": 0, "name": "ink", "type": "pixel", "visible": False, "locked": True,
        "opacity": 0.25, "blend_mode": "multiply", "clipping_mask": False, "parent": None,
    }  # fmt: skip
    assert _d(bridge)["layers"][0] == r
    assert bridge.call("history.undo")["undone"] == "Claude: layer properties"
    layer = _d(bridge)["layers"][0]
    assert (layer["visible"], layer["locked"], layer["opacity"], layer["blend_mode"]) == (True, False, 1.0, "normal")
    assert bridge.call("history.undo")["undone"] is None


def test_noop_changes_make_no_undo_step(bridge, fresh_project):
    bridge.call("layer.set_props", {"layer": 0, "visible": True, "opacity": 1.0})
    bridge.call("frame.set_duration", {"frame": 0, "duration": 1})
    assert bridge.call("frame.move", {"from": 0, "to": 0}) == {"index": 0}
    assert bridge.call("layer.move", {"from": 0, "to": 0}) == {"index": 0}
    assert bridge.call("history.undo")["undone"] is None


@pytest.mark.parametrize(
    ("method", "params", "code"),
    [
        ("frame.add", {"after": 1}, "OUT_OF_RANGE"),
        ("frame.add", {"after": -2}, "OUT_OF_RANGE"),
        ("frame.add", {"after": 0.5}, "BAD_PARAMS"),
        ("frame.remove", {"frames": []}, "BAD_PARAMS"),
        ("frame.remove", {"frames": 0}, "BAD_PARAMS"),
        ("frame.remove", {"frames": [3]}, "OUT_OF_RANGE"),
        ("frame.remove", {"frames": [None]}, "BAD_PARAMS"),
        ("frame.duplicate", {}, "BAD_PARAMS"),
        ("frame.duplicate", {"frame": 1}, "OUT_OF_RANGE"),
        ("frame.move", {"from": 0}, "BAD_PARAMS"),
        ("frame.move", {"from": 0, "to": 1}, "OUT_OF_RANGE"),
        ("frame.set_duration", {"frame": 0, "duration": 0}, "BAD_PARAMS"),
        ("frame.set_duration", {"frame": 0, "duration": 100.5}, "BAD_PARAMS"),
        ("frame.set_duration", {"frame": 0, "duration": "2"}, "BAD_PARAMS"),
        ("frame.set_duration", {"frame": 0, "duration": True}, "BAD_PARAMS"),
        ("layer.add", {"type": "3d"}, "UNSUPPORTED"),
        ("layer.add", {"type": "tilemap"}, "UNSUPPORTED"),
        ("layer.add", {"type": "Pixel"}, "BAD_PARAMS"),  # wrong case
        ("layer.add", {"type": 1}, "BAD_PARAMS"),
        ("layer.add", {"name": "  "}, "BAD_PARAMS"),
        ("layer.add", {"above": 1}, "OUT_OF_RANGE"),
        ("layer.remove", {"layer": 4}, "OUT_OF_RANGE"),
        ("layer.move", {"from": 0, "to": 0, "parent": 0}, "BAD_PARAMS"),  # not a group
        ("layer.move", {"from": 0, "to": 0, "parent": 5}, "OUT_OF_RANGE"),
        ("layer.set_props", {"layer": 0}, "BAD_PARAMS"),
        ("layer.set_props", {"layer": 0, "name": ""}, "BAD_PARAMS"),
        ("layer.set_props", {"layer": 0, "visible": "no"}, "BAD_PARAMS"),
        ("layer.set_props", {"layer": 0, "opacity": 1.5}, "BAD_PARAMS"),
        ("layer.set_props", {"layer": 0, "opacity": -0.1}, "BAD_PARAMS"),
        ("layer.set_props", {"layer": 0, "blend_mode": "sparkle"}, "BAD_PARAMS"),
        ("layer.set_props", {"layer": 0, "blend_mode": "pass_through"}, "BAD_PARAMS"),
        ("layer.set_props", {"layer": 0, "colour": "red"}, "BAD_PARAMS"),
        ("cel.select", {"frame": 1}, "OUT_OF_RANGE"),
        ("tag.add", {"name": "t", "from": 0}, "BAD_PARAMS"),
        ("tag.add", {"name": "", "from": 0, "to": 0}, "BAD_PARAMS"),
        ("tag.add", {"name": "t", "from": 0, "to": 1}, "OUT_OF_RANGE"),
        ("tag.add", {"name": "t", "from": 0, "to": 0, "color": "red"}, "BAD_PARAMS"),
        ("tag.remove", {"index": 0}, "OUT_OF_RANGE"),
        ("layer.add", {"project_id": "1"}, "NOT_CURRENT_PROJECT"),
    ],
)
def test_bad_requests_change_nothing(bridge, fresh_project, method, params, code):
    error = _error(bridge, method, params)
    assert error.code == code, error.message
    assert bridge.call("history.undo")["undone"] is None


def test_layer_type_error_lists_valid_types(bridge, fresh_project):
    message = _error(bridge, "layer.add", {"type": "Group"}).message
    assert all(t in message for t in ("pixel", "group", "3d", "tilemap", "audio"))


def test_blend_mode_error_lists_valid_names(bridge, fresh_project):
    message = _error(bridge, "layer.set_props", {"layer": 0, "blend_mode": "sparkle"}).message
    assert "multiply" in message and "normal" in message and "pass_through" not in message


def test_layer_move_refuses_invalid_hierarchy(bridge, fresh_project):
    group = bridge.call("layer.add", {"type": "group"})["index"]  # [0 pixel, 1 group]
    bridge.call("layer.move", {"from": 0, "to": 0, "parent": group})  # pixel into the group
    bridge.call("layer.add", {"above": group})  # [0 child, 1 group, 2 top]
    # Into itself:
    assert _error(bridge, "layer.move", {"from": 1, "to": 2, "parent": 1}).code == "BAD_PARAMS"
    # A top-level layer between the group and its child, keeping no parent:
    assert _error(bridge, "layer.move", {"from": 2, "to": 1}).code == "BAD_PARAMS"
    # The group cannot end below its own child count (it carries its child along):
    assert _error(bridge, "layer.move", {"from": 1, "to": 0}).code == "OUT_OF_RANGE"
    assert bridge.call("history.undo")["undone"] == "Claude: add layer"


def test_group_moves_with_children(bridge, fresh_project):
    group = bridge.call("layer.add", {"type": "group", "name": "g"})["index"]
    bridge.call("layer.move", {"from": 0, "to": 0, "parent": group})
    top = bridge.call("layer.add", {"above": group, "name": "top"})["index"]  # [child, g, top]
    assert top == 2
    assert bridge.call("layer.move", {"from": 1, "to": 2})["index"] == 2  # [top, child, g]
    names = [(entry["name"], entry["parent"]) for entry in _d(bridge)["layers"]]
    assert names == [("top", None), ("Layer 1", 2), ("g", None)]
    bridge.call("history.undo")
    names = [(entry["name"], entry["parent"]) for entry in _d(bridge)["layers"]]
    assert names == [("Layer 1", 1), ("g", None), ("top", None)]
    # Out of the group to the top level, above the group (-1 means no group):
    assert bridge.call("layer.move", {"from": 0, "to": 1, "parent": -1})["index"] == 1
    names = [(entry["name"], entry["parent"]) for entry in _d(bridge)["layers"]]
    assert names == [("g", None), ("Layer 1", None), ("top", None)]


def test_describe_group_blend_mode_and_tag(bridge, fresh_project):
    group = bridge.call("layer.add", {"type": "group", "name": "body"})["index"]
    bridge.call("layer.move", {"from": 0, "to": 0, "parent": group})
    child = bridge.call("layer.add", {"above": 0, "name": "inner"})["index"]
    d = _d(bridge)
    assert [(entry["name"], entry["type"], entry["parent"]) for entry in d["layers"]] == [
        ("Layer 1", "pixel", 2), ("inner", "pixel", 2), ("body", "group", None),
    ]  # fmt: skip
    assert child == 1 and d["layers"][2]["blend_mode"] == "pass_through"
    bridge.call("layer.set_props", {"layer": 1, "blend_mode": "screen"})
    bridge.call("layer.set_props", {"layer": 2, "blend_mode": "normal"})
    d = _d(bridge)
    assert (d["layers"][1]["blend_mode"], d["layers"][2]["blend_mode"]) == ("screen", "normal")
    bridge.call("frame.add")
    bridge.call("tag.add", {"name": "run", "from": 1, "to": 1, "color": "#00ff00"})
    assert _d(bridge)["tags"] == [{"index": 0, "name": "run", "color": "#00ff00ff", "from": 1, "to": 1}]
    # Removing the group removes its children too, and lists them all.
    bridge.call("layer.add", {"above": 2})
    assert bridge.call("layer.remove", {"layer": 2}) == {"removed": [0, 1, 2]}
    assert len(_d(bridge)["layers"]) == 1


def test_two_layer_composite(bridge, fresh_project):
    put(bridge, 0, 0, solid(1, 1, RED), mode="replace", layer=0)
    assert bridge.call("layer.add", {"above": 0})["index"] == 1
    put(bridge, 0, 0, solid(1, 1, HALF_BLUE), mode="replace", layer=1)
    a = HALF_BLUE[3] / 255
    want = [255 * (1 - a), 0, 255 * a, 255]
    got = _composite(bridge)
    assert _close(got, want, 1), (got, want)
    bridge.call("layer.set_props", {"layer": 1, "opacity": 0.5})
    a = HALF_BLUE[3] / 255 * 0.5
    want = [255 * (1 - a), 0, 255 * a, 255]
    got = _composite(bridge)
    assert _close(got, want, 2), (got, want)  # the layer opacity travels as an 8-bit value
    bridge.call("layer.set_props", {"layer": 1, "visible": False})
    assert _composite(bridge) == bytes(RED)
