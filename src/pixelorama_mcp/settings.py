"""The bridge's own settings file, ``claude_bridge_settings.json`` in Pixelorama's user folder.

It holds ``{"allow_eval": true|false}``. The extension reads it once when Pixelorama starts;
the MCP server reads it once when it starts. A missing or unreadable file means eval is off.
"""

import json
import logging
import os
from pathlib import Path
from typing import Any

from pixelorama_mcp import paths
from pixelorama_mcp.errors import BridgeError

logger = logging.getLogger(__name__)

__all__ = ["eval_allowed", "read_settings", "write_atomic", "write_settings"]


def read_settings() -> dict[str, Any]:
    """Return the settings file's object, or ``{}`` when it is missing or unreadable."""
    try:
        value = json.loads(paths.settings_file().read_text(encoding="utf-8"))
    except (OSError, ValueError, BridgeError) as error:
        logger.debug("No usable settings file: %s", error)
        return {}
    return value if isinstance(value, dict) else {}


def eval_allowed() -> bool:
    """Return True only when the settings file says ``"allow_eval": true`` (a JSON boolean)."""
    return read_settings().get("allow_eval") is True


def write_atomic(path: Path, data: bytes) -> None:
    """Write ``data`` to a temporary file beside ``path``, then rename it over ``path``.

    A reader sees either the old file or the new one, never half of one.
    """
    temp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    try:
        temp.write_bytes(data)
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)


def write_settings(allow_eval: bool) -> Path:
    """Write ``{"allow_eval": allow_eval}`` to the settings file atomically; return its path."""
    path = paths.settings_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    write_atomic(path, (json.dumps({"allow_eval": allow_eval}) + "\n").encode("utf-8"))
    return path
