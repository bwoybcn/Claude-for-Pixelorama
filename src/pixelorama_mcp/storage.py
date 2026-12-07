"""Words about where Pixelorama's files live when they are in a packaged app's private store."""

from pathlib import Path

from pixelorama_mcp import paths

__all__ = [
    "LAUNCH_NOTE",
    "STATUS_NOTE",
    "doctor_detail",
    "install_note",
    "no_bridge_message",
    "storage_kind",
]

STATUS_NOTE = (
    "Pixelorama's files (this bridge's extension and settings, and the profile Claude's "
    "Pixelorama uses) are in the Claude desktop app's private store, so a Pixelorama the user "
    "starts themselves from the Start menu uses their normal profile and has no bridge (unless "
    "they also installed from a normal terminal), and a Pixelorama that Claude launched may be "
    "closed without asking when the Claude session that launched it ends, though Pixelorama's "
    "own autosave may let the user restore recent work."
)
LAUNCH_NOTE = (
    "This Pixelorama uses a settings profile separate from the one the user's own Pixelorama "
    "uses, and it may be closed without asking if the Claude session that launched it ends, "
    "so save before ending the session."
)
_WHERE = "files are in the Claude desktop app's private store"
_CONSEQUENCE = (
    "A Pixelorama you start yourself (Start menu) uses your normal profile and will not have "
    "the bridge unless you also installed from a normal terminal. A Pixelorama that Claude "
    "launched may be closed without asking when the Claude session that launched it ends, so "
    "save before ending the session (Pixelorama's own autosave may let you restore recent work)."
)
NO_BRIDGE_PRIVATE = (
    "A Pixelorama is already open, but it is not one Claude can control. It was probably "
    "started from the Start menu, which uses your normal profile where the bridge is not "
    "installed. Save your work there, close it, then ask again and Claude will open its own "
    "Pixelorama."
)
NO_BRIDGE_NORMAL = (
    "A Pixelorama is already open but its bridge did not answer. Check with `doctor` that the "
    "extension is installed and enabled, then restart Pixelorama."
)


def storage_kind() -> str:
    """``"private_store"`` when the user folder is redirected into a packaged app's store, else ``"normal"``."""
    return "private_store" if paths.private_store() is not None else "normal"


def doctor_detail(store: Path) -> str:
    """The doctor NOTE text for a redirected user folder."""
    return f"{_WHERE}: {store}. {_CONSEQUENCE}"


def install_note(store: Path) -> str:
    """What install prints at the end when redirected, with the physical path of the zip."""
    zip_path = store / "extensions" / paths.extension_zip().name
    return f"Note: {_WHERE}: {store}. The extension zip is physically at {zip_path}. {_CONSEQUENCE}"


def no_bridge_message() -> str:
    """What to tell the user when a Pixelorama process runs but has no live bridge."""
    return NO_BRIDGE_PRIVATE if storage_kind() == "private_store" else NO_BRIDGE_NORMAL
