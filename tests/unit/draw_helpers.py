"""Shared parts of the drawing-tool unit tests: a fake canvas behind a fake bridge."""

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from conftest import image_reply
from fake_bridge import FakeBridge
from pixelorama_mcp.codec import Patch

__all__ = ["BLACK", "CLEAR", "RED", "Canvas", "big_canvas", "canvas", "opaque_positions", "patch_of"]

RED = (255, 0, 0, 255)
BLACK = (0, 0, 0, 255)
CLEAR = (0, 0, 0, 0)


class Canvas:
    """A fake bridge's canvas: serves the cel, records every call, answers put_image."""

    def __init__(self, width: int = 8, height: int = 8) -> None:
        self.width = width
        self.height = height
        self.pixels = bytearray(bytes(CLEAR) * (width * height))
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.put_result: dict[str, Any] = {
            "pixels_changed": 1,
            "pixels_clipped_by_selection": 0,
            "pixels_outside_canvas": 0,
            "pixels_remapped": 0,
            "remapped": [],
            "bounds": [0, 0, 1, 1],
        }
        self.undo_result: dict[str, Any] = {"undone": "Claude: draw line"}
        self.redo_result: dict[str, Any] = {"redone": "Claude: draw line"}

    def set(self, x: int, y: int, color: tuple[int, int, int, int]) -> None:
        """Set one canvas pixel."""
        i = (y * self.width + x) * 4
        self.pixels[i : i + 4] = bytes(color)

    def fill_all(self, color: tuple[int, int, int, int]) -> None:
        """Set every canvas pixel."""
        self.pixels = bytearray(bytes(color) * (self.width * self.height))

    def methods(self) -> list[str]:
        """The wire methods called so far, in order."""
        return [m for m, _ in self.calls]

    @property
    def puts(self) -> list[dict[str, Any]]:
        """Params of every cel.put_image call."""
        return [p for m, p in self.calls if m == "cel.put_image"]

    @property
    def last(self) -> tuple[str, dict[str, Any]]:
        """The most recent (method, params)."""
        return self.calls[-1]

    def cel_reply(self, params: dict[str, Any]) -> dict[str, Any]:
        """A cel.get_image reply: the whole canvas, or the rect clipped to the canvas."""
        rx, ry, rw, rh = params.get("rect", [0, 0, self.width, self.height])
        x0, y0 = max(rx, 0), max(ry, 0)
        x1, y1 = min(rx + rw, self.width), min(ry + rh, self.height)
        rows = [
            bytes(self.pixels[(y * self.width + x0) * 4 : (y * self.width + x1) * 4])
            for y in range(y0, y1)
        ]
        return image_reply(x1 - x0, y1 - y0, b"".join(rows), x=x0, y=y0)

    def handlers(self) -> dict[str, Any]:
        """Wire handlers that record each call."""

        def record(method: str, reply: Any) -> Any:
            def handler(params: dict[str, Any]) -> dict[str, Any]:
                self.calls.append((method, params))
                return reply(params) if callable(reply) else reply

            return handler

        describe = {
            "id": "1",
            "width": self.width,
            "height": self.height,
            "current_frame": 0,
            "current_layer": 0,
        }
        return {
            "project.describe": record("project.describe", describe),
            "cel.get_image": record(
                "cel.get_image",
                self.cel_reply,
            ),
            "cel.put_image": record("cel.put_image", lambda _p: self.put_result),
            "history.undo": record("history.undo", lambda _p: self.undo_result),
            "history.redo": record("history.redo", lambda _p: self.redo_result),
        }


@pytest.fixture
def canvas(tmp_user_dir: Path) -> Iterator[Canvas]:
    """An 8x8 clear canvas behind a fake bridge."""
    state = Canvas()
    with FakeBridge(tmp_user_dir, state.handlers()):
        yield state


@pytest.fixture
def big_canvas(tmp_user_dir: Path) -> Iterator[Canvas]:
    """A 2100x2100 canvas: more pixels than one drawing call may send (1024x1024)."""
    state = Canvas(2100, 2100)
    with FakeBridge(tmp_user_dir, state.handlers()):
        yield state


def patch_of(params: dict[str, Any]) -> Patch:
    """The patch a cel.put_image call carried."""
    return Patch.from_wire(params)


def opaque_positions(params: dict[str, Any]) -> set[tuple[int, int]]:
    """Canvas (x, y) of every pixel with alpha above zero in a put_image call."""
    patch = patch_of(params)
    out = set()
    for py in range(patch.height):
        for px in range(patch.width):
            if patch.rgba[(py * patch.width + px) * 4 + 3]:
                out.add((params["x"] + px, params["y"] + py))
    return out
