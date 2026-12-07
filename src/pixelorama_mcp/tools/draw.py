"""Drawing tools: draw_pixels, erase, paste_image, undo and redo.

Shapes and flood fills live in :mod:`pixelorama_mcp.tools.draw_shapes`; both modules
register through :func:`register`. Every drawing tool ends in one ``cel.put_image``.
"""

import io
import logging
from pathlib import Path
from typing import Literal

from mcp.server.mcpserver import MCPServer
from PIL import Image

from pixelorama_mcp.client import BridgeClient
from pixelorama_mcp.codec import Patch, grid_to_patch, parse_color, png_to_patch
from pixelorama_mcp.errors import BridgeError
from pixelorama_mcp.tools import draw_shapes
from pixelorama_mcp.tools.common import (
    bridge_tool,
    check_region,
    project_note,
    with_project,
)
from pixelorama_mcp.tools.draw_common import (
    Target,
    canvas_size,
    check_budget,
    check_side,
    describe_put,
    empty_result,
    opaque_marker,
    put_patch,
    shared_notes,
)

logger = logging.getLogger(__name__)

__all__ = ["register"]

MAX_GRID_SIDE = 256


def _load_png(path: str) -> Patch:
    """Read the PNG at an absolute ``path`` into a patch, or raise a clear error.

    Raises:
        BridgeError: ``BAD_PARAMS`` for a relative path or an image over 4096 pixels on a
            side; ``IO_ERROR`` when the file is missing, unreadable or not a PNG.
    """
    file = Path(path)
    if not file.is_absolute():
        raise BridgeError(
            "BAD_PARAMS", f"path must be an absolute path (for example C:/art/sprite.png), got {path!r}."
        )
    if not file.is_file():
        raise BridgeError("IO_ERROR", f"No file at {path}.")
    try:
        data = file.read_bytes()
        with Image.open(io.BytesIO(data)) as image:
            kind, size = image.format, image.size
    except (OSError, ValueError, Image.DecompressionBombError) as error:
        raise BridgeError("IO_ERROR", f"Could not open {path} as an image: {error}") from error
    if kind != "PNG":
        raise BridgeError("IO_ERROR", f"{path} is not a PNG file (it is {kind}).")
    check_side(size[0], size[1], f"image in {path}")
    try:
        return png_to_patch(data)
    except BridgeError as error:
        raise BridgeError("IO_ERROR", f"Could not read {path}: {error.message}") from error


def register(app: MCPServer, client: BridgeClient) -> None:
    """Register the drawing tools on ``app``, sharing ``client``."""
    draw_shapes.register(app, client)

    @bridge_tool(app)
    @shared_notes
    def pixelorama_draw_pixels(
        rows: list[str],
        legend: dict[str, str],
        x: int = 0,
        y: int = 0,
        erase_dots: bool = False,
        frame: int | None = None,
        layer: int | None = None,
        clip_to_selection: bool = True,
        force: bool = False,
        project_id: str | None = None,
    ) -> str:
        """Draw a sprite from a text grid: one character per pixel, placed at (x, y).

        This is the main way to draw. Each string in rows is one pixel row; the legend maps
        each character to a colour (#rgb, #rrggbb or #rrggbbaa). The character "." is
        built in and means "leave this pixel alone", so you can draw an irregular shape
        without touching the pixels around it. Example, a 3x2 sprite placed at x=10, y=12:
            rows = ["#o#", ".#."]
            legend = {"#": "#222222", "o": "#ff0000"}
        puts dark pixels at (10,12), (12,12) and (11,13), red at (11,12), and leaves the
        two "." pixels as they were. pixelorama_read_pixels returns the same format.

        A colour with an alpha below 255 replaces the pixel underneath with exactly that
        translucent colour; it does not blend with what was there. A fully transparent legend
        colour is refused (it would draw nothing). All rows must be the same
        length. Grids larger than 256x256 are refused: use pixelorama_paste_image for those.

        Args:
            rows: The grid, one string per row; all the same length.
            legend: Character -> colour text. Do not list ".".
            x: Canvas x of the grid's left column. Default 0.
            y: Canvas y of the grid's top row. Default 0.
            erase_dots: When true, "." clears the pixel to transparent instead of leaving
                it alone (the whole rectangle is overwritten).
        """
        patch = grid_to_patch_checked(rows, legend)
        mode = "replace" if erase_dots else "mask"
        canvas = canvas_size(client, project_id)
        result = put_patch(
            client, x, y, patch, canvas, mode, "Claude: draw pixels",
            Target(frame, layer, clip_to_selection, force, project_id),
        )  # fmt: skip
        return describe_put("Drew pixels", result)

    @bridge_tool(app)
    @shared_notes
    def pixelorama_erase(
        region: list[int] | None = None,
        frame: int | None = None,
        layer: int | None = None,
        clip_to_selection: bool = True,
        force: bool = False,
        project_id: str | None = None,
    ) -> str:
        """Clear pixels to transparent: a rectangle, or the whole cel.

        Args:
            region: [x, y, width, height] to clear (canvas pixels; the part outside the
                canvas is ignored and counted). Omit to clear the whole canvas-sized area of
                the cel; on a canvas over 1024x1024 give a region of at most that size.
        """
        region = check_region(region)
        canvas = canvas_size(client, project_id)
        if region is None:
            region = [0, 0, canvas[0], canvas[1]]
        left, top = max(region[0], 0), max(region[1], 0)
        right = min(region[0] + region[2], canvas[0])
        bottom = min(region[1] + region[3], canvas[1])
        if right <= left or bottom <= top:
            return describe_put("Erased", empty_result(region[2] * region[3]))
        width, height = right - left, bottom - top
        check_budget(width, height)
        result = put_patch(
            client, left, top, opaque_marker(width, height), canvas, "erase", "Claude: erase",
            Target(frame, layer, clip_to_selection, force, project_id),
            dropped=region[2] * region[3] - width * height,
        )  # fmt: skip
        return describe_put("Erased", result)

    @bridge_tool(app)
    @shared_notes
    def pixelorama_paste_image(
        path: str,
        x: int = 0,
        y: int = 0,
        mode: Literal["blend", "replace", "mask"] = "blend",
        frame: int | None = None,
        layer: int | None = None,
        clip_to_selection: bool = True,
        force: bool = False,
        project_id: str | None = None,
    ) -> str:
        """Paste a PNG file from disk onto the cel with its top-left corner at (x, y).

        Use it for pictures too big for pixelorama_draw_pixels, or made elsewhere. The file
        must be a PNG of at most 4096 pixels on a side, given by an absolute path.

        Args:
            path: Absolute path of the PNG file.
            x: Canvas x for the image's left edge. Default 0.
            y: Canvas y for the image's top edge. Default 0.
            mode: "blend" (default) composites the image over what is there; "replace"
                overwrites the whole rectangle, transparent pixels included; "mask" writes
                only the image's non-transparent pixels, exactly as they are.
        """
        patch = _load_png(path)
        canvas = canvas_size(client, project_id)
        result = put_patch(
            client, x, y, patch, canvas, mode, "Claude: paste image",
            Target(frame, layer, clip_to_selection, force, project_id),
        )  # fmt: skip
        return describe_put(f"Pasted {Path(path).name}", result)

    @bridge_tool(app)
    @project_note
    def pixelorama_undo(project_id: str | None = None) -> str:
        """Undo the last step in the project, whoever made it (you or the user).

        This is the same as the user pressing Ctrl+Z in Pixelorama; each drawing tool call
        is one step. It does not move the user's current frame or layer.

        Returns:
            Text naming what was undone, or saying there was nothing to undo.
        """
        undone = client.call("history.undo", with_project({}, project_id)).get("undone")
        return f"Undid: {undone}." if undone else "Nothing to undo."

    @bridge_tool(app)
    @project_note
    def pixelorama_redo(project_id: str | None = None) -> str:
        """Redo the step that was last undone (the same as Ctrl+Y in Pixelorama).

        Only available until something new is drawn after an undo. It does not move the
        user's current frame or layer.

        Returns:
            Text naming what was redone, or saying there was nothing to redo.
        """
        redone = client.call("history.redo", with_project({}, project_id)).get("redone")
        return f"Redid: {redone}." if redone else "Nothing to redo."


def grid_to_patch_checked(rows: list[str], legend: dict[str, str]) -> Patch:
    """Turn a text grid into a patch, refusing grids over 256 pixels on a side.

    Raises:
        BridgeError: ``BAD_PARAMS`` for a legend colour with alpha 0, which would silently
            draw nothing; the message says how to clear pixels instead.
    """
    for key, text in legend.items():
        if parse_color(text)[3] == 0:
            raise BridgeError(
                "BAD_PARAMS",
                f"Legend key {key!r} is fully transparent ({text}), which would draw nothing. "
                "To clear pixels use '.' together with erase_dots=True, or pixelorama_erase "
                "for a region.",
            )
    width = len(rows[0]) if rows else 0
    if len(rows) > MAX_GRID_SIDE or width > MAX_GRID_SIDE:
        raise BridgeError(
            "BAD_PARAMS",
            f"The grid is {width}x{len(rows)}; the limit is {MAX_GRID_SIDE}x{MAX_GRID_SIDE}. "
            "Use pixelorama_paste_image for bigger pictures, or draw it in pieces.",
        )
    return grid_to_patch(rows, legend)

