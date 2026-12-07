"""Read path against the real Pixelorama: project.describe, cel.get_image, frame.get_image."""

import base64

import anyio
import pytest
from mcp import Client

from pixelorama_mcp import server
from pixelorama_mcp.codec import Patch, png_to_patch
from pixelorama_mcp.errors import BridgeError

pytestmark = pytest.mark.integration


def _code(bridge, method, params):
    with pytest.raises(BridgeError) as error:
        bridge.call(method, params)
    return error.value.code


def test_describe_default_project(bridge):
    d = bridge.call("project.describe")
    assert d["layers"][0]["type"] == "pixel" and d["current_frame"] == 0
    assert d["selection"] == {"active": False, "rect": None}


def test_describe_fields_have_the_documented_shape(bridge):
    d = bridge.call("project.describe")
    assert isinstance(d["id"], str) and d["id"].lstrip("-").isdigit()
    assert d["color_mode"] in ("rgba", "indexed")
    assert d["width"] >= 1 and d["height"] >= 1 and d["fps"] > 0
    assert d["selected_cels"] == [[d["current_frame"], d["current_layer"]]]
    assert d["frames"][0] == {"index": 0, "duration": 1.0}
    layer = d["layers"][0]
    assert layer["index"] == 0 and layer["blend_mode"] == "normal" and layer["parent"] is None
    assert layer["visible"] is True and layer["locked"] is False and layer["opacity"] == 1.0
    assert layer["clipping_mask"] is False
    assert isinstance(d["has_changed"], bool) and isinstance(d["save_path"], str)
    assert d["tags"] == []
    assert d["palette"] is None or set(d["palette"]) == {"name", "count"}


def test_get_image_is_canvas_sized_and_empty(bridge):
    d = bridge.call("project.describe")
    img = Patch.from_wire(bridge.call("cel.get_image", {"frame": 0, "layer": 0}))
    assert (img.width, img.height) == (d["width"], d["height"])
    assert img.rgba == bytes(d["width"] * d["height"] * 4)


def test_cel_get_image_reports_the_cel_placement(bridge):
    reply = bridge.call("cel.get_image", {"frame": 0, "layer": 0})
    assert (reply["x"], reply["y"]) == (0, 0)
    assert set(reply["cel"]) == {"offset", "size"}
    assert len(reply["cel"]["offset"]) == 2 and len(reply["cel"]["size"]) == 2


def test_frame_get_image_is_canvas_sized_and_empty(bridge):
    d = bridge.call("project.describe")
    reply = bridge.call("frame.get_image")
    img = Patch.from_wire(reply)
    assert (img.width, img.height) == (d["width"], d["height"])
    assert img.rgba == bytes(d["width"] * d["height"] * 4)


@pytest.mark.parametrize("method", ["cel.get_image", "frame.get_image"])
def test_rect_is_clipped_to_the_canvas(bridge, method):
    d = bridge.call("project.describe")
    reply = bridge.call(method, {"rect": [-5, -5, 10, 10]})
    assert (reply["x"], reply["y"], reply["width"], reply["height"]) == (0, 0, 5, 5)
    reply = bridge.call(method, {"rect": [d["width"] - 2, 1, 50, 3]})
    assert (reply["x"], reply["y"], reply["width"], reply["height"]) == (d["width"] - 2, 1, 2, 3)
    assert len(Patch.from_wire(reply).rgba) == 2 * 3 * 4


@pytest.mark.parametrize("method", ["cel.get_image", "frame.get_image"])
@pytest.mark.parametrize(
    "rect", [[-10, 0, 5, 5], [0, 0, 0, 5], [0, 0, 5, 0], [0, 0, 5], "0,0,5,5", [0, 0, 1.5, 2], [0, 0, "a", 2]]
)
def test_bad_rect_is_bad_params(bridge, method, rect):
    assert _code(bridge, method, {"rect": rect}) == "BAD_PARAMS"


@pytest.mark.parametrize("method", ["cel.get_image", "frame.get_image"])
def test_frame_out_of_range(bridge, method):
    assert _code(bridge, method, {"frame": 7}) == "OUT_OF_RANGE"
    assert _code(bridge, method, {"frame": -1}) == "OUT_OF_RANGE"


def test_layer_out_of_range(bridge):
    assert _code(bridge, "cel.get_image", {"layer": 7}) == "OUT_OF_RANGE"
    assert _code(bridge, "cel.get_image", {"layer": -1}) == "OUT_OF_RANGE"


@pytest.mark.parametrize("value", [1.5, "0", True, [0]])
def test_non_integer_indexes_are_bad_params(bridge, value):
    assert _code(bridge, "cel.get_image", {"frame": value}) == "BAD_PARAMS"
    assert _code(bridge, "cel.get_image", {"layer": value}) == "BAD_PARAMS"


def test_integral_floats_are_accepted(bridge):
    reply = bridge.call("cel.get_image", {"frame": 0.0, "layer": 0.0})
    assert reply["width"] >= 1


def test_reads_do_not_move_the_view(bridge):
    before = bridge.call("project.describe")
    bridge.call("frame.get_image")
    bridge.call("cel.get_image")
    bridge.call("cel.get_image", {"frame": 0, "layer": 0, "rect": [0, 0, 3, 3]})
    bridge.call("frame.get_image", {"frame": 0, "rect": [1, 1, 3, 3]})
    after = bridge.call("project.describe")
    assert (after["current_frame"], after["current_layer"], after["selected_cels"]) == (
        before["current_frame"],
        before["current_layer"],
        before["selected_cels"],
    )
    assert after["has_changed"] == before["has_changed"]
    assert after["selection"] == before["selection"]
    assert after["layers"] == before["layers"] and after["frames"] == before["frames"]


def test_project_id_of_the_front_project_is_accepted(bridge):
    d = bridge.call("project.describe")
    assert bridge.call("project.describe", {"project_id": d["id"]})["id"] == d["id"]
    assert bridge.call("frame.get_image", {"project_id": d["id"]})["width"] == d["width"]


def test_wrong_project_id_refused(bridge):
    with pytest.raises(BridgeError) as e:
        bridge.call("project.describe", {"project_id": "1"})
    assert e.value.code == "NOT_CURRENT_PROJECT"
    d = bridge.call("project.describe")
    assert "'1'" in e.value.message and d["id"] in e.value.message
    for method in ("cel.get_image", "frame.get_image"):
        assert _code(bridge, method, {"project_id": "1"}) == "NOT_CURRENT_PROJECT"


def test_non_string_project_id_is_bad_params(bridge):
    assert _code(bridge, "project.describe", {"project_id": 12345}) == "BAD_PARAMS"


async def _call(name, args):
    async with Client(server.app) as client:
        return await client.call_tool(name, args)


def test_view_and_read_pixels_tools_against_the_real_app(bridge):
    """The MCP tools, end to end through a second connection to the same Pixelorama."""
    d = bridge.call("project.describe")
    view = anyio.run(_call, "pixelorama_view", {})
    assert not view.is_error
    png = png_to_patch(base64.b64decode(view.content[0].data))
    assert png.width % d["width"] == 0 and png.width >= d["width"]
    assert f"Canvas {d['width']}x{d['height']}" in view.content[1].text
    grid = anyio.run(_call, "pixelorama_read_pixels", {"region": [0, 0, 4, 3]})
    assert grid.structured_content["rows"] == ["...."] * 3
    assert grid.structured_content["legend"] == {}
    server.client.close()
