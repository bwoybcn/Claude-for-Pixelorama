"""Large canvases: the read and write size budgets, and timings of the heavy commands.

The timings are logged (run with ``-o log_cli=true --log-cli-level=WARNING`` to see them) and
checked against generous upper bounds, several times what the development machine measured
(an Intel i5-4590), so that only a gross regression fails.
"""

import logging
import time
from pathlib import Path

import pytest
from bridge_helpers import put, solid

from pixelorama_mcp.client import BridgeClient
from pixelorama_mcp.codec import Patch
from pixelorama_mcp.errors import BridgeError
from pixelorama_mcp.tools.draw_common import MAX_PATCH_SIDE

pytestmark = pytest.mark.integration
logger = logging.getLogger(__name__)

SLOW = 5.0  # seconds; anything slower is called out in the log
LONG_TIMEOUT = 600.0
# Upper bounds in seconds, by the start of the timing's name; measured values in comments.
BOUNDS = {
    "cel.put_image": 20.0,  # 1.1-1.3 s at 1024x1024; 2.5-4.9 s with a selection over half
    "cel.get_image": 5.0,  # 0.13 s at 1024x1024, 0.5 s at 2048x2048
    "frame.get_image": 5.0,  # 0.25 s at 1024x1024, 0.7 s at 2048x2048
    "project.save": 5.0,  # 0.22 s at 1024x1024
    "export animation (.gif)": 40.0,  # 6.0 s for three 1024x1024 frames
    "export": 8.0,  # PNG and APNG: 0.64 s at 1024x1024; one 4096x4096 PNG 1.1 s
}


def _check_bounds(timings: dict[str, float]) -> None:
    """Fail when a timing is over its bound (the most specific matching name wins)."""
    over = {}
    for what, seconds in timings.items():
        key = max((k for k in BOUNDS if what.startswith(k) or what.endswith(f"({k})")), key=len)
        if seconds > BOUNDS[key]:
            over[what] = (round(seconds, 2), BOUNDS[key])
    assert over == {}, f"slower than the bound (seconds, bound): {over}"


def test_large_canvas_reads_need_a_rect(bridge, cleanup):
    bridge.call("project.new", {"width": 2100, "height": 2100})
    for method in ("cel.get_image", "frame.get_image"):
        with pytest.raises(BridgeError) as error:
            bridge.call(method)
        assert error.value.code == "BAD_PARAMS" and "2048x2048" in error.value.message
        with pytest.raises(BridgeError) as error:
            bridge.call(method, {"rect": [0, 0, 2049, 2048]})
        assert error.value.code == "BAD_PARAMS"
        reply = bridge.call(method, {"rect": [0, 0, 2048, 2048]})
        assert (reply["width"], reply["height"]) == (2048, 2048)
        clipped = bridge.call(method, {"rect": [100, 100, 4000, 4000]})  # 2000x2000 after clipping
        assert (clipped["width"], clipped["height"]) == (2000, 2000)


def _timed(timings: dict[str, float], what: str, call) -> object:
    started = time.perf_counter()
    result = call()
    timings[what] = time.perf_counter() - started
    return result


def _pattern(side: int, seed: int) -> Patch:
    """An opaque side x side patch with well over 256 colours (worst case for GIF)."""
    data = bytearray((i * 7 + seed) % 251 for i in range(side * side * 4))
    data[3::4] = b"\xff" * (side * side)
    return Patch(side, side, bytes(data))


@pytest.mark.parametrize("side", [512, 1024])
def test_timings(bridge: BridgeClient, tmp_path: Path, cleanup, side: int) -> None:
    bridge.call("project.new", {"width": side, "height": side})
    bridge.call("frame.add", {"after": 0})
    bridge.call("frame.add", {"after": 1})
    timings: dict[str, float] = {}
    for f in (1, 2):
        put(bridge, 0, 0, _pattern(side, f), mode="replace", frame=f, layer=0)
    pattern = _pattern(side, 0)
    _timed(timings, "cel.put_image replace", lambda: put(bridge, 0, 0, pattern, mode="replace", frame=0, layer=0))
    blend = solid(side, side, (0, 0, 255, 100))
    _timed(timings, "cel.put_image blend", lambda: put(bridge, 0, 0, blend, mode="blend", frame=0, layer=0))
    _timed(timings, "cel.get_image", lambda: bridge.call("cel.get_image", {"frame": 0, "layer": 0}))
    _timed(timings, "frame.get_image", lambda: bridge.call("frame.get_image", {"frame": 0}))
    pxo = tmp_path / "big.pxo"
    _timed(timings, "project.save", lambda: bridge.call("project.save", {"path": str(pxo)}, timeout=LONG_TIMEOUT))
    for kind, name in [
        ("frame", "f.png"),
        ("frames", "s.png"),
        ("spritesheet", "sheet.png"),
        ("animation", "a.gif"),
        ("animation", "a.apng"),
    ]:
        label = f"export {kind} ({Path(name).suffix})"
        params = {"kind": kind, "path": str(tmp_path / name)}
        _timed(timings, label, lambda p=params: bridge.call("export.run", p, timeout=LONG_TIMEOUT))
    bridge.call("selection.set_rect", {"x": 0, "y": 0, "width": side // 2, "height": side})
    other = _pattern(side, 3)
    clipped = _timed(
        timings,
        "cel.put_image replace, selection over half",
        lambda: put(bridge, 0, 0, other, mode="replace", frame=0, layer=0),
    )
    assert clipped["pixels_clipped_by_selection"] > 0
    lines = [f"{what}: {seconds:.2f}s" for what, seconds in timings.items()]
    logger.warning("Timings at %dx%d, 3 frames:\n  %s", side, side, "\n  ".join(lines))
    slow = {what: s for what, s in timings.items() if s > SLOW}
    if slow:
        logger.warning("Over %.0f s at %dx%d: %s", SLOW, side, side, slow)
    _check_bounds(timings)


def test_timings_at_the_largest_write(bridge: BridgeClient, tmp_path: Path, cleanup) -> None:
    """The largest write (1024x1024) in each mode, with and without a selection; reads; and a
    4096x4096 (16.7 Mpx) PNG, the largest one export image."""
    side = MAX_PATCH_SIDE
    main = bridge.call("project.new", {"width": side, "height": side})["id"]
    timings: dict[str, float] = {}
    pattern = _pattern(side, 0)
    _timed(timings, "cel.put_image first (replace)", lambda: put(bridge, 0, 0, pattern, mode="replace", frame=0, layer=0))
    for mode in ("replace", "blend", "mask", "erase"):
        patch = solid(side, side, (0, 0, 255, 100)) if mode == "blend" else _pattern(side, len(mode))
        _timed(timings, f"cel.put_image {mode}", lambda m=mode, p=patch: put(bridge, 0, 0, p, mode=m, frame=0, layer=0))
    _timed(timings, "cel.get_image", lambda: bridge.call("cel.get_image", {"frame": 0, "layer": 0}))
    _timed(timings, "frame.get_image", lambda: bridge.call("frame.get_image", {"frame": 0}))
    params = {"kind": "frame", "path": str(tmp_path / "big.png"), "scale": 5}  # 5120x5120 is over
    with pytest.raises(BridgeError):
        bridge.call("export.run", params)
    bridge.call("project.new", {"width": 2048, "height": 2048})
    put(bridge, 0, 0, _pattern(side, 9), mode="replace", frame=0, layer=0)
    params = {"kind": "frame", "path": str(tmp_path / "big.png"), "scale": 2}  # 4096x4096
    _timed(timings, "export frame 4096x4096 PNG", lambda: bridge.call("export.run", params, timeout=LONG_TIMEOUT))
    bridge.call("project.switch", {"project_id": main})
    assert bridge.call("project.describe")["width"] == side
    bridge.call("selection.set_rect", {"x": 0, "y": 0, "width": side // 2, "height": side})
    for mode in ("replace", "blend", "mask", "erase"):
        patch = _pattern(side, 5 + len(mode))
        _timed(
            timings,
            f"cel.put_image {mode}, selection over half",
            lambda m=mode, p=patch: put(bridge, 0, 0, p, mode=m, frame=0, layer=0),
        )
    lines = [f"{what}: {seconds:.2f}s" for what, seconds in timings.items()]
    logger.warning("Timings at %dx%d:\n  %s", side, side, "\n  ".join(lines))
    _check_bounds(timings)


def test_a_write_over_the_budget_is_refused_by_the_extension(bridge: BridgeClient, cleanup) -> None:
    bridge.call("project.new", {"width": 2048, "height": 2048})
    started = time.perf_counter()
    with pytest.raises(BridgeError) as error:
        put(bridge, 0, 0, solid(MAX_PATCH_SIDE + 1, MAX_PATCH_SIDE, (1, 2, 3, 255)), mode="replace")
    assert time.perf_counter() - started < 5
    assert error.value.code == "BAD_PARAMS" and "1024x1024" in error.value.message
    assert bridge.call("history.undo")["undone"] is None  # no step was made

