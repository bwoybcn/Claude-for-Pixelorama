"""Failure paths of the file commands: a failed save keeps the work
marked unsaved, no dialog through a side folder, damaged .pxo files leave no half-made tab,
and the dialog check really sees a dialog."""

import json
import time
import zipfile
from pathlib import Path

import pytest
import win32
from bridge_helpers import put, solid

from pixelorama_mcp import paths
from pixelorama_mcp.client import BridgeClient
from pixelorama_mcp.errors import BridgeError

pytestmark = pytest.mark.integration

RED = (255, 0, 0, 255)


def _error(bridge: BridgeClient, method: str, params: dict) -> BridgeError:
    with pytest.raises(BridgeError) as error:
        bridge.call(method, params)
    return error.value


def _info(bridge: BridgeClient) -> dict:
    return bridge.call("app.info")


def _hwnd() -> int:
    return win32.find_main_window(json.loads(paths.discovery_file().read_text(encoding="utf-8"))["pid"])


def test_failed_save_keeps_the_work_marked_unsaved(bridge, tmp_path, fresh_project):
    """Holding the old file open without delete sharing makes Pixelorama's final rename fail."""
    path = tmp_path / "held.pxo"
    bridge.call("project.save", {"path": str(path)})
    old = path.read_bytes()
    put(bridge, 0, 0, solid(1, 1, RED), mode="replace")
    handle = win32.open_without_delete_share(str(path))
    try:
        error = _error(bridge, "project.save", {})
    finally:
        win32.close_handle(handle)
    side = tmp_path / "held.pxo1"
    assert error.code == "IO_ERROR"
    assert error.data["path_exists"] is True and Path(error.data["side_file"]) == side
    assert "held.pxo1" in error.message and error.data["stage"] == "move"
    assert "old file" in error.message and "unchanged" in error.message
    assert path.read_bytes() == old and zipfile.is_zipfile(side)  # the new data is kept there
    d = bridge.call("project.describe")
    assert d["has_changed"] is True and d["name"] == "held" and Path(d["save_path"]) == path
    assert _error(bridge, "project.close", {}).code == "UNSAVED_CHANGES"
    assert _error(bridge, "app.quit", {}).code == "UNSAVED_CHANGES"
    # The side file is the only copy of the new work: saving again is refused, never over it.
    assert _error(bridge, "project.save", {}).code == "IO_ERROR"
    assert zipfile.is_zipfile(side)


def test_save_refuses_a_folder_at_the_side_file(bridge, tmp_path, fresh_project):
    path = tmp_path / "a.pxo"
    path.write_bytes(b"old")
    (tmp_path / "a.pxo1").mkdir()
    error = _error(bridge, "project.save", {"path": str(path), "overwrite": True})
    assert error.code == "IO_ERROR" and "a.pxo1" in error.message
    assert path.read_bytes() == b"old"
    assert bridge.call("project.describe")["save_path"] == ""


def test_save_needs_a_lowercase_pxo_extension(bridge, tmp_path, fresh_project):
    assert _error(bridge, "project.save", {"path": str(tmp_path / "LOUD.PXO")}).code == "BAD_PARAMS"
    assert list(tmp_path.iterdir()) == []


def _pxo(path: Path, data: dict, entries: tuple[str, ...] = ("image_data/frames/1/layer_1",)) -> None:
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("data.json", json.dumps(data))
        for entry in entries:
            z.writestr(entry, bytes(4 * 4 * 4))


GOOD = {
    "size_x": 4,
    "size_y": 4,
    "layers": [{"name": "L", "type": 0, "new_cels_linked": False}],
    "frames": [{"cels": [{"opacity": 1.0}]}],
}


@pytest.mark.parametrize(
    "change",
    [
        {"layers": [{"name": "L", "type": 99, "new_cels_linked": False}]},  # unknown layer type
        {"size_x": None},
        {"size_y": "4"},
        {"size_x": 0},
        {"layers": [{"name": "T", "type": 3, "new_cels_linked": False}]},  # tilemap, no tileset keys
        {"layers": [{"name": "T", "type": 3, "tile_shape": 0, "tileset_index": 2}], "tilesets": []},
    ],
)
def test_damaged_pxo_leaves_no_half_made_tab(bridge, tmp_path, cleanup, change):
    data = {key: value for key, value in {**GOOD, **change}.items() if value is not None}
    path = tmp_path / "bad.pxo"
    _pxo(path, data)
    before = _info(bridge)
    assert _error(bridge, "project.open", {"path": str(path)}).code == "IO_ERROR"
    after = _info(bridge)
    assert [p["id"] for p in after["projects"]] == [p["id"] for p in before["projects"]]
    assert after["tabs"] == len(after["projects"])
    assert bridge.call("project.new", {"width": 2, "height": 2})["width"] == 2


def test_the_good_crafted_pxo_opens(bridge, tmp_path, cleanup):
    path = tmp_path / "good.pxo"
    _pxo(path, GOOD)
    assert bridge.call("project.open", {"path": str(path)})["width"] == 4
    info = _info(bridge)
    assert info["tabs"] == len(info["projects"])


def _dismiss_with_escape(bridge: BridgeClient, hwnd: int, name: str) -> bool:
    """Press Escape (posted to the window) until dialog `name` is gone; True when it went."""
    deadline = time.monotonic() + 5
    while name in _info(bridge)["dialogs"] and time.monotonic() < deadline:
        win32.bring_to_front(hwnd)
        win32.post_escape(hwnd)
        time.sleep(0.5)
    return name not in _info(bridge)["dialogs"]


@pytest.mark.dialog_test
def test_dialog_check_sees_the_quit_dialog(bridge, fresh_project):
    """A window close request with unsaved work shows QuitAndSaveDialog; app.info lists it.

    Godot ignores a close request while an exclusive dialog is open, so the startup splash
    (if still showing) is dismissed first; it stays closed for the rest of the run.
    """
    put(bridge, 0, 0, solid(1, 1, RED), mode="replace")  # unsaved work: closing asks
    hwnd = _hwnd()
    assert _dismiss_with_escape(bridge, hwnd, "SplashDialog"), "Escape did not close the splash"
    start = _info(bridge)["dialogs"]
    assert win32.bring_to_front(hwnd), "could not give Pixelorama the foreground"
    # With unsaved work the close request only asks; without it, it would quit the shared app.
    assert bridge.call("project.describe")["has_changed"] is True
    try:
        win32.post_close(hwnd)
        deadline = time.monotonic() + 5
        while "QuitAndSaveDialog" not in _info(bridge)["dialogs"] and time.monotonic() < deadline:
            time.sleep(0.2)
        assert "QuitAndSaveDialog" in _info(bridge)["dialogs"]
        assert bridge.call("ping")["pong"] is True
    finally:
        _dismiss_with_escape(bridge, hwnd, "QuitAndSaveDialog")
    deadline = time.monotonic() + 5
    while _info(bridge)["dialogs"] != start and time.monotonic() < deadline:
        time.sleep(0.2)
    assert _info(bridge)["dialogs"] == start
    assert fresh_project["id"] in [p["id"] for p in _info(bridge)["projects"]]
