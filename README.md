# Pixelorama bridge for Claude Code

Unofficial. Not affiliated with or endorsed by Anthropic or Orama Interactive.

This lets Claude Code see and edit the project open in a running Pixelorama: read pixels, draw,
manage layers, frames and tags, change palettes and the selection, and open, save and export
files. Every edit Claude makes to the project itself (pixels, layers, frames, tags, selection,
colour mode, project palettes) is one undo step in Pixelorama, so you can watch it work and press Ctrl+Z. File and
tab operations and choosing an existing palette are not undo steps; "How it behaves" lists the
exceptions. It has two parts: a small GDScript extension (`ClaudeBridge`) that runs inside
Pixelorama and answers on a local socket, and a Python MCP server (`pixelorama-mcp`) that Claude
Code starts and that turns tool calls into bridge commands.

```
Claude Code --(MCP over stdio)--> pixelorama-mcp (Python) --(JSON lines, TCP 127.0.0.1)--> ClaudeBridge (inside Pixelorama)
```

The Python side finds the extension through a small file the extension writes into Pixelorama's
user folder (`claude_bridge.json`: port, session token, process id).

## Requirements and install

- Windows only (tested on Windows 11; elsewhere the process checks fail closed and nothing is
  started).
- Pixelorama v1.2.4-stable at `%APPDATA%\Orama Interactive\Pixelorama\Pixelorama.exe`
  (or set `PIXELORAMA_EXE`). Other versions may work but are untested; see "Re-certifying".
  `PIXELORAMA_EXE` and `PIXELORAMA_USER_DIR` (another Pixelorama user folder) must be set in
  the environment of the MCP server that Claude Code starts, not only in the shell you run the
  installer from: set them as Windows user environment variables (Start menu: "Edit environment
  variables for your account"), then restart Claude Code, so that every program started
  afterwards, the server included, sees them.
- Python 3.12 and [uv](https://docs.astral.sh/uv/).
- Claude Code, with `claude` on `PATH` (for the registration step).

With Pixelorama closed, from this folder:

```
uv run python scripts/install.py install
```

What it changes, and how to undo each item (`uninstall` undoes most of them; see "Uninstall" for
what it leaves):

| Change | Undo |
|---|---|
| Creates `%APPDATA%\pixelorama\` and its `extensions\` folder if they do not exist yet | Pixelorama creates and uses them anyway; leave them |
| Builds `ClaudeBridge.zip` from `extension/` in a folder under the system temp directory (deleted afterwards) and copies it to `%APPDATA%\pixelorama\extensions\` | delete that file |
| Copies `config.ini` once to `config.ini.claudebridge.bak` in the same folder (never overwritten later) | delete the backup, or copy it back over `config.ini` |
| Adds or sets `ClaudeBridge=true` under `[extensions]` in `%APPDATA%\pixelorama\config.ini` (only that line; the file is rewritten atomically). If there is no `config.ini`, it creates a minimal one holding just that section | remove the line, or untick the extension in Preferences > Extensions |
| Writes `%APPDATA%\pixelorama\claude_bridge_settings.json` = `{"allow_eval": false}` (or `true` with `--allow-eval`) | delete the file (missing means off) |
| Registers the MCP server with Claude Code at user scope: `claude mcp add --scope user pixelorama -- uv run --directory <this folder> pixelorama-mcp` (this edits Claude Code's own user configuration) | `claude mcp remove --scope user pixelorama` |

The registration names this folder, so moving the folder breaks it: after a move, run `install`
again from the new place (it replaces the old registration).

Registration details: if a user-scope server named `pixelorama` already runs the same command it
is left alone; if it runs a different command it is removed and added again; a server of that name
in another scope is never touched. If `claude` is not on `PATH` or the command fails, the install
still succeeds and prints the exact command for you to run. `--no-register` skips this step.

While Pixelorama runs, the extension also writes `claude_bridge.json` beside `config.ini` and
deletes it when Pixelorama exits normally.

### If you use the Claude desktop app on Windows

Windows gives a packaged app such as the Claude desktop app a private copy of `AppData\Roaming`.
For Claude's processes, including this installer, the MCP server and the Pixelorama it launches,
`%APPDATA%\pixelorama` is really `%LOCALAPPDATA%\Packages\Claude_<id>\LocalCache\Roaming\pixelorama`,
so the extension, its settings and the Pixelorama profile Claude uses are stored there. A Pixelorama
you start yourself (Start menu) uses your normal profile: different preferences, palettes and
recent files, and no bridge unless you also installed from a normal terminal. `doctor` has a
`storage` line that says which case applies. Running the installer from a normal terminal
installs into the normal profile instead; that is a separate, independent install. Claude can
control only a Pixelorama it launched itself (or, with a normal-terminal install, one started
with the bridge in that profile); if another Pixelorama is already open, `pixelorama_launch`
fails with `NO_BRIDGE` after about 10 seconds and asks you to close it, and never closes it
for you.

## Using it

Open Claude Code anywhere and ask in plain words, for example "open Pixelorama and draw a 16x16
red mushroom on a new layer", "look at frame 3 and tell me what is wrong with the outline", or
"export this animation as a GIF next to the project file". Claude starts Pixelorama itself if it
is closed (`pixelorama_launch`); you do not need to open it first. You can keep working in the
same window; Claude acts on the project in the front tab. Tools that act on a project take its
id (`project_id`). The id is optional: when Claude passes it and you have switched tabs since
Claude last looked, the call is refused (`NOT_CURRENT_PROJECT`) instead of changing the other
project; without it the call acts on whatever project is in front. Closing a project with its
unsaved changes discarded always needs the id.

The tools Claude has (this table is checked against the registered tools by
`tests/unit/test_readme.py`):

<!-- tools:start -->
| Tool | What it does |
|---|---|
| `pixelorama_status` | Says whether Pixelorama is running and the extension is installed. |
| `pixelorama_launch` | Starts Pixelorama if needed and waits until the bridge answers. |
| `pixelorama_quit` | Closes Pixelorama cleanly; refuses while there are unsaved changes. |
| `pixelorama_describe_project` | Size, colour mode, frames, layers, tags, palette and selection of the front project. |
| `pixelorama_new_project` | Creates a project in a new tab. |
| `pixelorama_open_file` | Opens a `.pxo` project or an image file. |
| `pixelorama_save_project` | Saves the front project as `.pxo`; never overwrites another file unless told to. |
| `pixelorama_switch_project` | Brings another open project to the front. |
| `pixelorama_close_project` | Closes the front project; refuses while it has unsaved changes. |
| `pixelorama_export` | Exports PNG frames, a spritesheet, a GIF or an APNG; never overwrites unless told to. |
| `pixelorama_view` | Returns the canvas (one layer or the blended frame) as an enlarged PNG. |
| `pixelorama_read_pixels` | Returns exact colours as a text grid, up to 128x128. |
| `pixelorama_draw_pixels` | Draws a sprite from a text grid and a colour legend. |
| `pixelorama_draw_shape` | Draws a line, rectangle or ellipse, outlined or filled. |
| `pixelorama_fill` | Flood-fills like the bucket tool. |
| `pixelorama_erase` | Clears a rectangle or a whole cel to transparent. |
| `pixelorama_paste_image` | Pastes a PNG file from disk onto a cel. |
| `pixelorama_undo` | Undoes the last step, whoever made it. |
| `pixelorama_redo` | Redoes the last undone step. |
| `pixelorama_add_layer` | Adds a pixel or group layer. |
| `pixelorama_remove_layer` | Removes a layer and its cels. |
| `pixelorama_update_layer` | Changes a layer's name, visibility, lock, opacity or blend mode. |
| `pixelorama_move_layer` | Moves a layer up or down the stack, or into a group. |
| `pixelorama_select_cel` | Moves your view to a frame and layer (the only tool that does). |
| `pixelorama_add_frame` | Adds an empty frame. |
| `pixelorama_remove_frame` | Removes frames and their cels. |
| `pixelorama_duplicate_frame` | Copies a frame directly after itself. |
| `pixelorama_move_frame` | Moves a frame in the timeline. |
| `pixelorama_set_frame_duration` | Sets how long a frame shows. |
| `pixelorama_set_tag` | Adds or removes an animation tag. |
| `pixelorama_list_palettes` | Lists palettes and says which is current. |
| `pixelorama_get_palette` | Reads a palette's colours. |
| `pixelorama_set_palette` | Creates a palette or makes an existing one current. |
| `pixelorama_set_color_mode` | Switches the project between RGBA and indexed colour. |
| `pixelorama_select_region` | Selects a rectangle, clears or inverts the selection. |
| `pixelorama_run_gdscript` | Runs a GDScript snippet inside Pixelorama. Listed only when the escape hatch is on (see Safety). |
<!-- tools:end -->

## How it behaves

- Every edit to a project's pixels, layers, frames, tags, selection, colour mode or project
  palettes is one undo step named "Claude: ..." ("Claude: draw pixels", "Claude: add layer", ...).
  Ctrl+Z and Ctrl+Y in Pixelorama work on them like on your own steps. Not undo steps, as in
  Pixelorama itself: choosing an existing palette (it recolours every open indexed project, and
  Ctrl+Z does not change it back; choose the old palette again), creating a global palette (a file
  in Pixelorama's palette folder), moving your view with `pixelorama_select_cel`, and the file and
  tab operations: save, export, open, close, new project and switching projects. Files written by
  save and export stay on disk after Ctrl+Z.
- Your view does not move. Drawing, adding or removing frames and layers, and undo/redo of those
  keep your current frame and layer. Only `pixelorama_select_cel` moves the view on purpose, and
  `pixelorama_switch_project` changes the tab.
- An active selection restricts drawing, as it does for Pixelorama's own tools (unless Claude
  passes `clip_to_selection=false`). Each drawing result says how many pixels the selection
  blocked, so a forgotten selection cannot swallow a drawing silently.
- Locked and hidden layers are refused (`LAYER_LOCKED`) unless Claude passes `force`.
- Linked cels change together. A write to a linked cel changes every frame that shares it, and
  the result lists those frames.
- In indexed colour mode, colours not in the palette snap to the nearest palette colour, and the
  result lists the substitutions. The current palette belongs to the whole app, so making another
  palette current recolours every open indexed project. Drawing into an indexed project while no
  palette is current is refused, because the pixels would not be kept.
- Export never overwrites an existing file unless told to, and save overwrites no file other than
  the project's own (`FILE_EXISTS` otherwise); saving to the project's own file replaces it, as
  File > Save does. All paths must be absolute.
- Closing a project or quitting refuses while there are unsaved changes (`UNSAVED_CHANGES`) unless
  Claude is told to discard them.
- No bridge command opens a Pixelorama dialog. The bridge keeps answering while Pixelorama is
  unfocused or minimised.

## Limits

- One Pixelorama at a time. The bridge talks to the instance that wrote the discovery file last.
- A Pixelorama that Claude launched is a child process of the bridge's server. If the Claude
  session or app that started it is closed or crashes, the host ending the server may end that
  Pixelorama with it, at once and without asking to save (see Safety notes).
- Windows only.
- Drawing works on pixel layers only. Group, tilemap, 3D and audio layers are read (they appear
  in views and in the layer list) but not drawn on (`NOT_PIXEL_LAYER`).
- Size budgets (each checked against the code by `tests/unit/test_readme.py`):
<!-- limits:start -->
  - one read covers at most 2048x2048 pixels and one write at most 1024x1024 (larger canvases
    are handled region by region; a paste, line or outline whose part on the canvas is larger
    is refused, so draw it in sections);
  - a fill without a region covers at most 1024x1024 pixels (give a region on larger canvases);
  - `pixelorama_view` output is at most 4096 pixels per side;
  - `pixelorama_read_pixels` returns at most 128x128 pixels;
  - `pixelorama_paste_image` takes PNGs of at most 4096 pixels per side (the part that lands
    on the canvas must also fit the write limit above);
  - `pixelorama_draw_pixels` grid is at most 256x256 characters;
  - a new project is 1 to 8192 pixels per side;
  - export `scale` is 1 to 16; each exported image is at most 16384 pixels per side and
    16,777,216 pixels, and kind `frames` writes at most 134,217,728 pixels in all;
  - animation export, GIF: at most 2,097,152 output pixels per frame and 16,777,216 in all;
  - animation export, APNG: at most 16,777,216 output pixels per frame and 134,217,728 in all;
  - `pixelorama_run_gdscript` code is at most 65,536 bytes; results longer than 1,048,576
    characters are cut.
<!-- limits:end -->
- GIF encoding runs on Pixelorama's main thread, so Pixelorama does not respond while a GIF is
  written. Measured on the development machine (Intel i5-4590): a three-frame 1024x1024 GIF took
  6.0 s, about 2 s per megapixel of frame; at the per-frame limit above that is roughly 4 s a frame.
- Pixelorama also does not respond while one write is applied or one PNG is written. Measured
  on the same machine: a 1024x1024 write clipped by a selection took up to 4.9 s, and one
  4096x4096 PNG 1.1 s; a kind `frames` export lets Pixelorama catch up between its files.
- Global palettes cannot be created while Pixelorama keeps them read-only (its default):
  `UNSUPPORTED`, and the tool tells Claude to use a project palette instead.

## Safety notes

**A Pixelorama launched by Claude may be closed with the Claude session.** It runs as a child of
the bridge's server process. When a host ends the server by killing its whole process tree, that
Pixelorama is killed with it, without asking to save. This was observed with a host that does
this (the Python `mcp` client on Windows); it has not been confirmed either way for Claude Code
itself. So ask Claude to save before you end a session. `pixelorama_quit` is the safe way to
close Pixelorama, and it refuses while there are unsaved changes; `pixelorama_status` lists the
projects with unsaved changes. Close Pixelorama yourself with File > Quit, not Task Manager.

**If Pixelorama was closed without saving (killed, or after a crash).** Pixelorama autosaves
every open project once a minute by default (Preferences), into session folders under
`%APPDATA%\pixelorama\backups\`, and leaves a `.running` marker in its user folder when it does
not exit cleanly. Do not delete that marker: it is what makes the next start offer your work
back. Which Pixelorama to start depends on where the files are (`doctor`'s `storage` line):
with the Claude desktop app's private store, ask Claude to launch Pixelorama. A Pixelorama you
start from the Start menu uses your normal profile and cannot see these backups or the restore
offer (and while it is open, Claude's launch fails with `NO_BRIDGE`). With normal storage,
starting it yourself or asking Claude are both fine.

Observed once on purpose (a Claude-launched Pixelorama v1.2.4 killed with `taskkill /F` a
minute after a drawing, then launched again by Claude):

- Pixelorama opened with two dialogs behind the start-up splash, an error dialog and the restore
  question. Escape sent to the main window closed the splash but not those two.
- The extension zip stayed in `extensions\` and stayed enabled; the launch returned normally and
  the bridge answered, so nothing needed reinstalling. Pixelorama only created an empty
  `give_in_bug_report` folder.
- The autosaved file in the killed session's folder held the drawing as it was at the last
  autosave.
- After one clean quit, the next start was clean again: only the splash, no error.

From Pixelorama's source, not observed in that test (nothing was clicked in Pixelorama):

- The error dialog says a faulty extension, `ClaudeBridge.pck`, was found in the previous
  session and will be moved to `give_in_bug_report`. Pixelorama records the extension as
  `ClaudeBridge.pck` while the installed file is `ClaudeBridge.zip`, which is why nothing was
  moved or disabled.
- The restore question reads "Pixelorama did not close properly last time. Would you like to
  restore a previous session?". Answering OK opens Pixelorama's backup dialog, where you pick
  the session (the folder named after the date and time the killed Pixelorama started); Help >
  Restore Backup opens the same dialog later, in a Pixelorama that uses the same profile.

Answer those dialogs in the Pixelorama window before anything quits Pixelorama: a quit,
including `pixelorama_quit` and the end of a test run, discards the restore offer (the backup
files stay until Pixelorama rotates them out). While dialogs other than the splash are showing,
`pixelorama_launch` and `pixelorama_status` return a `dialogs_note` naming them, so Claude can
tell you, and the integration tests refuse to start while a stale `.running` marker is present.

Each Pixelorama start, including every integration test launch, adds a session folder under
`backups\`, and Pixelorama deletes the oldest folders beyond its limit (20 by default,
Preferences) at start-up. The test runs remove the folders they add, but a run can still push
out the oldest backups of the profile the tests use.

**Local only, with a token.** The extension listens on 127.0.0.1 only, on a port the system picks.
It writes a random session token into `claude_bridge.json`; every connection must present it
first, or it is closed without an answer. Other Windows users, web pages posting to localhost and
stray local connections therefore cannot drive Pixelorama. Any program running as your own Windows
user can read that file, though, so the token is no protection against software already running
as you.

**The run-GDScript escape hatch is off by default.** `pixelorama_run_gdscript` compiles and runs
any GDScript inside Pixelorama. It bypasses every rule above: no undo step, no overwrite check,
dialogs may open, your view, tool and selection may change, and it can do anything Pixelorama's
process can do on your machine. It exists so the fixed tool list is not a ceiling. To turn it on:
close Pixelorama and run `uv run python scripts/install.py install --allow-eval`; the tool then
appears in Claude Code sessions started afterwards, and Pixelorama must be started after the
change. To turn it off, run `install` again without the flag (it writes `{"allow_eval": false}` and
says so). Claude Code sessions started while it was on keep listing the tool until they are
restarted, but once Pixelorama has been restarted the extension refuses the call. The switch is not
a sandbox against Claude Code itself: an agent with shell access could run the installer with
`--allow-eval` or edit the JSON file. It prevents accidents and makes the capability visible; it is
not a hard boundary. `doctor` shows a NOTE line while it is on.

In Pixelorama's release build many runtime errors in a snippet (a null member access, for
example) do not stop it: the expression gives null and the code carries on. The tool returns any
errors and warnings Pixelorama logged during the call as `log`.

## Troubleshooting

Run `uv run python scripts/install.py doctor`. It changes nothing in Pixelorama's folder (it builds a
zip in the system temp folder to compare with the installed one), prints one line per check (OK,
NOTE, PROBLEM or SKIP) and exits with 1 if any line says PROBLEM:

| Check | Meaning when it is a PROBLEM |
|---|---|
| process check | `tasklist` could not tell whether Pixelorama runs (shown only then); install and uninstall refuse until it can. |
| storage | Never a PROBLEM: a NOTE when the files are in the Claude desktop app's private store (it shows the physical folder), OK otherwise. |
| executable | Pixelorama.exe is not where expected; install it or set `PIXELORAMA_EXE`. |
| extension zip | The zip is missing, or it is in `give_in_bug_report` (not seen after the forced close described in Safety notes, but checked). Run `install`. |
| config key | `[extensions] ClaudeBridge=true` is missing or false. Run `install` with Pixelorama closed. |
| crash marker | Never a PROBLEM: a NOTE when `.running` exists but Pixelorama is not running (it did not exit cleanly). Do not delete the marker; with the desktop app's private store ask Claude to launch Pixelorama (a Start-menu one cannot see these backups), otherwise start it either way, and answer the restore question before anything quits it (see Safety notes). Also a NOTE when a Pixelorama runs but no bridge answers for this profile: the marker may be stale and that Pixelorama may be another profile's. |
| test backup | `config.ini.pytest-backup` was left by an interrupted integration test run (see below). |
| eval test backup | `claude_bridge_settings.json.pytest-backup` was left by an interrupted `integration_eval` run, which may have left the escape hatch on (see below). |
| bridge | Pixelorama runs but no bridge answers (with the desktop app's private store, usually a Pixelorama started from the Start menu: close it and let Claude launch its own), or the running extension's version differs from this server's (run `install`, restart Pixelorama). SKIP when Pixelorama is closed. |
| version | Pixelorama is not v1.2.4-stable. SKIP when Pixelorama is closed. |
| installed zip up to date | The installed zip differs from a fresh build of `extension/`. Run `install`. |
| run-GDScript | Never a PROBLEM: OK when the escape hatch is off, a NOTE line when it is on, with the command that turns it off. |
| MCP registration | Not checked by default (it would run `claude`); run `claude mcp list` yourself, or `doctor --check-registration`. |

- **NOT_RUNNING**: Pixelorama is closed, or the extension did not load. Ask Claude to launch it.
  Starting it yourself gives Claude a Pixelorama it can control only if the bridge is installed
  in the profile it uses: not with the desktop app's private store (a Start-menu Pixelorama uses
  your normal profile), yes with an install from a normal terminal. If it persists, run `doctor`.
- **NO_BRIDGE**: a Pixelorama is already open but no bridge answered within about 10 seconds.
  With the desktop app this is usually your own Pixelorama from the Start menu: save your work
  there, close it, and ask again; Claude then opens its own. Otherwise check with `doctor` that
  the extension is installed and enabled, and restart Pixelorama. Claude never closes it.
- **TIMEOUT**: Pixelorama did not answer in time; the message says whether the command may have
  been applied (look before repeating it) or was never sent.
- **NOT_INSTALLED**: the executable, the zip or the config key is missing. Run `install`.
- **VERSION_MISMATCH**: the installed extension speaks another protocol than this server, usually
  after updating only one half. Close Pixelorama and run `install`.
- **The bridge is missing when I open Pixelorama myself**: with the Claude desktop app the
  extension lives in the app's private store, and a Pixelorama started from the Start menu uses
  your normal profile (see above). Ask Claude to launch Pixelorama, or install from a normal
  terminal if you want the bridge in your normal profile.
- **NOT_INSTALLED from a terminal, but it works in the desktop app**: the two installs are
  independent. Run the installer in the context you use (`doctor` shows which one it sees).
- **The "faulty extension" and "did not close properly" dialogs**: Pixelorama was closed
  without saving last time. See Safety notes: answer the restore question in the Pixelorama
  window before anything quits it; the extension keeps working and nothing needs reinstalling.
- **The integration tests stop because of a stale `.running` marker**: a Pixelorama of that
  profile did not close cleanly and may hold a restore offer. Launch Pixelorama through Claude
  and answer the restore question, then quit normally; or delete the marker with the command the
  message prints to discard the offer knowingly.
- **A warning that the extension's version differs from the server's**: after updating, run
  `install` with Pixelorama closed, then start it again.
- **A leftover `config.ini.pytest-backup`**: an integration test run was interrupted before it
  could put `config.ini` back. It is the `config.ini` from before that run. Keep your current
  settings by deleting it, or copy it over `config.ini` to go back. The integration tests refuse
  to start until it is gone and print both commands.
- **A leftover `claude_bridge_settings.json.pytest-backup`**: an `integration_eval` run was
  interrupted (a hard kill or power loss; Ctrl+C still restores) and the escape hatch may still be
  on. Every integration run refuses to start and prints both files, what each says about
  `allow_eval`, and the commands; going back to the copy is usually right. Or run `install`
  (escape hatch off) and delete the copy.

## Development

```
extension/src/Extensions/ClaudeBridge/   GDScript extension: Main.gd (queue, dispatch), server.gd
                                         (socket, token, discovery file), util.gd, commands/*.gd
src/pixelorama_mcp/                      MCP server: client.py (wire protocol), launch.py, server.py,
                                         settings.py, codec.py and raster.py (pure), tools/*.py
scripts/                                 pack.py (build the zip), install.py with install_config.py,
                                         install_register.py and doctor.py
tests/unit/                              no Pixelorama needed; fake_bridge.py is a fake extension
tests/integration/                       launch the real Pixelorama
plan/                                    the design and plan as written before the build
```

Unit tests: `uv run pytest tests/unit -q` (or just `uv run pytest`).

Integration tests: `uv run pytest -m integration -q`. Before running them, know that they:

- launch Pixelorama at the start of the run and quit it at the end, and refuse to run at all if
  a Pixelorama is already open (close yours first) or if the installed extension zip is not a
  build of the current `extension/` folder (run `uv run python scripts/install.py install
  --no-register` with Pixelorama closed after changing the extension);
- briefly bring Pixelorama's window to the front (sending a synthetic Alt key press so Windows
  allows the focus change), minimise and restore it, and open and dismiss Pixelorama's own
  unsaved-changes dialog once with a window close request and the Escape key;
- never force-kill Pixelorama: they quit it through the bridge, and fail loudly if it will not quit;
- save, export and open files only inside pytest's temporary folders. Outside them they touch only
  Pixelorama's user folder, and put back what they change: `config.ini` is copied to
  `config.ini.pytest-backup` first and restored byte for byte once Pixelorama has quit (Pixelorama
  writes recent files and window settings into it), then the copy is deleted; the session folders
  Pixelorama adds under `backups\` during the run are removed; Pixelorama itself writes its log
  under `logs\` as it always does.

The escape-hatch tests run separately: `uv run pytest -m integration_eval -q`. They include the
`BUSY` checks: through the escape hatch they put the project into a stroke in progress and a
selection transform in progress, and check that every command guarded against those refuses with
`BUSY` and changes nothing. That session also
copies `claude_bridge_settings.json` (or a marker saying there was none) to
`claude_bridge_settings.json.pytest-backup`, writes `{"allow_eval": true}` for its own launch, and
afterwards puts the file back exactly as it was, checks it and deletes the copy. The two runs are
separate commands; run them one after the other, since each refuses to start while a Pixelorama
is running or either copy is left over.

Two more runs start and stop Pixelorama themselves, each in its own command and with the same
warnings as the integration run above (they refuse to start while a Pixelorama is open or a
`.pytest-backup` copy is left over, copy `config.ini` aside and put it back byte for byte, quit
only through the bridge and never kill Pixelorama):

- `uv run pytest -m integration_restart -q` quits Pixelorama cleanly and starts it again (in three
  tests). It checks that no `.running` marker or `claude_bridge.json` is left after a quit,
  that the next launch has a new token, that `godot.log` has no "Faulty extension", "EXTENSION
  ERROR" or "SCRIPT ERROR", that no dialog is showing, that the extension zip stays in
  `extensions\` and nothing of it is moved to `give_in_bug_report\`, and that one `BridgeClient`
  used across a restart reconnects by itself.
- `uv run pytest -m integration_mcp -q -rP` starts from a closed Pixelorama and drives it only
  through the real MCP server, started as Claude Code starts it (`uv run --directory <this
  folder> pixelorama-mcp` over stdio): tool list against the table above, status, launch, a new
  project, drawing, `view`, layers, frames, tags, the selection, undo and redo, PNG and
  spritesheet export, save, close and reopen, a 64x64 sprite with 24 colours read back in four
  quadrants (its timings are printed with `-rP`), the frame, layer, palette, colour-mode, fill,
  erase, paste, switch-project and select-cel tools, the `project_id` guard, and
  `pixelorama_quit` refused and then accepted. It checks that every listed tool except
  `pixelorama_run_gdscript` was called. It saves and exports only into pytest's temporary
  folders.

Re-certifying after a Pixelorama upgrade: start Pixelorama and run `doctor` (with Pixelorama open
it checks the version), then close Pixelorama, because the integration runs refuse to start while
it is open, and run all four integration runs, one after the other (`integration`,
`integration_eval`, `integration_restart`, `integration_mcp`). The extension reaches into Pixelorama internals that are not
a stable API, so a new version can break commands even when the extension still loads.

A note for anyone changing the extension: in Pixelorama's release build a GDScript runtime error,
such as a member access on null, does not abort the function; it yields null and execution
continues. A command cannot rely on an error to stop it half way, so every command validates its
input and the project state before its first change, and builds its undo step only after that.

## Uninstall

With Pixelorama closed:

```
uv run python scripts/install.py uninstall
```

It removes: the zip; the `[extensions] ClaudeBridge` line (the rest of `config.ini` is untouched);
the settings file; a leftover `claude_bridge.json`; temporary files this project's own writers
leave if interrupted (`claude_bridge.json.tmp`, and `ClaudeBridge.zip.<n>.tmp`, `config.ini.<n>.tmp`,
`claude_bridge_settings.json.<n>.tmp` with `<n>` a number); and the Claude Code registration, only
if it is this bridge's (user scope, same command; otherwise it prints the command for you).
`--no-register` leaves the registration alone.

It works on the install of the context it runs in (see "If you use the Claude desktop app on
Windows"): run from a normal terminal it leaves the desktop app's private-store install in
place, and run by Claude in the desktop app it leaves a normal-terminal install in place. Run it
in each context you installed from.

It leaves, for you to remove by hand if you want (PowerShell, from `%APPDATA%\pixelorama`):

- `config.ini.claudebridge.bak`, the `config.ini` from before the first install. To go back to it:
  `Copy-Item .\config.ini.claudebridge.bak .\config.ini -Force`; to drop it:
  `Remove-Item .\config.ini.claudebridge.bak`.
- `config.ini` itself, also when install created it (if Pixelorama has never run since, it holds
  only an empty `[extensions]` section and can be deleted: `Remove-Item .\config.ini`).
- a copy Pixelorama moved after a crash, if any: `Remove-Item .\give_in_bug_report\ClaudeBridge.zip`.
- Pixelorama's own autosave folders under `backups\` (they are Pixelorama's, not this project's).

## Licence

MIT; see `LICENSE`. The extension and the server contain code ported from Pixelorama (MIT) and
from its aimg_io add-on (public domain, Unlicense); see `THIRD_PARTY_NOTICES.md`.
