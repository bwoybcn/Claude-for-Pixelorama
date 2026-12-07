"""The opt-in escape hatch: run a GDScript snippet inside Pixelorama.

Registered only when the settings file allows it at server start (see ``server.main``).
"""

import logging
from typing import Any

from mcp.server.mcpserver import MCPServer

from pixelorama_mcp import paths, settings
from pixelorama_mcp.client import BridgeClient
from pixelorama_mcp.errors import BridgeError
from pixelorama_mcp.tools.common import bridge_tool

logger = logging.getLogger(__name__)

__all__ = ["EVAL_TIMEOUT", "register"]

EVAL_TIMEOUT = 60.0
INSTALL_ALLOW = "uv run python scripts/install.py install --allow-eval"
OLD_EXTENSION_MESSAGE = (
    "The ClaudeBridge extension installed in Pixelorama is older than this server and has no "
    f"run-GDScript command. With Pixelorama closed, the user can run `{INSTALL_ALLOW}` in the "
    "bridge's project folder, then start Pixelorama again."
)
TURNED_OFF_MESSAGE = (
    "Running GDScript is turned off now ({path} does not allow it); this tool was listed "
    "because it was on when this MCP server started. Only the user can turn it on: with "
    f"Pixelorama closed, run `{INSTALL_ALLOW}`, then restart Pixelorama and Claude Code."
)
RESTART_MESSAGE = (
    "Running GDScript is allowed in the settings file, but the Pixelorama that is running "
    "started with it turned off (the extension reads the setting only at start-up). Restart "
    "Pixelorama: have the user save their work, then call pixelorama_quit and "
    "pixelorama_launch."
)


def _unsupported_message(error: BridgeError) -> str:
    """Say why Pixelorama refused debug.eval: old extension, setting off now, or restart needed."""
    if "Unknown method" in error.message:
        return OLD_EXTENSION_MESSAGE
    if not settings.eval_allowed():  # read again now: the user may have turned it off
        return TURNED_OFF_MESSAGE.format(path=paths.settings_file())
    return RESTART_MESSAGE


def register(app: MCPServer, client: BridgeClient) -> None:
    """Register ``pixelorama_run_gdscript`` on ``app``, sharing ``client``."""

    @bridge_tool(app)
    def pixelorama_run_gdscript(code: str) -> dict[str, Any]:
        """Run a GDScript snippet inside Pixelorama and return its value. Use with care.

        This bypasses every guarantee the other tools give: no undo step is made (Ctrl+Z
        will not take it back), the no-overwrite rule for files does not apply, dialogs can
        open, and the user's
        view, tool, colour and selection can change. It can do anything Pixelorama's process
        can. Prefer the dedicated pixelorama_ tools; use this only when no other pixelorama_
        tool covers what the user asked for, and tell the user what the snippet will do first.

        The code is the body of a function: write statements, end with `return <value>`.
        It may use `await`. Autoloads such as Global, Palettes and OpenSave are available
        (for example `return Global.current_project.size`). Line numbers in error messages
        count two wrapper lines before the first line of the code.

        Pixelorama's release build does not stop on most runtime errors (for example a null
        member access): the failing expression gives null and the code carries on, so a wrong
        snippet can still "succeed". Check `log` in the result for errors and warnings the
        engine wrote to its log while the code ran (some runtime errors are not logged at all
        in a release build, so check the result itself too). A snippet that never returns
        blocks every other tool until Pixelorama is restarted.

        Args:
            code: GDScript statements, at most 64 KB. Indent nested blocks consistently with
                tabs or with spaces.

        Returns:
            result: the returned value as text (Godot's var_to_str), "null" when nothing is
                returned; truncated: true when the text was longer than 1,048,576 characters
                and was cut (result_length gives the full length; the whole text is still built
                inside Pixelorama first, so do not return huge values such as images); log: the errors and warnings Pixelorama
                wrote to its log during the call (from the first one on), when there were any.
        Fails with BAD_PARAMS when the code does not compile (the message ends with the
        engine's error from the log), or UNSUPPORTED when the running Pixelorama has the
        escape hatch turned off.
        """
        try:
            return client.call("debug.eval", {"code": code}, timeout=EVAL_TIMEOUT)
        except BridgeError as error:
            if error.code == "UNSUPPORTED":
                raise BridgeError("UNSUPPORTED", _unsupported_message(error), error.data) from error
            log_tail = error.data.get("log_tail")
            if error.code == "BAD_PARAMS" and isinstance(log_tail, str) and log_tail.strip():
                message = f"{error.message}\nPixelorama's log:\n{log_tail.strip()}"
                raise BridgeError(error.code, message, error.data) from error
            raise
