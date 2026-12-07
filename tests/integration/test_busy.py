"""BUSY, observed: every command that checks util.busy_refusal refuses while a stroke or a
selection transform is in progress, and changes nothing.

Run in the eval session (``uv run pytest -m integration_eval -q``): the guarded states are set
through debug.eval, without simulated input, and put back afterwards. The command list is read
from the extension's handler table, so a new guarded command cannot be forgotten here.
"""

import re
from pathlib import Path
from typing import Any

import pytest
from bridge_helpers import snapshot
from PIL import Image

from pixelorama_mcp.client import BridgeClient
from pixelorama_mcp.errors import BridgeError

pytestmark = pytest.mark.integration_eval

COMMANDS = Path(__file__).resolve().parents[2] / "extension" / "src" / "Extensions" / "ClaudeBridge" / "commands"
GUARDS = ("editable_project(", "busy_refusal(", "_front_busy(")
STATES = {
    "stroke": ("Global.current_project.can_undo = false", "Global.current_project.can_undo = true"),
    "transform": (
        "Global.canvas.selection.transformation_handles.currently_transforming = true",
        "Global.canvas.selection.transformation_handles.currently_transforming = false",
    ),
}
WRITE = {"x": 0, "y": 0, "width": 1, "height": 1, "rgba": "AAD/fw==", "mode": "replace"}


def guarded_commands() -> set[str]:
    """Every wire command whose handler reaches util.busy_refusal, read from commands/*.gd."""
    found: set[str] = set()
    for script in COMMANDS.glob("*.gd"):
        source = script.read_text(encoding="utf-8")
        bodies = dict(re.findall(r"^func (\w+)\(.*?\n((?:\t.*\n|\n)*)", source, flags=re.MULTILINE))
        # A function is guarded if it calls a guard, or a guarded function of the same file.
        guarded = {name for name, body in bodies.items() if any(g in body for g in GUARDS)}
        while True:
            more = {n for n, b in bodies.items() if n not in guarded and any(f"{g}(" in b for g in guarded)}
            if not more:
                break
            guarded |= more
        for method, function in re.findall(r'handlers\["([\w.]+)"\] = (\w+)', source):
            if function in guarded:
                found.add(method)
    return found


def _params(folder: Path) -> dict[str, dict[str, Any]]:
    """Valid parameters for each guarded command, so that BUSY is the only reason to refuse."""
    png = folder / "in.png"
    Image.new("RGBA", (2, 2), (255, 0, 0, 255)).save(png)
    return {
        "cel.put_image": WRITE,
        "history.undo": {},
        "history.redo": {},
        "frame.add": {},
        "frame.remove": {"frames": [1]},
        "frame.duplicate": {"frame": 0},
        "frame.move": {"from": 0, "to": 1},
        "frame.set_duration": {"frame": 0, "duration": 2.0},
        "layer.add": {"type": "pixel"},
        "layer.remove": {"layer": 0},
        "layer.move": {"from": 0, "to": 1},
        "layer.set_props": {"layer": 0, "name": "busy"},
        "cel.select": {"frame": 1, "layer": 1},
        "tag.add": {"name": "busy", "from": 0, "to": 0},
        "tag.remove": {"index": 0},
        "palette.select": {"name": "busy palette"},
        "palette.create": {"name": "busy new", "colors": ["#000000"]},
        "project.set_color_mode": {"mode": "indexed"},
        "selection.set_rect": {"x": 0, "y": 0, "width": 2, "height": 2, "operation": "replace"},
        "selection.clear": {},
        "selection.invert": {},
        "project.new": {"width": 4, "height": 4},
        "project.open": {"path": str(png)},
        "project.save": {"path": str(folder / "busy.pxo")},
        "project.switch": {"index": 0},
        "project.close": {"discard_unsaved": True},
        "export.run": {"kind": "frame", "path": str(folder / "busy.png")},
    }


def _state(bridge: BridgeClient, folder: Path) -> dict[str, Any]:
    return {
        "project": snapshot(bridge),
        "projects": bridge.call("app.info")["projects"],
        "files": sorted(p.name for p in folder.iterdir()),
    }


@pytest.fixture
def busy_project(bridge_eval: BridgeClient) -> Any:
    """A 2-frame, 2-layer project with a tag, a selection, a project palette and an undo step."""
    created = bridge_eval.call("project.new", {"name": "busy_test", "width": 8, "height": 8})
    bridge_eval.call("frame.add", {})
    bridge_eval.call("layer.add", {"type": "pixel"})
    bridge_eval.call("tag.add", {"name": "t", "from": 0, "to": 1})
    bridge_eval.call("palette.create", {"name": "busy palette", "colors": ["#ffffff", "#000000"]})
    bridge_eval.call("selection.set_rect", {"x": 1, "y": 1, "width": 3, "height": 3, "operation": "replace"})
    bridge_eval.call("cel.put_image", {**WRITE, "frame": 0, "layer": 0, "clip_to_selection": False})
    bridge_eval.call("history.undo")  # leaves a step to redo as well as steps to undo
    yield created["id"]
    for project in bridge_eval.call("app.info")["projects"]:
        if project["id"] == created["id"]:
            bridge_eval.call("project.switch", {"project_id": created["id"]})
            bridge_eval.call("project.close", {"discard_unsaved": True})


def test_the_handler_table_gives_the_expected_guarded_commands(tmp_path):
    assert guarded_commands() == set(_params(tmp_path)), "update _params for the new guarded command"


@pytest.mark.parametrize("state", list(STATES))
def test_every_guarded_command_is_busy_and_changes_nothing(bridge_eval, busy_project, tmp_path, state):
    on, off = STATES[state]
    params = _params(tmp_path)
    before = _state(bridge_eval, tmp_path)
    refused: dict[str, str] = {}
    bridge_eval.call("debug.eval", {"code": on})
    try:
        for method in sorted(guarded_commands()):
            try:
                bridge_eval.call(method, params[method])
                refused[method] = "ACCEPTED"
            except BridgeError as error:
                refused[method] = error.code
    finally:
        bridge_eval.call("debug.eval", {"code": off})
    assert {m: c for m, c in refused.items() if c != "BUSY"} == {}
    assert len(refused) >= 27
    assert _state(bridge_eval, tmp_path) == before
    # With the state cleared, a normal write works again.
    written = bridge_eval.call("cel.put_image", {**WRITE, "frame": 0, "layer": 0, "clip_to_selection": False})
    assert written["pixels_changed"] == 1
    assert bridge_eval.call("history.undo")["undone"] == "Claude: draw"
