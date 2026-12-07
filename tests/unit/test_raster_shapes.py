"""raster.shape_patch must paint exactly what the point functions give, without point lists."""

import time

import pytest

from pixelorama_mcp import raster
from pixelorama_mcp.codec import Patch

COLOR = (10, 20, 30, 255)


def painted(origin: tuple[int, int, Patch]) -> dict[tuple[int, int], tuple[int, ...]]:
    """Canvas (x, y) -> RGBA for every pixel with alpha above zero in a patch."""
    x0, y0, patch = origin
    out = {}
    for py in range(patch.height):
        for px in range(patch.width):
            i = (py * patch.width + px) * 4
            if patch.rgba[i + 3]:
                out[(x0 + px, y0 + py)] = tuple(patch.rgba[i : i + 4])
    return out


def reference(points: list[tuple[int, int]], clip: tuple[int, int, int, int]) -> dict:
    """The expected pixels: the point function's points inside the clip rectangle."""
    cx, cy, cw, ch = clip
    return {p: COLOR for p in points if cx <= p[0] < cx + cw and cy <= p[1] < cy + ch}


def check(shape: str, x0: int, y0: int, x1: int, y1: int, points: list, filled: bool, clip) -> None:
    """Compare shape_patch with the reference inside ``clip`` (and its geometry)."""
    got = raster.shape_patch(shape, x0, y0, x1, y1, COLOR, filled, clip)
    expected = reference(points, clip)
    left, top = min(x0, x1), min(y0, y1)
    right, bottom = max(x0, x1), max(y0, y1)
    cx, cy, cw, ch = clip
    ix0, iy0 = max(left, cx), max(top, cy)
    ix1, iy1 = min(right + 1, cx + cw), min(bottom + 1, cy + ch)
    if ix1 <= ix0 or iy1 <= iy0:
        assert got is None
        assert not expected
        return
    assert got is not None
    assert (got[0], got[1], got[2].width, got[2].height) == (ix0, iy0, ix1 - ix0, iy1 - iy0)
    assert painted(got) == expected, (shape, x0, y0, x1, y1, filled, clip)


def clips_for(left: int, top: int, w: int, h: int) -> list[tuple[int, int, int, int]]:
    """A clip holding the whole shape, plus ones that cut it, miss it, or sit inside it."""
    return [
        (left - 5, top - 5, w + 10, h + 10),
        (left + 1, top, max(1, w - 2), h),
        (left, top + 1, w, max(1, h - 2)),
        (left - 3, top - 3, 4, 4),
        (left + w - 2, top + h - 2, 5, 5),
        (left + w + 2, top, 3, 3),
        (left + w // 2, top + h // 2, 1, 1),
    ]


@pytest.mark.parametrize("filled", [False, True])
def test_rect_matches_the_point_function(filled):
    for w in range(1, 25):
        for h in range(1, 25):
            pts = raster.rect(3, -2, w, h, filled)
            for clip in clips_for(3, -2, w, h):
                check("rect", 3 + w - 1, -2 + h - 1, 3, -2, pts, filled, clip)


@pytest.mark.parametrize("filled", [False, True])
def test_ellipse_matches_the_point_function(filled):
    for w in range(1, 25):
        for h in range(1, 25):
            pts = raster.ellipse(-4, 7, w, h, filled)
            for clip in clips_for(-4, 7, w, h):
                check("ellipse", -4, 7, -4 + w - 1, 7 + h - 1, pts, filled, clip)


def test_line_matches_the_point_function_in_every_octant():
    for dx in range(-9, 10):
        for dy in range(-9, 10):
            x1, y1 = 5 + dx, 5 + dy
            pts = raster.line(5, 5, x1, y1)
            left, top = min(5, x1), min(5, y1)
            w, h = abs(dx) + 1, abs(dy) + 1
            for clip in clips_for(left, top, w, h):
                check("line", 5, 5, x1, y1, pts, False, clip)


def test_a_filled_4096_ellipse_clipped_to_2048_is_quick():
    start = time.perf_counter()
    got = raster.shape_patch("ellipse", 0, 0, 4095, 4095, COLOR, True, (0, 0, 2048, 2048))
    elapsed = time.perf_counter() - start
    assert got is not None and (got[2].width, got[2].height) == (2048, 2048)
    assert elapsed < 2.0, elapsed


def test_a_filled_4096_rect_clipped_to_2048_is_quick():
    start = time.perf_counter()
    got = raster.shape_patch("rect", 0, 0, 4095, 4095, COLOR, True, (0, 0, 2048, 2048))
    elapsed = time.perf_counter() - start
    assert got is not None and got[2].rgba == bytes(COLOR) * (2048 * 2048)
    assert elapsed < 2.0, elapsed


def test_a_4096_point_diagonal_line_clipped_to_64_is_at_most_64_square():
    got = raster.shape_patch("line", 0, 0, 4095, 4095, COLOR, False, (0, 0, 64, 64))
    assert got is not None and got[2].width <= 64 and got[2].height <= 64
    assert len(painted(got)) == 64
