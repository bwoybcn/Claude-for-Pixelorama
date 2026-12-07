"""Project tools: describe_project."""

from typing import Any

from mcp.server.mcpserver import MCPServer

from pixelorama_mcp.client import BridgeClient
from pixelorama_mcp.tools.common import bridge_tool, project_note, with_project

__all__ = ["register"]


def register(app: MCPServer, client: BridgeClient) -> None:
    """Register the project tools on ``app``, sharing ``client``."""

    @bridge_tool(app)
    @project_note
    def pixelorama_describe_project(project_id: str | None = None) -> dict[str, Any]:
        """Describe the project open in the front tab of Pixelorama.

        Call this before drawing or reading, to learn the canvas size, the frames and the
        layers. Frames are numbered from 0, left to right along the timeline. Layers are
        numbered from 0 at the bottom of the layer stack upwards. All coordinates are canvas
        pixels with (0, 0) at the top-left.

        Returns:
            id: stable project id (a string); pass it as project_id to other tools so they
                refuse instead of acting on a different project.
            name, width, height: project name and canvas size in pixels.
            color_mode: "rgba" or "indexed" (indexed snaps colours to the palette).
            fps, has_changed (unsaved changes), save_path ("" when never saved).
            current_frame, current_layer: the cel the user has selected.
            selected_cels: list of [frame, layer] pairs the user has selected.
            frames: list of {index, duration} (duration is a multiplier of 1/fps).
            layers: list of {index, name, type, visible, locked, opacity, blend_mode,
                clipping_mask, parent}. type is pixel, group, 3d, tilemap or audio; only
                pixel layers hold drawable pixels. parent is the index of the containing
                group layer or null.
            tags: animation tags {index, name, color, from, to} with 0-based inclusive frames.
            selection: {active, rect} where rect is [x, y, width, height] or null.
            palette: {name, count} of the active palette, or null.
        """
        return client.call("project.describe", with_project({}, project_id))
