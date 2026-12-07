"""The README must agree with the code: its tool table and every limit it states."""

import math
import re
from pathlib import Path

import anyio
from mcp import Client

from pixelorama_mcp import server
from pixelorama_mcp.client import BridgeClient
from pixelorama_mcp.tools import draw, draw_common, draw_shapes, files, view

ROOT = Path(__file__).resolve().parents[2]
README = ROOT / "README.md"
EXTENSION = ROOT / "extension" / "src" / "Extensions" / "ClaudeBridge"


def _block(name: str) -> str:
    text = README.read_text(encoding="utf-8")
    return text.split(f"<!-- {name}:start -->", 1)[1].split(f"<!-- {name}:end -->", 1)[0]


def _gd(script: str, name: str) -> int | dict[str, int]:
    """An int constant, or a {"key": int} dictionary constant, read from a .gd file."""
    source = (EXTENSION / script).read_text(encoding="utf-8")
    match = re.search(rf"^const {name} := (.+)$", source, flags=re.MULTILINE)
    assert match is not None, f"{name} not found in {script}"
    value = match.group(1).split("#", 1)[0].strip()
    if value.startswith("{"):
        return {k: int(v) for k, v in re.findall(r'"(\w+)": (\d+)', value)}
    return int(eval(value, {"__builtins__": {}}))  # plain integer arithmetic such as 64 * 1024


def _readme_tools() -> list[str]:
    return re.findall(r"^\| `(pixelorama_\w+)` \|", _block("tools"), flags=re.MULTILINE)


async def _registered() -> list[str]:
    async with Client(server.create_app(BridgeClient(), allow_eval=True)) as mcp_client:
        return [t.name for t in (await mcp_client.list_tools()).tools]


def test_readme_tool_table_matches_the_registered_tools():
    listed = _readme_tools()
    assert len(listed) == len(set(listed)), "a tool is listed twice"
    assert sorted(listed) == sorted(anyio.run(_registered))


def _n(value: int) -> str:
    """How the README writes a large number."""
    return f"{value:,}" if value >= 10000 else str(value)


def _limits() -> dict[str, int]:
    """Each README limit sentence and the constant(s) it must match."""
    side = math.isqrt(draw_common.MAX_PATCH_PIXELS)
    read_side = math.isqrt(view.MAX_READ_PIXELS)
    fill = math.isqrt(draw_shapes.MAX_FILL_PIXELS)
    gif = _gd("commands/export.gd", "MAX_ANIMATION_FRAME_PIXELS")
    total = _gd("commands/export.gd", "MAX_ANIMATION_PIXELS")
    out_side = _gd("commands/export.gd", "MAX_OUTPUT_SIDE")
    out_pixels = _gd("commands/export.gd", "MAX_OUTPUT_PIXELS")
    frames_pixels = _gd("commands/export.gd", "MAX_FRAMES_PIXELS")
    code = _gd("commands/debug.gd", "MAX_CODE_BYTES")
    result = _gd("commands/debug.gd", "MAX_RESULT_CHARS")
    return {
        f"one read covers at most {read_side}x{read_side} pixels and one write at most {side}x{side}": side,
        f"a fill without a region covers at most {fill}x{fill} pixels": fill,
        f"`pixelorama_view` output is at most {view.MAX_OUTPUT_SIDE} pixels per side": view.MAX_OUTPUT_SIDE,
        f"`pixelorama_read_pixels` returns at most {view.MAX_READ_SIDE}x{view.MAX_READ_SIDE} pixels": view.MAX_READ_SIDE,
        f"`pixelorama_paste_image` takes PNGs of at most {draw_common.MAX_SIDE} pixels per side": draw_common.MAX_SIDE,
        f"`pixelorama_draw_pixels` grid is at most {draw.MAX_GRID_SIDE}x{draw.MAX_GRID_SIDE} characters": draw.MAX_GRID_SIDE,
        f"export `scale` is 1 to {files.MAX_EXPORT_SCALE}": files.MAX_EXPORT_SCALE,
        f"a new project is 1 to {files.MAX_SIDE} pixels per side": files.MAX_SIDE,
        f"each exported image is at most {out_side} pixels per side and {_n(out_pixels)} pixels": out_pixels,
        f"kind `frames` writes at most {_n(frames_pixels)} pixels in all": frames_pixels,
        f"GIF: at most {_n(gif['gif'])} output pixels per frame and {_n(total['gif'])} in all": gif["gif"],
        f"APNG: at most {_n(gif['apng'])} output pixels per frame and {_n(total['apng'])} in all": gif["apng"],
        f"`pixelorama_run_gdscript` code is at most {_n(code)} bytes; results longer than {_n(result)} characters are cut": code,
    }


def test_python_and_extension_limits_agree():
    assert draw_common.MAX_PATCH_PIXELS == _gd("util.gd", "MAX_WRITE_PIXELS")
    assert draw_common.MAX_PATCH_SIDE ** 2 == draw_common.MAX_PATCH_PIXELS
    assert draw_common.MAX_PATCH_SIDE == _gd("util.gd", "MAX_WRITE_SIDE_HINT")
    assert view.MAX_READ_PIXELS == _gd("util.gd", "MAX_READ_PIXELS")
    assert files.MAX_EXPORT_SCALE == _gd("commands/export.gd", "MAX_SCALE")
    assert files.MAX_SIDE == _gd("commands/files.gd", "MAX_SIDE")
    assert files.MAX_EXPORT_IMAGE_PIXELS == _gd("commands/export.gd", "MAX_OUTPUT_PIXELS")
    assert files.MAX_FRAMES_EXPORT_PIXELS == _gd("commands/export.gd", "MAX_FRAMES_PIXELS")


def test_every_limit_sentence_in_the_readme_matches_the_code():
    block = " ".join(_block("limits").split())
    missing = [sentence for sentence in _limits() if sentence not in block]
    assert missing == [], f"README limits differ from the code: {missing}"


def test_the_limits_section_states_no_number_the_test_does_not_check():
    block = " ".join(_block("limits").split())
    checked = " ".join(_limits())
    stated = {int(n.replace(",", "")) for n in re.findall(r"\b\d[\d,]*\d\b|\b\d\b", block)}
    known = {int(n.replace(",", "")) for n in re.findall(r"\b\d[\d,]*\d\b|\b\d\b", checked)}
    assert stated <= known, f"unchecked numbers in the README limits: {sorted(stated - known)}"


def test_readme_stays_short():
    assert len(README.read_text(encoding="utf-8").splitlines()) <= 470
