"""Shape and flood-fill drawing tools. Registered by :mod:`pixelorama_mcp.tools.draw`."""

import logging
from typing import Literal

from mcp.server.mcpserver import MCPServer

from pixelorama_mcp import raster
from pixelorama_mcp.client import BridgeClient
from pixelorama_mcp.codec import Patch, parse_color
from pixelorama_mcp.errors import BridgeError
from pixelorama_mcp.tools.common import bridge_tool, check_region, with_project
from pixelorama_mcp.tools.draw_common import (
    OPAQUE_BLACK,
    Target,
    canvas_size,
    check_side,
    crop_patch,
    describe_put,
    empty_result,
    put_patch,
    shared_notes,
)

logger = logging.getLogger(__name__)

__all__ = ["register"]

Color = tuple[int, int, int, int]
MAX_FILL_PIXELS = 1_048_576  # 1024 x 1024: the flood fill runs in Python
SHAPE_NAMES = {"line": "line", "rect": "rectangle", "ellipse": "ellipse"}


def _bounds(patch: Patch) -> tuple[int, int, int, int] | None:
    """Return (x, y, width, height) of the pixels with alpha above zero, or None if none."""
    alpha = patch.rgba[3::4]
    width = patch.width
    top: int | None = None
    bottom = left = right = 0
    for row in range(patch.height):
        line = alpha[row * width : (row + 1) * width]
        trimmed_left = line.lstrip(b"\0")
        if not trimmed_left:
            continue
        first = width - len(trimmed_left)
        last = len(line.rstrip(b"\0")) - 1
        if top is None:
            top, left, right = row, first, last
        else:
            left, right = min(left, first), max(right, last)
        bottom = row
    if top is None:
        return None
    return left, top, right - left + 1, bottom - top + 1


def _pixel_at(patch: Patch, x: int, y: int) -> Color:
    """The RGBA colour of one pixel."""
    i = (y * patch.width + x) * 4
    r, g, b, a = patch.rgba[i : i + 4]
    return (r, g, b, a)


def register(app: MCPServer, client: BridgeClient) -> None:
    """Register the shape and fill tools on ``app``, sharing ``client``."""

    @bridge_tool(app)
    @shared_notes
    def pixelorama_draw_shape(
        shape: Literal["line", "rect", "ellipse"],
        x: int,
        y: int,
        x2: int,
        y2: int,
        color: str,
        filled: bool = False,
        frame: int | None = None,
        layer: int | None = None,
        clip_to_selection: bool = True,
        force: bool = False,
        project_id: str | None = None,
    ) -> str:
        """Draw a one-pixel-wide line, rectangle or ellipse.

        For a line the two points are its endpoints. For a rect or an ellipse they are
        opposite corners of its bounding box, in either order; both corners are included,
        so corners (2, 3) and (5, 5) give a box 4 wide and 3 high. The ellipse matches the
        one Pixelorama's own ellipse tool draws for the same box, except for tall, narrow
        boxes (for example 3x8), where Pixelorama's own result misses the box and the wide
        shape turned sideways is used instead. The shape may run past
        the canvas edge: the part outside is dropped and counted in the reply.

        An opaque or translucent colour is written exactly as given (a translucent one
        replaces the pixel underneath; it does not blend). A fully transparent colour such
        as "#00000000" erases the shape's pixels instead.

        Args:
            shape: "line", "rect" or "ellipse".
            x: Canvas x of the first point.
            y: Canvas y of the first point.
            x2: Canvas x of the second point.
            y2: Canvas y of the second point.
            color: #rgb, #rrggbb or #rrggbbaa.
            filled: Fill the rect or ellipse instead of drawing only its outline. Ignored
                for a line.
        """
        rgba = parse_color(color)
        width, height = abs(x2 - x) + 1, abs(y2 - y) + 1
        check_side(width, height, SHAPE_NAMES[shape])
        canvas = canvas_size(client, project_id)
        erasing = rgba[3] == 0
        drawn = raster.shape_patch(
            shape, x, y, x2, y2, OPAQUE_BLACK if erasing else rgba,
            filled and shape != "line", (0, 0, *canvas),
        )  # fmt: skip
        action = f"Drew a {SHAPE_NAMES[shape]}"
        if drawn is None:
            return describe_put(action, empty_result(width * height))
        left, top, patch = drawn
        result = put_patch(
            client, left, top, patch, canvas, "erase" if erasing else "mask",
            f"Claude: draw {SHAPE_NAMES[shape]}", Target(frame, layer, clip_to_selection, force, project_id),
            dropped=width * height - patch.width * patch.height,
        )  # fmt: skip
        return describe_put(action, result)

    @bridge_tool(app)
    @shared_notes
    def pixelorama_fill(
        x: int,
        y: int,
        color: str,
        tolerance: int = 0,
        region: list[int] | None = None,
        frame: int | None = None,
        layer: int | None = None,
        clip_to_selection: bool = True,
        force: bool = False,
        project_id: str | None = None,
    ) -> str:
        """Flood-fill the area around (x, y) with a colour, like the bucket tool.

        The fill spreads up, down, left and right from (x, y) over pixels that match the
        colour found there, and stops at pixels that differ (such as an outline). It reads
        the cel first, so it looks at this cel's own pixels, not other layers. An active
        selection does not stop the fill spreading: the fill is worked out over the whole
        cel (or region) by colour and then clipped to the selection when it is written, so
        the result can be smaller than the enclosed area. A fully transparent colour such as
        "#00000000" clears the area. If the start pixel already is that colour nothing
        changes and no undo step is made.

        The fill is computed in Python, so it works on at most 1024x1024 pixels. On a bigger
        canvas you must give a region of at most 1024x1024 that contains the start point.

        Args:
            x: Canvas x of the start pixel; must be inside the canvas (and the region).
            y: Canvas y of the start pixel; must be inside the canvas (and the region).
            color: #rgb, #rrggbb or #rrggbbaa. A translucent colour replaces the pixels
                underneath exactly; it does not blend.
            tolerance: 0 to 255. A pixel joins the fill when each of its red, green, blue
                and alpha values is within this many steps of the start pixel's. 0 (default)
                means exactly the same colour.
            region: [x, y, width, height] to limit the fill to (clipped to the canvas). Its
                edges act as walls: the fill never leaves it. Omit to fill over the whole
                canvas.
        """
        rgba = parse_color(color)
        if not 0 <= tolerance <= 255:
            raise BridgeError("BAD_PARAMS", f"tolerance must be 0 to 255, got {tolerance}.")
        region = check_region(region)
        canvas = canvas_size(client, project_id)
        if not (0 <= x < canvas[0] and 0 <= y < canvas[1]):
            raise BridgeError(
                "BAD_PARAMS",
                f"Fill start ({x}, {y}) is outside the canvas ({canvas[0]}x{canvas[1]}).",
            )
        read: dict[str, int | list[int]] = {
            k: v for k, v in (("frame", frame), ("layer", layer)) if v is not None
        }
        if region is None:
            if canvas[0] * canvas[1] > MAX_FILL_PIXELS:
                raise BridgeError(
                    "BAD_PARAMS",
                    f"The canvas is {canvas[0]}x{canvas[1]}, too large to flood in one call. "
                    "Pass a region of at most 1024x1024 pixels that contains the start point.",
                )
        else:
            rx, ry = max(region[0], 0), max(region[1], 0)
            rw = min(region[0] + region[2], canvas[0]) - rx
            rh = min(region[1] + region[3], canvas[1]) - ry
            if rw < 1 or rh < 1 or not (rx <= x < rx + rw and ry <= y < ry + rh):
                raise BridgeError(
                    "BAD_PARAMS",
                    f"The region {region} (clipped to the canvas) must contain the start "
                    f"point ({x}, {y}).",
                )
            if rw * rh > MAX_FILL_PIXELS:
                raise BridgeError(
                    "BAD_PARAMS", f"The region is {rw}x{rh}; the limit is 1024x1024 pixels."
                )
            read["rect"] = [rx, ry, rw, rh]
        reply = client.call("cel.get_image", with_project(read, project_id))
        cel = Patch.from_wire(reply)
        ox, oy = int(reply.get("x", 0)), int(reply.get("y", 0))
        erasing = rgba[3] == 0
        start = _pixel_at(cel, x - ox, y - oy)
        if erasing:
            if start[3] == 0:
                return "Fill: 0 pixels changed. The start pixel is already transparent."
            marker = OPAQUE_BLACK if start != OPAQUE_BLACK else (255, 255, 255, 255)
        elif start == rgba:
            return f"Fill: 0 pixels changed. The start pixel is already {color}."
        else:
            marker = rgba
        # Erasing writes only where the patch is opaque, so the marker colour is never stored.
        filled = raster.flood_fill(cel, x - ox, y - oy, marker, tolerance)
        box = _bounds(filled)
        assert box is not None  # the start pixel differs from the fill colour, so it is filled
        bx, by, bw, bh = box
        result = put_patch(
            client, ox + bx, oy + by, crop_patch(filled, bx, by, bw, bh), canvas,
            "erase" if erasing else "mask", "Claude: fill",
            Target(frame, layer, clip_to_selection, force, project_id),
        )  # fmt: skip
        return describe_put("Filled", result)
