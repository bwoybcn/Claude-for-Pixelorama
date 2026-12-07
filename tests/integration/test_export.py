"""export.run against the real Pixelorama: PNG frame(s), spritesheet, GIF and APNG."""

import io
import json
import logging
import threading
import time
import zipfile
from pathlib import Path

import pytest
import win32
from bridge_helpers import put, solid
from PIL import Image

from pixelorama_mcp import paths
from pixelorama_mcp.client import BridgeClient
from pixelorama_mcp.codec import Patch, png_to_patch
from pixelorama_mcp.errors import BridgeError
from pixelorama_mcp.raster import upscale

pytestmark = pytest.mark.integration
logger = logging.getLogger(__name__)

RED = (255, 0, 0, 255)
GREEN = (0, 255, 0, 255)
BLUE = (0, 0, 255, 255)
COLOURS = (RED, GREEN, BLUE)


def _code(bridge: BridgeClient, params: dict) -> BridgeError:
    with pytest.raises(BridgeError) as error:
        bridge.call("export.run", params)
    return error.value


def _frame(bridge: BridgeClient, index: int) -> Patch:
    return Patch.from_wire(bridge.call("frame.get_image", {"frame": index}))


def _three_frames(bridge: BridgeClient) -> None:
    """Make the project 3 frames, frame i with a 2x2 block of COLOURS[i] at (i * 3, 1)."""
    bridge.call("frame.add", {"after": 0})
    bridge.call("frame.add", {"after": 1})
    for i, colour in enumerate(COLOURS):
        put(bridge, i * 3, 1, solid(2, 2, colour), mode="replace", frame=i, layer=0)


def _files(folder: Path) -> list[str]:
    return sorted(p.name for p in folder.iterdir())


def test_export_frame_matches_view(bridge, tmp_path, fresh_project):
    put(bridge, 0, 0, solid(3, 3, RED), mode="replace")
    out = tmp_path / "f.png"
    reply = bridge.call("export.run", {"kind": "frame", "path": str(out), "scale": 2})
    assert [Path(p) for p in reply["paths"]] == [out]
    assert (reply["width"], reply["height"]) == (64, 64)
    png = png_to_patch(out.read_bytes())
    assert png.rgba == upscale(Patch.from_wire(bridge.call("frame.get_image")), 2).rgba
    assert _files(tmp_path) == ["f.png"]


def test_export_frame_defaults_to_the_current_frame(bridge, tmp_path, fresh_project):
    _three_frames(bridge)
    bridge.call("cel.select", {"frame": 1, "layer": 0})
    bridge.call("export.run", {"kind": "frame", "path": str(tmp_path / "cur.png")})
    assert png_to_patch((tmp_path / "cur.png").read_bytes()) == _frame(bridge, 1)
    bridge.call("export.run", {"kind": "frame", "frame": 2, "path": str(tmp_path / "two.png")})
    assert png_to_patch((tmp_path / "two.png").read_bytes()) == _frame(bridge, 2)


def test_export_frames_numbers_each_file(bridge, tmp_path, fresh_project):
    _three_frames(bridge)
    reply = bridge.call("export.run", {"kind": "frames", "path": str(tmp_path / "walk.png")})
    names = ["walk_0001.png", "walk_0002.png", "walk_0003.png"]
    assert [Path(p) for p in reply["paths"]] == [tmp_path / n for n in names]
    assert _files(tmp_path) == names
    for i, name in enumerate(names):
        assert png_to_patch((tmp_path / name).read_bytes()) == _frame(bridge, i)


def test_spritesheet_dimensions(bridge, tmp_path, fresh_project):
    _three_frames(bridge)
    row = bridge.call("export.run", {"kind": "spritesheet", "path": str(tmp_path / "row.png")})
    sheet = Image.open(tmp_path / "row.png")
    assert sheet.size == (96, 32) == (row["width"], row["height"])
    for i, colour in enumerate(COLOURS):
        assert sheet.getpixel((i * 32 + i * 3, 1)) == colour
    bridge.call("export.run", {"kind": "spritesheet", "path": str(tmp_path / "grid.png"), "columns": 2, "scale": 2})
    grid = Image.open(tmp_path / "grid.png")
    assert grid.size == (128, 128)
    assert grid.getpixel((64 + 6, 2)) == GREEN  # frame 1: top right, block at x=3 scaled
    assert grid.getpixel((12, 64 + 2)) == BLUE  # frame 2: second row, first column
    assert grid.getpixel((64 + 10, 64 + 10)) == (0, 0, 0, 0)  # the empty fourth cell


def test_gif_is_written(bridge, tmp_path, fresh_project):
    _three_frames(bridge)
    out = tmp_path / "anim.gif"
    bridge.call("export.run", {"kind": "animation", "path": str(out), "scale": 2})
    data = out.read_bytes()
    assert data.startswith(b"GIF8")
    gif = Image.open(io.BytesIO(data))
    assert gif.size == (64, 64) and gif.n_frames == 3
    for i, colour in enumerate(COLOURS):
        gif.seek(i)
        assert gif.convert("RGBA").getpixel((i * 6, 2)) == colour
    assert _files(tmp_path) == ["anim.gif"]


def test_apng_is_written(bridge, tmp_path, fresh_project):
    _three_frames(bridge)
    out = tmp_path / "anim.apng"
    bridge.call("export.run", {"kind": "animation", "path": str(out)})
    data = out.read_bytes()
    assert data.startswith(b"\x89PNG") and b"acTL" in data
    apng = Image.open(io.BytesIO(data))
    assert apng.size == (32, 32) and apng.n_frames == 3
    for i, colour in enumerate(COLOURS):
        apng.seek(i)
        assert apng.convert("RGBA").getpixel((i * 3, 1)) == colour


def test_animation_export_finishes_while_minimised(bridge, tmp_path, fresh_project):
    """The reply comes only once the file is complete, even with nothing being drawn."""
    _three_frames(bridge)
    hwnd = win32.find_main_window(json.loads(paths.discovery_file().read_text(encoding="utf-8"))["pid"])
    try:
        win32.minimize(hwnd)
        time.sleep(1)
        for name in ("min.gif", "min.apng"):
            bridge.call("export.run", {"kind": "animation", "path": str(tmp_path / name)}, timeout=60)
            assert Image.open(tmp_path / name).n_frames == 3
    finally:
        win32.restore(hwnd)
        time.sleep(0.5)


def test_export_will_not_overwrite(bridge, tmp_path, fresh_project):
    out = tmp_path / "f.png"
    out.write_bytes(b"keep")
    error = _code(bridge, {"kind": "frame", "path": str(out)})
    assert error.code == "FILE_EXISTS" and Path(error.data["path"]) == out
    assert out.read_bytes() == b"keep"
    bridge.call("export.run", {"kind": "frame", "path": str(out), "overwrite": True})
    assert out.read_bytes().startswith(b"\x89PNG")
    assert _files(tmp_path) == ["f.png"]


def test_export_frames_checks_every_name_first(bridge, tmp_path, fresh_project):
    _three_frames(bridge)
    (tmp_path / "s_0002.png").write_bytes(b"keep")
    error = _code(bridge, {"kind": "frames", "path": str(tmp_path / "s.png")})
    assert error.code == "FILE_EXISTS" and Path(error.data["path"]) == tmp_path / "s_0002.png"
    assert _files(tmp_path) == ["s_0002.png"]  # nothing else written
    bridge.call("export.run", {"kind": "frames", "path": str(tmp_path / "s.png"), "overwrite": True})
    assert _files(tmp_path) == ["s_0001.png", "s_0002.png", "s_0003.png"]
    assert png_to_patch((tmp_path / "s_0002.png").read_bytes()) == _frame(bridge, 1)


@pytest.mark.parametrize(
    ("params", "code"),
    [
        ({"kind": "movie", "path": "TMP/a.png"}, "BAD_PARAMS"),
        ({"path": "TMP/a.png"}, "BAD_PARAMS"),
        ({"kind": "frame", "path": "a.png"}, "BAD_PARAMS"),
        ({"kind": "frame", "path": "TMP/a.jpg"}, "BAD_PARAMS"),
        ({"kind": "animation", "path": "TMP/a.png"}, "BAD_PARAMS"),
        ({"kind": "frame", "path": "TMP/a.png", "scale": 0}, "BAD_PARAMS"),
        ({"kind": "frame", "path": "TMP/a.png", "scale": 17}, "BAD_PARAMS"),
        ({"kind": "frame", "path": "TMP/a.png", "scale": 1.5}, "BAD_PARAMS"),
        ({"kind": "frame", "path": "TMP/a.png", "frame": 5}, "OUT_OF_RANGE"),
        ({"kind": "frames", "path": "TMP/a.png", "frame": 0}, "BAD_PARAMS"),
        ({"kind": "frame", "path": "TMP/a.png", "columns": 1}, "BAD_PARAMS"),
        ({"kind": "spritesheet", "path": "TMP/a.png", "columns": 0}, "BAD_PARAMS"),
        ({"kind": "spritesheet", "path": "TMP/a.png", "columns": 2}, "BAD_PARAMS"),  # 1 frame
        ({"kind": "frame", "path": "TMP/a.png", "overwrite": 1}, "BAD_PARAMS"),
        ({"kind": "frame", "path": "TMP/no/such/a.png"}, "IO_ERROR"),
        ({"kind": "frame", "path": "TMP/sub"}, "BAD_PARAMS"),
        ({"kind": "frame", "path": "TMP/sub.png"}, "BAD_PARAMS"),  # a folder
    ],
)
def test_export_bad_params_write_nothing(bridge, tmp_path, fresh_project, params, code):
    (tmp_path / "sub.png").mkdir()
    if isinstance(params.get("path"), str):
        params = {**params, "path": params["path"].replace("TMP", str(tmp_path))}
    assert _code(bridge, params).code == code
    assert _files(tmp_path) == ["sub.png"]


def _export_profile(pxo: Path) -> dict:
    with zipfile.ZipFile(pxo) as z:
        return json.loads(z.read("data.json"))["export_profile"]


def test_export_changes_nothing_in_the_project(bridge, tmp_path, fresh_project):
    _three_frames(bridge)
    pxo = tmp_path / "p.pxo"
    bridge.call("project.save", {"path": str(pxo)})
    profile = _export_profile(pxo)
    before = bridge.call("project.describe")
    out = tmp_path / "out"
    out.mkdir()
    for kind, name in [("frame", "a.png"), ("frames", "b.png"), ("spritesheet", "c.png"), ("animation", "d.gif"), ("animation", "e.apng")]:
        bridge.call("export.run", {"kind": kind, "path": str(out / name), "scale": 2})
    after = bridge.call("project.describe")
    assert after == before and after["has_changed"] is False
    assert bridge.call("history.undo")["undone"] == "Claude: draw"  # the last draw, not an export
    bridge.call("history.redo")
    bridge.call("project.save", {})
    assert _export_profile(pxo) == profile
    for key in ("directory_path", "file_name", "current_tab", "resize", "file_format", "lines_count", "orientation"):
        assert key in profile


def test_output_size_limit(bridge, cleanup):
    bridge.call("project.new", {"width": 2100, "height": 2100})
    error = _code(bridge, {"kind": "frame", "path": r"C:\no\such\a.png", "scale": 8})
    assert error.code == "BAD_PARAMS" and "16800x16800" in error.message


# --- animation work budget ------------------------------------------------------------------


def _many_colour_frames(bridge: BridgeClient, count: int) -> None:
    """A new 64x64 project of `count` frames, each opaque with over 256 colours (GIF worst case)."""
    bridge.call("project.new", {"width": 64, "height": 64})
    for _ in range(count - 1):
        bridge.call("frame.add", {})
    for f in range(count):
        data = bytearray((i * 7 + f * 13) % 251 for i in range(64 * 64 * 4))
        data[3::4] = bytes([255]) * (64 * 64)
        put(bridge, 0, 0, Patch(64, 64, bytes(data)), mode="replace", frame=f, layer=0)


@pytest.mark.parametrize(
    ("side", "frames", "scale", "ext", "refused"),
    [
        (64, 60, 16, "gif", "total"),  # 1024x1024 frames, 63 million pixels in all
        (256, 15, 8, "gif", "frame"),  # one 2048x2048 frame is over the per-frame cap
        (512, 1, 16, "gif", "frame"),
        (2048, 1, 1, "gif", "frame"),  # 4194304 pixels in one GIF frame
        (1024, 9, 4, "apng", "total"),  # 4096x4096 frames (at the APNG frame cap), 151 million
        (1024, 1, 5, "apng", "frame"),  # one 5120x5120 frame
    ],
)
def test_animation_over_the_work_budget_is_refused_at_once(
    bridge, tmp_path, cleanup, side, frames, scale, ext, refused
):
    bridge.call("project.new", {"width": side, "height": side})
    for _ in range(frames - 1):
        bridge.call("frame.add", {})
    started = time.perf_counter()
    error = _code(bridge, {"kind": "animation", "path": str(tmp_path / f"a.{ext}"), "scale": scale})
    assert time.perf_counter() - started < 2
    per_frame = (side * scale) ** 2
    expected = per_frame if refused == "frame" else frames * per_frame
    assert error.code == "BAD_PARAMS" and str(expected) in error.message, error.message
    assert ("per frame" in error.message) == (refused == "frame")
    assert "scale" in error.message and "spritesheet" in error.message
    assert _files(tmp_path) == []


def test_a_single_1024_gif_frame_is_allowed(bridge, tmp_path, cleanup):
    bridge.call("project.new", {"width": 1024, "height": 1024, "fill_color": "#336699"})
    bridge.call("export.run", {"kind": "animation", "path": str(tmp_path / "one.gif")}, timeout=120)
    gif = Image.open(tmp_path / "one.gif")
    assert gif.size == (1024, 1024) and gif.n_frames == 1
    assert gif.convert("RGBA").getpixel((500, 500)) == (0x33, 0x66, 0x99, 255)


def test_gif_just_under_the_budget_keeps_pixelorama_responding(bridge, tmp_path, cleanup):
    """16 frames of 1024x1024 output (exactly the GIF budget): Windows never marks it hung."""
    _many_colour_frames(bridge, 16)
    hwnd = win32.find_main_window(json.loads(paths.discovery_file().read_text(encoding="utf-8"))["pid"])
    result: dict = {}
    worker = threading.Thread(
        target=lambda: result.update(bridge.call(
            "export.run", {"kind": "animation", "path": str(tmp_path / "big.gif"), "scale": 16}, timeout=120
        ))
    )  # fmt: skip
    started = time.perf_counter()
    worker.start()
    hung = False
    while worker.is_alive():
        hung = hung or win32.is_hung(hwnd)
        time.sleep(0.5)
    worker.join()
    assert result["width"] == 1024, result
    assert not hung, "Windows reported Pixelorama as not responding during the GIF export"
    assert Image.open(tmp_path / "big.gif").n_frames == 16
    logger.warning("GIF of 16 x 1024x1024 frames took %.1fs", time.perf_counter() - started)


def test_a_file_that_appears_during_the_export_is_not_overwritten(bridge, tmp_path, cleanup):
    _many_colour_frames(bridge, 6)
    target = tmp_path / "race.gif"
    outcome: dict = {}

    def export() -> None:
        try:
            bridge.call("export.run", {"kind": "animation", "path": str(target), "scale": 16}, timeout=120)
            outcome["code"] = "OK"
        except BridgeError as error:
            outcome["code"] = error.code

    worker = threading.Thread(target=export)
    worker.start()
    time.sleep(1.5)  # the encode of 6 megapixel-frames takes several seconds
    assert worker.is_alive(), "the export finished before the file could be created"
    target.write_bytes(b"mine")
    worker.join()
    assert outcome["code"] == "FILE_EXISTS"
    assert target.read_bytes() == b"mine" and _files(tmp_path) == ["race.gif"]
