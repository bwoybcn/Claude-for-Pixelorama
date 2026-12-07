"""PNG export budgets and yields, a rename that fails keeps the finished file, colour strings,
and the open-image size cap, against the real Pixelorama."""

import json
import threading
import time
from pathlib import Path

import pytest
import win32
from PIL import Image

from pixelorama_mcp import paths
from pixelorama_mcp.client import BridgeClient
from pixelorama_mcp.errors import BridgeError

pytestmark = pytest.mark.integration


def _error(bridge: BridgeClient, method: str, params: dict) -> BridgeError:
    with pytest.raises(BridgeError) as error:
        bridge.call(method, params)
    return error.value


@pytest.mark.parametrize("kind", ["frame", "frames", "spritesheet"])
def test_one_png_over_16_megapixels_is_refused_at_once(bridge, tmp_path, cleanup, kind):
    bridge.call("project.new", {"width": 1100, "height": 1000})  # x4: 4400x4000, 17.6 Mpx
    started = time.perf_counter()
    error = _error(bridge, "export.run", {"kind": kind, "path": str(tmp_path / "big.png"), "scale": 4})
    assert time.perf_counter() - started < 2
    assert error.code == "BAD_PARAMS" and "17600000" in error.message and "16777216" in error.message
    assert "scale" in error.message
    assert list(tmp_path.iterdir()) == []


def test_frames_over_the_total_budget_are_refused_at_once(bridge, tmp_path, cleanup):
    bridge.call("project.new", {"width": 1024, "height": 1024})
    for _ in range(8):
        bridge.call("frame.add", {})
    error = _error(bridge, "export.run", {"kind": "frames", "path": str(tmp_path / "f.png"), "scale": 4})
    assert error.code == "BAD_PARAMS"
    assert str(9 * 4096 * 4096) in error.message and "134217728" in error.message
    assert "frame" in error.message and "scale" in error.message
    assert list(tmp_path.iterdir()) == []


def test_frames_at_the_per_image_cap_are_written_and_pixelorama_keeps_responding(bridge, tmp_path, cleanup):
    """Three 4096x4096 PNGs (each exactly at the cap): Windows never marks Pixelorama hung."""
    bridge.call("project.new", {"width": 1024, "height": 1024, "fill_color": "#336699"})
    bridge.call("frame.add", {"after": 0})
    bridge.call("frame.add", {"after": 1})
    hwnd = win32.find_main_window(json.loads(paths.discovery_file().read_text(encoding="utf-8"))["pid"])
    result: dict = {}
    worker = threading.Thread(
        target=lambda: result.update(bridge.call(
            "export.run", {"kind": "frames", "path": str(tmp_path / "f.png"), "scale": 4}, timeout=120
        ))
    )  # fmt: skip
    worker.start()
    hung = False
    while worker.is_alive():
        hung = hung or win32.is_hung(hwnd)
        time.sleep(0.25)
    worker.join()
    assert len(result["paths"]) == 3 and (result["width"], result["height"]) == (4096, 4096)
    assert not hung, "Windows reported Pixelorama as not responding while it wrote the frames"
    with Image.open(tmp_path / "f_0001.png") as image:
        assert image.size == (4096, 4096) and image.convert("RGBA").getpixel((10, 10)) == (0x33, 0x66, 0x99, 255)


def test_a_failed_rename_leaves_the_finished_file_and_says_where(bridge, tmp_path, fresh_project):
    target = tmp_path / "held.png"
    target.write_bytes(b"old data")
    with open(target, "rb"):  # held open: Windows refuses to replace it
        error = _error(bridge, "export.run", {"kind": "frame", "path": str(target), "overwrite": True})
    assert error.code == "IO_ERROR"
    temp = Path(error.data["temp"])
    assert temp.is_file() and temp.parent == tmp_path, error.data
    assert str(temp).replace("\\", "/") in error.message.replace("\\", "/")
    with Image.open(temp) as image:
        assert image.size == (32, 32)
    assert target.read_bytes() == b"old data"
    temp.unlink()


@pytest.mark.parametrize("color", ["#f00f", "#ff00", "ff0000", "#ff00000", "red"])
def test_colour_strings_other_than_rgb_rrggbb_rrggbbaa_are_refused(bridge, fresh_project, color):
    tag = _error(bridge, "tag.add", {"name": "t", "from": 0, "to": 0, "color": color})
    assert tag.code == "BAD_PARAMS"
    new = _error(bridge, "project.new", {"width": 4, "height": 4, "fill_color": color})
    assert new.code == "BAD_PARAMS"


@pytest.mark.parametrize("color", ["#f00", "#FF0000", "#ff000080"])
def test_the_three_colour_forms_are_accepted(bridge, fresh_project, color):
    bridge.call("tag.add", {"name": "t", "from": 0, "to": 0, "color": color})
    assert bridge.call("history.undo")["undone"] == "Claude: add tag"


def test_an_image_over_8192_pixels_on_a_side_is_not_opened(bridge, tmp_path, cleanup):
    wide = tmp_path / "wide.png"
    Image.new("RGBA", (8193, 1)).save(wide)
    before = len(bridge.call("app.info")["projects"])
    error = _error(bridge, "project.open", {"path": str(wide)})
    assert error.code == "BAD_PARAMS" and "8193" in error.message and "8192" in error.message
    assert len(bridge.call("app.info")["projects"]) == before
