"""Shared parts of the structure tools (frames, layers, tags): refreshed lists and docs."""

import logging
import textwrap
from collections.abc import Callable
from typing import Any, TypeVar

from pixelorama_mcp.client import BridgeClient
from pixelorama_mcp.errors import BridgeError
from pixelorama_mcp.tools.common import project_note, with_project

logger = logging.getLogger(__name__)

__all__ = [
    "cels_reply",
    "check_name",
    "frames_reply",
    "layers_reply",
    "structure_notes",
]

F = TypeVar("F", bound=Callable[..., Any])

STRUCTURE_NOTES = """\

    Numbering: indices are 0-based. Frames count from 0, left to right along the timeline;
    layers count from 0 at the bottom of the layer stack upwards. Indices after a change
    are in the reply; earlier indices may have shifted.

    Safety: the call is one undo step, so the user can undo it with Ctrl+Z (or call
    pixelorama_undo). It does not move the user's view: the user stays on the same frame
    and layer they were on, even when their index shifts. Only when the step removes the
    frame or layer the user is on does the view move to the nearest one left (the next
    frame, or the layer below), and undoing the step puts it back. A change that would
    change nothing is not an undo step. BUSY means the user is in the middle of a stroke
    or a selection transform: try again in a moment.
"""


def structure_notes(fn: F) -> F:
    """Append the rules every structure tool shares (and the project_id rule) to its docstring."""
    notes = textwrap.indent(textwrap.dedent(STRUCTURE_NOTES), " " * 8)  # tool docstrings sit at 8
    fn.__doc__ = (fn.__doc__ or "").rstrip() + "\n" + notes
    return project_note(fn)


def check_name(name: str | None, what: str = "name") -> None:
    """Raise ``BAD_PARAMS`` for a name that is given but blank."""
    if name is not None and not name.strip():
        raise BridgeError("BAD_PARAMS", f"{what} must not be blank.")


def _view(described: dict[str, Any]) -> dict[str, Any]:
    return {
        "current_frame": described.get("current_frame"),
        "current_layer": described.get("current_layer"),
    }


def _describe_after_change(
    client: BridgeClient, result: dict[str, Any], project_id: str | None
) -> dict[str, Any] | None:
    """project.describe after a change that was applied; None (and a note in ``result``) if
    that read fails, so the tool still reports the change as done and is not retried."""
    try:
        return client.call("project.describe", with_project({}, project_id))
    except BridgeError as error:
        logger.warning("The change was applied but project.describe failed: %s", error)
        result["note"] = (
            f"The change was applied, but the refreshed list could not be read ({error}). "
            "Do not repeat the change; call pixelorama_describe_project to see the result."
        )
        return None


def layers_reply(
    client: BridgeClient, result: dict[str, Any], project_id: str | None = None
) -> dict[str, Any]:
    """``result`` plus the refreshed layer list and the user's current frame and layer."""
    result = dict(result)
    described = _describe_after_change(client, result, project_id)
    if described is None:
        return result
    return {**result, "layers": described.get("layers", []), **_view(described)}


def frames_reply(
    client: BridgeClient, result: dict[str, Any], project_id: str | None = None
) -> dict[str, Any]:
    """``result`` plus the refreshed frame and tag lists and the user's current cel."""
    result = dict(result)
    described = _describe_after_change(client, result, project_id)
    if described is None:
        return result
    return {
        **result,
        "frames": described.get("frames", []),
        "tags": described.get("tags", []),
        **_view(described),
    }


def cels_reply(
    client: BridgeClient, result: dict[str, Any], project_id: str | None = None
) -> dict[str, Any]:
    """``result`` plus the refreshed frame and layer lists (after the view moved)."""
    result = dict(result)
    described = _describe_after_change(client, result, project_id)
    if described is None:
        return result
    return {**result, "frames": described.get("frames", []), "layers": described.get("layers", [])}
