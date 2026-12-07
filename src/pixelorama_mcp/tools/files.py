"""Project and file tools: new_project, open_file, save_project, switch_project,
close_project and export."""

import logging
from pathlib import Path
from typing import Any, Literal

from mcp.server.mcpserver import MCPServer

from pixelorama_mcp.client import BridgeClient
from pixelorama_mcp.errors import BridgeError
from pixelorama_mcp.tools.common import bridge_tool, project_note, with_project

logger = logging.getLogger(__name__)

__all__ = [
    "FILE_TIMEOUT",
    "MAX_EXPORT_IMAGE_PIXELS",
    "MAX_EXPORT_SCALE",
    "MAX_FRAMES_EXPORT_PIXELS",
    "MAX_SIDE",
    "OPEN_EXTENSIONS",
    "register",
]

MAX_SIDE = 8192
MAX_EXPORT_SCALE = 16
# The extension's export budgets (export.gd), stated in the export tool's docstring.
MAX_EXPORT_IMAGE_PIXELS = 16_777_216  # one PNG (or one animation frame)
MAX_FRAMES_EXPORT_PIXELS = 134_217_728  # all PNGs of one kind "frames" export
OPEN_EXTENSIONS = (".pxo", ".png", ".jpg", ".jpeg", ".webp", ".bmp")
FILE_TIMEOUT = 120.0  # seconds, for open, save and export (large projects take a while)


def _checked_path(
    path: str, extensions: tuple[str, ...], code: str = "BAD_PARAMS", exact_case: bool = False
) -> str:
    """Return ``path`` when it is absolute and ends in one of ``extensions``.

    With ``exact_case`` the extension must also be lowercase (as given in ``extensions``).

    Raises:
        BridgeError: ``BAD_PARAMS`` for a relative path; ``code`` for another extension.
    """
    if not path or not Path(path).is_absolute():
        raise BridgeError(
            "BAD_PARAMS", f"path must be absolute (such as C:/Users/me/art/sprite.pxo), got {path!r}."
        )
    if Path(path).suffix.lower() not in extensions:
        raise BridgeError(code, f"path must end in {', '.join(extensions)}: {path!r}.")
    if exact_case and Path(path).suffix not in extensions:
        raise BridgeError(code, f"path must end in lowercase {', '.join(extensions)}: {path!r}.")
    return path


def register(app: MCPServer, client: BridgeClient) -> None:
    """Register the project and file tools on ``app``, sharing ``client``."""

    @bridge_tool(app)
    def pixelorama_new_project(
        width: int, height: int, name: str | None = None, fill_color: str | None = None
    ) -> dict[str, Any]:
        """Create a new project in a new tab and bring it to the front.

        The project has one pixel layer and one frame. Other open projects are not touched.
        This is not an undo step (close the project to get rid of it).

        Args:
            width: Canvas width in pixels, 1 to 8192.
            height: Canvas height in pixels, 1 to 8192.
            name: Project name, also used as the file name when it is saved. It must be a
                valid file name (no : / \\ ? * " | < > %, no leading or trailing spaces).
                Default: "untitled".
            fill_color: "#rgb", "#rrggbb" or "#rrggbbaa" to fill the first frame with.
                Default: transparent.

        Returns:
            id, index, name, width, height, has_changed, save_path of the new project.
        """
        for label, value in (("width", width), ("height", height)):
            if not 1 <= value <= MAX_SIDE:
                raise BridgeError("BAD_PARAMS", f"{label} must be from 1 to {MAX_SIDE}, got {value}.")
        params: dict[str, Any] = {"width": width, "height": height}
        if name is not None:
            params["name"] = name
        if fill_color is not None:
            params["fill_color"] = fill_color
        return client.call("project.new", params)

    @bridge_tool(app)
    def pixelorama_open_file(path: str) -> dict[str, Any]:
        """Open a Pixelorama project (.pxo) or an image (.png, .jpg, .jpeg, .webp, .bmp).

        The file opens in a new tab in front; other open projects are not touched or closed.
        An image becomes a new one-frame project (save it as .pxo to keep it as a project).
        If the .pxo is already open, its tab is brought to the front instead of opening it
        twice (already_open is true). The file itself is not changed; like File > Open,
        Pixelorama adds it to its recent-files list and remembers its folder in its own
        settings (config.ini).

        Args:
            path: Absolute path of the file.

        Returns:
            id, index, name, width, height, has_changed, save_path of the opened project,
            and already_open.
        """
        checked = _checked_path(path, OPEN_EXTENSIONS, "UNSUPPORTED")
        return client.call("project.open", {"path": checked}, timeout=FILE_TIMEOUT)

    @bridge_tool(app)
    @project_note
    def pixelorama_save_project(
        path: str | None = None, overwrite: bool = False, project_id: str | None = None
    ) -> dict[str, Any]:
        """Save the project in front as a Pixelorama project file (.pxo).

        Overwrite rule: saving to the project's own file (its save_path, or omitting path)
        replaces it, as File > Save does. Saving to any other existing file fails with
        FILE_EXISTS unless overwrite is true; never set overwrite unless the user asked to
        replace that file. The folder must already exist.

        After saving, the project is named after the file and has no unsaved changes. If the
        save fails, the project keeps its name and unsaved changes, and the error says where
        the new data is (Pixelorama may leave it in "<path>1" beside the file).

        Work in a Pixelorama that Claude launched should be saved before the session ends,
        because ending the session may close that Pixelorama without asking.

        A project whose own file name ends in an upper-case .PXO cannot be saved in place:
        save it to a new path ending in lowercase .pxo.

        Pass project_id: saving renames the project after the file, so saving the wrong
        project would put it under that name.

        Args:
            path: Absolute path ending in lowercase .pxo. Omit to save to the project's own file (an
                error if it has never been saved).
            overwrite: Replace an existing file that is not the project's own file.
            project_id: The id of the project to act on (see "Which project" below).

        Returns:
            path (as saved), name and has_changed (false).
        """
        params: dict[str, Any] = {}
        if path is not None:
            params["path"] = _checked_path(path, (".pxo",), exact_case=True)
        if overwrite:
            params["overwrite"] = True
        return client.call("project.save", with_project(params, project_id), timeout=FILE_TIMEOUT)

    @bridge_tool(app)
    def pixelorama_switch_project(project_id: str | None = None, index: int | None = None) -> dict[str, Any]:
        """Bring another open project to the front (switch tabs). Give exactly one argument.

        Every other tool acts on the project in front; pixelorama_status lists the open
        projects with their ids and indices. Switching is not an undo step.

        Args:
            project_id: The project's id (from pixelorama_status or describe_project).
            index: The project's tab index, 0 for the leftmost tab.

        Returns:
            id, index, name, width, height, has_changed, save_path of the project now in front.
        """
        if (project_id is None) == (index is None):
            raise BridgeError("BAD_PARAMS", "give exactly one of project_id or index.")
        params = {"project_id": project_id} if project_id is not None else {"index": index}
        return client.call("project.switch", params)

    @bridge_tool(app)
    @project_note
    def pixelorama_close_project(
        discard_unsaved: bool = False, project_id: str | None = None
    ) -> dict[str, Any]:
        """Close the project in front. Pixelorama then shows one of the other open projects.

        Unsaved-changes rule: a project with unsaved changes is not closed (UNSAVED_CHANGES)
        unless discard_unsaved is true, which throws those changes away for good. Never set
        it unless the user said to discard them; save first with pixelorama_save_project.
        The last open project cannot be closed (Pixelorama always keeps one).

        Pass project_id. It is required with discard_unsaved (BAD_PARAMS otherwise), so that
        a project the user has since brought to the front is never closed and thrown away
        by mistake.

        Args:
            discard_unsaved: Close even though the project has unsaved changes.
            project_id: The id of the project to act on (see "Which project" below).

        Returns:
            closed: the id of the closed project; current_project_id: the project now in front.
        """
        if discard_unsaved and project_id is None:
            raise BridgeError(
                "BAD_PARAMS",
                "closing with discard_unsaved needs project_id, the id of the project to throw "
                "away (read it from pixelorama_describe_project or pixelorama_status), so that "
                "no other project is closed by mistake. Nothing was closed.",
            )
        params: dict[str, Any] = {"discard_unsaved": True} if discard_unsaved else {}
        return client.call("project.close", with_project(params, project_id))

    @bridge_tool(app)
    @project_note
    def pixelorama_export(
        kind: Literal["frame", "frames", "spritesheet", "animation"],
        path: str,
        frame: int | None = None,
        scale: int = 1,
        columns: int | None = None,
        overwrite: bool = False,
        project_id: str | None = None,
    ) -> dict[str, Any]:
        """Export the project in front as image files, all visible layers blended.

        Kinds:
            frame: one frame as a PNG (path ends in .png).
            frames: every frame as its own PNG, named <stem>_0001.png, <stem>_0002.png, ...
                beside path (path ends in .png; path itself is not written).
            spritesheet: every frame in one PNG, left to right then top to bottom
                (path ends in .png).
            animation: an animated GIF (.gif) or APNG (.apng), using each frame's duration.

        Overwrite rule: every output file is checked first; if any exists the export fails
        with FILE_EXISTS and writes nothing, unless overwrite is true. Never set overwrite
        unless the user asked to replace those files. The folder must already exist.

        The export does not change the project, mark it changed, or touch the settings of
        Pixelorama's own Export dialog. Pass project_id, so that the files are made from the
        project you mean even if the user has switched tabs.

        PNG limits (BAD_PARAMS otherwise): each output image at most 16384 pixels on a side
        and 16777216 pixels in all (e.g. 4096x4096); kind "frames" at most 134217728 output
        pixels in all (frames x width x height). Pixelorama does not respond while it writes
        one PNG; between the files of kind "frames" it catches up.

        Animation limits (BAD_PARAMS otherwise; use a smaller scale, fewer frames, .apng, or
        kind "frames"/"spritesheet"):
            GIF: at most 2097152 output pixels per frame (e.g. 1448x1448) and 16777216 in
                all (frames x width x height).
            APNG: at most 16777216 output pixels per frame and 134217728 in all.
        GIF encoding is slow, about 2 seconds per million output pixels per frame (16 frames
        of 1024x1024 take about half a minute). Pixelorama is unresponsive to the user while
        each frame is encoded and catches up between frames; APNG is about 12 times faster.

        Args:
            kind: What to write (see above).
            path: Absolute output path (.png, or .gif / .apng for an animation).
            frame: Frame index for kind "frame". Default: the frame the user is on.
            scale: Whole-number enlargement from 1 to 16, nearest-neighbour (pixels stay sharp).
            columns: Frames per row for kind "spritesheet", 1 to the frame count. Default: all
                frames in one row.
            overwrite: Replace existing files.
            project_id: The id of the project to act on (see "Which project" below).

        Returns:
            kind, paths (every file written, in order), width and height of one output image.
        """
        exts = (".gif", ".apng") if kind == "animation" else (".png",)
        params: dict[str, Any] = {"kind": kind, "path": _checked_path(path, exts)}
        if not 1 <= scale <= MAX_EXPORT_SCALE:
            raise BridgeError("BAD_PARAMS", f"scale must be from 1 to {MAX_EXPORT_SCALE}, got {scale}.")
        if scale != 1:
            params["scale"] = scale
        if frame is not None:
            params["frame"] = frame
        if columns is not None:
            params["columns"] = columns
        if overwrite:
            params["overwrite"] = True
        return client.call("export.run", with_project(params, project_id), timeout=FILE_TIMEOUT)
