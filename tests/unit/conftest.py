"""Shared unit-test fixtures and helpers."""

import base64
from collections.abc import Iterator
from pathlib import Path
from typing import TYPE_CHECKING, Any

import anyio
import pytest
from fake_bridge import DEAD_PID, FakeBridge, FakeError, write_discovery
from mcp import Client
from mcp.server.mcpserver import Image
from mcp.types import ImageContent, TextContent

if TYPE_CHECKING:
    from draw_helpers import Canvas

__all__ = ["DEAD_PID", "FakeError", "call_tool", "call_tool_error", "write_discovery"]

RED = bytes([255, 0, 0, 255])
CLEAR = bytes(4)


@pytest.fixture
def tmp_user_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """An empty stand-in for Pixelorama's user folder, set as PIXELORAMA_USER_DIR."""
    user_dir = tmp_path / "pixelorama"
    user_dir.mkdir()
    monkeypatch.setenv("PIXELORAMA_USER_DIR", str(user_dir))
    return user_dir


def describe_reply(width: int, height: int) -> dict[str, Any]:
    """A project.describe reply for a one-frame, one-layer project of this size."""
    return {
        "id": "1",
        "width": width,
        "height": height,
        "current_frame": 0,
        "current_layer": 0,
        "frames": [{"index": 0, "duration": 1.0}],
        "layers": [{"index": 0, "name": "Layer 1", "type": "pixel"}],
    }


def image_reply(width: int, height: int, pixels: bytes, x: int = 0, y: int = 0) -> dict[str, Any]:
    """A cel.get_image / frame.get_image reply."""
    return {
        "x": x,
        "y": y,
        "width": width,
        "height": height,
        "rgba": base64.b64encode(pixels).decode("ascii"),
    }


def read_handlers(width: int = 2, height: int = 2) -> dict[str, Any]:
    """Handlers for the read commands: a canvas that is clear except red on the diagonal."""
    pixels = bytearray(CLEAR * (width * height))
    for i in range(min(width, height)):
        pixels[(i * width + i) * 4 : (i * width + i) * 4 + 4] = RED
    reply = image_reply(width, height, bytes(pixels))
    return {
        "project.describe": lambda _p: describe_reply(width, height),
        "cel.get_image": lambda _p: {**reply, "cel": {"offset": [0, 0], "size": [width, height]}},
        "frame.get_image": lambda _p: reply,
    }


def _default_handlers() -> dict[str, Any]:
    def boom(_params: dict[str, Any]) -> dict[str, Any]:
        raise FakeError("BAD_PARAMS", "nope", {"field": "x"})

    return {
        "ping": lambda _p: {"pong": True},
        "boom": boom,
        "app.info": lambda _p: {"projects": []},
        **read_handlers(),
    }


@pytest.fixture
def fake(tmp_user_dir: Path) -> Iterator[FakeBridge]:
    """A fake bridge speaking protocol 1 with ping, boom and app.info."""
    with FakeBridge(tmp_user_dir, _default_handlers()) as bridge:
        yield bridge


@pytest.fixture
def fake_protocol_2(tmp_user_dir: Path) -> Iterator[FakeBridge]:
    """A fake bridge that speaks protocol 2 and rejects protocol 1 clients."""
    with FakeBridge(tmp_user_dir, _default_handlers(), protocol=2) as bridge:
        yield bridge


@pytest.fixture
def fake_recording(tmp_user_dir: Path) -> Iterator[tuple[FakeBridge, list[tuple[str, dict]]]]:
    """A fake bridge plus the list of (method, params) it receives; every method answers {}."""
    calls: list[tuple[str, dict]] = []

    class Recording(dict):
        def get(self, method: str, default: Any = None) -> Any:
            def handler(params: dict[str, Any]) -> dict[str, Any]:
                calls.append((method, params))
                return {}

            return handler

    with FakeBridge(tmp_user_dir, Recording()) as bridge:
        yield bridge, calls


@pytest.fixture
def fake_2048(tmp_user_dir: Path) -> Iterator[FakeBridge]:
    """A fake bridge with a 2048x2048 canvas that is entirely clear."""
    with FakeBridge(tmp_user_dir, read_handlers(2048, 2048)) as bridge:
        yield bridge


@pytest.fixture
def canvas(tmp_user_dir: Path) -> Iterator["Canvas"]:
    """An 8x8 clear canvas behind a fake bridge."""
    from draw_helpers import Canvas  # draw_helpers imports this module

    state = Canvas()
    with FakeBridge(tmp_user_dir, state.handlers()):
        yield state


@pytest.fixture
def big_canvas(tmp_user_dir: Path) -> Iterator["Canvas"]:
    """A 2100x2100 canvas: more pixels than one drawing call may send (1024x1024)."""
    from draw_helpers import Canvas  # draw_helpers imports this module

    state = Canvas(2100, 2100)
    with FakeBridge(tmp_user_dir, state.handlers()):
        yield state


@pytest.fixture(autouse=True)
def _fresh_tool_client() -> Iterator[None]:
    """Drop the MCP server's shared bridge connection around each test."""
    from pixelorama_mcp import server

    server.client.close()
    yield
    server.client.close()


async def _call(name: str, args: dict[str, Any]) -> Any:
    from pixelorama_mcp import server

    async with Client(server.app) as mcp_client:
        return await mcp_client.call_tool(name, args)


def _run(name: str, args: dict[str, Any]) -> Any:
    return anyio.run(_call, name, args)


def _text(result: Any) -> str:
    return "\n".join(c.text for c in result.content if isinstance(c, TextContent))


def call_tool(name: str, args: dict[str, Any]) -> Any:
    """Call an MCP tool through the app and return its successful result.

    A tool that returns data gives that data (a dict); one that returns text gives the str.
    A tool that returns an image and a line of text gives ``(Image, str)``; ``Image.data`` holds the PNG bytes.
    """
    result = _run(name, args)
    assert not result.is_error, f"{name} failed: {_text(result)}"
    structured = result.structured_content
    if isinstance(structured, dict) and set(structured) == {"result"}:
        return structured["result"]  # a tool that returns plain text
    if structured is not None:
        return structured
    items: list[Any] = []
    for content in result.content:
        if isinstance(content, ImageContent):
            items.append(Image(data=base64.b64decode(content.data), format="png"))
        elif isinstance(content, TextContent):
            items.append(content.text)
    return items[0] if len(items) == 1 else tuple(items)


def call_tool_error(name: str, args: dict[str, Any]) -> str:
    """Call an MCP tool that must fail as a tool error (isError) and return its text."""
    result = _run(name, args)
    assert result.is_error, f"{name} should have failed but returned {result.content!r}"
    return _text(result)
