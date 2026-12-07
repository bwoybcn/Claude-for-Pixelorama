"""Projects and files against the real Pixelorama: new, open, save, switch, close, quit."""

import json
import zipfile
from pathlib import Path

import pytest
from bridge_helpers import get, put, solid
from PIL import Image

from pixelorama_mcp.client import BridgeClient
from pixelorama_mcp.codec import Patch
from pixelorama_mcp.errors import BridgeError

pytestmark = pytest.mark.integration

RED = (255, 0, 0, 255)
BLUE = (0, 0, 255, 255)


def _ids(bridge: BridgeClient) -> list[str]:
    return [p["id"] for p in bridge.call("app.info")["projects"]]


def _code(bridge: BridgeClient, method: str, params: dict) -> BridgeError:
    with pytest.raises(BridgeError) as error:
        bridge.call(method, params)
    return error.value


def _same(a: str, b: str | Path) -> bool:
    return Path(a) == Path(b)


# --- project.new ---------------------------------------------------------------------------


def test_new_project_is_in_front(bridge, cleanup):
    p = bridge.call("project.new", {"name": "t", "width": 16, "height": 8})
    d = bridge.call("project.describe")
    assert (d["id"], d["width"], d["height"]) == (p["id"], 16, 8)
    assert (p["name"], p["has_changed"], p["save_path"]) == ("t", False, "")
    assert bridge.call("app.info")["current_project_id"] == p["id"]
    assert len(d["layers"]) == 1 and len(d["frames"]) == 1
    assert bridge.call("history.undo")["undone"] is None  # not an undo step


def test_new_project_fill_and_default_name(bridge, cleanup):
    p = bridge.call("project.new", {"width": 3, "height": 2, "fill_color": "#0000ff"})
    assert p["name"] == "untitled"
    assert Patch.from_wire(bridge.call("frame.get_image")).rgba == bytes(BLUE) * 6
    assert bridge.call("project.describe")["has_changed"] is False
    bridge.call("frame.add", {})  # later frames start empty
    assert Patch.from_wire(bridge.call("frame.get_image", {"frame": 1})).rgba == bytes(6 * 4)


@pytest.mark.parametrize(
    "params",
    [
        {"width": 0, "height": 8},
        {"width": 8193, "height": 8},
        {"width": 8, "height": 1.5},
        {"width": "8", "height": 8},
        {"height": 8},
        {"width": 8, "height": 8, "name": "a/b"},
        {"width": 8, "height": 8, "name": " lead"},
        {"width": 8, "height": 8, "name": ""},
        {"width": 8, "height": 8, "name": 7},
        {"width": 8, "height": 8, "fill_color": "red"},
        {"width": 8, "height": 8, "fill_color": "#12"},
        {"width": 8, "height": 8, "fill_color": 255},
    ],
)
def test_new_project_bad_params(bridge, params):
    before = _ids(bridge)
    assert _code(bridge, "project.new", params).code == "BAD_PARAMS"
    assert _ids(bridge) == before


# --- save and open -------------------------------------------------------------------------


def test_save_reopen_roundtrip(bridge, tmp_path, fresh_project, cleanup):
    put(bridge, 1, 1, solid(2, 2, RED), mode="replace")
    path = tmp_path / "a.pxo"
    saved = bridge.call("project.save", {"path": str(path)})
    assert _same(saved["path"], path) and saved["name"] == "a" and saved["has_changed"] is False
    d = bridge.call("project.describe")
    assert d["has_changed"] is False and _same(d["save_path"], path) and d["name"] == "a"
    assert zipfile.is_zipfile(path)
    closed = bridge.call("project.close")  # saved, so no discard needed
    assert closed["closed"] == fresh_project["id"]
    assert closed["current_project_id"] == bridge.call("app.info")["current_project_id"]
    opened = bridge.call("project.open", {"path": str(path)})
    assert opened["already_open"] is False and opened["name"] == "a"
    assert bridge.call("project.describe")["id"] == opened["id"]
    assert get(bridge, rect=[1, 1, 2, 2]).rgba == bytes(RED) * 4


def test_open_already_open_brings_it_to_front(bridge, tmp_path, fresh_project, cleanup):
    path = tmp_path / "same.pxo"
    bridge.call("project.save", {"path": str(path)})
    other = bridge.call("project.new", {"width": 4, "height": 4})
    count = len(_ids(bridge))
    again = bridge.call("project.open", {"path": str(path).upper()})  # case does not matter on Windows
    assert again["already_open"] is True and again["id"] == fresh_project["id"]
    assert bridge.call("app.info")["current_project_id"] == fresh_project["id"]
    assert len(_ids(bridge)) == count and other["id"] in _ids(bridge)


def test_save_without_path(bridge, tmp_path, fresh_project):
    error = _code(bridge, "project.save", {})
    assert error.code == "BAD_PARAMS"
    path = tmp_path / "own.pxo"
    bridge.call("project.save", {"path": str(path)})
    put(bridge, 0, 0, solid(1, 1, RED), mode="replace")
    assert bridge.call("project.describe")["has_changed"] is True
    saved = bridge.call("project.save", {})
    assert _same(saved["path"], path) and saved["has_changed"] is False
    with zipfile.ZipFile(path) as z:
        assert "image_data/frames/1/layer_1" in z.namelist()


def test_save_to_own_path_needs_no_overwrite(bridge, tmp_path, fresh_project):
    path = tmp_path / "mine.pxo"
    bridge.call("project.save", {"path": str(path)})
    put(bridge, 0, 0, solid(1, 1, RED), mode="replace")
    assert _same(bridge.call("project.save", {"path": str(path)})["path"], path)
    assert not (tmp_path / "mine.pxo1").exists()


def test_save_will_not_overwrite(bridge, tmp_path, fresh_project):
    path = tmp_path / "b.pxo"
    path.write_bytes(b"x")
    error = _code(bridge, "project.save", {"path": str(path)})
    assert error.code == "FILE_EXISTS" and path.read_bytes() == b"x"
    d = bridge.call("project.describe")
    assert d["save_path"] == "" and d["name"] == fresh_project["name"]
    bridge.call("project.save", {"path": str(path), "overwrite": True})
    assert zipfile.is_zipfile(path) and not (tmp_path / "b.pxo1").exists()


def test_save_refuses_when_its_side_file_exists(bridge, tmp_path, fresh_project):
    path = tmp_path / "c.pxo"
    path.write_bytes(b"old")
    (tmp_path / "c.pxo1").write_bytes(b"side")
    error = _code(bridge, "project.save", {"path": str(path), "overwrite": True})
    assert error.code == "IO_ERROR" and "c.pxo1" in error.message
    assert path.read_bytes() == b"old" and (tmp_path / "c.pxo1").read_bytes() == b"side"


def test_save_refuses_a_read_only_file(bridge, tmp_path, fresh_project):
    path = tmp_path / "ro.pxo"
    path.write_bytes(b"keep")
    path.chmod(0o444)
    try:
        error = _code(bridge, "project.save", {"path": str(path), "overwrite": True})
        assert error.code == "IO_ERROR" and path.read_bytes() == b"keep"
    finally:
        path.chmod(0o666)


@pytest.mark.parametrize(
    ("params", "code"),
    [
        ({"path": "rel.pxo"}, "BAD_PARAMS"),
        ({"path": r"C:\no\such\folder\a.pxo"}, "IO_ERROR"),
        ({"path": r"C:\Windows\notes.txt"}, "BAD_PARAMS"),
        ({"path": "user://a.pxo"}, "BAD_PARAMS"),
        ({"path": r"C:\Users\..\a.pxo"}, "BAD_PARAMS"),
        ({"path": 5}, "BAD_PARAMS"),
        ({"path": "TMP/dir.pxo"}, "BAD_PARAMS"),  # a folder
        ({"path": "TMP/a?.pxo"}, "BAD_PARAMS"),
        ({"path": "TMP/ok.pxo", "overwrite": "yes"}, "BAD_PARAMS"),
    ],
)
def test_bad_save_paths(bridge, tmp_path, fresh_project, params, code):
    (tmp_path / "dir.pxo").mkdir()
    if isinstance(params["path"], str):
        params = {**params, "path": params["path"].replace("TMP", str(tmp_path))}
    assert _code(bridge, "project.save", params).code == code
    d = bridge.call("project.describe")
    assert d["save_path"] == "" and d["name"] == fresh_project["name"]
    assert sorted(p.name for p in tmp_path.iterdir()) == ["dir.pxo"]


def test_open_problems_open_nothing(bridge, tmp_path):
    (tmp_path / "notes.txt").write_text("hello")
    (tmp_path / "junk.pxo").write_bytes(b"not a project\n")
    (tmp_path / "junk.png").write_bytes(b"not an image")
    with zipfile.ZipFile(tmp_path / "empty.pxo", "w") as z:
        z.writestr("mimetype", "application/x-pixelorama")
    with zipfile.ZipFile(tmp_path / "partial.pxo", "w") as z:
        z.writestr("data.json", json.dumps({"layers": [{"name": "L", "new_cels_linked": False}], "frames": [{"cels": [{"opacity": 1.0}]}]}))
    before = _ids(bridge)
    for name, code in [
        ("notes.txt", "UNSUPPORTED"),
        ("missing.pxo", "IO_ERROR"),
        ("junk.pxo", "IO_ERROR"),
        ("junk.png", "IO_ERROR"),
        ("empty.pxo", "IO_ERROR"),
        ("partial.pxo", "IO_ERROR"),  # no image data for its one cel
    ]:
        error = _code(bridge, "project.open", {"path": str(tmp_path / name)})
        assert error.code == code, (name, error)
    assert _code(bridge, "project.open", {"path": "a.pxo"}).code == "BAD_PARAMS"
    assert _ids(bridge) == before


def test_open_unsupported_type(bridge, tmp_path):
    path = tmp_path / "a.txt"
    path.write_text("x")
    assert _code(bridge, "project.open", {"path": str(path)}).code == "UNSUPPORTED"


def test_open_png_as_new_project_keeps_the_empty_one(bridge, tmp_path, fresh_project, cleanup):
    image = Image.new("RGBA", (3, 2), (0, 0, 0, 0))
    image.putpixel((1, 0), RED)
    path = tmp_path / "sprite.png"
    image.save(path)
    opened = bridge.call("project.open", {"path": str(path)})
    assert (opened["name"], opened["width"], opened["height"]) == ("sprite.png", 3, 2)
    assert opened["save_path"] == "" and opened["already_open"] is False
    assert fresh_project["id"] in _ids(bridge)  # the empty project in front was not closed
    pixels = Patch.from_wire(bridge.call("frame.get_image"))
    assert pixels.rgba == bytes(4) + bytes(RED) + bytes(4 * 4)


def test_open_old_single_file_pxo(bridge, tmp_path, cleanup):
    header = {
        "size_x": 2,
        "size_y": 1,
        "layers": [{"name": "Old", "new_cels_linked": False}],
        "frames": [{"cels": [{"opacity": 1.0}]}],
    }
    path = tmp_path / "old.pxo"
    path.write_bytes(json.dumps(header).encode() + b"\n" + bytes(RED) + bytes(BLUE))
    opened = bridge.call("project.open", {"path": str(path)})
    assert (opened["name"], opened["width"], opened["height"]) == ("old", 2, 1)
    assert Patch.from_wire(bridge.call("frame.get_image")).rgba == bytes(RED) + bytes(BLUE)


# --- switch and close ----------------------------------------------------------------------


def test_switch_by_id_and_index(bridge, fresh_project, cleanup):
    other = bridge.call("project.new", {"width": 5, "height": 5})
    assert bridge.call("app.info")["current_project_id"] == other["id"]
    back = bridge.call("project.switch", {"project_id": fresh_project["id"]})
    assert back["id"] == fresh_project["id"]
    assert bridge.call("project.describe")["id"] == fresh_project["id"]
    by_index = bridge.call("project.switch", {"index": other["index"]})
    assert by_index["id"] == other["id"] and bridge.call("project.describe")["width"] == 5
    assert bridge.call("project.switch", {"index": other["index"]})["id"] == other["id"]  # no-op


@pytest.mark.parametrize(
    ("params", "code"),
    [
        ({}, "BAD_PARAMS"),
        ({"index": 0, "project_id": "1"}, "BAD_PARAMS"),
        ({"index": 999}, "OUT_OF_RANGE"),
        ({"index": -1}, "OUT_OF_RANGE"),
        ({"index": 0.5}, "BAD_PARAMS"),
        ({"project_id": "123"}, "OUT_OF_RANGE"),
        ({"project_id": 123}, "BAD_PARAMS"),
    ],
)
def test_switch_bad_params(bridge, fresh_project, params, code):
    assert _code(bridge, "project.switch", params).code == code
    assert bridge.call("project.describe")["id"] == fresh_project["id"]


def test_close_refuses_unsaved(bridge, fresh_project, cleanup):
    put(bridge, 0, 0, solid(1, 1, RED), mode="replace")
    error = _code(bridge, "project.close", {})
    assert error.code == "UNSAVED_CHANGES"
    assert error.data["projects"] == [fresh_project["name"]]
    assert error.data["project_ids"] == [fresh_project["id"]]
    assert fresh_project["id"] in _ids(bridge)
    assert _code(bridge, "project.close", {"discard_unsaved": "yes"}).code == "BAD_PARAMS"
    closed = bridge.call("project.close", {"discard_unsaved": True})
    assert closed["closed"] == fresh_project["id"] and fresh_project["id"] not in _ids(bridge)
    assert closed["current_project_id"] in _ids(bridge)


def test_close_must_be_the_project_in_front(bridge, fresh_project, cleanup):
    other = bridge.call("project.new", {"width": 4, "height": 4})
    error = _code(bridge, "project.close", {"project_id": fresh_project["id"]})
    assert error.code == "NOT_CURRENT_PROJECT"
    assert bridge.call("project.close", {"project_id": other["id"]})["closed"] == other["id"]


def test_close_the_only_project_is_unsupported(bridge, tmp_path):
    """Close every other project (saving none), then try to close the last one."""
    info = bridge.call("app.info")
    if len(info["projects"]) != 1:
        pytest.skip("needs exactly one open project (the startup one)")
    assert _code(bridge, "project.close", {"discard_unsaved": True}).code == "UNSUPPORTED"
    assert len(bridge.call("app.info")["projects"]) == 1


def test_quit_refuses_unsaved_and_lists(bridge, fresh_project):
    put(bridge, 0, 0, solid(1, 1, RED), mode="replace")
    error = _code(bridge, "app.quit", {})
    assert error.code == "UNSAVED_CHANGES"
    assert fresh_project["name"] in error.data["projects"]
    assert fresh_project["id"] in error.data["project_ids"]
    assert bridge.call("ping")["pong"] is True
    assert fresh_project["id"] in _ids(bridge)
