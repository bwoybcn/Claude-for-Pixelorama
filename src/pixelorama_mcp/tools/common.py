"""Shared helpers for tool modules: error mapping, region validation and the project_id rule."""

import functools
import logging
import textwrap
from collections.abc import Callable
from typing import Any, TypeVar

from mcp.server.mcpserver import MCPServer
from mcp.types import CallToolResult, TextContent

from pixelorama_mcp.errors import BridgeError

logger = logging.getLogger(__name__)

__all__ = ["PROJECT_ID_NOTE", "bridge_tool", "check_region", "project_note", "with_project"]

F = TypeVar("F", bound=Callable[..., Any])
LAUNCH_HINT = " Call pixelorama_launch to start Pixelorama, then try again."
PROJECT_ID_NOTE = """\

    Which project: the call acts on the project in the front tab. Optional project_id is
    the id of the project you mean (the "id" from pixelorama_describe_project, or from the
    open projects listed by pixelorama_status). Passing it makes the call fail with
    NOT_CURRENT_PROJECT, changing nothing, instead of acting on whatever project the user
    has since brought to the front.
"""


def project_note(fn: F) -> F:
    """Append :data:`PROJECT_ID_NOTE` to a tool's docstring (tool docstrings sit at 8 spaces)."""
    notes = textwrap.indent(textwrap.dedent(PROJECT_ID_NOTE), " " * 8)
    fn.__doc__ = (fn.__doc__ or "").rstrip() + "\n" + notes
    return fn


def with_project(params: dict[str, Any], project_id: str | None) -> dict[str, Any]:
    """``params`` plus ``project_id`` when one is given (a new dict; ``params`` is not changed)."""
    return params if project_id is None else {**params, "project_id": project_id}


def error_result(error: BridgeError, hint_launch: bool = True) -> CallToolResult:
    """Build a tool error (``isError``) whose text is ``"<CODE>: <message>"``."""
    text = str(error)
    if hint_launch and error.code == "NOT_RUNNING" and "pixelorama_launch" not in text:
        text += LAUNCH_HINT
    return CallToolResult(content=[TextContent(type="text", text=text)], is_error=True)


def bridge_tool(app: MCPServer, hint_launch: bool = True) -> Callable[[F], F]:
    """Register a function as an MCP tool whose ``BridgeError`` becomes a tool error.

    The tool's description is the function's docstring, so write it for the
    assistant that will call the tool. A ``BridgeError`` is returned as an error
    result reading ``"<CODE>: <message>"`` (for ``NOT_RUNNING`` it also says to call
    ``pixelorama_launch``, unless ``hint_launch`` is false). Any other exception is
    left to the SDK, which reports a generic failure without a stack trace.

    Args:
        app: The MCP server to register on.
        hint_launch: Add the "call pixelorama_launch" hint to ``NOT_RUNNING`` errors.
    """

    def decorator(fn: F) -> F:
        @functools.wraps(fn)
        def wrapper(*args: Any, **kwargs: Any) -> Any:
            try:
                return fn(*args, **kwargs)
            except BridgeError as error:
                logger.info("%s failed: %s", fn.__name__, error)
                return error_result(error, hint_launch)

        app.tool()(wrapper)
        return wrapper  # type: ignore[return-value]

    return decorator


def check_region(region: list[int] | None, max_side: int | None = None) -> list[int] | None:
    """Validate a ``[x, y, width, height]`` region and return it (or None).

    Raises:
        BridgeError: ``BAD_PARAMS`` if it is not four integers, has a size under 1,
            or (with ``max_side``) a side longer than ``max_side``.
    """
    if region is None:
        return None
    if len(region) != 4:
        raise BridgeError("BAD_PARAMS", "region must be [x, y, width, height].")
    _, _, width, height = region
    if width < 1 or height < 1:
        raise BridgeError("BAD_PARAMS", "region width and height must be at least 1.")
    if max_side is not None and (width > max_side or height > max_side):
        raise BridgeError(
            "BAD_PARAMS",
            f"region {width}x{height} is larger than {max_side}x{max_side}. Ask for a smaller "
            "region, or use pixelorama_view to look at a larger area as an image.",
        )
    return list(region)
