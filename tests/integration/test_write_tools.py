"""The drawing MCP tools, end to end against the real Pixelorama (each test on its own new
32x32 project from the fresh_project fixture)."""

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import anyio
import pytest
from bridge_helpers import get
from mcp import Client
from mcp.types import TextContent
from PIL import Image

from pixelorama_mcp import server
from pixelorama_mcp.codec import Patch, parse_color

pytestmark = pytest.mark.integration

RED = (255, 0, 0, 255)
GREEN = (0, 255, 0, 255)
BLUE = (0, 0, 255, 255)
CLEAR = (0, 0, 0, 0)


@pytest.fixture(autouse=True, scope="module")
def _drop_tool_connection() -> Iterator[None]:
    """Close the MCP server's own bridge connection when this module is done."""
    yield
    server.client.close()


async def _call(name: str, args: dict[str, Any]) -> Any:
    async with Client(server.app) as client:
        return await client.call_tool(name, args)


def tool(name: str, **args: Any) -> Any:
    """Call an MCP tool for real; return its text (or data) and fail on a tool error."""
    result = anyio.run(_call, name, args)
    assert not result.is_error, f"{name} failed: {result.content[0].text}"
    structured = result.structured_content
    if isinstance(structured, dict) and set(structured) == {"result"}:
        return structured["result"]
    return structured if structured is not None else result.content[0].text


def tool_error(name: str, **args: Any) -> str:
    """Call an MCP tool that must fail as a tool error; return its text."""
    result = anyio.run(_call, name, args)
    assert result.is_error, f"{name} should have failed"
    return "".join(c.text for c in result.content if isinstance(c, TextContent))


def pixel(patch: Patch, x: int, y: int) -> tuple[int, int, int, int]:
    """One pixel of a whole-canvas patch."""
    i = (y * patch.width + x) * 4
    r, g, b, a = patch.rgba[i : i + 4]
    return (r, g, b, a)


def opaque(patch: Patch) -> set[tuple[int, int]]:
    """Every (x, y) whose alpha is above zero."""
    return {
        (x, y)
        for y in range(patch.height)
        for x in range(patch.width)
        if pixel(patch, x, y)[3]
    }


def blank(described: dict[str, Any]) -> bytes:
    """The RGBA bytes of a fully transparent canvas of the described project's size."""
    return bytes(described["width"] * described["height"] * 4)


def cells(rows: list[str], legend: dict[str, str]) -> list[list[str]]:
    """A grid as per-cell colours, so grids with different legend characters compare equal."""
    return [["clear" if c == "." else legend[c] for c in row] for row in rows]


def test_draw_pixels_then_read_pixels_round_trips(bridge, fresh_project):
    rows = [
        "..aabb..",
        ".abbbba.",
        "abbccbba",
        "abcccc.a",
        "abbccbba",
        ".abbbba.",
        "..aabb..",
        "........",
    ]
    legend = {"a": "#102030", "b": "#ff8800", "c": "#00aa55"}
    text = tool("pixelorama_draw_pixels", rows=rows, legend=legend, x=10, y=12)
    assert "pixels changed" in text and "x=10" in text and "y=12" in text
    back = tool("pixelorama_read_pixels", frame=0, layer=0, region=[10, 12, 8, 8])
    expected = cells(rows, {k: v + "ff" for k, v in legend.items()})
    assert cells(back["rows"], back["legend"]) == expected
    drawn = sum(c != "." for row in rows for c in row)
    assert len(opaque(get(bridge))) == drawn  # nothing outside the sprite


def test_dots_leave_pixels_alone_unless_erase_dots(bridge, fresh_project):
    tool("pixelorama_draw_pixels", rows=["###"], legend={"#": "#f00"}, x=5, y=5)
    tool("pixelorama_draw_pixels", rows=[".#."], legend={"#": "#00f"}, x=5, y=5)
    canvas = get(bridge)
    assert [pixel(canvas, 5 + i, 5) for i in range(3)] == [RED, BLUE, RED]
    tool("pixelorama_draw_pixels", rows=["#.#"], legend={"#": "#00f"}, x=5, y=5, erase_dots=True)
    canvas = get(bridge)
    assert [pixel(canvas, 5 + i, 5) for i in range(3)] == [BLUE, CLEAR, BLUE]


def test_shapes_have_exact_pixels(bridge, fresh_project):
    tool("pixelorama_draw_shape", shape="rect", x=9, y=6, x2=2, y2=2, color="#f00")
    tool("pixelorama_draw_shape", shape="ellipse", x=20, y=20, x2=31, y2=27, color="#0f0", filled=True)
    tool("pixelorama_draw_shape", shape="line", x=22, y=2, x2=29, y2=7, color="#00f")
    canvas = get(bridge)
    box = {(x, y) for x in range(2, 10) for y in range(2, 7)}
    rect_pixels = {p for p in opaque(canvas) if p[0] < 12 and p[1] < 12}
    assert len(rect_pixels) == 22  # 8x5 outline
    assert rect_pixels == {p for p in box if p[0] in (2, 9) or p[1] in (2, 6)}
    assert pixel(canvas, 2, 2) == RED and pixel(canvas, 9, 6) == RED and pixel(canvas, 5, 4) == CLEAR
    ellipse = {p for p in opaque(canvas) if 20 <= p[0] <= 31 and 20 <= p[1] <= 27}
    assert len(ellipse) == 72
    assert pixel(canvas, 25, 23) == GREEN and pixel(canvas, 26, 20) == GREEN
    assert pixel(canvas, 20, 20) == CLEAR  # a corner of the box is not in an ellipse
    line = {p for p in opaque(canvas) if p[0] >= 20 and p[1] < 12}
    assert line == {(22, 2), (23, 3), (24, 3), (25, 4), (26, 5), (27, 6), (28, 6), (29, 7)}
    assert pixel(canvas, 29, 7) == BLUE


def test_fill_an_enclosed_area(bridge, fresh_project):
    tool("pixelorama_draw_shape", shape="rect", x=4, y=4, x2=13, y2=11, color="#000")
    before = get(bridge)
    text = tool("pixelorama_fill", x=6, y=6, color="#f00")
    assert "48 pixels changed" in text  # the 8x6 interior
    after = get(bridge)
    changed = {p for p in opaque(after) if pixel(after, *p) != pixel(before, *p)}
    assert len(changed) == 48 and all(5 <= x <= 12 and 5 <= y <= 10 for x, y in changed)
    assert all(pixel(after, x, y) == (0, 0, 0, 255) for x, y in opaque(before))  # outline intact

    again = tool("pixelorama_fill", x=6, y=6, color="#f00")
    assert "0 pixels changed" in again
    assert get(bridge) == after
    # No undo step was made for the repeat: the very next undo is the first fill.
    assert tool("pixelorama_undo") == "Undid: Claude: fill."
    assert tool("pixelorama_undo") == "Undid: Claude: draw rectangle."


def test_fill_outside_the_canvas_is_refused(bridge, fresh_project):
    assert tool_error("pixelorama_fill", x=fresh_project["width"], y=0, color="#f00").startswith("BAD_PARAMS:")
    assert get(bridge).rgba == blank(fresh_project)


def test_erase_a_region_then_everything(bridge, fresh_project):
    tool("pixelorama_draw_shape", shape="rect", x=0, y=0, x2=9, y2=9, color="#f00", filled=True)
    text = tool("pixelorama_erase", region=[2, 2, 3, 3])
    assert "9 pixels changed" in text
    canvas = get(bridge)
    assert len(opaque(canvas)) == 100 - 9 and pixel(canvas, 3, 3) == CLEAR
    assert pixel(canvas, 1, 1) == RED and pixel(canvas, 5, 5) == RED
    text = tool("pixelorama_erase")
    assert "91 pixels changed" in text
    assert get(bridge).rgba == blank(fresh_project)


def test_a_transparent_colour_erases_the_shape(bridge, fresh_project):
    tool("pixelorama_draw_shape", shape="rect", x=0, y=0, x2=5, y2=5, color="#f00", filled=True)
    text = tool("pixelorama_draw_shape", shape="rect", x=2, y=2, x2=3, y2=3, color="#00000000", filled=True)
    assert "4 pixels changed" in text
    canvas = get(bridge)
    assert {pixel(canvas, x, y) for x in (2, 3) for y in (2, 3)} == {CLEAR}
    assert pixel(canvas, 1, 1) == RED and len(opaque(canvas)) == 36 - 4
    fill_text = tool("pixelorama_fill", x=0, y=0, color="#00000000")  # clears the red ring
    assert "32 pixels changed" in fill_text
    assert get(bridge).rgba == blank(fresh_project)


def test_paste_image_in_each_mode(bridge, fresh_project, tmp_path: Path):
    source = Image.new("RGBA", (3, 1))
    source.putdata([RED, CLEAR, (255, 255, 255, 128)])
    path = tmp_path / "strip.png"
    source.save(path, format="PNG")
    row = {"rows": ["###"], "legend": {"#": "#0f0"}, "x": 20, "y": 20}

    def line() -> list[tuple[int, int, int, int]]:
        canvas = get(bridge)
        return [pixel(canvas, 20 + i, 20) for i in range(3)]

    tool("pixelorama_draw_pixels", **row)
    assert "Pasted strip.png" in tool("pixelorama_paste_image", path=str(path), x=20, y=20)
    blended = line()
    assert blended[0] == RED and blended[1] == GREEN
    assert blended[2][3] == 255 and blended[2] not in (GREEN, (255, 255, 255, 128))

    tool("pixelorama_draw_pixels", **row)
    tool("pixelorama_paste_image", path=str(path), x=20, y=20, mode="mask")
    assert line() == [RED, GREEN, (255, 255, 255, 128)]

    tool("pixelorama_draw_pixels", **row)
    tool("pixelorama_paste_image", path=str(path), x=20, y=20, mode="replace")
    assert line() == [RED, CLEAR, (255, 255, 255, 128)]


def test_paste_image_problems_are_tool_errors(bridge, fresh_project, tmp_path: Path):
    assert tool_error("pixelorama_paste_image", path="relative.png").startswith("BAD_PARAMS:")
    assert tool_error("pixelorama_paste_image", path=str(tmp_path / "x.png")).startswith("IO_ERROR:")
    assert get(bridge).rgba == blank(fresh_project)


def test_undo_and_redo_walk_the_history(bridge, fresh_project):
    tool("pixelorama_draw_pixels", rows=["#"], legend={"#": "#f00"}, x=1, y=1)
    tool("pixelorama_draw_shape", shape="line", x=0, y=10, x2=5, y2=10, color="#0f0")
    tool("pixelorama_draw_shape", shape="ellipse", x=10, y=10, x2=15, y2=15, color="#00f")
    final = get(bridge)
    assert tool("pixelorama_undo") == "Undid: Claude: draw ellipse."
    assert tool("pixelorama_undo") == "Undid: Claude: draw line."
    assert tool("pixelorama_undo") == "Undid: Claude: draw pixels."
    assert tool("pixelorama_undo") == "Nothing to undo."
    assert get(bridge).rgba == blank(fresh_project)
    assert tool("pixelorama_redo") == "Redid: Claude: draw pixels."
    assert tool("pixelorama_redo") == "Redid: Claude: draw line."
    assert tool("pixelorama_redo") == "Redid: Claude: draw ellipse."
    assert tool("pixelorama_redo") == "Nothing to redo."
    assert get(bridge) == final


def test_drawing_partly_off_canvas_reports_the_dropped_pixels(bridge, fresh_project):
    text = tool("pixelorama_draw_shape", shape="rect", x=-3, y=-3, x2=2, y2=2, color="#f00", filled=True)
    assert "9 pixels changed" in text
    assert "27 pixels fell outside the canvas" in text
    assert len(opaque(get(bridge))) == 9


def test_drawing_wholly_off_canvas_says_nothing_changed(bridge, fresh_project):
    text = tool("pixelorama_draw_shape", shape="line", x=-9, y=-9, x2=-5, y2=-5, color="#f00")
    assert "No pixels changed" in text and "25 pixels fell outside the canvas" in text
    assert tool("pixelorama_undo") == "Nothing to undo."  # a no-op makes no undo step


def test_colour_parsing_matches_what_lands_in_the_cel(bridge, fresh_project):
    tool("pixelorama_draw_shape", shape="line", x=0, y=0, x2=0, y2=0, color="#1a2B3c")
    assert pixel(get(bridge), 0, 0) == parse_color("#1a2b3c")


def test_fill_with_a_region_stops_at_the_region_edges(bridge, fresh_project):
    text = tool("pixelorama_fill", x=12, y=12, color="#f00", region=[10, 10, 6, 4])
    assert "24 pixels changed" in text
    canvas = get(bridge)
    assert opaque(canvas) == {(x, y) for x in range(10, 16) for y in range(10, 14)}
    assert tool_error("pixelorama_fill", x=1, y=1, color="#f00", region=[10, 10, 6, 4]).startswith(
        "BAD_PARAMS:"
    )


def test_a_huge_erase_region_on_the_small_canvas_works_and_counts_the_outside(bridge, fresh_project):
    tool("pixelorama_draw_shape", shape="rect", x=0, y=0, x2=9, y2=9, color="#f00", filled=True)
    text = tool("pixelorama_erase", region=[0, 0, 4096, 4096])
    assert "100 pixels changed" in text
    assert f"{4096 * 4096 - fresh_project["width"] * fresh_project["height"]} pixels fell outside the canvas" in text
    assert get(bridge).rgba == blank(fresh_project)


def test_a_huge_shape_is_cropped_to_the_canvas(bridge, fresh_project):
    text = tool("pixelorama_draw_shape", shape="ellipse", x=-2000, y=-2000, x2=2000, y2=2000, color="#0f0", filled=True)
    assert "pixels changed" in text and "outside the canvas" in text
    assert opaque(get(bridge)) == {(x, y) for x in range(fresh_project["width"]) for y in range(fresh_project["height"])}
