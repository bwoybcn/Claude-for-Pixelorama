"""Unit tests for pixelorama_mcp.codec."""

import base64
import io

import pytest
from PIL import Image

from pixelorama_mcp.codec import (
    LEGEND_ALPHABET,
    Patch,
    format_color,
    grid_to_patch,
    parse_color,
    patch_to_grid,
    patch_to_png,
    png_to_patch,
)
from pixelorama_mcp.errors import BridgeError


def test_parse_color_forms() -> None:
    assert parse_color("#f00") == (255, 0, 0, 255)
    assert parse_color("#FF8000") == (255, 128, 0, 255)
    assert parse_color("#ff000080") == (255, 0, 0, 128)
    assert parse_color("#AbC") == (170, 187, 204, 255)


@pytest.mark.parametrize("bad", ["", "red", "ff0000", "#ff", "#ggg", "#12345", "#1234567", "#ff0000ff0", " #fff"])
def test_parse_color_rejects(bad: str) -> None:
    with pytest.raises(BridgeError) as e:
        parse_color(bad)
    assert e.value.code == "BAD_PARAMS" and repr(bad) in e.value.message


def test_parse_color_rejects_non_string() -> None:
    with pytest.raises(BridgeError) as e:
        parse_color(5)  # type: ignore[arg-type]
    assert e.value.code == "BAD_PARAMS"


def test_format_color() -> None:
    assert format_color((255, 0, 10, 128)) == "#ff000a80"


def test_patch_validation() -> None:
    for w, h, data in [(0, 1, b""), (1, 0, b""), (1, 1, bytes(3)), (2, 1, bytes(4))]:
        with pytest.raises(BridgeError) as e:
            Patch(w, h, data)
        assert e.value.code == "BAD_PARAMS"


def test_patch_wire_roundtrip_and_extra_keys() -> None:
    p = Patch(2, 1, bytes([1, 2, 3, 4, 5, 6, 7, 8]))
    wire = p.to_wire()
    assert wire["width"] == 2 and wire["height"] == 1
    assert base64.b64decode(wire["rgba"]) == p.rgba
    wire["x"], wire["y"], wire["frame"] = 3, 4, 0
    assert Patch.from_wire(wire) == p


def test_from_wire_rejects_bad_input() -> None:
    for bad in [
        {"width": 1, "height": 1, "rgba": "!!notbase64!!"},
        {"width": 1, "height": 1, "rgba": base64.b64encode(bytes(3)).decode()},
        {"width": 1, "height": 1},
        {"rgba": "AAAAAA=="},
    ]:
        with pytest.raises(BridgeError) as e:
            Patch.from_wire(bad)
        assert e.value.code == "BAD_PARAMS"


def test_grid_roundtrip() -> None:
    rows, legend = ["#.", ".A"], {"#": "#ff0000ff", "A": "#00ff0080"}
    p = grid_to_patch(rows, legend)
    assert (p.width, p.height) == (2, 2)
    assert p.rgba[0:4] == bytes([255, 0, 0, 255]) and p.rgba[4:8] == bytes(4)
    assert patch_to_grid(p) == (rows, legend)


def test_ragged_rows_rejected() -> None:
    with pytest.raises(BridgeError) as e:
        grid_to_patch(["##", "#"], {"#": "#000"})
    assert e.value.code == "BAD_PARAMS" and "row 1" in e.value.message


def test_unknown_char_names_position() -> None:
    with pytest.raises(BridgeError) as e:
        grid_to_patch(["#?"], {"#": "#000"})
    assert "row 0" in e.value.message and "column 1" in e.value.message


def test_grid_input_validation() -> None:
    for rows, legend in [
        ([], {"#": "#000"}),
        ([""], {"#": "#000"}),
        (["#"], {"##": "#000"}),
        (["#"], {"#": "#000", ".": "#fff"}),
        (["#"], {"#": "nope"}),
    ]:
        with pytest.raises(BridgeError) as e:
            grid_to_patch(rows, legend)
        assert e.value.code == "BAD_PARAMS"


def test_grid_short_colour_in_legend() -> None:
    p = grid_to_patch(["a"], {"a": "#f00"})
    assert p.rgba == bytes([255, 0, 0, 255])


def test_transparent_pixels_ignore_rgb() -> None:
    p = Patch(2, 1, bytes([9, 9, 9, 0, 1, 2, 3, 0]))
    assert patch_to_grid(p) == ([".."], {})


def test_patch_to_grid_first_seen_order() -> None:
    p = grid_to_patch(["ba"], {"a": "#111111ff", "b": "#222222ff"})
    rows, legend = patch_to_grid(p)
    assert rows == ["#A"]
    assert legend == {"#": "#222222ff", "A": "#111111ff"}


def test_same_rgb_different_alpha_are_distinct() -> None:
    p = Patch(2, 1, bytes([5, 5, 5, 255, 5, 5, 5, 128]))
    rows, legend = patch_to_grid(p)
    assert rows == ["#A"] and len(legend) == 2


def test_alphabet_exactly_fits() -> None:
    n = len(LEGEND_ALPHABET)
    p = Patch(n, 1, b"".join(bytes([i, 0, 0, 255]) for i in range(n)))
    rows, legend = patch_to_grid(p)
    assert len(legend) == n and rows[0] == LEGEND_ALPHABET


def test_too_many_colours_for_grid() -> None:
    n = len(LEGEND_ALPHABET) + 1
    p = Patch(n, 1, b"".join(bytes([i, 0, 0, 255]) for i in range(n)))
    with pytest.raises(BridgeError) as e:
        patch_to_grid(p)
    assert e.value.code == "UNSUPPORTED" and "view" in e.value.message


def test_png_roundtrip() -> None:
    p = Patch(2, 2, bytes([255, 0, 0, 255, 0, 255, 0, 128, 0, 0, 255, 0, 10, 20, 30, 255]))
    data = patch_to_png(p)
    assert data[:8] == b"\x89PNG\r\n\x1a\n"
    back = png_to_patch(data)
    assert (back.width, back.height) == (2, 2)
    # Fully transparent pixel RGB may legitimately be preserved or not; compare others.
    assert back.rgba[:12] == p.rgba[:12] and back.rgba[15] == 255 and back.rgba[12:15] == p.rgba[12:15]


def test_png_to_patch_converts_modes() -> None:
    buf = io.BytesIO()
    Image.new("RGB", (3, 1), (1, 2, 3)).save(buf, format="PNG")
    p = png_to_patch(buf.getvalue())
    assert p.rgba == bytes([1, 2, 3, 255] * 3)


def test_png_to_patch_rejects_garbage() -> None:
    with pytest.raises(BridgeError) as e:
        png_to_patch(b"not a png")
    assert e.value.code == "BAD_PARAMS"
