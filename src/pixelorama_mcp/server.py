"""The MCP server: one MCPServer app and one shared bridge client.

Nothing here starts Pixelorama. Only the ``pixelorama_launch`` tool does that.
"""

import logging
import sys

from mcp.server.mcpserver import MCPServer

from pixelorama_mcp import paths, settings
from pixelorama_mcp.client import BridgeClient
from pixelorama_mcp.tools import (
    debug,
    draw,
    files,
    frames,
    layers,
    palette,
    project,
    selection,
    session,
    view,
)
from pixelorama_mcp.tools.common import bridge_tool

logger = logging.getLogger(__name__)

__all__ = ["app", "bridge_tool", "client", "create_app", "main"]

INSTRUCTIONS = (
    "Tools to see and edit the project open in a running Pixelorama pixel-art editor. "
    "Start with pixelorama_status; if Pixelorama is closed, call pixelorama_launch. "
    "Use pixelorama_describe_project to learn the canvas, frames and layers, then "
    "pixelorama_view to look at it. Coordinates are canvas pixels, (0, 0) top-left; "
    "frames count from 0 left to right; layers count from 0 at the bottom. To draw, use "
    "pixelorama_draw_pixels (a text grid and legend) for sprites, pixelorama_draw_shape, "
    "pixelorama_fill, pixelorama_erase and pixelorama_paste_image; each call is one undo "
    "step, and pixelorama_undo / pixelorama_redo move through them. Frames, layers and "
    "animation tags are added, removed, moved and changed with the frame, layer and tag "
    "tools; they never move the user's view (only pixelorama_select_cel does). Projects are "
    "created, opened, saved, switched and closed with the project tools, and exported with "
    "pixelorama_export; paths are absolute, and no file is overwritten and no unsaved work "
    "discarded unless the user asked for it. An active selection (pixelorama_select_region) "
    "restricts every drawing tool until it is cleared. In indexed colour mode "
    "(pixelorama_set_color_mode) colours snap to the current palette (pixelorama_set_palette). "
    "The user may switch tabs at any time: pass the project's id (project_id, from "
    "pixelorama_describe_project) so a tool refuses with NOT_CURRENT_PROJECT instead of acting "
    "on another project."
)

TOOL_MODULES = (session, project, files, view, draw, layers, frames, palette, selection)


def create_app(bridge: BridgeClient, allow_eval: bool = False) -> MCPServer:
    """Build an MCP app with every tool, sharing ``bridge``.

    Args:
        bridge: The client every tool talks through.
        allow_eval: Also register ``pixelorama_run_gdscript``.
    """
    new_app = MCPServer("pixelorama", instructions=INSTRUCTIONS)
    for module in TOOL_MODULES:
        module.register(new_app, bridge)
    if allow_eval:
        debug.register(new_app, bridge)
    return new_app


client = BridgeClient()
app = create_app(client)


def main() -> int:
    """Serve MCP over stdio until the client disconnects. Logs go to stderr.

    ``pixelorama_run_gdscript`` is added only when the settings file allows it now, at start-up;
    Pixelorama is not contacted here.
    """
    logging.basicConfig(level=logging.INFO, stream=sys.stderr)
    if settings.eval_allowed():
        logger.info("Run-GDScript is allowed by %s; registering pixelorama_run_gdscript", paths.settings_file())
        debug.register(app, client)
    app.run("stdio")
    return 0
