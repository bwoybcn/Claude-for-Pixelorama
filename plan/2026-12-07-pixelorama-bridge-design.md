# Pixelorama bridge: design

> **Historical document.** This is the design as written before the build. The README and the
> code are authoritative where they differ. The main changes during the build: about 36 MCP
> tools instead of the list below; a different file layout (more command scripts, shared tool
> modules, separate install, doctor and test helpers); export is done by the bridge itself
> (composing and encoding the images) rather than through Pixelorama's own export path; the
> view rule (no command moves the user's frame, layer or tab, except the select-cel and
> switch-project tools); and Claude-only storage (with the Claude desktop app the extension and
> the profile Claude's Pixelorama uses live in the app's private store).

Date: 2026-12-07
Status: approved by the user and built (see the note above)
Target: Pixelorama v1.2.4-stable (Godot 4.7.1, ExtensionsAPI version 10) on Windows 11

## Intent

Let Claude Code work inside a running Pixelorama: see the open project, draw
exact pixels, manage layers and frames, and save or export, while the user
watches and can keep working in the same window.

The user asked for "the extension bridge" and said to take the time to get it
right. They have not yet said what they mainly want to do with it (draw new
sprites, edit existing art, batch work), so the design covers all three and
does not optimise for one.

## Goals

1. Claude can read the full state of the open project (size, layers, frames,
   tags, palette, selection) and see the canvas as an image.
2. Claude can change pixels on any pixel layer at exact coordinates, and every
   change is one ordinary undo step in Pixelorama (Ctrl+Z works for the user).
3. Claude can add, remove, rename, reorder and configure layers and frames.
4. Claude can create, open, save and export projects.
5. The bridge keeps working while Pixelorama is unfocused or minimised.
6. Setup is one install script; after that Claude can launch Pixelorama itself.
7. A repeatable test suite proves the above against a real Pixelorama.

## Non-goals

- Editing tilemap, 3D, audio or group layer content. v1 reads them (they
  appear in composites and in the layer list) but refuses to draw on them.
- Driving the UI as a user would (mouse, tool selection, dialogs).
- Access from another machine. The bridge is local only.
- Publishing to Pixelorama's extension explorer.
- Several Pixelorama instances at once. One instance, last one started wins.
- macOS and Linux installs. Code stays portable; only Windows is tested.

## Anti-goals

These would make the bridge a failure even if it "works":

- Corrupting a project or its undo history.
- Overwriting a file on disk without being told to.
- Popping dialogs, stealing focus, or changing the user's tool, colour or
  selection as a side effect of a read.
- Any command reachable without the session token.
- Going silently dead: quarantined after a crash, paused when unfocused, or
  broken by a Pixelorama update with no clear message saying why.

## Constraints found in the Pixelorama 1.2.4 source

- **Loading.** `src/HandleExtensions.gd` loads every `.pck` or `.zip` in
  `user://extensions` (on Windows `%APPDATA%\pixelorama\extensions\`) with
  `ProjectSettings.load_resource_pack`, then reads
  `res://src/Extensions/<FileNameWithoutExt>/extension.json` and instantiates
  each scene in its `nodes` list as a child of the `Extensions` node.
- **Enabling.** An extension is off until config key `[extensions] <name>` is
  true in `user://config.ini` (set by Preferences > Extensions).
- **API version.** `extension.json` must list `supported_api_versions`
  containing 10, or the extension is rejected with a popup.
- **Reach.** The official `ExtensionsApi` has no pixel-level calls. Extensions
  reach internals through autoloads: `Global`, `OpenSave`, `Export`,
  `DrawingAlgos`, `Palettes`, `Tools`. These are not a stable API.
- **Cel images are not canvas-sized.** New in 1.2.4: a `PixelCel` image can be
  any size and has an `offset` in canvas space. Helpers exist:
  `ensure_canvas_rect_in_bounds`, `shrink_to_content`,
  `Project.crop_image_to_project_size(image, offset)`.
- **Undo.** Tools snapshot with `Project.serialize_cel_undo_data(cels, dict)`
  before and after, then `undo_redo.create_action(name)`,
  `Project.deserialize_cel_undo_data(redo, undo)`, add
  `Global.undo_or_redo.bind(...)` do/undo methods, `commit_action()`.
  Reference implementations: `OpenSave.open_image_at_cel` and
  `BaseDraw.commit_undo`. `Global.undo_or_redo` only refreshes cel textures
  for a fixed list of action names ("Draw", "Draw Shape", ...); other names
  must add `cel.update_texture` themselves, as `open_image_at_cel` does.
- **Structure changes.** `Project.add_frames/remove_frames/move_frames`,
  `add_layers/remove_layers/move_layers` are the reversible primitives that
  also update the timeline UI.
- **Indexed colour mode.** `ImageExtended` keeps a parallel index image;
  writes must go through `set_pixelv_custom` or be followed by
  `convert_rgb_to_indexed()`.
- **Focus pause.** `Global.pause_when_unfocused` defaults to true and pauses
  the scene tree on focus loss. Nodes need `PROCESS_MODE_ALWAYS` to keep running.
- **Crash detection.** `user://.running` is refreshed every 5 s and deleted on
  clean exit. If it is stale at next launch, Pixelorama treats the last session
  as crashed, shows a popup blaming extensions, and may move the extension
  file to `user://give_in_bug_report`. A hard kill counts as a crash.
- **Quit.** A window close request shows a dialog when any project has
  unsaved changes. `get_tree().quit()` exits cleanly without it.
- **Export.** `Export.external_export(project)` runs the exporter from
  `project.export_profile` (format, tab IMAGE or SPRITESHEET, scale,
  directory, file name) without opening the dialog.

## Approaches

**A. Thin extension, smart server (chosen).** A small GDScript extension
exposes a few primitives over a local socket. A Python MCP server builds the
drawing tools on top. Little code touches Pixelorama internals, so less breaks
on updates, and the drawing logic is unit-testable without the app. Cost: two
components to install.

**B. Everything in the extension.** All tools in GDScript, Python only relays.
Reuses Pixelorama's own fill and shape code, but puts most of the code on
unstable internals and makes it testable only inside the app.

**C. Extension is the MCP server.** GDScript speaks MCP over HTTP, no Python.
One fewer part, but MCP-over-HTTP in GDScript is fiddly, and Claude could
neither launch Pixelorama nor report "not running" cleanly.

The user left the how to Claude. A was picked for maintainability.

## Architecture

```
Claude Code --stdio MCP--> pixelorama-mcp (Python) --TCP 127.0.0.1--> ClaudeBridge extension (inside Pixelorama)
```

### Component 1: ClaudeBridge extension (GDScript)

Packed as `ClaudeBridge.zip` containing `src/Extensions/ClaudeBridge/`:

- `extension.json`: name `ClaudeBridge`, `nodes: ["Main.tscn"]`,
  `supported_api_versions: [10]`.
- `Main.tscn` + `Main.gd`: lifecycle, owns the server, dispatches commands.
- `server.gd`: `TCPServer` on 127.0.0.1, connection handling, framing, auth.
- `commands/*.gd`: one file per command group.

Rules for the extension code:

- `process_mode = PROCESS_MODE_ALWAYS`; all work on the main thread in
  `_process`, with a per-frame time budget so large requests do not stall
  the UI.
- No `class_name` declarations; sibling scripts are `preload`ed by path.
- Every command validates its parameters and returns a structured error.
  A script error in one command must not take the server down.
- Reads never change selection, current cel, tool or colour.

### Component 2: pixelorama-mcp (Python, uv, official `mcp` SDK)

- `client.py`: discovery, connect, auth, request/response, reconnect.
- `raster.py`: pure functions. Text grid to RGBA and back, line, rectangle,
  ellipse, flood fill, nearest-neighbour upscale. No Pixelorama dependency.
- `tools/*.py`: MCP tool definitions, thin wrappers over client + raster.
- `launch.py`: find and start `Pixelorama.exe`, wait for the bridge.

### Component 3: install script

`scripts/install.py` builds the zip, copies it to the extensions folder, sets
`[extensions] ClaudeBridge=true` in `config.ini` (refusing if Pixelorama is
running, since the app rewrites that file on exit), and registers the MCP
server with Claude Code at user scope. It also has `uninstall` and `doctor`
(detects quarantine, missing files, version mismatch).

## Wire protocol

- Newline-delimited JSON, UTF-8, over TCP bound to 127.0.0.1 only.
- Request `{"id": 7, "method": "cel.put_image", "params": {...}}`.
- Response `{"id": 7, "ok": true, "result": {...}}` or
  `{"id": 7, "ok": false, "error": {"code": "NOT_PIXEL_LAYER", "message": "..."}}`.
- Pixel data travels as base64 of raw RGBA8, row-major, with explicit width
  and height.
- **Discovery and auth.** At startup the extension binds an OS-assigned port,
  generates a random token, and writes `user://claude_bridge.json`
  (`port`, `token`, `pid`, `protocol`, versions). It deletes the file on clean
  exit. The first message on a connection must be `hello` with the token and
  protocol number; anything else closes the connection. This stops other local
  software, including web pages posting to localhost, from driving the app.
- Message size cap (64 MB) and a connection idle timeout.
- Error codes: `BAD_PARAMS`, `OUT_OF_RANGE`, `NOT_PIXEL_LAYER`, `LAYER_LOCKED`,
  `NO_PROJECT`, `NOT_CURRENT_PROJECT`, `FILE_EXISTS`, `IO_ERROR`, `BUSY`,
  `UNSUPPORTED`, `INTERNAL`.
  The Python side adds `NOT_RUNNING`, `NOT_INSTALLED`, `VERSION_MISMATCH`.

## Extension commands (the primitive set)

| Group | Commands |
|---|---|
| Session | `hello`, `ping`, `app.info`, `app.quit` |
| Project | `project.describe`, `project.new`, `project.open`, `project.save`, `project.switch`, `project.close` |
| Timeline | `frame.add`, `frame.remove`, `frame.duplicate`, `frame.move`, `frame.set_duration`, `layer.add`, `layer.remove`, `layer.move`, `layer.set_props` (name, visible, locked, opacity, blend mode), `cel.select`, `tag.add`, `tag.remove` |
| Pixels | `cel.get_image`, `frame.get_image` (all visible layers blended), `cel.put_image` |
| Palette | `palette.list`, `palette.get`, `palette.select`, `palette.create` |
| Selection | `selection.get`, `selection.set_rect`, `selection.clear`, `selection.invert` |
| Export | `export.run` (PNG frames, spritesheet, GIF/APNG; scale; path) |
| History | `history.undo`, `history.redo` |
| Escape hatch | `debug.eval` |

Behaviour that must hold:

- **Addressing.** Commands act on the project in front (the current tab).
  Frame and layer are given explicitly and default to the current cel.
  `project.describe` returns a stable id for each open project; a command may
  pass that id, and if it is not the project in front the command fails with
  `NOT_CURRENT_PROJECT` instead of switching tabs or drawing into the wrong
  project. Only `project.switch` changes the tab.
- **Writes do not move the user's view.** Drawing on a cel does not change
  the current frame or layer, in the do step or in undo/redo. (The reference
  `open_image_at_cel` calls `project.change_cel`; the bridge must not copy
  that part.) `cel.select` is the only way Claude moves the view, and it is a
  deliberate, separate call.
- **Coordinates are canvas space everywhere.** The extension hides cel
  offsets. `cel.get_image` returns the cel composited at its offset and
  cropped to the canvas (or to a requested rectangle). `cel.put_image` grows
  the cel as needed and shrinks it to content afterwards.
- **`cel.put_image` modes:** `replace` (overwrite the rectangle), `blend`
  (alpha-composite over), `mask` (write only where the patch alpha is above
  zero), `erase` (clear where the patch alpha is above zero). One call is one
  undo step. It is the only pixel write primitive.
- **Selection clips writes, and says so.** Like Pixelorama's own tools,
  `cel.put_image` only changes pixels inside the active selection when there
  is one (`clip_to_selection`, default true; false ignores it). Every write
  returns `pixels_changed` and `pixels_clipped_by_selection`, so a selection
  the user left active can never swallow a drawing silently. Selection
  changes made through the bridge are undo steps, as they are in the app.
- **Indexed colour mode.** Colours not in the palette snap to the nearest
  palette colour, which is what Pixelorama itself does. The write returns
  `pixels_remapped` and the colours that were substituted. "Read back
  exactly" in tests means equal to the palette-snapped expectation.
- **Locked layers** are refused unless the request sets `force`.
- **Files.** Paths must be absolute. `project.save` and `export.run` refuse to
  overwrite an existing file unless `overwrite` is true.
- **Quit.** `app.quit` refuses when any project has unsaved changes and lists
  them, unless `discard_unsaved` is true. It always exits through the clean
  path so no crash marker is left.
- **`debug.eval`** compiles and runs a GDScript snippet inside Pixelorama and
  returns its result. It exists so the fixed command list is not a ceiling.
  It bypasses the undo, no-overwrite and no-dialog guarantees and can do
  anything Pixelorama's process can, so it is **off by default**. The install
  script turns it on only with an explicit `--allow-eval` flag, which writes
  the setting to the bridge's own settings file in the Pixelorama user
  folder. When off, the extension rejects `debug.eval` with `UNSUPPORTED`
  and the MCP server does not list `run_gdscript` at all.

## MCP tools (what Claude calls)

Around 28 tools, named `pixelorama_*`:

- **Session:** `status`, `launch`, `quit`.
- **Project:** `describe_project`, `new_project`, `open_file`, `save_project`,
  `switch_project`, `close_project`.
- **Structure:** `add_layer`, `remove_layer`, `update_layer`, `move_layer`,
  `add_frame`, `remove_frame`, `duplicate_frame`, `move_frame`,
  `set_frame_duration`, `select_cel`, `set_tag`.
- **Seeing:** `view` returns a PNG (one layer or the blended frame, optional
  region, nearest-neighbour upscaled so small sprites are legible, optional
  grid). `read_pixels` returns an exact text grid plus a colour legend.
- **Drawing:** `draw_pixels` takes a text grid and a legend mapping characters
  to colours, placed at x,y. This is the main way Claude draws.
  `draw_shape` (line, rectangle, ellipse; outline or filled), `fill`
  (flood fill with tolerance), `paste_image` (PNG file from disk),
  `erase` (rectangle or whole cel).
- **Other:** `get_palette`, `set_palette`, `select_region`, `export`, `undo`,
  `redo`, `run_gdscript`.

Shapes and fills are computed in Python and sent as one `cel.put_image` patch.
`fill` reads the cel first, so it is a read followed by a write.

## Testing

1. **Unit (no Pixelorama):** `raster.py` and the protocol client against a fake
   bridge. Run with `uv run pytest`.
2. **Integration (real Pixelorama):** a marked suite that launches the app and
   checks: describe; draw then read back exactly; undo restores the previous
   pixels exactly; redo; drawing outside the current cel bounds; a locked
   layer is refused; indexed-mode project; add/remove/move layers and frames;
   save then reopen round-trips; PNG export matches `view`; no overwrite
   without the flag; the bridge answers while the window is unfocused;
   `app.quit` leaves no `.running` file and the extension still loads next
   launch.
3. **By eye, with the user:** drawings appear live, Ctrl+Z in the app undoes
   Claude's last step, the timeline updates.

Tests never hard-kill Pixelorama. If a test must abandon a hung instance, it
removes the stale `.running` marker afterwards.

## Build order

Each step ends in something checked before the next starts.

0. **Proof.** A minimal zip extension that opens the port and answers `ping`;
   confirm it loads from a zip, survives focus loss, and quits cleanly. If
   zip loading of plain `.gd`/`.tscn` fails, fall back to writing a `.pck`
   (a small Python packer, or the Godot 4.7.1 editor as a last resort) and
   handle the stricter quarantine behaviour that `.pck` files get.
1. **Read path.** `app.info`, `project.describe`, `cel.get_image`,
   `frame.get_image`; MCP `status`, `launch`, `describe_project`, `view`,
   `read_pixels`.
2. **Write path.** `cel.put_image` with undo; `draw_pixels`, `draw_shape`,
   `fill`, `erase`, `undo`, `redo`.
3. **Structure.** Layers, frames, tags, cel selection.
4. **Files and the rest.** New/open/save/close, export, palette, selection,
   quit.
5. **Finish.** `run_gdscript`, install/uninstall/doctor, registration,
   README, full integration run.

## Risks

- **Zip packaging is unproven.** Handled by step 0.
- **Internals change between Pixelorama versions.** The extension pins API
  version 10, reports the Pixelorama version in `hello`, and the Python side
  warns on any version it was not tested with. The integration suite is the
  re-certification step after an upgrade.
- **Cel offset and shrink logic** is new in 1.2.4 and easy to get subtly
  wrong. The exact read-back and undo tests exist for this.
- **The user and Claude editing at once.** Commands run between frames on the
  main thread, so each is atomic, but a `fill` (read then write) could race a
  user stroke. Accepted for v1.
- **A selection transform in progress** when a write arrives. The extension
  returns `BUSY` rather than confirming or cancelling the user's transform.

## Calls made by Claude (not decided by the user)

- Python with uv for the server, because that is the user's stated stack.
- Code lives in `<project root>`, as its own project.
- The MCP server is registered at user scope, so it works from any folder.
- The install script enables the extension by editing `config.ini` rather
  than asking the user to tick a box in Preferences.
- `run_gdscript` / `debug.eval` is built but off unless the install is run
  with `--allow-eval`. **This one is the user's to confirm.**
- Commands act only on the project in front, and drawing never moves the
  user's view.
- Writes respect the active selection by default and report what was clipped.
- In indexed colour mode, off-palette colours snap to the nearest palette
  colour and the write reports the substitution.
- Save and export never overwrite unless told to.
- Extension name `ClaudeBridge`; tool prefix `pixelorama_`.
- Nothing is committed to git unless the user asks.

## Left to the builder

- Exact parameter names and JSON shapes beyond what is fixed above.
- Undo action names and whether pixel writes reuse "Draw" or add their own
  texture refresh (both patterns are referenced under Constraints).
- The per-frame time budget and chunking of large images.
- Text grid details for `draw_pixels` and `read_pixels` (legend format,
  transparent character), provided reads and writes use the same format.
- How `view` draws its optional grid and picks a default upscale factor.
- Internal file layout within each component.
