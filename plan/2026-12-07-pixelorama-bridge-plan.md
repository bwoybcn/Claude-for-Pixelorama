# Pixelorama Bridge Implementation Plan

> **Historical document.** This is the implementation plan as written before the build. The README and the
> code are authoritative where they differ. The main changes during the build: about 36 MCP
> tools instead of the list below; a different file layout (more command scripts, shared tool
> modules, separate install, doctor and test helpers); export is done by the bridge itself
> (composing and encoding the images) rather than through Pixelorama's own export path; the
> view rule (no command moves the user's frame, layer or tab, except the select-cel and
> switch-project tools); and Claude-only storage (with the Claude desktop app the extension and
> the profile Claude's Pixelorama uses live in the app's private store).

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Let Claude Code see, draw in, restructure, save and export the project open in a running Pixelorama, with every change an ordinary undo step.

**Architecture:** A small GDScript extension (`ClaudeBridge`) runs inside Pixelorama and serves a token-protected, newline-delimited JSON protocol on 127.0.0.1. A Python MCP server (`pixelorama-mcp`) discovers it through a file in Pixelorama's user folder, and builds the drawing tools (text grids, shapes, fills) on top of one pixel-write primitive.

**Tech Stack:** GDScript (Godot 4.7.1, as embedded in Pixelorama v1.2.4-stable, ExtensionsAPI 10); Python 3.12, uv, `mcp` SDK (FastMCP), Pillow, pytest.

**Spec:** `plan/2026-12-07-pixelorama-bridge-design.md` (read it first; this plan argues from it).

**Reference source (read-only, never execute):** Pixelorama v1.2.4 at
`<pixelorama source checkout>`.
If it has been cleaned up, re-clone tag `v1.2.4` of `Orama-Interactive/Pixelorama` into a fresh scratch folder.

## Global Constraints

- Project root: `<project root>`. All paths below are relative to it.
- **No git operations** (init, add, commit) unless the user asks. Each task ends with a test checkpoint instead of a commit.
- **Never hard-kill Pixelorama.** Stop it only through `app.quit`. If an instance must be abandoned, delete `%APPDATA%\pixelorama\.running` afterwards.
- Integration tests must not drive a Pixelorama the user already has open: if a live discovery file exists before the suite launches its own instance, abort with a clear message.
- Integration tests write only inside pytest temp folders. They never save palettes globally or touch the user's existing files.
- Pixelorama user folder: `%APPDATA%\pixelorama\` (override with env `PIXELORAMA_USER_DIR`). Executable: env `PIXELORAMA_EXE`, else `%APPDATA%\Orama Interactive\Pixelorama\Pixelorama.exe`.
- Extension name `ClaudeBridge`; zip name `ClaudeBridge.zip`; scripts under `res://src/Extensions/ClaudeBridge/`. No `class_name` in extension scripts; `preload` siblings by absolute `res://` path.
- Wire protocol number: `1`. Bind address: `127.0.0.1` only. Port: OS-assigned.
- All indices on the wire are 0-based. Frames count left to right; layers count bottom (0) to top. (Pixelorama's animation tags are 1-based internally; the bridge converts.)
- All coordinates are canvas space. Colours are `#rrggbbaa` lowercase hex on the wire.
- Pixel data: base64 of raw RGBA8, row-major, with explicit `width` and `height`.
- Project ids are strings (`str(project.get_instance_id())`), because Godot instance ids do not survive JSON number parsing.
- Error codes: `BAD_PARAMS`, `OUT_OF_RANGE`, `NOT_PIXEL_LAYER`, `LAYER_LOCKED`, `NO_PROJECT`, `NOT_CURRENT_PROJECT`, `FILE_EXISTS`, `IO_ERROR`, `BUSY`, `UNSUPPORTED`, `UNSAVED_CHANGES`, `INTERNAL` (extension); `NOT_RUNNING`, `NOT_INSTALLED`, `VERSION_MISMATCH` (Python side).
- Reads never change selection, current cel, tool or colour. Drawing never changes the current frame or layer, in do, undo or redo.
- No bridge command may open a Pixelorama dialog.
- Python style (user's standing rules): PEP 8, type hints on every function, docstrings, `logging` not `print`, specific `except` clauses, files under 400 lines, `__all__` in each package `__init__.py`, frozen dataclasses for configuration values.
- MCP tool names are prefixed `pixelorama_`.

## Review Focus

Conditions the spec implies but does not spell out, most likely first. Each has a test in the task named.

1. **Pixelorama is closed or restarted mid-session** (new port and token). The next tool call must rediscover and reconnect, or return `NOT_RUNNING` in plain words, never a stack trace. (Task 2)
2. **A stale discovery file** left by a crash, whose pid is dead. `status` reports not running; `launch` still works. (Task 2)
3. **A patch that is partly or wholly outside the canvas, zero-sized, or whose data length does not match width x height x 4.** Outside pixels are clipped and counted; malformed input is `BAD_PARAMS`; nothing is drawn and no undo step is created for a no-op. (Task 5)
4. **A text grid with ragged rows, a character missing from the legend, or more colours than the legend alphabet.** `BAD_PARAMS` naming the row and column, or for reads an error that suggests `view` or a smaller region. (Tasks 3, 6)
5. **A relative path, a missing folder, or an unsupported file type** given to open, save or export. `BAD_PARAMS` or `IO_ERROR` before anything is touched, and no dialog. (Task 8)

## File Structure

```
pyproject.toml                      uv project, console script `pixelorama-mcp`
README.md                           install, use, troubleshooting (Task 10)
extension/src/Extensions/ClaudeBridge/
  extension.json                    name, nodes, supported_api_versions [10]
  Main.tscn                         one Node, process_mode ALWAYS, script Main.gd
  Main.gd                           lifecycle, handler table, request queue
  server.gd                         TCPServer, connections, framing, auth, discovery file
  util.gd                           ok()/fail(), param validation, colour and image helpers, target resolution
  commands/session.gd               hello is in server.gd; ping, app.info, app.quit
  commands/project.gd               project.describe
  commands/pixels.gd                cel.get_image, frame.get_image, cel.put_image
  commands/history.gd               history.undo, history.redo
  commands/timeline.gd              frame.*, layer.*, cel.select, tag.*
  commands/files.gd                 project.new/open/save/switch/close, export.run
  commands/palette.gd               palette.*
  commands/selection.gd             selection.*
  commands/debug.gd                 debug.eval (gated)
src/pixelorama_mcp/
  __init__.py  __main__.py
  errors.py                         BridgeError(code, message, data)
  paths.py                          user dir, exe, extensions dir, discovery and settings file paths
  client.py                         BridgeClient: discover, connect, hello, call, reconnect
  launch.py                         start Pixelorama and wait for the bridge
  codec.py                          RGBA bytes <-> base64, PNG, text grid; colour parsing
  raster.py                         line, rectangle, ellipse, flood fill, upscale, grid overlay
  server.py                         FastMCP app, tool registration, error-to-text mapping
  tools/session.py project.py view.py draw.py structure.py files.py misc.py
scripts/pack.py                     build dist/ClaudeBridge.zip
scripts/install.py                  install / uninstall / doctor, config.ini editing, MCP registration
tests/unit/                         no Pixelorama needed; includes fake_bridge.py
tests/integration/                  marked `integration`; launches the real app
```

Handler convention (all `commands/*.gd`): each file `extends RefCounted` and exposes
`func register(handlers: Dictionary, util: RefCounted) -> void`, adding entries
`method_name -> Callable`. A handler has signature `func(params: Dictionary) -> Dictionary`
(it may `await`) and returns `util.ok(result: Dictionary)` or
`util.fail(code: String, message: String, data := {})`. A handler that returns anything
else (including `null` after a script error) is reported as `INTERNAL`.

---

### Task 1: Proof that a zip extension loads, answers, and quits cleanly

This is the gate for the whole design. Do not start Task 2 until Step 8 passes.

**Files:**
- Create: `pyproject.toml`, `scripts/pack.py`, `scripts/install.py` (commands `install`, `uninstall` only; `doctor` and registration come in Task 10)
- Create: `extension/src/Extensions/ClaudeBridge/{extension.json,Main.tscn,Main.gd,server.gd,util.gd,commands/session.gd}`
- Test: `tests/unit/test_pack.py`, `tests/unit/test_config_edit.py`

**Interfaces:**
- Produces (wire): `hello {token, protocol}` -> `{protocol, extension_version, pixelorama_version, api_version, eval_enabled}`; `ping {}` -> `{pong: true, frames: int}`; `app.info {}` -> `{pixelorama_version, api_version, extension_version, eval_enabled, current_project_id, projects: [{id, index, name, width, height, has_changed, save_path}]}`; `app.quit {discard_unsaved?: false}` -> `{quitting: true}` or `UNSAVED_CHANGES` with `data.projects: [name]`.
- Produces (file): `user://claude_bridge.json` = `{"port", "token", "pid", "protocol", "extension_version", "pixelorama_version"}`, written after the port is bound, deleted in `_exit_tree`.
- Produces (Python): `scripts/pack.py: build_zip(out_dir: Path) -> Path`; `scripts/install.py: set_extension_enabled(config_text: str, name: str, enabled: bool) -> str`.
- Produces (GDScript, `util.gd`): `ok(result: Dictionary) -> Dictionary`, `fail(code: String, message: String, data := {}) -> Dictionary`.

- [ ] **Step 1: Write the failing unit tests**

```python
# tests/unit/test_pack.py
def test_zip_layout(tmp_path):
    z = zipfile.ZipFile(build_zip(tmp_path))
    names = set(z.namelist())
    assert "src/Extensions/ClaudeBridge/extension.json" in names
    assert "src/Extensions/ClaudeBridge/Main.tscn" in names
    assert all("\\" not in n for n in names)
    meta = json.loads(z.read("src/Extensions/ClaudeBridge/extension.json"))
    assert meta["name"] == "ClaudeBridge"
    assert meta["nodes"] == ["Main.tscn"]
    assert 10 in meta["supported_api_versions"]

# tests/unit/test_config_edit.py  (SAMPLE = the real config.ini text, including the
# multi-line `pencil={ ... }` value under [left_tool])
def test_adds_section_when_missing():
    out = set_extension_enabled(SAMPLE, "ClaudeBridge", True)
    assert out.startswith(SAMPLE.rstrip("\n"))
    assert "[extensions]\n\nClaudeBridge=true\n" in out

def test_updates_existing_key_only():
    once = set_extension_enabled(SAMPLE, "ClaudeBridge", True)
    off = set_extension_enabled(once, "ClaudeBridge", False)
    assert "ClaudeBridge=false" in off and "ClaudeBridge=true" not in off
    assert off.replace("ClaudeBridge=false", "ClaudeBridge=true") == once
```

- [ ] **Step 2: Run them and see them fail** — `uv run pytest tests/unit -q` -> import errors.

- [ ] **Step 3: Implement `pyproject.toml`, `scripts/pack.py`, and the config editor**

`pyproject.toml`: package `pixelorama_mcp` under `src/`, deps `mcp`, `pillow`; dev deps `pytest`; script `pixelorama-mcp = "pixelorama_mcp.__main__:main"`; pytest marker `integration` (deselected by default).
The config editor is line-based, not `configparser`: Godot's file holds multi-line values. Find the `[extensions]` header; replace an existing `ClaudeBridge=` line, else insert after the header's blank line; if the section is absent, append `\n[extensions]\n\nClaudeBridge=true\n`.

- [ ] **Step 4: Write the extension skeleton**

`Main.tscn`, exact text:

```
[gd_scene load_steps=2 format=3]

[ext_resource type="Script" path="res://src/Extensions/ClaudeBridge/Main.gd" id="1"]

[node name="ClaudeBridge" type="Node"]
process_mode = 3
script = ExtResource("1")
```

`server.gd`: `TCPServer.listen(0, "127.0.0.1")`; token = `Crypto.new().generate_random_bytes(32).hex_encode()`; per-connection byte buffer split on `\n`; a connection whose first message is not a valid `hello` is closed; messages over 64 MB close the connection; connections idle for 10 minutes are closed.
`Main.gd`: polls the server in `_process`; requests go through one FIFO queue and are handled one at a time with `await`, so commands never interleave.

- [ ] **Step 5: Implement `scripts/install.py install|uninstall`**

`install`: refuse if a Pixelorama process is running; `build_zip`; copy to `<user dir>/extensions/ClaudeBridge.zip`; back up `config.ini` to `config.ini.claudebridge.bak` once (do not overwrite an existing backup); write the edited config. `uninstall` reverses both and leaves the backup.

- [ ] **Step 6: Run unit tests** — `uv run pytest tests/unit -q` -> all pass.

- [ ] **Step 7: Install and launch by hand**

Run `uv run python scripts/install.py install`, then start `Pixelorama.exe`. Expected within 20 s: `%APPDATA%\pixelorama\claude_bridge.json` exists and no error popup appears. If a popup appears or the file is missing, read `%APPDATA%\pixelorama\logs\godot.log` for the reason.

- [ ] **Step 8: Prove the three properties with a throwaway script** (`scratch/prove.py`, deleted after)

1. Connect, `hello`, `ping` -> `pong`.
2. Bring another window to the front, wait 15 s, `ping` again -> still answers (focus-pause opt-out works).
3. `app.quit` -> the process exits within 10 s, `.running` and `claude_bridge.json` are gone. Relaunch -> no "faulty extension" popup, bridge answers again. Quit again.

**If plain `.gd`/`.tscn` do not load from a zip:** stop and switch packaging to `.pck` before continuing. Write the PCK from Python (Godot 4 PCK format, version 2 header) or, if that proves impractical, ask the user before downloading the Godot 4.7.1 editor. With `.pck`, a crashed session moves the file to `give_in_bug_report`; `doctor` (Task 10) must then detect and repair that.

- [ ] **Step 9: Checkpoint** — unit tests green, Step 8 results noted in the task report. No commit.

---

### Task 2: Python client, discovery, launch

**Files:**
- Create: `src/pixelorama_mcp/{__init__.py,errors.py,paths.py,client.py,launch.py}`
- Test: `tests/unit/fake_bridge.py`, `tests/unit/test_client.py`, `tests/integration/conftest.py`, `tests/integration/test_session.py`

**Interfaces:**
- Consumes: wire `hello`, `ping`, `app.info`, `app.quit`; discovery file (Task 1).
- Produces:
  - `errors.BridgeError(code: str, message: str, data: dict | None = None)`
  - `paths.user_dir() -> Path`, `paths.exe_path() -> Path`, `paths.discovery_file() -> Path`, `paths.extension_zip() -> Path`, `paths.settings_file() -> Path` (`<user dir>/claude_bridge_settings.json`)
  - `client.BridgeClient()` with `call(method: str, params: dict | None = None, timeout: float = 30.0) -> dict`, `is_running() -> bool`, `close() -> None`. `call` connects lazily, re-reads the discovery file and reconnects once on a dropped connection, and raises `BridgeError` for every failure.
  - `launch.launch(timeout: float = 45.0) -> dict` (returns `app.info`); raises `NOT_INSTALLED` if the zip or the config key is missing.
  - `tests/unit/fake_bridge.FakeBridge(user_dir: Path, handlers: dict[str, Callable[[dict], dict]])`: context manager, real TCP server thread, writes a discovery file with the test process's own pid; `.restart()` rebinds with a new port and token.
  - `tests/integration/conftest.py`: session fixture `bridge` (aborts if a live discovery file already exists; launches; yields a `BridgeClient`; calls `app.quit {discard_unsaved: true}` at teardown and asserts `.running` is gone). Only one Pixelorama runs at a time, so there is one shared instance per pytest run. Tests that need different startup settings (Task 10's eval tests) use their own marker `integration_eval` and are run as a separate pytest invocation.

- [ ] **Step 1: Write the failing unit tests**

```python
def test_call_roundtrip(fake):                    # fake handles "ping"
    assert BridgeClient().call("ping") == {"pong": True}

def test_error_becomes_bridge_error(fake):         # fake returns ok:false BAD_PARAMS
    with pytest.raises(BridgeError) as e:
        BridgeClient().call("boom")
    assert e.value.code == "BAD_PARAMS"

def test_reconnects_after_restart(fake):           # Review Focus 1
    c = BridgeClient(); c.call("ping")
    fake.restart()
    assert c.call("ping") == {"pong": True}

def test_not_running_when_no_discovery_file(tmp_user_dir):
    with pytest.raises(BridgeError) as e:
        BridgeClient().call("ping")
    assert e.value.code == "NOT_RUNNING"

def test_stale_discovery_file_is_not_running(tmp_user_dir):   # Review Focus 2
    write_discovery(tmp_user_dir, port=1, token="x", pid=DEAD_PID)
    assert BridgeClient().is_running() is False

def test_wrong_protocol_is_version_mismatch(fake_protocol_2):
    with pytest.raises(BridgeError) as e:
        BridgeClient().call("ping")
    assert e.value.code == "VERSION_MISMATCH"
```

- [ ] **Step 2: Run and see them fail.**
- [ ] **Step 3: Implement `errors.py`, `paths.py`, `client.py`, `launch.py`.** Pid liveness on Windows via `ctypes` `OpenProcess`/`GetExitCodeProcess` (no extra dependency). `launch` starts the exe detached (`DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP`) and polls for a live discovery file plus a successful `hello`.
- [ ] **Step 4: Unit tests pass** — `uv run pytest tests/unit -q`.
- [ ] **Step 5: Write and run the first integration test**

```python
@pytest.mark.integration
def test_info_reports_versions(bridge):
    info = bridge.call("app.info")
    assert info["pixelorama_version"] == "v1.2.4-stable"
    assert info["api_version"] == 10
    assert len(info["projects"]) >= 1
```

Run: `uv run pytest -m integration tests/integration/test_session.py -q` -> pass, and Pixelorama is closed afterwards with no `.running` file.

- [ ] **Step 6: Checkpoint.**

---

### Task 3: Codec and raster (pure Python)

**Files:**
- Create: `src/pixelorama_mcp/codec.py`, `src/pixelorama_mcp/raster.py`
- Test: `tests/unit/test_codec.py`, `tests/unit/test_raster.py`

**Interfaces (produces):**
- `codec.parse_color(text: str) -> tuple[int, int, int, int]` accepts `#rgb`, `#rrggbb`, `#rrggbbaa`, any case; `codec.format_color(rgba) -> str` gives `#rrggbbaa` lowercase.
- `codec.Patch` frozen dataclass: `width: int, height: int, rgba: bytes`; `Patch.to_wire() -> dict` (`width`, `height`, `rgba` base64) and `Patch.from_wire(d: dict) -> Patch`.
- `codec.grid_to_patch(rows: list[str], legend: dict[str, str]) -> Patch`. `.` is always fully transparent and must not appear in `legend`.
- `codec.patch_to_grid(patch: Patch) -> tuple[list[str], dict[str, str]]`. Legend characters are assigned in first-seen order from `LEGEND_ALPHABET = "#ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789@%&*+=?~^"`; any pixel with alpha 0 is `.`.
- `codec.patch_to_png(patch: Patch) -> bytes`, `codec.png_to_patch(data: bytes) -> Patch`.
- `raster.line(x0, y0, x1, y1) -> list[tuple[int, int]]` (Bresenham, endpoints included).
- `raster.rect(x, y, w, h, filled: bool) -> list[tuple[int, int]]`; `raster.ellipse(x, y, w, h, filled: bool) -> list[tuple[int, int]]` (bounding box given).
- `raster.points_to_patch(points, color) -> tuple[int, int, Patch]` (origin x, y and a patch transparent elsewhere).
- `raster.flood_fill(patch: Patch, x: int, y: int, color, tolerance: int = 0) -> Patch` returns a patch the same size containing only the newly filled pixels (4-connected; tolerance is the maximum per-channel difference, 0 to 255).
- `raster.upscale(patch: Patch, factor: int) -> Patch` (nearest neighbour); `raster.auto_scale(width: int, height: int, target: int = 512, max_factor: int = 16) -> int` (largest integer factor keeping the longer side at or under `target`, minimum 1); `raster.overlay_grid(patch: Patch, cell: int) -> Patch`.

- [ ] **Step 1: Write the failing tests** (these pin the spec's values; add the obvious round-trip and shape cases alongside)

```python
def test_grid_roundtrip():
    rows, legend = ["#.", ".A"], {"#": "#ff0000ff", "A": "#00ff0080"}
    p = grid_to_patch(rows, legend)
    assert (p.width, p.height) == (2, 2)
    assert p.rgba[0:4] == bytes([255, 0, 0, 255]) and p.rgba[4:8] == bytes(4)
    assert patch_to_grid(p) == (rows, legend)

def test_ragged_rows_rejected():                      # Review Focus 4
    with pytest.raises(BridgeError) as e:
        grid_to_patch(["##", "#"], {"#": "#000"})
    assert e.value.code == "BAD_PARAMS" and "row 1" in e.value.message

def test_unknown_char_names_position():               # Review Focus 4
    with pytest.raises(BridgeError) as e:
        grid_to_patch(["#?"], {"#": "#000"})
    assert "row 0" in e.value.message and "column 1" in e.value.message

def test_too_many_colours_for_grid():                 # Review Focus 4
    n = len(LEGEND_ALPHABET) + 1                      # one more colour than the alphabet holds
    p = Patch(n, 1, b"".join(bytes([i, 0, 0, 255]) for i in range(n)))
    with pytest.raises(BridgeError) as e:
        patch_to_grid(p)
    assert e.value.code == "UNSUPPORTED" and "view" in e.value.message

def test_line_endpoints_and_length():
    pts = line(0, 0, 3, 1)
    assert pts[0] == (0, 0) and pts[-1] == (3, 1) and len(pts) == 4

def test_rect_outline_count():
    assert len(rect(0, 0, 4, 3, filled=False)) == 10
    assert len(rect(0, 0, 4, 3, filled=True)) == 12

def test_flood_fill_stops_at_border():
    # 3x3 white with a black middle column: filling (0,0) red changes exactly 3 pixels
    ...
    assert count_opaque(flood_fill(p, 0, 0, (255, 0, 0, 255))) == 3

def test_auto_scale():
    assert auto_scale(16, 16) == 16
    assert auto_scale(64, 32) == 8
    assert auto_scale(2048, 2048) == 1
```

- [ ] **Step 2: Run and see them fail.**
- [ ] **Step 3: Implement `codec.py` and `raster.py`.** Use Pillow only for PNG encode/decode and upscale; everything else is plain `bytes`/`bytearray` work so it stays easy to test.
- [ ] **Step 4: Tests pass.**
- [ ] **Step 5: Checkpoint.**

---

### Task 4: Read path (extension) and the first MCP tools

**Files:**
- Create: `extension/.../commands/project.gd`, `extension/.../commands/pixels.gd` (read half)
- Modify: `extension/.../util.gd`, `Main.gd` (register)
- Create: `src/pixelorama_mcp/{__main__.py,server.py,tools/__init__.py,tools/session.py,tools/project.py,tools/view.py}`
- Test: `tests/unit/test_tools_read.py`, `tests/integration/test_read.py`

**Interfaces:**
- Consumes: `BridgeClient.call`, `codec`, `raster`.
- Produces (GDScript, `util.gd`):
  - `resolve_project(params: Dictionary) -> Variant` returns the current `Project`, or a `fail(...)` Dictionary: `NO_PROJECT` if none, `NOT_CURRENT_PROJECT` if `params.project_id` is given and is not the project in front.
  - `resolve_cel(project, params: Dictionary) -> Variant` returns `{"frame": int, "layer": int, "cel": BaseCel}` using `params.frame`/`params.layer` or the current ones; `OUT_OF_RANGE` otherwise.
  - `color_to_hex(c: Color) -> String`, `hex_to_color(s: String) -> Color`, `image_to_wire(img: Image, origin: Vector2i) -> Dictionary` (`x, y, width, height, rgba`), `wire_to_image(d: Dictionary) -> Variant` (`Image` in `FORMAT_RGBA8`, or `fail(BAD_PARAMS)` when the byte count is not `width * height * 4` or either side is under 1).
- Produces (wire):
  - `project.describe {project_id?}` -> `{id, index, name, width, height, color_mode: "rgba"|"indexed", fps, has_changed, save_path, current_frame, current_layer, selected_cels: [[f, l]], frames: [{index, duration}], layers: [{index, name, type: "pixel"|"group"|"3d"|"tilemap"|"audio", visible, locked, opacity, blend_mode, clipping_mask, parent: int|null}], tags: [{index, name, color, from, to}], selection: {active, rect: [x, y, w, h]|null}, palette: {name, count}|null}`. `blend_mode` is the `BaseLayer.BlendModes` key lowercased. Tag `from`/`to` are 0-based inclusive.
  - `cel.get_image {frame?, layer?, rect?: [x, y, w, h]}` -> `{x, y, width, height, rgba, cel: {offset: [x, y], size: [w, h]}}`. The cel image is placed at its offset and cropped to the canvas, or to `rect` clipped to the canvas. `UNSUPPORTED` when `cel.get_image()` is null.
  - `frame.get_image {frame?, rect?}` -> `{x, y, width, height, rgba}` using `DrawingAlgos.blend_layers(image, frame, Vector2i.ZERO, project)` on a `project.new_empty_image()`.
- Produces (MCP tools): `pixelorama_status()` (returns `{running, installed, version_tested, info}`; `version_tested` is false, with a one-line warning, when `pixelorama_version` is not `v1.2.4-stable`), `pixelorama_launch()`, `pixelorama_quit(discard_unsaved: bool = False)`, `pixelorama_describe_project()`, `pixelorama_view(frame: int | None, layer: int | None, region: list[int] | None, scale: int | None, grid: bool = False)` (returns a PNG image plus one line of text: size, scale, frame, layer or "all layers"), `pixelorama_read_pixels(frame, layer, region)` (returns rows and legend; `layer=None` reads the blended frame).
- Produces (Python): `server.app` (the FastMCP instance) and `server.bridge_tool` decorator, which converts `BridgeError` into a readable tool error `"<CODE>: <message>"`.

- [ ] **Step 1: Confirm the installed `mcp` SDK's API** for returning an image plus text from a FastMCP tool (read the package source under `.venv`), and note the exact import in `server.py`. Do not rely on memory for this.

- [ ] **Step 2: Write the failing unit tests** (FakeBridge returns a fixed 2x2 patch)

```python
def test_view_upscales_and_returns_png(fake):
    img, text = call_tool("pixelorama_view", {})
    patch = png_to_patch(img.data)
    assert (patch.width, patch.height) == (32, 32)       # auto_scale(2, 2) == 16

def test_view_large_canvas_is_not_upscaled(fake_2048):   # large canvas must not blow up the reply
    img, _ = call_tool("pixelorama_view", {})
    assert png_to_patch(img.data).width == 2048

def test_read_pixels_returns_grid(fake):
    out = call_tool("pixelorama_read_pixels", {"frame": 0, "layer": 0})
    assert out["rows"] == ["#.", ".#"] and out["legend"] == {"#": "#ff0000ff"}

def test_status_when_closed(tmp_user_dir):
    assert call_tool("pixelorama_status", {})["running"] is False
```

- [ ] **Step 3: Run and see them fail.**
- [ ] **Step 4: Implement the extension commands**, then `uv run python scripts/install.py install` (Pixelorama closed).
- [ ] **Step 5: Implement `server.py` and the three tool modules.**
- [ ] **Step 6: Unit tests pass.**
- [ ] **Step 7: Integration tests**

```python
@pytest.mark.integration
def test_describe_default_project(bridge):
    d = bridge.call("project.describe")
    assert d["layers"][0]["type"] == "pixel" and d["current_frame"] == 0
    assert d["selection"] == {"active": False, "rect": None}

@pytest.mark.integration
def test_get_image_is_canvas_sized_and_empty(bridge):
    d = bridge.call("project.describe")
    img = Patch.from_wire(bridge.call("cel.get_image", {"frame": 0, "layer": 0}))
    assert (img.width, img.height) == (d["width"], d["height"])
    assert img.rgba == bytes(d["width"] * d["height"] * 4)

@pytest.mark.integration
def test_reads_do_not_move_the_view(bridge):
    before = bridge.call("project.describe")
    bridge.call("frame.get_image"); bridge.call("cel.get_image")
    after = bridge.call("project.describe")
    assert (after["current_frame"], after["current_layer"], after["selected_cels"]) == \
           (before["current_frame"], before["current_layer"], before["selected_cels"])

@pytest.mark.integration
def test_wrong_project_id_refused(bridge):
    with pytest.raises(BridgeError) as e:
        bridge.call("project.describe", {"project_id": "1"})
    assert e.value.code == "NOT_CURRENT_PROJECT"
```

- [ ] **Step 8: Checkpoint.**

---

### Task 5: Write path with undo (extension)

The riskiest task. Read `OpenSave.open_image_at_cel`, `BaseDraw.commit_undo`, `PixelCel.gd` and `Project.serialize_cel_undo_data` in the reference source before writing code.

**Files:**
- Modify: `extension/.../commands/pixels.gd`
- Create: `extension/.../commands/history.gd`
- Test: `tests/integration/test_write.py`

**Interfaces (produces, wire):**
- `cel.put_image {frame?, layer?, x, y, width, height, rgba, mode: "replace"|"blend"|"mask"|"erase", clip_to_selection?: true, force?: false, undo_name?: "Claude: draw"}` -> `{pixels_changed, pixels_clipped_by_selection, pixels_outside_canvas, pixels_remapped, remapped: [{from, to, count}], bounds: [x, y, w, h]|null}`. `remapped` lists at most 16 entries. `bounds` is the bounding box of changed pixels.
- `history.undo {}` -> `{undone: String|null}`; `history.redo {}` -> `{redone: String|null}` (the action name, or null when there is nothing to undo or redo). Use `project.commit_undo()` / `project.commit_redo()`.

Algorithm for `cel.put_image` (the signature does not determine this):

1. Resolve project and cel. Fail with `NOT_PIXEL_LAYER` unless the cel is a `PixelCel` on a `PixelLayer`; `LAYER_LOCKED` when `not layer.can_layer_get_drawn()` and `force` is false; `BUSY` when `Global.canvas.selection.transformation_handles.is_transforming()`.
2. Decode the patch. Clip its rectangle to the canvas; pixels outside are counted in `pixels_outside_canvas`. If nothing is left, return zeros without creating an undo step.
3. `before` = the canvas-space region of the cel for the clipped rectangle (same helper as `cel.get_image`).
4. `after` = a copy of `before` with the patch applied by mode, using `Image` operations rather than per-pixel loops: `replace` -> `blit_rect`; `blend` -> `blend_rect`; `mask` -> `blit_rect_mask(patch, patch, ...)`; `erase` -> blit a transparent image through the patch as mask.
5. If `clip_to_selection` and `project.has_selection`: restore into `after` every pixel that is not selected (blit `before` through the inverted selection region as mask), counting pixels that would otherwise have changed as `pixels_clipped_by_selection`.
6. `pixels_changed` = count of pixels differing between `before` and `after`. If 0, return without an undo step.
7. Snapshot undo data with `project.serialize_cel_undo_data([cel], undo_data)`; `cel.ensure_canvas_rect_in_bounds(rect.position, rect.size)`; blit `after` into `cel.image` at `rect.position - cel.offset`; in an indexed project call `cel.image.convert_rgb_to_indexed()`, then re-read the region and report differences from `after` as `pixels_remapped` / `remapped`; `cel.shrink_to_content()`; snapshot redo data.
8. `project.undo_redo.create_action(undo_name)`; `project.deserialize_cel_undo_data(redo_data, undo_data)`; add `cel.update_texture` and `Global.undo_or_redo.bind(false|true, frame, layer, project)` as do/undo methods; `commit_action()`. Do **not** add `project.change_cel` or touch `selected_cels`.

- [ ] **Step 1: Write the failing integration tests.** Helpers: `get(bridge, **kw) -> Patch`, `put(bridge, x, y, patch, **kw) -> dict`, `solid(w, h, rgba) -> Patch`; fixture `fresh_project` (calls `project.new` 32x32 once Task 8 exists; until then uses the startup project and undoes everything at teardown).

```python
RED = (255, 0, 0, 255)

def test_draw_then_read_back_exactly(bridge, fresh_project):
    r = put(bridge, 3, 4, solid(2, 2, RED), mode="replace")
    assert r["pixels_changed"] == 4 and r["bounds"] == [3, 4, 2, 2]
    region = get(bridge, rect=[3, 4, 2, 2])
    assert region.rgba == bytes(RED) * 4

def test_undo_restores_exact_pixels_and_redo_reapplies(bridge, fresh_project):
    before = get(bridge)
    put(bridge, 0, 0, solid(5, 5, RED), mode="replace")
    after = get(bridge)
    assert bridge.call("history.undo")["undone"] == "Claude: draw"
    assert get(bridge).rgba == before.rgba
    bridge.call("history.redo")
    assert get(bridge).rgba == after.rgba

def test_write_does_not_move_view(bridge, fresh_project):
    v = lambda: (lambda d: (d["current_frame"], d["current_layer"]))(bridge.call("project.describe"))
    start = v()
    put(bridge, 0, 0, solid(1, 1, RED), mode="replace")
    bridge.call("history.undo"); bridge.call("history.redo")
    assert v() == start

def test_partly_outside_canvas_is_clipped_and_counted(bridge, fresh_project):   # Review Focus 3
    r = put(bridge, 30, 30, solid(4, 4, RED), mode="replace")      # canvas is 32x32
    assert r["pixels_changed"] == 4 and r["pixels_outside_canvas"] == 12

def test_wholly_outside_is_a_noop_without_undo_step(bridge, fresh_project):     # Review Focus 3
    r = put(bridge, 100, 100, solid(2, 2, RED), mode="replace")
    assert r["pixels_changed"] == 0 and r["bounds"] is None
    assert bridge.call("history.undo")["undone"] is None

def test_bad_length_rejected(bridge, fresh_project):                            # Review Focus 3
    with pytest.raises(BridgeError) as e:
        bridge.call("cel.put_image", {"x": 0, "y": 0, "width": 2, "height": 2,
                                      "rgba": b64(b"\x00" * 15), "mode": "replace"})
    assert e.value.code == "BAD_PARAMS"

def test_modes(bridge, fresh_project):
    put(bridge, 0, 0, solid(2, 1, RED), mode="replace")
    half = Patch(2, 1, bytes([0, 0, 255, 255, 0, 0, 0, 0]))         # blue, transparent
    put(bridge, 0, 0, half, mode="mask")
    assert get(bridge, rect=[0, 0, 2, 1]).rgba == bytes([0, 0, 255, 255, 255, 0, 0, 255])
    put(bridge, 0, 0, half, mode="erase")
    assert get(bridge, rect=[0, 0, 2, 1]).rgba == bytes([0, 0, 0, 0, 255, 0, 0, 255])
    put(bridge, 0, 0, half, mode="replace")
    assert get(bridge, rect=[0, 0, 2, 1]).rgba == bytes([0, 0, 255, 255, 0, 0, 0, 0])

def test_erasing_everything_leaves_a_valid_cel(bridge, fresh_project):
    put(bridge, 0, 0, solid(32, 32, RED), mode="replace")
    put(bridge, 0, 0, solid(32, 32, RED), mode="erase")
    assert get(bridge).rgba == bytes(32 * 32 * 4)
```

Selection-clip, locked-layer and indexed-mode tests are written here but marked `xfail(reason="needs Task 7/8/9 commands")` and un-marked in those tasks:

```python
def test_selection_clips_and_reports(bridge, fresh_project):        # un-xfail in Task 9
    bridge.call("selection.set_rect", {"x": 0, "y": 0, "width": 2, "height": 2})
    r = put(bridge, 0, 0, solid(4, 4, RED), mode="replace")
    assert r["pixels_changed"] == 4 and r["pixels_clipped_by_selection"] == 12
    r = put(bridge, 0, 0, solid(4, 4, (0, 255, 0, 255)), mode="replace", clip_to_selection=False)
    assert r["pixels_changed"] == 16 and r["pixels_clipped_by_selection"] == 0

def test_locked_layer_refused_unless_forced(bridge, fresh_project): # un-xfail in Task 7
    bridge.call("layer.set_props", {"layer": 0, "locked": True})
    with pytest.raises(BridgeError) as e:
        put(bridge, 0, 0, solid(1, 1, RED), mode="replace")
    assert e.value.code == "LAYER_LOCKED"
    assert put(bridge, 0, 0, solid(1, 1, RED), mode="replace", force=True)["pixels_changed"] == 1
```

- [ ] **Step 2: Run and see them fail** (`UNSUPPORTED`/unknown method).
- [ ] **Step 3: Implement `cel.put_image` and `history.*`; reinstall.**
- [ ] **Step 4: Integration tests pass** — `uv run pytest -m integration tests/integration/test_write.py -q`.
- [ ] **Step 5: By-eye check.** With Pixelorama visible, draw a 5x5 red square through the client: it appears without clicking the window; Edit > Undo shows and undoes "Claude: draw"; the timeline thumbnail updates.
- [ ] **Step 6: Independent review.** Dispatch the `code-reviewer` agent on `commands/pixels.gd`, `history.gd`, `util.gd` with the spec's anti-goals as the brief. Fix what it finds before Task 6.
- [ ] **Step 7: Checkpoint.**

---

### Task 6: Drawing tools (MCP)

**Files:**
- Create: `src/pixelorama_mcp/tools/draw.py`
- Test: `tests/unit/test_tools_draw.py`, `tests/integration/test_draw_tools.py`

**Interfaces:**
- Consumes: `cel.get_image`, `cel.put_image`, `history.*`; `codec`, `raster`.
- Produces (MCP tools). Every drawing tool takes optional `frame`, `layer`, `clip_to_selection: bool = True`, `force: bool = False`, and returns the `cel.put_image` result as text.
  - `pixelorama_draw_pixels(rows: list[str], legend: dict[str, str], x: int = 0, y: int = 0, erase_dots: bool = False)`. `.` leaves the pixel alone (wire mode `mask`); with `erase_dots=True` `.` clears it (wire mode `replace`).
  - `pixelorama_draw_shape(shape: "line"|"rect"|"ellipse", x: int, y: int, x2: int, y2: int, color: str, filled: bool = False)`. For `line`, the two points are endpoints; otherwise opposite corners of the bounding box (either order). Wire mode `mask` when the colour is opaque or translucent; a fully transparent colour means erase (wire mode `erase`).
  - `pixelorama_fill(x: int, y: int, color: str, tolerance: int = 0)`: reads the cel, flood fills in Python, writes the result with wire mode `mask` (or `erase` for a transparent colour).
  - `pixelorama_erase(region: list[int] | None = None)`: clears a rectangle or the whole cel.
  - `pixelorama_paste_image(path: str, x: int = 0, y: int = 0, mode: "blend"|"replace"|"mask" = "blend")`: absolute PNG path only.
  - `pixelorama_undo()`, `pixelorama_redo()`.

- [ ] **Step 1: Failing unit tests** against FakeBridge, asserting the exact wire call made:

```python
def test_draw_pixels_sends_mask_patch(fake_recording):
    call_tool("pixelorama_draw_pixels", {"rows": ["#."], "legend": {"#": "#f00"}, "x": 5, "y": 6})
    m, p = fake_recording.last
    assert m == "cel.put_image" and (p["x"], p["y"], p["width"], p["height"], p["mode"]) == (5, 6, 2, 1, "mask")

def test_draw_pixels_erase_dots_uses_replace(fake_recording): ...  # mode == "replace"
def test_shape_rect_normalises_corners(fake_recording): ...        # (5,5)-(2,3) -> x=2,y=3,w=4,h=3
def test_transparent_colour_erases(fake_recording): ...            # mode == "erase"
def test_paste_rejects_relative_path(fake_recording):
    assert "BAD_PARAMS" in call_tool_error("pixelorama_paste_image", {"path": "a.png"})
def test_draw_pixels_bad_grid_is_tool_error(fake_recording):       # Review Focus 4
    assert "row 1" in call_tool_error("pixelorama_draw_pixels", {"rows": ["##", "#"], "legend": {"#": "#000"}})
```

- [ ] **Step 2: Fail, Step 3: implement, Step 4: unit tests pass.**
- [ ] **Step 5: Integration test**: draw an 8x8 sprite with `draw_pixels`, `read_pixels` returns the same rows and an equivalent legend; `fill` an enclosed area and count changed pixels; `undo` twice returns the canvas to empty.
- [ ] **Step 6: Checkpoint.**

---

### Task 7: Layers, frames, tags, cel selection

**Files:**
- Create: `extension/.../commands/timeline.gd`, `src/pixelorama_mcp/tools/structure.py`
- Test: `tests/integration/test_structure.py`, `tests/unit/test_tools_structure.py`

**Interfaces (produces, wire).** Each is one undo step and returns the same shape as the list entry in `project.describe` where relevant.
- `frame.add {after?: int}` -> `{index}` (new empty frame after `after`, default the current frame)
- `frame.remove {frames: [int]}` -> `{removed: [int]}`; `BAD_PARAMS` if it would remove every frame
- `frame.duplicate {frame: int}` -> `{index}`
- `frame.move {from: int, to: int}` -> `{index}`
- `frame.set_duration {frame: int, duration: float}` (multiplier, > 0)
- `layer.add {above?: int, name?: String, type?: "pixel"|"group"}` -> `{index}`
- `layer.remove {layer: int}`; `BAD_PARAMS` if it is the only layer
- `layer.move {from: int, to: int}` -> `{index}`
- `layer.set_props {layer: int, name?, visible?, locked?, opacity?: 0..1, blend_mode?}` -> the layer entry
- `cel.select {frame: int, layer: int}` -> `{current_frame, current_layer}` (the only command that moves the view; not an undo step)
- `tag.add {name: String, from: int, to: int, color?: String}` -> `{index}`; `tag.remove {index: int}`

Approach: reuse the app's own code paths so the timeline UI stays consistent, the way `ExtensionsApi.project.add_new_frame` does (temporarily set `project.current_frame`/`current_layer`, call `Global.animation_timeline.add_frame()`, `delete_frames(indices)`, `copy_frames(...)`, `add_layer(layer, project)`), and `Project.move_frames`/`move_layers` inside a bridge-made undo action for moves. The app's functions select the new item; afterwards re-select the cel that was current before, with its index adjusted for the insertion or removal. Property changes go through `undo_redo.add_do_property`/`add_undo_property` plus the layer's own signals and `Global.canvas.queue_redraw()`.

MCP tools: `pixelorama_add_layer`, `remove_layer`, `update_layer`, `move_layer`, `add_frame`, `remove_frame`, `duplicate_frame`, `move_frame`, `set_frame_duration`, `select_cel`, `set_tag` (`action: "add"|"remove"`), each a thin wrapper returning the refreshed layer or frame list.

- [ ] **Step 1: Failing integration tests**

```python
def test_add_layer_named_and_undo(bridge, fresh_project):
    n = len(bridge.call("project.describe")["layers"])
    r = bridge.call("layer.add", {"name": "ink"})
    d = bridge.call("project.describe")
    assert len(d["layers"]) == n + 1 and d["layers"][r["index"]]["name"] == "ink"
    bridge.call("history.undo")
    assert len(bridge.call("project.describe")["layers"]) == n

def test_structure_ops_keep_the_view(bridge, fresh_project):
    bridge.call("frame.add"); bridge.call("layer.add")
    d = bridge.call("project.describe")
    assert (d["current_frame"], d["current_layer"]) == (0, 0)

def test_hidden_layer_leaves_composite(bridge, fresh_project):
    put(bridge, 0, 0, solid(1, 1, RED), mode="replace")
    bridge.call("layer.set_props", {"layer": 0, "visible": False})
    assert Patch.from_wire(bridge.call("frame.get_image")).rgba[:4] == bytes(4)

def test_frame_add_duplicate_move_remove(bridge, fresh_project):
    put(bridge, 0, 0, solid(1, 1, RED), mode="replace")
    i = bridge.call("frame.duplicate", {"frame": 0})["index"]
    assert get(bridge, frame=i, rect=[0, 0, 1, 1]).rgba == bytes(RED)
    bridge.call("frame.add")                       # empty frame after current
    assert len(bridge.call("project.describe")["frames"]) == 3
    bridge.call("frame.remove", {"frames": [1, 2]})
    assert len(bridge.call("project.describe")["frames"]) == 1

def test_cannot_remove_last_frame_or_layer(bridge, fresh_project): ...   # BAD_PARAMS both
def test_tag_roundtrip_is_zero_based(bridge, fresh_project): ...         # add from=0,to=0 -> describe shows 0,0
def test_draw_on_group_layer_refused(bridge, fresh_project): ...         # NOT_PIXEL_LAYER
```

Also remove the `xfail` from `test_locked_layer_refused_unless_forced` (Task 5).

- [ ] **Step 2: Fail, Step 3: implement extension + tools, reinstall, Step 4: pass.**
- [ ] **Step 5: By-eye check**: new layers and frames appear in the timeline immediately; Ctrl+Z removes them.
- [ ] **Step 6: Checkpoint.**

---

### Task 8: Projects, files and export

**Files:**
- Create: `extension/.../commands/files.gd`, `src/pixelorama_mcp/tools/files.py`
- Test: `tests/integration/test_files.py`, `tests/unit/test_tools_files.py`

**Interfaces (produces, wire):**
- `project.new {name?: String, width: int, height: int, fill_color?: String}` -> project summary (as in `app.info`), and the new project becomes the one in front. Sizes 1 to 8192.
- `project.open {path}` -> project summary. `.pxo` via `OpenSave.open_pxo_file(path)`; `.png`, `.jpg`, `.jpeg`, `.webp`, `.bmp` via `Image.load_from_file` then `OpenSave.open_image_as_new_tab(path, image)`. Never `OpenSave.handle_loading_file` (it opens the import dialog). Other extensions: `UNSUPPORTED`.
- `project.save {path?: String, overwrite?: false}` -> `{path}`. With no `path`, saves to `project.save_path`, or `BAD_PARAMS` if there is none. `FILE_EXISTS` when `path` exists, differs from `project.save_path`, and `overwrite` is false. Must end in `.pxo`. Uses `OpenSave.save_pxo_file(path, false, project)`.
- `project.switch {project_id?: String, index?: int}` -> project summary.
- `project.close {discard_unsaved?: false}` -> `{closed: id}`; `UNSAVED_CHANGES` when changed and not discarding; `UNSUPPORTED` when it is the only project (the app itself refuses that). Uses `Global.tabs.delete_tab(index)`.
- `export.run {kind: "frame"|"frames"|"spritesheet"|"animation", path: String, frame?: int, scale?: int = 1, columns?: int, overwrite?: false}` -> `{paths: [String]}`.
  - `frame`: blend one frame, scale nearest-neighbour, `save_png`. Path must end `.png`.
  - `frames`: one PNG per frame, named `<stem>_0001.png` upward next to `path`.
  - `spritesheet`: set a temporary `project.export_profile` (`current_tab = SPRITESHEET`, `orientation = COLUMNS`, `lines_count = columns` or the frame count), `Export.cache_blended_frames(project)`, `Export.process_spritesheet(project)`, save `Export.processed_images[0].image`, restore the profile.
  - `animation`: `.gif` or `.apng`; set `directory_path`, `file_name`, `file_format`, `resize`, `current_tab = IMAGE` on the profile, call `Export.external_export(project)`, restore the profile.
  - Every output path is checked first: absolute, parent folder exists, extension allowed, and not existing unless `overwrite`. Any failure returns before anything is written.

MCP tools: `pixelorama_new_project`, `open_file`, `save_project`, `switch_project`, `close_project`, `export`.

- [ ] **Step 1: Failing integration tests**

```python
def test_new_project_is_in_front(bridge):
    p = bridge.call("project.new", {"name": "t", "width": 16, "height": 8})
    d = bridge.call("project.describe")
    assert (d["id"], d["width"], d["height"]) == (p["id"], 16, 8)

def test_save_reopen_roundtrip(bridge, tmp_path, fresh_project):
    put(bridge, 1, 1, solid(2, 2, RED), mode="replace")
    path = str(tmp_path / "a.pxo")
    bridge.call("project.save", {"path": path})
    bridge.call("project.close")
    bridge.call("project.open", {"path": path})
    assert get(bridge, rect=[1, 1, 2, 2]).rgba == bytes(RED) * 4

def test_save_will_not_overwrite(bridge, tmp_path, fresh_project):
    path = tmp_path / "b.pxo"; path.write_bytes(b"x")
    with pytest.raises(BridgeError) as e:
        bridge.call("project.save", {"path": str(path)})
    assert e.value.code == "FILE_EXISTS" and path.read_bytes() == b"x"

def test_export_frame_matches_view(bridge, tmp_path, fresh_project):
    put(bridge, 0, 0, solid(3, 3, RED), mode="replace")
    out = tmp_path / "f.png"
    bridge.call("export.run", {"kind": "frame", "path": str(out), "scale": 2})
    png = png_to_patch(out.read_bytes())
    assert png.rgba == upscale(Patch.from_wire(bridge.call("frame.get_image")), 2).rgba

def test_spritesheet_dimensions(bridge, tmp_path, fresh_project): ...   # 3 frames, 16x8 -> 48x8
def test_gif_is_written(bridge, tmp_path, fresh_project): ...           # file exists, starts with b"GIF8"

@pytest.mark.parametrize("params,code", [                               # Review Focus 5
    ({"path": "rel.pxo"}, "BAD_PARAMS"),
    ({"path": r"C:\no\such\folder\a.pxo"}, "IO_ERROR"),
    ({"path": r"C:\Windows\notes.txt"}, "BAD_PARAMS"),
])
def test_bad_save_paths(bridge, fresh_project, params, code): ...

def test_open_unsupported_type(bridge, tmp_path): ...                   # .txt -> UNSUPPORTED
def test_close_refuses_unsaved(bridge, fresh_project): ...              # UNSAVED_CHANGES, then discard works
def test_quit_refuses_unsaved_and_lists(bridge, fresh_project): ...     # draw, then app.quit -> UNSAVED_CHANGES,
                                                                        # data.projects non-empty, app still answers ping
```

Switch the `fresh_project` fixture to `project.new` (32x32) with `project.close {discard_unsaved: true}` at teardown.

- [ ] **Step 2: Fail, Step 3: implement, reinstall, Step 4: pass.**
- [ ] **Step 5: Checkpoint.**

---

### Task 9: Palette and selection

**Files:**
- Create: `extension/.../commands/palette.gd`, `extension/.../commands/selection.gd`, `src/pixelorama_mcp/tools/misc.py`
- Test: `tests/integration/test_palette_selection.py`

**Interfaces (produces, wire):**
- `palette.list {}` -> `{current: String|null, palettes: [{name, count, scope: "global"|"project"}]}`
- `palette.get {name?: String}` -> `{name, width, height, colors: [{index, color}]}` (default: current palette)
- `palette.select {name}` -> same as `palette.get`
- `palette.create {name, colors: [String], width?: int, scope?: "project"|"global" = "project"}` -> same as `palette.get`. `project` scope stores the palette in the project and writes nothing to the user's palette folder; `global` saves a file there.
- `selection.get {}` -> `{active, rect}`
- `selection.set_rect {x, y, width, height, operation?: "replace"|"add"|"subtract"|"intersect" = "replace"}` -> `{active, rect}` (via `ExtensionsApi.selection`; `replace` clears first)
- `selection.clear {}`, `selection.invert {}` -> `{active, rect}`
- `project.set_color_mode {mode: "rgba"|"indexed"}` -> `{color_mode}` (one undo step if the app's own route is undoable; added because the indexed-mode behaviour cannot be tested, or used, without it)

MCP tools: `pixelorama_get_palette`, `pixelorama_set_palette` (create and/or select), `pixelorama_select_region` (`action: "set"|"clear"|"invert"`).

- [ ] **Step 1: Failing integration tests**: create a project palette of 4 colours, `get` returns them in order; `select_region` set, then `describe` shows the rect; clear makes it inactive; undo after `set_rect` restores no selection. Remove the `xfail` from `test_selection_clips_and_reports` (Task 5). Add the indexed-mode test:

```python
def test_indexed_mode_snaps_and_reports(bridge, indexed_project):   # palette: black, white
    r = put(bridge, 0, 0, solid(1, 1, (250, 250, 250, 255)), mode="replace")
    assert r["pixels_remapped"] == 1
    assert r["remapped"][0] == {"from": "#fafafaff", "to": "#ffffffff", "count": 1}
    assert get(bridge, rect=[0, 0, 1, 1]).rgba == bytes([255, 255, 255, 255])
```

`indexed_project` creates a project, a two-colour project palette, and calls `project.set_color_mode {mode: "indexed"}`. Implement that command the way the app's own colour-mode menu item does (find it in the reference source under the Project/Image menu handling in `src/UI/TopMenuContainer/TopMenuContainer.gd`); expose it to Claude through `pixelorama_set_palette`'s sibling tool `pixelorama_set_color_mode`.

- [ ] **Step 2: Fail, Step 3: implement, reinstall, Step 4: pass.**
- [ ] **Step 5: Checkpoint.**

---

### Task 10: Escape hatch, installer, registration, README

**Files:**
- Create: `extension/.../commands/debug.gd`, `README.md`
- Modify: `scripts/install.py` (add `doctor`, `--allow-eval`, `--register/--no-register`), `src/pixelorama_mcp/server.py` (conditional tool), `tools/misc.py`
- Test: `tests/unit/test_install.py`, `tests/integration/test_eval.py`

**Interfaces:**
- Settings file `<user dir>/claude_bridge_settings.json` = `{"allow_eval": bool}`; absent means false. Read once by the extension at startup and reported as `eval_enabled` in `hello`.
- `debug.eval {code: String}` -> `{result: String}` (the return value through `var_to_str`). `UNSUPPORTED` when not enabled. The snippet is a function body: it is wrapped as `extends RefCounted\nfunc run():\n` + the code indented one tab, compiled with `GDScript.new()` / `reload()`; a compile failure is `BAD_PARAMS` with the last lines of `user://logs/godot.log` attached.
- `pixelorama_run_gdscript(code: str)` is registered only when `hello` reported `eval_enabled`, or (when Pixelorama is not running at server start) when the settings file says so.
- `install.py install [--allow-eval] [--no-register]`: as Task 1, plus writes the settings file and, unless `--no-register`, runs `claude mcp add --scope user pixelorama -- uv run --directory <project root> pixelorama-mcp`. If the `claude` command is not on PATH, print that exact command for the user to run and continue.
- `install.py doctor`: prints one line each for: exe found; zip present in `extensions` (or sitting in `give_in_bug_report`, with the fix); config key enabled; stale `.running`; live discovery file and a successful `hello`; version matches the tested one (`v1.2.4-stable`); eval setting; MCP registration present.
- `install.py uninstall`: removes the zip, config key, settings file, and runs `claude mcp remove --scope user pixelorama`.

- [ ] **Step 1: Failing tests**: `doctor` on a temp user dir reports each missing piece by name; eval disabled -> `UNSUPPORTED` and `pixelorama_run_gdscript` absent from the tool list. Marked `integration_eval` (fixture `bridge_eval` writes the settings file with `allow_eval: true` before launching and restores the previous file after quitting): `debug.eval {"code": "return 1 + 1"}` -> `{"result": "2"}` and a syntax error -> `BAD_PARAMS`. Run with `uv run pytest -m integration_eval -q`.
- [ ] **Step 2: Fail, Step 3: implement, Step 4: pass.**
- [ ] **Step 5: Write `README.md`**: what it is, install, the tool list in one table, how undo and selections interact with Claude's drawing, the no-hard-kill rule and what the "faulty extension" popup means, re-certifying after a Pixelorama upgrade (`doctor`, then the integration suite), uninstall.
- [ ] **Step 6: Install for real** with eval off: `uv run python scripts/install.py install`. Confirm registration with `claude mcp list` (or tell the user the command if `claude` is not on PATH).
- [ ] **Step 7: Checkpoint.**

---

### Task 11: Full verification

- [ ] **Step 1: Whole suite** — `uv run pytest tests/unit -q` then `uv run pytest -m integration -q`. All green; Pixelorama closed afterwards; no `.running`; `doctor` all OK.
- [ ] **Step 2: Unfocused test** (spec goal 5) — `tests/integration/test_session.py::test_answers_while_unfocused`: minimise the Pixelorama window (Win32 `ShowWindow` via `ctypes`), wait 10 s, `ping` and a `cel.put_image` both succeed; restore the window.
- [ ] **Step 3: Restart survival** — after a clean `app.quit` and relaunch, `hello` succeeds and no popup appeared (check `godot.log` for "Faulty extension").
- [ ] **Step 4: Through the real MCP path** — in a new Claude Code session, the `pixelorama_*` tools are listed; run status, launch, new project 16x16, draw a small sprite with `draw_pixels`, `view` it, undo, export a PNG to a temp folder.
- [ ] **Step 5: With the user** — they watch a drawing appear live, press Ctrl+Z themselves, and confirm the view did not jump.
- [ ] **Step 6: Final review** — one fresh reviewer over the whole project against the spec's goals and anti-goals; fix findings; rerun Step 1.
- [ ] **Step 7: Clean up** — delete `scratch/`, any temp projects, and `dist/` if the user does not want it kept.
