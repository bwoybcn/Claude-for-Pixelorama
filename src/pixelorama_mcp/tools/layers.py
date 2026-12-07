"""Layer tools: add_layer, remove_layer, update_layer, move_layer, and select_cel."""

import logging
from typing import Any, Literal

from mcp.server.mcpserver import MCPServer

from pixelorama_mcp.client import BridgeClient
from pixelorama_mcp.errors import BridgeError
from pixelorama_mcp.tools.common import bridge_tool, project_note, with_project
from pixelorama_mcp.tools.structure_common import (
    cels_reply,
    check_name,
    layers_reply,
    structure_notes,
)

logger = logging.getLogger(__name__)

__all__ = ["register"]


def register(app: MCPServer, client: BridgeClient) -> None:
    """Register the layer tools on ``app``, sharing ``client``."""

    @bridge_tool(app)
    @structure_notes
    def pixelorama_add_layer(
        name: str | None = None,
        above: int | None = None,
        type: Literal["pixel", "group"] = "pixel",
        project_id: str | None = None,
    ) -> dict[str, Any]:
        """Add a new, empty layer directly above another one.

        The new layer goes directly above layer `above` (default: the user's current layer)
        and gets the same parent group as that layer, so adding above a group puts the new
        layer above the whole group, not inside it. To put a layer inside a group, add it
        above one of the group's children, or move it in with pixelorama_move_layer.

        Args:
            name: Name for the layer. Default: Pixelorama's own ("Layer 3", "Group 2"...).
            above: Index of the layer to add above. Default: the current layer.
            type: "pixel" (default; holds pixels to draw on) or "group" (holds other layers).

        Returns:
            index: the new layer's index; layers: the refreshed layer list (index, name,
            type, visible, locked, opacity, blend_mode, clipping_mask, parent);
            current_frame, current_layer: where the user is.
        """
        check_name(name)
        params: dict[str, Any] = {"type": type}
        if name is not None:
            params["name"] = name
        if above is not None:
            params["above"] = above
        return layers_reply(client, client.call("layer.add", with_project(params, project_id)), project_id)

    @bridge_tool(app)
    @structure_notes
    def pixelorama_remove_layer(layer: int, project_id: str | None = None) -> dict[str, Any]:
        """Remove a layer, with all its cels on every frame.

        Removing a group removes every layer inside it too; the reply lists every index
        removed. The last remaining layer cannot be removed.

        Args:
            layer: Index of the layer to remove.

        Returns:
            removed: the removed indices (before removal); layers: the refreshed list;
            current_frame, current_layer: where the user is.
        """
        params = with_project({"layer": layer}, project_id)
        return layers_reply(client, client.call("layer.remove", params), project_id)

    @bridge_tool(app)
    @structure_notes
    def pixelorama_update_layer(
        layer: int,
        name: str | None = None,
        visible: bool | None = None,
        locked: bool | None = None,
        opacity: float | None = None,
        blend_mode: str | None = None,
        new_cels_linked: bool | None = None,
        project_id: str | None = None,
    ) -> dict[str, Any]:
        """Change a layer's name, visibility, lock, opacity or blend mode.

        Give only what should change; everything given changes together as one step.
        Hidden or locked layers refuse drawing unless the drawing tool passes force=True.

        Args:
            layer: Index of the layer to change.
            name: New name (not blank).
            visible: Show (true) or hide (false) the layer.
            locked: Lock (true) or unlock (false) the layer against drawing.
            opacity: Layer opacity from 0 (invisible) to 1 (opaque).
            blend_mode: normal, erase, darken, multiply, color_burn, linear_burn, lighten,
                screen, color_dodge, add, overlay, soft_light, hard_light, difference,
                exclusion, subtract, divide, hue, saturation, color, luminosity,
                intersection, match_colors; pass_through for group layers only.
            new_cels_linked: Pixel layers only. When true, frames added or duplicated later
                share (link) this layer's cel with the frame they come from, so drawing on
                one changes all of them.

        Returns:
            The changed layer's entry, layers: the refreshed list, current_frame,
            current_layer.
        """
        check_name(name)
        if opacity is not None and not 0.0 <= opacity <= 1.0:
            raise BridgeError("BAD_PARAMS", f"opacity must be from 0 to 1, got {opacity}.")
        changes = {
            "name": name,
            "visible": visible,
            "locked": locked,
            "opacity": opacity,
            "blend_mode": blend_mode,
            "new_cels_linked": new_cels_linked,
        }
        props = {key: value for key, value in changes.items() if value is not None}
        if not props:
            raise BridgeError("BAD_PARAMS", "nothing to change: give at least one property.")
        params = with_project({"layer": layer, **props}, project_id)
        return layers_reply(client, client.call("layer.set_props", params), project_id)

    @bridge_tool(app)
    @structure_notes
    def pixelorama_move_layer(
        layer: int, to: int, parent: int | None = None, project_id: str | None = None
    ) -> dict[str, Any]:
        """Move a layer up or down the stack (a group moves with everything inside it).

        `to` is the index the layer has afterwards. A group with N layers inside it cannot
        end below index N. Without `parent` the layer stays in the group it is in (or at the
        top level); a move that would land it inside another group, or split a group from
        its children, is refused with BAD_PARAMS: say where it belongs with `parent`.

        Args:
            layer: Index of the layer to move.
            to: Index the layer should have after the move.
            parent: Group to put the layer in, as its index before the move; -1 for the top
                level (no group). Default: keep the current group.

        Returns:
            index: the layer's new index; layers: the refreshed list; current_frame,
            current_layer.
        """
        params: dict[str, Any] = {"from": layer, "to": to}
        if parent is not None:
            params["parent"] = parent
        return layers_reply(client, client.call("layer.move", with_project(params, project_id)), project_id)

    @bridge_tool(app)
    @project_note
    def pixelorama_select_cel(
        frame: int | None = None, layer: int | None = None, project_id: str | None = None
    ) -> dict[str, Any]:
        """Move the user's view to a frame and layer, as clicking a cel in the timeline does.

        This is the only tool that moves the user's view; it is not an undo step. Use it
        only when the user wants to look at, or work in, that cel: every other tool takes
        explicit frame and layer indices instead. Indices are 0-based: frames from 0 left to
        right, layers from 0 at the bottom. BUSY means the user is in the middle of a
        stroke or a selection transform.

        Args:
            frame: Frame to show. Default: the current frame.
            layer: Layer to select. Default: the current layer.

        Returns:
            current_frame, current_layer, and the refreshed frames and layers lists (or,
            if that refresh fails, a note saying the view was moved and not to repeat it).
        """
        params: dict[str, Any] = {}
        if frame is not None:
            params["frame"] = frame
        if layer is not None:
            params["layer"] = layer
        return cels_reply(client, client.call("cel.select", with_project(params, project_id)), project_id)
