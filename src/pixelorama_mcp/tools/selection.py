"""Selection tool: select_region (set, clear or invert the selection)."""

import logging
from typing import Any, Literal

from mcp.server.mcpserver import MCPServer

from pixelorama_mcp.client import BridgeClient
from pixelorama_mcp.errors import BridgeError
from pixelorama_mcp.tools.common import bridge_tool, project_note, with_project

logger = logging.getLogger(__name__)

__all__ = ["register"]


def register(app: MCPServer, client: BridgeClient) -> None:
    """Register the selection tool on ``app``, sharing ``client``."""

    @bridge_tool(app)
    @project_note
    def pixelorama_select_region(
        action: Literal["set", "clear", "invert"],
        x: int | None = None,
        y: int | None = None,
        width: int | None = None,
        height: int | None = None,
        operation: Literal["replace", "add", "subtract", "intersect"] = "replace",
        project_id: str | None = None,
    ) -> dict[str, Any]:
        """Change the selection: select a rectangle, clear it, or invert it.

        While a selection is active, every drawing tool (draw_pixels, draw_shape, fill,
        erase, paste_image) only changes pixels inside it, and says how many pixels the
        selection blocked; clear the selection when you are done with it, or pass
        clip_to_selection=False to a drawing tool to ignore it. pixelorama_describe_project
        and pixelorama_view show the current selection.

        "set" selects the rectangle x, y, width, height (canvas pixels, (0, 0) top-left);
        operation "replace" (default) drops the old selection first, "add" adds to it,
        "subtract" removes the rectangle from it, "intersect" keeps only the overlap. Combine
        calls to build other shapes (an L from a replace and a subtract). Like Pixelorama's
        rectangle select tool, only the part of the rectangle on the canvas is selected. "clear"
        selects nothing; "invert" selects exactly what was not selected (everything when
        nothing was).

        Safety: each call that changes the selection is one undo step; a call that leaves it as
        it was is none. It never moves the user's view. BUSY means the user is in the middle
        of a stroke or a selection transform: try again in a moment.

        Args:
            action: "set", "clear" or "invert".
            x, y, width, height: The rectangle, for "set" only (width and height at least 1).
            operation: For "set": "replace", "add", "subtract" or "intersect".

        Returns:
            active: whether anything is selected; rect: [x, y, width, height] bounding the
            selection, or null.
        """
        box = {"x": x, "y": y, "width": width, "height": height}
        if action != "set":
            if any(v is not None for v in box.values()) or operation != "replace":
                raise BridgeError("BAD_PARAMS", f"x, y, width, height and operation only apply to action 'set', not '{action}'.")
            method = "selection.clear" if action == "clear" else "selection.invert"
            return client.call(method, with_project({}, project_id))
        missing = [key for key, value in box.items() if value is None]
        if missing:
            raise BridgeError("BAD_PARAMS", f"action 'set' needs x, y, width and height; missing: {', '.join(missing)}.")
        if width < 1 or height < 1:  # type: ignore[operator]
            raise BridgeError("BAD_PARAMS", "width and height must be at least 1.")
        return client.call("selection.set_rect", with_project({**box, "operation": operation}, project_id))
