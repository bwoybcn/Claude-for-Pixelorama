"""Pure conversions between colours, RGBA patches, text grids and PNG data.

A :class:`Patch` is a rectangle of raw RGBA8 pixels (row-major, 4 bytes per
pixel). The text-grid format is the way the assistant reads and draws
sprites: one string per row, one character per pixel, with a legend mapping
characters to ``#rrggbbaa`` colours. ``.`` is always fully transparent.
"""

import base64
import binascii
import io
import logging
import re
from dataclasses import dataclass
from typing import Any

from PIL import Image

from pixelorama_mcp.errors import BridgeError

logger = logging.getLogger(__name__)

__all__ = [
    "LEGEND_ALPHABET",
    "TRANSPARENT_CHAR",
    "Patch",
    "format_color",
    "grid_to_patch",
    "parse_color",
    "patch_to_grid",
    "patch_to_png",
    "png_to_patch",
]

Color = tuple[int, int, int, int]

LEGEND_ALPHABET = "#ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789@%&*+=?~^"
TRANSPARENT_CHAR = "."

_COLOR_RE = re.compile(r"#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{6}|[0-9a-fA-F]{8})")


def parse_color(text: str) -> Color:
    """Parse ``#rgb``, ``#rrggbb`` or ``#rrggbbaa`` (any case) into RGBA ints.

    ``#rgb`` expands each digit, so ``#f00`` is ``(255, 0, 0, 255)``. Colours
    without an alpha part are fully opaque.

    Raises:
        BridgeError: ``BAD_PARAMS`` if ``text`` is not one of those forms.
    """
    if not isinstance(text, str) or not _COLOR_RE.fullmatch(text):
        raise BridgeError(
            "BAD_PARAMS",
            f"Invalid colour {text!r}: use #rgb, #rrggbb or #rrggbbaa hex (for example #ff0000).",
        )
    digits = text[1:]
    if len(digits) == 3:
        digits = "".join(ch * 2 for ch in digits)
    if len(digits) == 6:
        digits += "ff"
    return (
        int(digits[0:2], 16),
        int(digits[2:4], 16),
        int(digits[4:6], 16),
        int(digits[6:8], 16),
    )


def format_color(rgba: Color) -> str:
    """Return ``rgba`` as lowercase ``#rrggbbaa``."""
    r, g, b, a = rgba
    return f"#{r:02x}{g:02x}{b:02x}{a:02x}"


@dataclass(frozen=True)
class Patch:
    """A width x height block of RGBA8 pixels, row-major."""

    width: int
    height: int
    rgba: bytes

    def __post_init__(self) -> None:
        """Validate the dimensions and the data length."""
        if isinstance(self.rgba, (bytearray, memoryview)):
            object.__setattr__(self, "rgba", bytes(self.rgba))
        if not isinstance(self.rgba, bytes):
            raise BridgeError("BAD_PARAMS", "Pixel data must be bytes.")
        if (
            not isinstance(self.width, int)
            or not isinstance(self.height, int)
            or self.width < 1
            or self.height < 1
        ):
            raise BridgeError(
                "BAD_PARAMS",
                f"Patch size must be at least 1x1, got {self.width!r}x{self.height!r}.",
            )
        expected = self.width * self.height * 4
        if len(self.rgba) != expected:
            raise BridgeError(
                "BAD_PARAMS",
                f"Pixel data is {len(self.rgba)} bytes but a {self.width}x{self.height} "
                f"patch needs {expected} (width x height x 4).",
            )

    def to_wire(self) -> dict[str, Any]:
        """Return the wire form: ``width``, ``height`` and base64 ``rgba``."""
        return {
            "width": self.width,
            "height": self.height,
            "rgba": base64.b64encode(self.rgba).decode("ascii"),
        }

    @classmethod
    def from_wire(cls, data: dict[str, Any]) -> "Patch":
        """Build a patch from a wire dictionary; extra keys are ignored.

        Raises:
            BridgeError: ``BAD_PARAMS`` for missing keys, bad base64 or a
                length that does not match the size.
        """
        try:
            width, height, encoded = data["width"], data["height"], data["rgba"]
        except (KeyError, TypeError) as exc:
            raise BridgeError("BAD_PARAMS", "Pixel data needs width, height and rgba.") from exc
        if not isinstance(encoded, str):
            raise BridgeError("BAD_PARAMS", "Pixel data rgba must be a base64 string.")
        try:
            raw = base64.b64decode(encoded, validate=True)
        except (binascii.Error, ValueError) as exc:
            raise BridgeError("BAD_PARAMS", "Pixel data rgba is not valid base64.") from exc
        return cls(width, height, raw)


def grid_to_patch(rows: list[str], legend: dict[str, str]) -> Patch:
    """Convert a text grid and legend to a patch.

    Args:
        rows: One string per row, one character per pixel, all the same length.
        legend: Single character -> colour text (see :func:`parse_color`).
            ``.`` is reserved for fully transparent and must not be listed.

    Raises:
        BridgeError: ``BAD_PARAMS`` naming the row and column (0-based) of
            ragged rows or characters missing from the legend.
    """
    if not rows:
        raise BridgeError("BAD_PARAMS", "The grid has no rows.")
    palette: dict[str, bytes] = {TRANSPARENT_CHAR: bytes(4)}
    for key, text in legend.items():
        if not isinstance(key, str) or len(key) != 1:
            raise BridgeError("BAD_PARAMS", f"Legend key {key!r} must be a single character.")
        if key == TRANSPARENT_CHAR:
            raise BridgeError(
                "BAD_PARAMS", "'.' is always fully transparent and must not be in the legend."
            )
        palette[key] = bytes(parse_color(text))
    width = len(rows[0])
    if width == 0:
        raise BridgeError("BAD_PARAMS", "Grid row 0 is empty.")
    out = bytearray()
    for r, row in enumerate(rows):
        if len(row) != width:
            raise BridgeError(
                "BAD_PARAMS",
                f"Grid row {r} has {len(row)} characters but row 0 has {width}; "
                "all rows must be the same length.",
            )
        for c, ch in enumerate(row):
            pixel = palette.get(ch)
            if pixel is None:
                raise BridgeError(
                    "BAD_PARAMS",
                    f"Grid row {r}, column {c}: character {ch!r} is not in the legend "
                    "(only '.' is built in).",
                )
            out += pixel
    return Patch(width, len(rows), bytes(out))


def patch_to_grid(patch: Patch) -> tuple[list[str], dict[str, str]]:
    """Convert a patch to a text grid and legend.

    Characters are taken from :data:`LEGEND_ALPHABET` in first-seen order. Any
    pixel with alpha 0 is ``.`` whatever its RGB; other distinct RGBA values
    get distinct characters.

    Raises:
        BridgeError: ``UNSUPPORTED`` if there are more distinct colours than
            legend characters.
    """
    chars: dict[bytes, str] = {}
    rows: list[str] = []
    data = patch.rgba
    for y in range(patch.height):
        row: list[str] = []
        base = y * patch.width * 4
        for x in range(patch.width):
            i = base + x * 4
            if data[i + 3] == 0:
                row.append(TRANSPARENT_CHAR)
                continue
            key = data[i : i + 4]
            ch = chars.get(key)
            if ch is None:
                if len(chars) >= len(LEGEND_ALPHABET):
                    raise BridgeError(
                        "UNSUPPORTED",
                        f"More than {len(LEGEND_ALPHABET)} distinct colours: too many for a "
                        "text grid. Use the view tool to see it as an image, or read a "
                        "smaller region.",
                    )
                ch = LEGEND_ALPHABET[len(chars)]
                chars[key] = ch
            row.append(ch)
        rows.append("".join(row))
    legend = {ch: format_color(tuple(key)) for key, ch in chars.items()}  # type: ignore[arg-type]
    return rows, legend


def patch_to_png(patch: Patch) -> bytes:
    """Encode a patch as PNG bytes."""
    image = Image.frombytes("RGBA", (patch.width, patch.height), patch.rgba)
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def png_to_patch(data: bytes) -> Patch:
    """Decode PNG (or any Pillow-readable image) bytes into a patch.

    Raises:
        BridgeError: ``BAD_PARAMS`` if the data is not a readable image.
    """
    try:
        with Image.open(io.BytesIO(data)) as image:
            rgba = image.convert("RGBA")
            return Patch(rgba.width, rgba.height, rgba.tobytes())
    except (OSError, ValueError, Image.DecompressionBombError) as exc:
        logger.debug("png decode failed: %s", exc)
        raise BridgeError("BAD_PARAMS", f"Could not read image data: {exc}") from exc
