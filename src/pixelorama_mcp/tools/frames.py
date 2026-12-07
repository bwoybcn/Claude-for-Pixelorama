"""Frame and tag tools: add_frame, remove_frame, duplicate_frame, move_frame,
set_frame_duration and set_tag."""

import logging
from typing import Any, Literal

from mcp.server.mcpserver import MCPServer

from pixelorama_mcp.client import BridgeClient
from pixelorama_mcp.errors import BridgeError
from pixelorama_mcp.tools.common import bridge_tool, with_project
from pixelorama_mcp.tools.structure_common import frames_reply, structure_notes

logger = logging.getLogger(__name__)

__all__ = ["MAX_DURATION", "register"]

MAX_DURATION = 100.0


def _tag_params(
    name: str | None, from_frame: int | None, to_frame: int | None, color: str | None
) -> dict[str, Any]:
    """The tag.add parameters, or ``BAD_PARAMS`` naming what is missing or wrong."""
    if name is None or not name.strip():
        raise BridgeError("BAD_PARAMS", "adding a tag needs a name (not blank).")
    if from_frame is None or to_frame is None:
        raise BridgeError("BAD_PARAMS", "adding a tag needs from_frame and to_frame.")
    if from_frame > to_frame:
        raise BridgeError(
            "BAD_PARAMS", f"from_frame ({from_frame}) must not be after to_frame ({to_frame})."
        )
    params: dict[str, Any] = {"name": name, "from": from_frame, "to": to_frame}
    if color is not None:
        params["color"] = color
    return params


def register(app: MCPServer, client: BridgeClient) -> None:
    """Register the frame and tag tools on ``app``, sharing ``client``."""

    @bridge_tool(app)
    @structure_notes
    def pixelorama_add_frame(after: int | None = None, project_id: str | None = None) -> dict[str, Any]:
        """Add a new, empty frame to the timeline.

        Layers whose "new cels linked" switch is on share their cel with the frame before
        the new one (as in Pixelorama), so those layers are not empty in the new frame. With
        after=-1 there is no frame before it: those layers share their cel with the old
        frame 0, which then follows the new frame (as index 1).

        Args:
            after: Index of the frame the new one follows. -1 puts it at the start.
                Default: after the user's current frame.

        Returns:
            index: the new frame's index; frames: the refreshed list of {index, duration};
            tags: the refreshed tags; current_frame, current_layer: where the user is.
        """
        params = {} if after is None else {"after": after}
        return frames_reply(client, client.call("frame.add", with_project(params, project_id)), project_id)

    @bridge_tool(app)
    @structure_notes
    def pixelorama_remove_frame(frames: list[int], project_id: str | None = None) -> dict[str, Any]:
        """Remove one or more frames, with their cels on every layer.

        Indices may be in any order and repeat. At least one frame must stay; a tag whose
        frames are all removed goes with them.

        Args:
            frames: Indices of the frames to remove.

        Returns:
            removed: the removed indices (before removal), ascending; frames, tags,
            current_frame, current_layer as after the change.
        """
        if not frames:
            raise BridgeError("BAD_PARAMS", "frames must list at least one frame index.")
        params = with_project({"frames": list(frames)}, project_id)
        return frames_reply(client, client.call("frame.remove", params), project_id)

    @bridge_tool(app)
    @structure_notes
    def pixelorama_duplicate_frame(frame: int, project_id: str | None = None) -> dict[str, Any]:
        """Copy a frame, with its duration and every cel's pixels, directly after itself.

        Cels of layers whose "new cels linked" switch is on are linked to the original
        rather than copied, as Pixelorama does.

        Args:
            frame: Index of the frame to copy.

        Returns:
            index: the copy's index (frame + 1); frames, tags, current_frame, current_layer.
        """
        params = with_project({"frame": frame}, project_id)
        return frames_reply(client, client.call("frame.duplicate", params), project_id)

    @bridge_tool(app)
    @structure_notes
    def pixelorama_move_frame(frame: int, to: int, project_id: str | None = None) -> dict[str, Any]:
        """Move a frame to another place in the timeline.

        Args:
            frame: Index of the frame to move.
            to: Index the frame should have after the move.

        Returns:
            index: the frame's new index; frames, tags, current_frame, current_layer.
        """
        params = with_project({"from": frame, "to": to}, project_id)
        return frames_reply(client, client.call("frame.move", params), project_id)

    @bridge_tool(app)
    @structure_notes
    def pixelorama_set_frame_duration(
        frame: int, duration: float, project_id: str | None = None
    ) -> dict[str, Any]:
        """Set how long a frame shows, as a multiple of the project's frame time (1/fps).

        Args:
            frame: Index of the frame.
            duration: Multiplier, greater than 0 and at most 100. 1 is the normal length;
                2 shows the frame twice as long.

        Returns:
            index, duration: the frame's new entry; frames, tags, current_frame,
            current_layer.
        """
        if not duration > 0:
            raise BridgeError("BAD_PARAMS", f"duration must be greater than 0, got {duration}.")
        if duration > MAX_DURATION:
            raise BridgeError("BAD_PARAMS", f"duration must be at most 100, got {duration}.")
        params = with_project({"frame": frame, "duration": duration}, project_id)
        return frames_reply(client, client.call("frame.set_duration", params), project_id)

    @bridge_tool(app)
    @structure_notes
    def pixelorama_set_tag(
        action: Literal["add", "remove"],
        name: str | None = None,
        from_frame: int | None = None,
        to_frame: int | None = None,
        color: str | None = None,
        index: int | None = None,
        project_id: str | None = None,
    ) -> dict[str, Any]:
        """Add or remove an animation tag (a named, coloured range of frames).

        To add: action="add" with name, from_frame and to_frame (inclusive) and optionally
        color (#rgb, #rrggbb or #rrggbbaa; default: a random colour, as Pixelorama picks).
        To remove: action="remove" with index (the tag's position in the tags list).
        Tags follow their frames: adding, removing, duplicating or moving frames shifts and
        resizes tags the way Pixelorama's own timeline does.

        Args:
            action: "add" or "remove".
            name: Tag name (add).
            from_frame: First frame in the tag (add).
            to_frame: Last frame in the tag, inclusive (add).
            color: Tag colour (add, optional).
            index: Index of the tag to remove (remove).

        Returns:
            index (add) or removed (remove); frames, tags (each {index, name, color, from,
            to}), current_frame, current_layer.
        """
        if action == "add":
            params = _tag_params(name, from_frame, to_frame, color)
            return frames_reply(client, client.call("tag.add", with_project(params, project_id)), project_id)
        if index is None:
            raise BridgeError("BAD_PARAMS", "removing a tag needs its index.")
        params = with_project({"index": index}, project_id)
        return frames_reply(client, client.call("tag.remove", params), project_id)
