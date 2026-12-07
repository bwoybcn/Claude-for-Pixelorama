"""Shared parts of the drawing tools: the one write call, result text and shared docs.

Every drawing tool sends its pixels through :func:`put_patch`, which crops them to the
canvas (so a patch is never bigger than the canvas) and keeps one call under
``MAX_PATCH_PIXELS``, the extension's own limit for one write (``MAX_WRITE_PIXELS``).
"""

import logging
import textwrap
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, TypeVar

from pixelorama_mcp.client import BridgeClient
from pixelorama_mcp.codec import Patch
from pixelorama_mcp.errors import BridgeError
from pixelorama_mcp.tools.common import project_note, with_project

logger = logging.getLogger(__name__)

__all__ = [
    "MAX_PATCH_PIXELS",
    "MAX_PATCH_SIDE",
    "MAX_SIDE",
    "OPAQUE_BLACK",
    "WRITE_TIMEOUT",
    "Target",
    "canvas_size",
    "check_budget",
    "check_side",
    "crop_patch",
    "describe_put",
    "empty_result",
    "opaque_marker",
    "put_patch",
    "shared_notes",
]

F = TypeVar("F", bound=Callable[..., Any])

MAX_SIDE = 4096
# 1024 x 1024. Measured on the development machine (Intel i5-4590, other load present), a
# write clipped by a selection, the slowest kind, took 2.5 to 4.9 s at this size, during which
# Pixelorama does not respond; 1448 x 1448 took 4.7 to 9.5 s and 2048 x 2048 about 10 s.
MAX_PATCH_PIXELS = 1_048_576
MAX_PATCH_SIDE = 1024
# Seconds to wait for one cel.put_image: over four times the slowest write measured (10.1 s at
# 2048 x 2048 with a selection, a size that is now refused; 4.9 s at the limit).
WRITE_TIMEOUT = 45.0
OPAQUE_BLACK = (0, 0, 0, 255)

SHARED_NOTES = """\

    Where it draws: frame and layer are 0-based (frames count from 0, left to right; layers
    from 0 at the bottom upwards) and default to the cel the user currently has selected.
    Coordinates are canvas pixels with (0, 0) at the top left. The layer must be a pixel
    layer. If the cel is linked across several frames, drawing on it changes all the linked
    frames. Anything that falls outside the canvas is dropped and counted in the reply. One
    call can write at most 1024x1024 pixels of canvas.

    Safety: the whole call is one undo step, so the user can undo it with Ctrl+Z (or call
    pixelorama_undo). An active selection restricts drawing to the selected area, and
    pixels outside it are skipped and counted in the reply; pass clip_to_selection=False
    to ignore the selection. A locked or hidden layer is refused with LAYER_LOCKED unless
    you pass force=True. BUSY means the user is in the middle of a stroke or transform:
    try again in a moment.

    Shared options (all optional, the same for every drawing tool):
        frame: Frame index to draw on. Default: the frame the user has selected.
        layer: Layer index to draw on. Default: the layer the user has selected.
        clip_to_selection: Restrict drawing to the active selection. Default true.
        force: Draw even on a locked or hidden layer. Default false.
        project_id: The project you mean (see "Which project" below). Default: the one in
            front.

    Reply: text saying how many pixels changed, how many fell outside the canvas, how many
    the selection blocked, how many were snapped to palette colours (indexed mode), and the
    bounding box that changed.
"""


@dataclass(frozen=True)
class Target:
    """Which cel a drawing goes to and how it treats selection and locks."""

    frame: int | None = None
    layer: int | None = None
    clip_to_selection: bool = True
    force: bool = False
    project_id: str | None = None


def shared_notes(fn: F) -> F:
    """Append the rules every drawing tool shares (and the project_id rule) to its docstring."""
    notes = textwrap.indent(textwrap.dedent(SHARED_NOTES), " " * 8)  # tool docstrings sit at 8
    fn.__doc__ = (fn.__doc__ or "").rstrip() + "\n" + notes
    return project_note(fn)


def check_side(width: int, height: int, what: str) -> None:
    """Raise ``BAD_PARAMS`` if a side is longer than :data:`MAX_SIDE`."""
    if width > MAX_SIDE or height > MAX_SIDE:
        raise BridgeError(
            "BAD_PARAMS",
            f"The {what} would be {width}x{height} pixels; the limit is {MAX_SIDE} on a side.",
        )


def check_budget(width: int, height: int) -> None:
    """Raise ``BAD_PARAMS`` if one write of ``width`` x ``height`` is over the pixel budget."""
    if width * height > MAX_PATCH_PIXELS:
        raise BridgeError(
            "BAD_PARAMS",
            f"{width}x{height} pixels is too large to write in one call (the limit is "
            f"{MAX_PATCH_SIDE}x{MAX_PATCH_SIDE} pixels). Work on a region of at most "
            f"{MAX_PATCH_SIDE}x{MAX_PATCH_SIDE} pixels, for example by passing a region or "
            "splitting the drawing into pieces.",
        )


def opaque_marker(width: int, height: int) -> Patch:
    """An opaque patch used to mark which pixels an ``erase`` write should clear."""
    return Patch(width, height, bytes(OPAQUE_BLACK) * (width * height))


def canvas_size(client: BridgeClient, project_id: str | None = None) -> tuple[int, int]:
    """Ask Pixelorama for the canvas width and height (one call; never cached)."""
    described = client.call("project.describe", with_project({}, project_id))
    return int(described["width"]), int(described["height"])


def crop_patch(patch: Patch, x: int, y: int, width: int, height: int) -> Patch:
    """The ``width`` x ``height`` part of ``patch`` whose top-left is (x, y) in the patch."""
    stride = patch.width * 4
    rows = [
        patch.rgba[(y + r) * stride + x * 4 : (y + r) * stride + (x + width) * 4]
        for r in range(height)
    ]
    return Patch(width, height, b"".join(rows))


def empty_result(outside: int) -> dict[str, Any]:
    """The result text input for a drawing that never reached Pixelorama (nothing on canvas)."""
    return {
        "pixels_changed": 0,
        "pixels_clipped_by_selection": 0,
        "pixels_outside_canvas": outside,
        "pixels_remapped": 0,
        "remapped": [],
        "bounds": None,
        "linked_frames": [],
    }


def put_patch(
    client: BridgeClient,
    x: int,
    y: int,
    patch: Patch,
    canvas: tuple[int, int],
    mode: str,
    undo_name: str,
    target: Target,
    dropped: int = 0,
) -> dict[str, Any]:
    """Crop ``patch`` (top-left at canvas x, y) to the canvas and send one ``cel.put_image``.

    Args:
        canvas: ``(width, height)`` of the canvas.
        dropped: Pixels the caller already cut off before building ``patch``; they are
            added to the outside-canvas count.

    Returns:
        The extension's result with ``pixels_outside_canvas`` including everything cut here
        and by the caller. Nothing is sent when nothing overlaps the canvas.

    Raises:
        BridgeError: ``BAD_PARAMS`` when the part on the canvas is over the pixel budget.
    """
    left, top = max(x, 0), max(y, 0)
    right, bottom = min(x + patch.width, canvas[0]), min(y + patch.height, canvas[1])
    kept = max(0, right - left) * max(0, bottom - top)
    outside = dropped + patch.width * patch.height - kept
    if kept == 0:
        return empty_result(outside)
    check_budget(right - left, bottom - top)
    if (left, top, right, bottom) != (x, y, x + patch.width, y + patch.height):
        patch = crop_patch(patch, left - x, top - y, right - left, bottom - top)
    params: dict[str, Any] = {
        "x": left,
        "y": top,
        **patch.to_wire(),
        "mode": mode,
        "undo_name": undo_name,
        "clip_to_selection": target.clip_to_selection,
        "force": target.force,
    }
    if target.frame is not None:
        params["frame"] = target.frame
    if target.layer is not None:
        params["layer"] = target.layer
    result = client.call("cel.put_image", with_project(params, target.project_id), timeout=WRITE_TIMEOUT)
    seen = int(result.get("pixels_outside_canvas", 0))
    return {**result, "pixels_outside_canvas": seen + outside}


def _pixels(count: int) -> str:
    """``1 pixel`` or ``N pixels``."""
    return f"{count} pixel" if count == 1 else f"{count} pixels"


def describe_put(action: str, result: dict[str, Any]) -> str:
    """Turn a ``cel.put_image`` result into the text the assistant reads.

    Args:
        action: What was attempted, for example ``"Drew a line"``.
        result: The extension's reply (pixels_changed, pixels_outside_canvas,
            pixels_clipped_by_selection, pixels_remapped, remapped, bounds).
    """
    changed = int(result.get("pixels_changed", 0))
    outside = int(result.get("pixels_outside_canvas", 0))
    blocked = int(result.get("pixels_clipped_by_selection", 0))
    remapped = int(result.get("pixels_remapped", 0))
    parts = [f"{action}: {_pixels(changed)} changed." if changed else f"{action}: No pixels changed."]
    if outside:
        parts.append(f"{_pixels(outside)} fell outside the canvas and were dropped.")
    if blocked:
        parts.append(
            f"{_pixels(blocked)} were blocked by the active selection "
            "(pass clip_to_selection=False to ignore the selection)."
        )
    if remapped:
        moves = ", ".join(
            f"{m.get('from')} -> {m.get('to')} ({m.get('count')})"
            for m in result.get("remapped", [])
        )
        parts.append(
            f"{_pixels(remapped)} were remapped to the nearest palette colour (indexed "
            f"color mode){': ' + moves if moves else ''}."
        )
    if not changed and not outside and not blocked:
        parts.append("The pixels already had that colour.")
    linked = result.get("linked_frames") or []
    if changed and len(linked) > 1:
        frames = ", ".join(str(f) for f in linked)
        parts.append(f"The cel is linked, so the change shows in frames {frames}.")
    bounds = result.get("bounds")
    if bounds:
        bx, by, bw, bh = bounds
        parts.append(f"Changed area: x={bx} y={by} width={bw} height={bh}.")
    else:
        parts.append("Changed area: none.")
    return " ".join(parts)
