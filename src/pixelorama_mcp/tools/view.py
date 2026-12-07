"""Seeing tools: view (PNG) and read_pixels (exact text grid)."""

import logging
from typing import Any

from mcp.server.mcpserver import Image, MCPServer

from pixelorama_mcp import raster
from pixelorama_mcp.client import BridgeClient
from pixelorama_mcp.codec import Patch, patch_to_grid, patch_to_png
from pixelorama_mcp.errors import BridgeError
from pixelorama_mcp.tools.common import (
    bridge_tool,
    check_region,
    project_note,
    with_project,
)

logger = logging.getLogger(__name__)

__all__ = ["register"]

MAX_SCALE = 32
MIN_GRID_SCALE = 4
MAX_OUTPUT_SIDE = 4096
MAX_READ_SIDE = 128
MAX_READ_PIXELS = 2048 * 2048  # the most one image read may return (the extension's limit)


def _read_image(
    client: BridgeClient,
    frame: int | None,
    layer: int | None,
    region: list[int] | None,
    project_id: str | None,
) -> tuple[int, int, Patch]:
    """Read one cel (``layer`` given) or the blended frame; return its x, y and pixels."""
    params: dict[str, Any] = {}
    if frame is not None:
        params["frame"] = frame
    if layer is not None:
        params["layer"] = layer
    if region is not None:
        params["rect"] = region
    method = "frame.get_image" if layer is None else "cel.get_image"
    reply = client.call(method, with_project(params, project_id))
    return int(reply.get("x", 0)), int(reply.get("y", 0)), Patch.from_wire(reply)


def _check_read_budget(description: dict[str, Any], region: list[int] | None) -> None:
    """Refuse, with advice, an area (the region clipped to the canvas) over MAX_READ_PIXELS."""
    width, height = int(description.get("width", 0)), int(description.get("height", 0))
    if region is None:
        area_w, area_h = width, height
    else:
        x, y, w, h = region
        area_w = max(0, min(x + w, width) - max(x, 0))
        area_h = max(0, min(y + h, height) - max(y, 0))
    if area_w * area_h > MAX_READ_PIXELS:
        raise BridgeError(
            "BAD_PARAMS",
            f"The area to show is {area_w}x{area_h} pixels, more than one view can read "
            f"({MAX_READ_PIXELS} pixels, 2048x2048). Give a region of at most 2048x2048, "
            "such as [0, 0, 2048, 2048], and view the canvas in parts.",
        )


def _layer_text(description: dict[str, Any], layer: int | None) -> str:
    """Return ``layer 2 ('Sky')`` or ``all layers``."""
    if layer is None:
        return "all layers"
    layers = description.get("layers")
    if isinstance(layers, list) and 0 <= layer < len(layers):
        name = layers[layer].get("name")
        if name:
            return f"layer {layer} ('{name}')"
    return f"layer {layer}"


def _selection_text(description: dict[str, Any]) -> str:
    """Return ``selection x=1 y=2 3x4`` (the bounding rectangle) or ``no selection``."""
    selection = description.get("selection")
    rect = selection.get("rect") if isinstance(selection, dict) and selection.get("active") else None
    if not isinstance(rect, list) or len(rect) != 4:
        return "no selection"
    x, y, w, h = rect
    return f"selection x={x} y={y} {w}x{h} (drawing tools only change pixels inside it)"


def register(app: MCPServer, client: BridgeClient) -> None:
    """Register the seeing tools on ``app``, sharing ``client``."""

    @bridge_tool(app)
    @project_note
    def pixelorama_view(
        frame: int | None = None,
        layer: int | None = None,
        region: list[int] | None = None,
        scale: int | None = None,
        grid: bool = False,
        project_id: str | None = None,
    ) -> list[Image | str]:
        """Look at the project as a PNG image, enlarged so small pixel art is legible.

        Use this to see what is on the canvas. It only reads: it never changes the project,
        the selection or what the user has selected. Coordinates are canvas pixels with
        (0, 0) at the top-left. Frames are numbered from 0, left to right; layers from 0 at
        the bottom upwards (see pixelorama_describe_project).

        Args:
            frame: Frame index to show. Default: the frame the user has selected.
            layer: Layer index. Omit to show all visible layers blended together as the user
                sees them; give a number to show only that layer's pixels (a pixel layer).
            region: [x, y, width, height] of the canvas area to show; it is clipped to the
                canvas. Omit for the whole canvas. Use it to zoom in on detail. One view
                reads at most 2048x2048 canvas pixels; view a bigger canvas in parts.
            scale: Whole-number enlargement from 1 to 32 (nearest-neighbour, so pixels stay
                sharp). Omit to pick one automatically so the image is about 512 pixels on
                its longest side (1 for big canvases).
            grid: Draw a thin grid line between canvas pixels. Only applied when the scale
                is 4 or more; the text says when it was skipped.

        Returns:
            The PNG image, then one line of text giving the canvas size, the region shown,
            the scale, the frame, the layer (or "all layers"), and the active selection's
            bounding rectangle (or "no selection"); the image does not show the selection.
        """
        if scale is not None and not 1 <= scale <= MAX_SCALE:
            raise BridgeError("BAD_PARAMS", f"scale must be a whole number from 1 to {MAX_SCALE}.")
        region = check_region(region)
        description = client.call("project.describe", with_project({}, project_id))
        _check_read_budget(description, region)
        x, y, patch = _read_image(client, frame, layer, region, project_id)
        used = scale if scale is not None else raster.auto_scale(patch.width, patch.height)
        if patch.width * used > MAX_OUTPUT_SIDE or patch.height * used > MAX_OUTPUT_SIDE:
            raise BridgeError(
                "BAD_PARAMS",
                f"At scale {used} the {patch.width}x{patch.height} region would be "
                f"{patch.width * used}x{patch.height * used} pixels, over the {MAX_OUTPUT_SIDE} "
                "limit. Use a smaller scale or a smaller region.",
            )
        big = raster.upscale(patch, used)
        grid_note = ""
        if grid:
            if used >= MIN_GRID_SCALE:
                big = raster.overlay_grid(big, used)
                grid_note = " Grid drawn."
            else:
                grid_note = f" Grid skipped: it needs a scale of {MIN_GRID_SCALE} or more."
        shown_frame = frame if frame is not None else description.get("current_frame", 0)
        text = (
            f"Canvas {description.get('width')}x{description.get('height')}; "
            f"region x={x} y={y} {patch.width}x{patch.height}; "
            f"scale {used}x (image {big.width}x{big.height}); frame {shown_frame}; "
            f"{_layer_text(description, layer)}; {_selection_text(description)}.{grid_note}"
        )
        return [Image(data=patch_to_png(big), format="png"), text]

    @bridge_tool(app)
    @project_note
    def pixelorama_read_pixels(
        frame: int | None = None,
        layer: int | None = None,
        region: list[int] | None = None,
        project_id: str | None = None,
    ) -> dict[str, Any]:
        """Read exact pixel colours as a text grid, for a region of at most 128x128 pixels.

        Use this when you need exact colours or to check a drawing precisely; use
        pixelorama_view to look at the picture. It only reads. Coordinates are canvas
        pixels with (0, 0) at the top-left. Frames are numbered from 0, left to right;
        layers from 0 at the bottom upwards.

        Args:
            frame: Frame index. Default: the frame the user has selected.
            layer: Layer index to read (a pixel layer). Omit to read all visible layers
                blended together as the user sees them.
            region: [x, y, width, height] to read, at most 128 wide and 128 high; clipped to
                the canvas. Omit to read the whole canvas, which is only allowed when the
                canvas itself is at most 128x128.

        Returns:
            x, y, width, height: the region actually read (after clipping to the canvas).
            rows: one string per pixel row, one character per pixel. "." is fully
                transparent; every other character is a colour listed in the legend.
            legend: maps each character to its "#rrggbbaa" colour.
        """
        region = check_region(region, MAX_READ_SIDE)
        if region is None:
            canvas = client.call("project.describe", with_project({}, project_id))
            if canvas.get("width", 0) > MAX_READ_SIDE or canvas.get("height", 0) > MAX_READ_SIDE:
                raise BridgeError(
                    "BAD_PARAMS",
                    f"The canvas is {canvas.get('width')}x{canvas.get('height')}, more than "
                    f"{MAX_READ_SIDE}x{MAX_READ_SIDE}. Give a smaller region, or use "
                    "pixelorama_view to look at it as an image.",
                )
        x, y, patch = _read_image(client, frame, layer, region, project_id)
        rows, legend = patch_to_grid(patch)
        return {
            "x": x,
            "y": y,
            "width": patch.width,
            "height": patch.height,
            "rows": rows,
            "legend": legend,
        }
