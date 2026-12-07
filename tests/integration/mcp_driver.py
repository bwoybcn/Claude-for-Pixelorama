"""Driving the real ``pixelorama-mcp`` server over stdio, the way Claude Code does.

The server is started with the same command Claude Code is registered with
(``uv run --directory <project root> pixelorama-mcp``) and spoken to with the ``mcp`` client.
Nothing here touches Pixelorama directly.
"""

import io
import os
import re
import shutil
from base64 import b64decode
from pathlib import Path
from typing import Any

from mcp import Client, StdioServerParameters
from mcp.types import CallToolResult, ImageContent, TextContent
from PIL import Image

__all__ = [
    "Driver",
    "grid_colors",
    "png_size",
    "readme_tools",
    "server_params",
]

ROOT = Path(__file__).resolve().parents[2]
CALL_TIMEOUT = 180.0  # pixelorama_launch alone can take 45 s


def server_params() -> StdioServerParameters:
    """The command Claude Code runs for the registered ``pixelorama`` server."""
    uv = shutil.which("uv")
    assert uv, "uv is not on PATH"
    return StdioServerParameters(
        command=uv,
        args=["run", "--directory", str(ROOT), "pixelorama-mcp"],
        env={**os.environ},
    )


def readme_tools() -> set[str]:
    """Tool names in the README's tool table (between the tools:start and tools:end markers)."""
    text = (ROOT / "README.md").read_text(encoding="utf-8")
    block = text.split("<!-- tools:start -->", 1)[1].split("<!-- tools:end -->", 1)[0]
    return set(re.findall(r"^\| `(pixelorama_\w+)` \|", block, flags=re.MULTILINE))


def png_size(image: ImageContent) -> tuple[int, int]:
    """Width and height of a PNG image content block, after checking that it is a PNG."""
    assert image.mime_type == "image/png", image.mime_type
    with Image.open(io.BytesIO(b64decode(image.data))) as decoded:
        assert decoded.format == "PNG"
        return decoded.size


def grid_colors(rows: list[str], legend: dict[str, str]) -> list[list[str | None]]:
    """A text grid as rows of ``#rrggbbaa`` (lower case) or None for a transparent pixel.

    "." is transparent; a legend colour may be given as ``#rrggbb`` (opaque) or ``#rrggbbaa``.
    """
    out: list[list[str | None]] = []
    for row in rows:
        line: list[str | None] = []
        for char in row:
            if char == ".":
                line.append(None)
                continue
            color = legend[char].lower()
            line.append(color if len(color) == 9 else color + "ff")
        out.append(line)
    return out


class Driver:
    """A connected MCP client with helpers that fail loudly with the tool's own words."""

    def __init__(self, client: Client) -> None:
        self.client = client
        self.called: set[str] = set()  # every tool called, to check that all were exercised

    @staticmethod
    def text(result: CallToolResult) -> str:
        """All text blocks of a result, joined by newlines."""
        return "\n".join(c.text for c in result.content if isinstance(c, TextContent))

    async def tool_names(self) -> set[str]:
        """The names of every tool the server lists."""
        return {t.name for t in (await self.client.list_tools()).tools}

    async def call(self, tool: str, /, **args: Any) -> CallToolResult:
        """Call a tool that must succeed; return its result."""
        self.called.add(tool)
        result = await self.client.call_tool(tool, args, read_timeout_seconds=CALL_TIMEOUT)
        assert not result.is_error, f"{tool}({args}) failed: {self.text(result)}"
        return result

    async def data(self, tool: str, /, **args: Any) -> dict[str, Any]:
        """Call a tool that returns an object; return its structured content."""
        result = await self.call(tool, **args)
        assert result.structured_content is not None, f"{tool} returned no structured content"
        return result.structured_content

    async def says(self, tool: str, /, **args: Any) -> str:
        """Call a tool that returns text; return the text."""
        return self.text(await self.call(tool, **args))

    async def error(self, tool: str, /, **args: Any) -> str:
        """Call a tool that must fail with a tool error (not a protocol error); return its text."""
        self.called.add(tool)
        result = await self.client.call_tool(tool, args, read_timeout_seconds=CALL_TIMEOUT)
        assert result.is_error, f"{tool}({args}) should have failed but said: {self.text(result)}"
        return self.text(result)

    async def pixels(self, **args: Any) -> dict[str, Any]:
        """``pixelorama_read_pixels`` with the same arguments, as its structured result."""
        return await self.data("pixelorama_read_pixels", **args)
