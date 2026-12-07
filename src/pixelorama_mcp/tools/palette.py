"""Palette tools: list_palettes, get_palette, set_palette, and set_color_mode."""

import logging
from typing import Any, Literal

from mcp.server.mcpserver import MCPServer

from pixelorama_mcp.client import BridgeClient
from pixelorama_mcp.codec import parse_color
from pixelorama_mcp.errors import BridgeError
from pixelorama_mcp.tools.common import bridge_tool, project_note, with_project
from pixelorama_mcp.tools.structure_common import check_name

logger = logging.getLogger(__name__)

__all__ = ["register"]

MAX_COLORS = 256
MAX_WIDTH = 64
INDEXED_NOTE = (
    "The project is in indexed colour mode, so its pixels now show the current palette's "
    "colours (each pixel keeps its palette index). This recolours every open indexed project, "
    "not only this one, and the recolouring is not an undo step: making the previous palette "
    "current again brings the old colours back."
)
CREATED_INDEXED_NOTE = (
    "The project is in indexed colour mode, so its pixels now show the new palette's colours "
    "(each pixel keeps its palette index). This recolours every open indexed project, not only "
    "this one. The recolouring is part of the palette's undo step: pixelorama_undo removes the "
    "palette, makes the previous one current again and so brings the old colours back."
)


def _check_colors(colors: list[str]) -> None:
    """Raise ``BAD_PARAMS`` for an empty, too long or malformed colour list."""
    if not 1 <= len(colors) <= MAX_COLORS:
        raise BridgeError("BAD_PARAMS", f"colors must hold 1 to {MAX_COLORS} colours, got {len(colors)}.")
    for i, color in enumerate(colors):
        try:
            parse_color(color)
        except BridgeError as error:
            raise BridgeError("BAD_PARAMS", f"colors[{i}]: {error.message}") from error


def _with_mode_note(
    client: BridgeClient,
    result: dict[str, Any],
    project_id: str | None,
    indexed_note: str = INDEXED_NOTE,
) -> dict[str, Any]:
    """``result`` plus ``indexed_note`` when the project in front is indexed (its pixels follow
    the current palette). A failed follow-up read is reported as a note, not as a failure."""
    result = dict(result)
    try:
        described = client.call("project.describe", with_project({}, project_id))
    except BridgeError as error:
        logger.warning("The palette change was applied but project.describe failed: %s", error)
        result["note"] = f"The palette change was applied, but the project could not be read ({error})."
        return result
    if described.get("color_mode") == "indexed":
        result["note"] = indexed_note
    return result


def register(app: MCPServer, client: BridgeClient) -> None:
    """Register the palette tools on ``app``, sharing ``client``."""

    @bridge_tool(app)
    @project_note
    def pixelorama_list_palettes(project_id: str | None = None) -> dict[str, Any]:
        """List the palettes Pixelorama has and say which one is current.

        Global palettes are files on the user's machine, shared by every project; project
        palettes are saved inside the project's .pxo file. It only reads.

        Returns:
            current: name of the current palette (or null); palettes: [{name, count, scope}]
            with scope "global" or "project".
        """
        return client.call("palette.list", with_project({}, project_id))

    @bridge_tool(app)
    @project_note
    def pixelorama_get_palette(name: str | None = None, project_id: str | None = None) -> dict[str, Any]:
        """Read a palette's colours in index order. It only reads.

        Args:
            name: Palette name (see pixelorama_list_palettes). Default: the current palette.

        Returns:
            name, width and height (the swatch grid), scope ("global" or "project"), and
            colors: [{index, color}] with colours as "#rrggbbaa".
        """
        params: dict[str, Any] = {} if name is None else {"name": name}
        return client.call("palette.get", with_project(params, project_id))

    @bridge_tool(app)
    @project_note
    def pixelorama_set_palette(
        name: str,
        colors: list[str] | None = None,
        width: int | None = None,
        scope: Literal["project", "global"] = "project",
        project_id: str | None = None,
    ) -> dict[str, Any]:
        """Create a palette and make it current, or (without colors) make an existing one current.

        A project palette (the default) is saved inside the project's .pxo file and nowhere
        else; creating it is one undo step. A global palette is written as a file into the
        user's own Pixelorama palette folder, is shared by every project, and is not an undo
        step: only create one when the user asks for that. Pixelorama refuses global palettes
        when its preferences make them read-only (UNSUPPORTED); use a project palette then.
        Choosing an existing palette is not an undo step, as in Pixelorama's palette panel.

        Indexed colour mode: in an indexed project every pixel is an index into the current
        palette, so making another palette current recolours the whole picture by index
        (index 0 takes the new palette's colour 0, and so on). The current palette is shared by
        the whole app, so this recolours every open indexed project, not only the one in
        front. When an existing palette is chosen (or a global one created), that recolouring
        is not an undo step (choosing the previous palette again brings the old colours back).
        When this tool creates a project palette, the recolouring is part of that palette's
        undo step: pixelorama_undo brings the old colours back. Check with pixelorama_view.

        Args:
            name: Palette name. With colors: the new palette's name (it must not exist yet).
                Without colors: the existing palette to make current.
            colors: The new palette's colours in index order, 1 to 256 of "#rgb", "#rrggbb"
                or "#rrggbbaa". Omit to select an existing palette.
            width: Swatches per row in the palette panel, 1 to 64. Default: up to 8.
            scope: "project" (default) or "global"; only used when creating.

        Returns:
            The palette: name, width, height, scope, colors [{index, color}]; created: whether
            it was created; selected (when created): whether it is now the current palette
            (Pixelorama always makes a new palette current when no palette was current);
            note: when the project is indexed.
        """
        check_name(name)
        if colors is None:
            if width is not None or scope != "project":
                raise BridgeError("BAD_PARAMS", "width and scope only apply when creating a palette (with colors).")
            selected = client.call("palette.select", with_project({"name": name}, project_id))
            return {**_with_mode_note(client, selected, project_id), "created": False}
        _check_colors(colors)
        if width is not None and not 1 <= width <= MAX_WIDTH:
            raise BridgeError("BAD_PARAMS", f"width must be from 1 to {MAX_WIDTH}, got {width}.")
        params: dict[str, Any] = {"name": name, "colors": colors, "scope": scope}
        if width is not None:
            params["width"] = width
        created = client.call("palette.create", with_project(params, project_id))
        # A project palette's creation is an undo step that includes the recolouring; a global
        # palette's is not an undo step at all.
        note = CREATED_INDEXED_NOTE if created.get("scope") == "project" else INDEXED_NOTE
        return {**_with_mode_note(client, created, project_id, note), "created": True}

    @bridge_tool(app)
    @project_note
    def pixelorama_set_color_mode(
        mode: Literal["rgba", "indexed"], project_id: str | None = None
    ) -> dict[str, Any]:
        """Switch the project between RGBA and indexed colour mode, as Project > Color Mode does.

        Indexed mode limits every pixel to a colour of the current palette: switching to it
        snaps every pixel of every frame and layer to the nearest palette colour, which can
        visibly change the artwork; afterwards drawing tools snap off-palette colours too
        (their reply lists what was snapped), and making another palette current recolours
        the picture by index. It needs a current palette with at least one colour (create or
        choose one with pixelorama_set_palette). When the current palette is a global one
        and Pixelorama keeps global palettes read-only (its default), the project gets its
        own copy of that palette, as in the app. Switching back to RGBA keeps the colours.

        Safety: the switch is one undo step (pixelorama_undo restores every pixel exactly).
        Asking for the mode the project already has does nothing. BUSY means the user is in
        the middle of a stroke or a selection transform.

        Args:
            mode: "rgba" or "indexed".

        Returns:
            color_mode: the project's mode now; palette: the current palette's name.
        """
        return client.call("project.set_color_mode", with_project({"mode": mode}, project_id))
