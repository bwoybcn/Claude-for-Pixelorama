"""Small helpers shared by the integration tests that write pixels."""

import base64
from typing import Any

from pixelorama_mcp.client import BridgeClient
from pixelorama_mcp.codec import Patch

__all__ = ["b64", "get", "placement", "put", "snapshot", "solid", "undo_all"]

# Upper bound on undo steps a test's teardown will take before giving up.
MAX_UNDO_STEPS = 500


def b64(data: bytes) -> str:
    """Base64-encode raw bytes for the wire."""
    return base64.b64encode(data).decode("ascii")


def get(bridge: BridgeClient, **kw: Any) -> Patch:
    """Read a cel (default: the current cel, whole canvas) as a Patch."""
    return Patch.from_wire(bridge.call("cel.get_image", kw))


def placement(bridge: BridgeClient, **kw: Any) -> tuple[list[int], list[int]]:
    """The cel's image offset and size in canvas space, as cel.get_image reports them."""
    cel = bridge.call("cel.get_image", {**kw, "rect": [0, 0, 1, 1]})["cel"]
    return cel["offset"], cel["size"]


def put(bridge: BridgeClient, x: int, y: int, patch: Patch, **kw: Any) -> dict[str, Any]:
    """Write a patch at canvas position (x, y) with cel.put_image."""
    return bridge.call("cel.put_image", {"x": x, "y": y, **patch.to_wire(), **kw})


def solid(w: int, h: int, rgba: tuple[int, int, int, int]) -> Patch:
    """A w x h patch filled with one colour."""
    return Patch(w, h, bytes(rgba) * (w * h))


def snapshot(bridge: BridgeClient) -> dict[str, Any]:
    """Everything undo must restore: project.describe (minus has_changed) and every pixel cel.

    Cels are keyed "frame,layer"; group and other non-pixel layers have no pixels to read.
    """
    described = bridge.call("project.describe")
    described.pop("has_changed")
    cels = {}
    for frame in described["frames"]:
        for layer in described["layers"]:
            if layer["type"] == "pixel":
                at = {"frame": frame["index"], "layer": layer["index"]}
                cels[f"{frame['index']},{layer['index']}"] = (get(bridge, **at).rgba, placement(bridge, **at))
    return {"describe": described, "cels": cels}


def undo_all(bridge: BridgeClient) -> int:
    """Undo until history.undo reports nothing left; return the number of steps undone."""
    for steps in range(MAX_UNDO_STEPS):
        if bridge.call("history.undo")["undone"] is None:
            return steps
    raise AssertionError(f"history.undo still undoing after {MAX_UNDO_STEPS} steps")
