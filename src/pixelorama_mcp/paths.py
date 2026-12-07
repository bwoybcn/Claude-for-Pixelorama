"""Locations of Pixelorama's executable and of the files this project owns."""

import os
from pathlib import Path

from pixelorama_mcp.errors import BridgeError

EXTENSION_NAME = "ClaudeBridge"
DISCOVERY_NAME = "claude_bridge.json"
SETTINGS_NAME = "claude_bridge_settings.json"
RUNNING_MARKER_NAME = ".running"


def _appdata(override_hint: str) -> Path:
    """Return ``%APPDATA%``, or raise ``NOT_INSTALLED`` naming the variable to set instead."""
    appdata = os.environ.get("APPDATA")
    if not appdata:
        raise BridgeError(
            "NOT_INSTALLED",
            f"The APPDATA environment variable is not set, so Pixelorama's files cannot be "
            f"found. Set {override_hint}.",
        )
    return Path(appdata)


def user_dir() -> Path:
    """Return Pixelorama's user folder (env ``PIXELORAMA_USER_DIR`` overrides).

    Raises:
        BridgeError: ``NOT_INSTALLED`` when neither ``PIXELORAMA_USER_DIR`` nor ``APPDATA`` is set.
    """
    override = os.environ.get("PIXELORAMA_USER_DIR")
    if override:
        return Path(override)
    return _appdata("PIXELORAMA_USER_DIR to Pixelorama's user folder") / "pixelorama"


def exe_path() -> Path:
    """Return the Pixelorama executable (env ``PIXELORAMA_EXE`` overrides).

    Raises:
        BridgeError: ``NOT_INSTALLED`` when neither ``PIXELORAMA_EXE`` nor ``APPDATA`` is set.
    """
    override = os.environ.get("PIXELORAMA_EXE")
    if override:
        return Path(override)
    return (
        _appdata("PIXELORAMA_EXE to the full path of Pixelorama.exe")
        / "Orama Interactive"
        / "Pixelorama"
        / "Pixelorama.exe"
    )


def discovery_file() -> Path:
    """Return the file the extension writes with its port and token."""
    return user_dir() / DISCOVERY_NAME


def extension_zip() -> Path:
    """Return where the installed extension zip lives."""
    return user_dir() / "extensions" / f"{EXTENSION_NAME}.zip"


def quarantined_zip() -> Path:
    """Return where Pixelorama moves an extension it blames for a crash."""
    return user_dir() / "give_in_bug_report" / f"{EXTENSION_NAME}.zip"


def settings_file() -> Path:
    """Return the bridge's settings file."""
    return user_dir() / SETTINGS_NAME


def config_file() -> Path:
    """Return Pixelorama's ``config.ini``."""
    return user_dir() / "config.ini"


def running_marker() -> Path:
    """Return Pixelorama's ``.running`` marker (present while an instance runs)."""
    return user_dir() / RUNNING_MARKER_NAME


def private_store() -> Path | None:
    r"""Return the physical Pixelorama folder when this process's view of it is a private store.

    Windows gives a packaged app (the Claude desktop app) a private copy of ``AppData\Roaming``:
    what its processes see as ``%APPDATA%\pixelorama`` is really
    ``%LOCALAPPDATA%\Packages\Claude_<id>\LocalCache\Roaming\pixelorama``. This looks for that
    folder and returns it only if it is the same folder as the one the normal path leads to
    (``os.path.samefile``), so an unrelated copy in the store, as seen from a normal terminal,
    does not count. It only reads; it never writes and never looks at the real profile.

    Returns:
        The physical folder, or None when not redirected, or when this cannot be determined
        (no ``LOCALAPPDATA`` or ``APPDATA``, no Packages folder, folder outside ``%APPDATA%``,
        any OS error, non-Windows).
    """
    local = os.environ.get("LOCALAPPDATA")
    appdata = os.environ.get("APPDATA")
    if not local or not appdata:
        return None
    try:
        visible = user_dir()
        relative = visible.relative_to(Path(appdata))
        if not visible.is_dir():
            return None
        for package in sorted((Path(local) / "Packages").glob("Claude_*")):
            candidate = package / "LocalCache" / "Roaming" / relative
            if candidate.is_dir() and os.path.samefile(visible, candidate):
                return candidate
    except (OSError, ValueError, BridgeError):
        return None
    return None
