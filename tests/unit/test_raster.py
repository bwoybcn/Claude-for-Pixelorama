"""Unit tests for pixelorama_mcp.raster."""

import pytest

from pixelorama_mcp.codec import Patch
from pixelorama_mcp.errors import BridgeError
from pixelorama_mcp.raster import (
    auto_scale,
    ellipse,
    flood_fill,
    line,
    overlay_grid,
    points_to_patch,
    rect,
    upscale,
)

RED = (255, 0, 0, 255)
WHITE = (255, 255, 255, 255)
BLACK = (0, 0, 0, 255)


def make_patch(width: int, height: int, pixels: list) -> Patch:
    return Patch(width, height, b"".join(bytes(c) for c in pixels))


def px(p: Patch, x: int, y: int) -> tuple:
    i = (y * p.width + x) * 4
    return tuple(p.rgba[i : i + 4])


def count_opaque(p: Patch) -> int:
    return sum(1 for i in range(3, len(p.rgba), 4) if p.rgba[i] != 0)


def test_line_endpoints_and_length() -> None:
    pts = line(0, 0, 3, 1)
    assert pts[0] == (0, 0) and pts[-1] == (3, 1) and len(pts) == 4


def test_line_single_point_and_reverse_and_vertical() -> None:
    assert line(2, 2, 2, 2) == [(2, 2)]
    assert line(3, 1, 0, 0)[0] == (3, 1) and line(3, 1, 0, 0)[-1] == (0, 0)
    assert line(1, 0, 1, 3) == [(1, 0), (1, 1), (1, 2), (1, 3)]
    assert len(line(0, 0, 5, 5)) == 6


def test_rect_outline_count() -> None:
    assert len(rect(0, 0, 4, 3, filled=False)) == 10
    assert len(rect(0, 0, 4, 3, filled=True)) == 12


def test_rect_thin_has_no_duplicates() -> None:
    for w, h in [(1, 1), (1, 5), (5, 1), (2, 2)]:
        pts = rect(3, 4, w, h, filled=False)
        assert len(pts) == len(set(pts)) == w * h
    assert rect(3, 4, 1, 1, filled=False) == [(3, 4)]


def test_rect_offset_and_bad_size() -> None:
    assert set(rect(5, 6, 2, 2, filled=True)) == {(5, 6), (6, 6), (5, 7), (6, 7)}
    for w, h in [(0, 1), (1, 0), (-1, 3)]:
        with pytest.raises(BridgeError) as e:
            rect(0, 0, w, h, filled=True)
        assert e.value.code == "BAD_PARAMS"


def _grid(pts: list, w: int, h: int, x0: int = 0, y0: int = 0) -> list:
    s = set(pts)
    return ["".join("#" if (x0 + x, y0 + y) in s else "." for x in range(w)) for y in range(h)]


SIZES = [(w, h) for w in range(1, 41) for h in range(1, 41)]


@pytest.mark.parametrize("w,h", SIZES)
def test_ellipse_properties(w: int, h: int) -> None:
    x0, y0 = 10, 20
    outline = ellipse(x0, y0, w, h, filled=False)
    pts = set(outline)
    assert len(outline) == len(pts)
    assert all(x0 <= x < x0 + w and y0 <= y < y0 + h for x, y in pts)
    assert pts == {(2 * x0 + w - 1 - x, y) for x, y in pts}
    assert pts == {(x, 2 * y0 + h - 1 - y) for x, y in pts}
    assert {x for x, _ in pts} >= {x0, x0 + w - 1}
    assert {y for _, y in pts} >= {y0, y0 + h - 1}
    filled_list = ellipse(x0, y0, w, h, filled=True)
    filled = set(filled_list)
    assert len(filled_list) == len(filled)
    assert pts <= filled
    assert all(x0 <= x < x0 + w and y0 <= y < y0 + h for x, y in filled)
    for y in range(y0, y0 + h):
        xs = sorted(x for x, yy in filled if yy == y)
        assert xs and xs == list(range(xs[0], xs[-1] + 1))


def test_ellipse_degenerate() -> None:
    assert ellipse(4, 5, 1, 1, filled=False) == [(4, 5)]
    assert set(ellipse(0, 0, 1, 4, filled=False)) == {(0, 0), (0, 1), (0, 2), (0, 3)}
    assert set(ellipse(0, 0, 4, 1, filled=True)) == {(0, 0), (1, 0), (2, 0), (3, 0)}
    for w, h in [(0, 3), (3, 0)]:
        with pytest.raises(BridgeError) as e:
            ellipse(0, 0, w, h, filled=False)
        assert e.value.code == "BAD_PARAMS"


def test_ellipse_exact_shapes() -> None:
    assert _grid(ellipse(0, 0, 5, 5, False), 5, 5) == [".###.", "#...#", "#...#", "#...#", ".###."]
    assert _grid(ellipse(3, 2, 5, 5, False), 5, 5, 3, 2) == [".###.", "#...#", "#...#", "#...#", ".###."]
    assert _grid(ellipse(0, 0, 5, 5, True), 5, 5) == [".###.", "#####", "#####", "#####", ".###."]


def test_ellipse_pinned_shapes() -> None:
    def shape(w: int, h: int, filled: bool) -> list:
        return _grid(ellipse(0, 0, w, h, filled), w, h)

    assert shape(4, 4, False) == [".##.", "#..#", "#..#", ".##."]
    assert shape(4, 4, True) == [".##.", "####", "####", ".##."]
    assert shape(7, 5, False) == ["..###..", ".#...#.", "#.....#", ".#...#.", "..###.."]
    assert shape(7, 5, True) == ["..###..", ".#####.", "#######", ".#####.", "..###.."]
    assert shape(8, 8, False) == [
        "..####..", ".#....#.", "#......#", "#......#", "#......#", "#......#", ".#....#.", "..####..",
    ]
    assert shape(8, 8, True) == [
        "..####..", ".######.", "########", "########", "########", "########", ".######.", "..####..",
    ]


def test_ellipse_tall_narrow_uses_transposed_shape() -> None:
    # Pixelorama's own algorithm leaves the top and bottom rows of a 3x8 empty;
    # the port flips the 8x3 result instead so the box is covered.
    tall = set(ellipse(0, 0, 3, 8, filled=False))
    wide = set(ellipse(0, 0, 8, 3, filled=False))
    assert tall == {(b, a) for a, b in wide}


def test_points_to_patch() -> None:
    x, y, p = points_to_patch([(5, 7), (7, 8), (5, 7)], RED)
    assert (x, y) == (5, 7) and (p.width, p.height) == (3, 2)
    assert px(p, 0, 0) == RED and px(p, 2, 1) == RED
    assert count_opaque(p) == 2
    assert px(p, 1, 0) == (0, 0, 0, 0)


def test_points_to_patch_negative_and_empty() -> None:
    x, y, p = points_to_patch([(-2, -3)], RED)
    assert (x, y, p.width, p.height) == (-2, -3, 1, 1)
    with pytest.raises(BridgeError) as e:
        points_to_patch([], RED)
    assert e.value.code == "BAD_PARAMS"


def test_flood_fill_stops_at_border() -> None:
    p = make_patch(3, 3, [WHITE, BLACK, WHITE] * 3)
    out = flood_fill(p, 0, 0, RED)
    assert (out.width, out.height) == (3, 3)
    assert count_opaque(out) == 3
    for y in range(3):
        assert px(out, 0, y) == RED
        assert px(out, 1, y)[3] == 0 and px(out, 2, y)[3] == 0


def test_flood_fill_is_four_connected() -> None:
    # diagonal neighbour must not be filled
    p = make_patch(2, 2, [WHITE, BLACK, BLACK, WHITE])
    assert count_opaque(flood_fill(p, 0, 0, RED)) == 1


def test_flood_fill_tolerance() -> None:
    p = make_patch(3, 1, [(100, 100, 100, 255), (105, 100, 100, 255), (120, 100, 100, 255)])
    assert count_opaque(flood_fill(p, 0, 0, RED, tolerance=0)) == 1
    assert count_opaque(flood_fill(p, 0, 0, RED, tolerance=5)) == 2
    assert count_opaque(flood_fill(p, 0, 0, RED, tolerance=255)) == 3


def test_flood_fill_tolerance_reaches_transparent_pixels() -> None:
    # tolerance 255 covers the whole connected region, transparent pixels included
    p = make_patch(3, 1, [RED, (0, 0, 0, 0), WHITE])
    assert count_opaque(flood_fill(p, 2, 0, BLACK, tolerance=255)) == 3
    # alpha difference of 5 is within tolerance 10
    q = make_patch(2, 1, [(100, 100, 100, 5), (100, 100, 100, 0)])
    assert count_opaque(flood_fill(q, 0, 0, RED, tolerance=10)) == 2
    # transparent start reaches a nearly transparent neighbour
    r = make_patch(2, 1, [(0, 0, 0, 0), (9, 9, 9, 3)])
    assert count_opaque(flood_fill(r, 0, 0, RED, tolerance=10)) == 2
    # but not at tolerance 0
    assert count_opaque(flood_fill(r, 0, 0, RED, tolerance=0)) == 1


def test_flood_fill_transparent_region_and_same_colour() -> None:
    p = make_patch(2, 1, [(0, 0, 0, 0), (0, 0, 0, 0)])
    assert count_opaque(flood_fill(p, 1, 0, RED)) == 2
    q = make_patch(2, 1, [RED, WHITE])
    assert count_opaque(flood_fill(q, 0, 0, RED)) == 0


def test_flood_fill_out_of_bounds_and_bad_tolerance() -> None:
    p = make_patch(1, 1, [WHITE])
    for x, y in [(1, 0), (0, 1), (-1, 0), (0, -1)]:
        with pytest.raises(BridgeError) as e:
            flood_fill(p, x, y, RED)
        assert e.value.code == "BAD_PARAMS"
    with pytest.raises(BridgeError):
        flood_fill(p, 0, 0, RED, tolerance=256)


def test_flood_fill_large_blank_does_not_recurse() -> None:
    p = Patch(512, 512, bytes(512 * 512 * 4))
    assert count_opaque(flood_fill(p, 0, 0, RED)) == 512 * 512


def test_upscale() -> None:
    p = make_patch(2, 1, [RED, BLACK])
    u = upscale(p, 3)
    assert (u.width, u.height) == (6, 3)
    assert px(u, 2, 2) == RED and px(u, 3, 0) == BLACK
    assert upscale(p, 1) == p
    for f in (0, -1):
        with pytest.raises(BridgeError) as e:
            upscale(p, f)
        assert e.value.code == "BAD_PARAMS"


def test_auto_scale() -> None:
    assert auto_scale(16, 16) == 16
    assert auto_scale(64, 32) == 8
    assert auto_scale(2048, 2048) == 1
    assert auto_scale(1, 1) == 16
    assert auto_scale(100, 10) == 5
    assert auto_scale(16, 16, target=1024, max_factor=64) == 64


def test_overlay_grid() -> None:
    p = Patch(8, 8, bytes([255, 255, 255, 255]) * 64)
    g = overlay_grid(p, 4)
    assert (g.width, g.height) == (8, 8)
    assert px(g, 1, 1) == WHITE  # cell interior untouched
    assert px(g, 4, 1) != WHITE and px(g, 1, 4) != WHITE and px(g, 0, 0) != WHITE
    dark = overlay_grid(Patch(8, 8, bytes([0, 0, 0, 255]) * 64), 4)
    assert px(dark, 4, 1) != BLACK
    assert px(g, 4, 1)[3] == 255
    assert p.rgba == bytes([255, 255, 255, 255]) * 64  # input not mutated
    with pytest.raises(BridgeError) as e:
        overlay_grid(p, 1)
    assert e.value.code == "BAD_PARAMS"


def test_overlay_grid_on_transparent_stays_visible() -> None:
    g = overlay_grid(Patch(4, 4, bytes(64)), 2)
    assert px(g, 0, 0)[3] > 0 and px(g, 1, 1) == (0, 0, 0, 0)
