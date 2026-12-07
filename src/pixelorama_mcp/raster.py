"""Pure-Python drawing maths: shapes, flood fill, upscaling and a grid overlay.

Colours here are ``(r, g, b, a)`` int tuples; text colours are parsed at the
edges with :func:`pixelorama_mcp.codec.parse_color`. Shape functions return
lists of integer ``(x, y)`` points without duplicates.
"""

import logging
from collections.abc import Iterable

from PIL import Image

from pixelorama_mcp.codec import Patch
from pixelorama_mcp.errors import BridgeError

logger = logging.getLogger(__name__)

__all__ = [
    "auto_scale",
    "ellipse",
    "flood_fill",
    "line",
    "overlay_grid",
    "points_to_patch",
    "rect",
    "shape_patch",
    "upscale",
]

Color = tuple[int, int, int, int]
Point = tuple[int, int]

# Grid lines are mid-grey at 50% opacity, composited over the pixel: visible on
# both light and dark pixels, and still visible (as translucent grey) on
# transparent ones.
_GRID_RGB = (128, 128, 128)
_GRID_ALPHA = 128


def line(x0: int, y0: int, x1: int, y1: int) -> list[Point]:
    """Return the Bresenham line from (x0, y0) to (x1, y1), endpoints included."""
    points: list[Point] = []
    dx, dy = abs(x1 - x0), -abs(y1 - y0)
    sx = 1 if x0 < x1 else -1
    sy = 1 if y0 < y1 else -1
    err = dx + dy
    x, y = x0, y0
    while True:
        points.append((x, y))
        if x == x1 and y == y1:
            return points
        e2 = 2 * err
        if e2 >= dy:
            err += dy
            x += sx
        if e2 <= dx:
            err += dx
            y += sy


def _check_size(w: int, h: int, what: str) -> None:
    """Raise ``BAD_PARAMS`` unless the box is at least 1x1."""
    if w < 1 or h < 1:
        raise BridgeError("BAD_PARAMS", f"A {what} needs width and height of at least 1, got {w}x{h}.")


def rect(x: int, y: int, w: int, h: int, filled: bool) -> list[Point]:
    """Return the pixels of a ``w`` x ``h`` rectangle with top-left (x, y)."""
    _check_size(w, h, "rectangle")
    points: list[Point] = []
    for yy in range(y, y + h):
        on_edge_row = yy in (y, y + h - 1)
        for xx in range(x, x + w):
            if filled or on_edge_row or xx in (x, x + w - 1):
                points.append((xx, yy))
    return points


def _ellipse_outline(x: int, y: int, w: int, h: int) -> list[Point]:
    """Port of Pixelorama's ``DrawingAlgos.get_ellipse_points(pos, size)`` (MIT; see
    THIRD_PARTY_NOTICES.md).

    Bresenham ellipse (easyfilter.html): ``size`` is the number of pixels, so
    the box spans ``x .. x + w - 1``. Points may repeat; callers de-duplicate.
    """
    out: list[Point] = []
    x0, x1, y0, y1 = x, x + w - 1, y, y + h - 1
    a, b = abs(x1 - x0), abs(y1 - y0)
    b1 = b & 1
    dx = 4 * (1 - a) * b * b
    dy = 4 * (b1 + 1) * a * a
    err = dx + dy + b1 * a * a
    y0 += (b + 1) // 2
    y1 = y0 - b1
    a *= 8 * a
    b1 = 8 * b * b
    while x0 <= x1:
        out += [(x1, y0), (x0, y0), (x0, y1), (x1, y1)]
        e2 = 2 * err
        if e2 <= dy:
            y0 += 1
            y1 -= 1
            dy += a
            err += dy
        if e2 >= dx or 2 * err > dy:
            x0 += 1
            x1 -= 1
            dx += b1
            err += dx
    while y0 - y1 < b:
        out += [(x0 - 1, y0), (x1 + 1, y0), (x0 - 1, y1), (x1 + 1, y1)]
        y0 += 1
        y1 -= 1
    return out


def _ellipse_fill_points(x: int, y: int, w: int, h: int, border: set[Point]) -> list[Point]:
    """Port of the filling pass of Pixelorama's ``get_ellipse_points_filled`` (thickness 1;
    MIT, see THIRD_PARTY_NOTICES.md)."""
    out: list[Point] = []
    for ix in range(1, -(-w // 2)):
        fill = prev_is_true = False
        for iy in range(-(-h // 2)):
            bit = (x + ix, y + iy) in border
            if bit and not fill:
                prev_is_true = True
                continue
            if not bit and (fill or prev_is_true):
                out += [
                    (x + ix, y + iy),
                    (x + ix, y + h - iy - 1),
                    (x + w - ix - 1, y + iy),
                    (x + w - ix - 1, y + h - iy - 1),
                ]
                if prev_is_true:
                    fill = True
                    prev_is_true = False
            elif bit and fill:
                break
    return out


def _pixelorama_ellipse(x: int, y: int, w: int, h: int, filled: bool) -> list[Point]:
    """Pixelorama's ellipse (outline, or outline plus filling) for a box."""
    border = dict.fromkeys(_ellipse_outline(x, y, w, h))
    if not filled:
        return list(border)
    found = dict(border)
    found.update(dict.fromkeys(_ellipse_fill_points(x, y, w, h, set(border))))
    return list(found)


def _touches_box(points: list[Point], x: int, y: int, w: int, h: int) -> bool:
    """Return True if ``points`` reach all four sides of the box."""
    xs = {p[0] for p in points}
    ys = {p[1] for p in points}
    return {x, x + w - 1} <= xs and {y, y + h - 1} <= ys


def ellipse(x: int, y: int, w: int, h: int, filled: bool) -> list[Point]:
    """Return an ellipse inscribed in the ``w`` x ``h`` box with top-left (x, y).

    The pixels are those of Pixelorama's own ellipse tool for the same box
    (``get_ellipse_points`` and ``get_ellipse_points_filled``), so the
    assistant's ellipses look like hand-drawn ones. One case deviates, because
    Pixelorama's algorithm itself breaks the box contract there:

    * Tall narrow boxes (for example 3x8, 4x7, 6x20) leave the top and bottom
      rows empty. For those the ellipse of the transposed box is computed with
      the same algorithm and flipped back.
    """
    _check_size(w, h, "ellipse")
    points = _pixelorama_ellipse(x, y, w, h, filled)
    if _touches_box(points, x, y, w, h):
        return points
    flipped = _pixelorama_ellipse(y, x, h, w, filled)
    return [(py, px) for px, py in flipped]


def _ellipse_border(x: int, y: int, w: int, h: int) -> list[Point]:
    """The outline points :func:`ellipse` uses for the box (transposed for tall narrow boxes)."""
    border = _ellipse_outline(x, y, w, h)
    if _touches_box(border, x, y, w, h):
        return border
    return [(py, px) for px, py in _ellipse_outline(y, x, h, w)]


def shape_patch(
    shape: str,
    x0: int,
    y0: int,
    x1: int,
    y1: int,
    color: Color,
    filled: bool,
    clip: tuple[int, int, int, int],
) -> tuple[int, int, Patch] | None:
    """Paint a line, rectangle or ellipse straight into a patch limited to ``clip``.

    ``(x0, y0)`` and ``(x1, y1)`` are the endpoints of a line or opposite corners of a
    rectangle or ellipse box, in either order, inclusive. ``clip`` is ``(x, y, width,
    height)``. The pixels equal those of :func:`line`, :func:`rect` and :func:`ellipse`,
    but no list of every pixel is built: filled interiors are written as row slices.

    Returns:
        ``(x, y, patch)`` covering the overlap of the shape's bounding box with ``clip``,
        or None when they do not overlap.
    """
    left, top = min(x0, x1), min(y0, y1)
    w, h = abs(x1 - x0) + 1, abs(y1 - y0) + 1
    cx, cy, cw, ch = clip
    ax, ay = max(left, cx), max(top, cy)
    bx, by = min(left + w, cx + cw), min(top + h, cy + ch)
    if bx <= ax or by <= ay:
        return None
    pw = bx - ax
    data = bytearray(pw * (by - ay) * 4)
    pixel = bytes(color)

    def span(y: int, xa: int, xb: int) -> None:
        """Paint canvas row ``y`` from ``xa`` to ``xb`` inclusive, inside the overlap."""
        xa, xb = max(xa, ax), min(xb, bx - 1)
        if ay <= y < by and xa <= xb:
            i = ((y - ay) * pw + xa - ax) * 4
            data[i : i + (xb - xa + 1) * 4] = pixel * (xb - xa + 1)

    if shape == "rect":
        for y in range(ay, by):
            if filled or y in (top, top + h - 1):
                span(y, left, left + w - 1)
            else:
                span(y, left, left)
                span(y, left + w - 1, left + w - 1)
    else:
        points = line(x0, y0, x1, y1) if shape == "line" else _ellipse_border(left, top, w, h)
        if shape == "ellipse" and filled:
            rows: dict[int, list[int]] = {}
            for px, py in points:
                lo_hi = rows.setdefault(py, [px, px])
                lo_hi[0], lo_hi[1] = min(lo_hi[0], px), max(lo_hi[1], px)
            for py, (lo, hi) in rows.items():
                span(py, lo, hi)
        else:
            for px, py in points:
                span(py, px, px)
    return ax, ay, Patch(pw, by - ay, bytes(data))


def points_to_patch(points: Iterable[Point], color: Color) -> tuple[int, int, Patch]:
    """Paint ``points`` in ``color`` onto the smallest patch that holds them.

    Returns:
        ``(x, y, patch)``: the patch origin and a patch transparent elsewhere.

    Raises:
        BridgeError: ``BAD_PARAMS`` if there are no points.
    """
    pts = list(points)
    if not pts:
        raise BridgeError("BAD_PARAMS", "There are no points to draw.")
    min_x = min(p[0] for p in pts)
    min_y = min(p[1] for p in pts)
    width = max(p[0] for p in pts) - min_x + 1
    height = max(p[1] for p in pts) - min_y + 1
    data = bytearray(width * height * 4)
    pixel = bytes(color)
    for px, py in pts:
        i = ((py - min_y) * width + (px - min_x)) * 4
        data[i : i + 4] = pixel
    return min_x, min_y, Patch(width, height, bytes(data))


def flood_fill(patch: Patch, x: int, y: int, color: Color, tolerance: int = 0) -> Patch:
    """Return a same-size patch holding only the newly filled pixels.

    The fill is 4-connected from (x, y) over pixels whose every channel is
    within ``tolerance`` (0 to 255) of the start pixel in every channel, alpha
    included. Two fully transparent pixels always match, whatever their RGB. If the start pixel already equals ``color``
    the result is entirely transparent. It uses an explicit stack, so large
    patches cannot hit the recursion limit.

    Raises:
        BridgeError: ``BAD_PARAMS`` if the start is outside the patch or the
            tolerance is outside 0 to 255.
    """
    w, h, data = patch.width, patch.height, patch.rgba
    if not (0 <= x < w and 0 <= y < h):
        raise BridgeError("BAD_PARAMS", f"Fill start ({x}, {y}) is outside the {w}x{h} image.")
    if not 0 <= tolerance <= 255:
        raise BridgeError("BAD_PARAMS", f"Tolerance must be 0 to 255, got {tolerance}.")
    out = bytearray(w * h * 4)
    start = (y * w + x) * 4
    target = data[start : start + 4]
    fill = bytes(color)
    if target == fill:
        return Patch(w, h, bytes(out))
    tr, tg, tb, ta = target
    target_clear = ta == 0

    def matches(i: int) -> bool:
        if data[i + 3] == 0 and target_clear:
            return True  # all fully transparent pixels are one colour
        return (
            abs(data[i] - tr) <= tolerance
            and abs(data[i + 1] - tg) <= tolerance
            and abs(data[i + 2] - tb) <= tolerance
            and abs(data[i + 3] - ta) <= tolerance
        )

    seen = bytearray(w * h)
    seen[y * w + x] = 1
    stack = [(x, y)]
    while stack:
        cx, cy = stack.pop()
        out[(cy * w + cx) * 4 : (cy * w + cx) * 4 + 4] = fill
        for nx, ny in ((cx - 1, cy), (cx + 1, cy), (cx, cy - 1), (cx, cy + 1)):
            if 0 <= nx < w and 0 <= ny < h and not seen[ny * w + nx]:
                seen[ny * w + nx] = 1
                if matches((ny * w + nx) * 4):
                    stack.append((nx, ny))
    return Patch(w, h, bytes(out))


def upscale(patch: Patch, factor: int) -> Patch:
    """Return ``patch`` enlarged ``factor`` times with nearest-neighbour sampling."""
    if factor < 1:
        raise BridgeError("BAD_PARAMS", f"Scale factor must be at least 1, got {factor}.")
    if factor == 1:
        return patch
    image = Image.frombytes("RGBA", (patch.width, patch.height), patch.rgba)
    big = image.resize((patch.width * factor, patch.height * factor), Image.Resampling.NEAREST)
    return Patch(big.width, big.height, big.tobytes())


def auto_scale(width: int, height: int, target: int = 512, max_factor: int = 16) -> int:
    """Return the largest integer factor keeping the longer side within ``target``.

    The result is capped at ``max_factor`` and is never below 1.
    """
    if width < 1 or height < 1:
        raise BridgeError("BAD_PARAMS", f"Image size must be at least 1x1, got {width}x{height}.")
    return max(1, min(max_factor, target // max(width, height)))


def overlay_grid(patch: Patch, cell: int) -> Patch:
    """Draw 1-pixel grid lines every ``cell`` pixels over an upscaled patch.

    Lines run along the left and top edge of every cell (columns and rows
    ``0, cell, 2*cell, ...``). Each line pixel is mid-grey at 50% opacity
    composited over what is there, so it shows on light, dark and transparent
    pixels alike.

    Raises:
        BridgeError: ``BAD_PARAMS`` if ``cell`` is under 2.
    """
    if cell < 2:
        raise BridgeError("BAD_PARAMS", f"Grid cell size must be at least 2, got {cell}.")
    w, h = patch.width, patch.height
    data = bytearray(patch.rgba)
    for yy in range(h):
        for xx in range(w):
            if xx % cell and yy % cell:
                continue
            i = (yy * w + xx) * 4
            da = data[i + 3]
            out_a = _GRID_ALPHA + da * (255 - _GRID_ALPHA) // 255
            for c in range(3):
                num = _GRID_RGB[c] * _GRID_ALPHA * 255 + data[i + c] * da * (255 - _GRID_ALPHA)
                data[i + c] = min(255, num // (out_a * 255)) if out_a else 0
            data[i + 3] = out_a
    return Patch(w, h, bytes(data))
