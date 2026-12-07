"""Session tools: status, launch, quit."""

import logging
import time
from typing import Any

from mcp.server.mcpserver import MCPServer

import pixelorama_mcp
from pixelorama_mcp import launch as launcher
from pixelorama_mcp.client import BridgeClient, read_discovery
from pixelorama_mcp.errors import BridgeError
from pixelorama_mcp.storage import (
    LAUNCH_NOTE,
    STATUS_NOTE,
    no_bridge_message,
    storage_kind,
)
from pixelorama_mcp.tools.common import bridge_tool

logger = logging.getLogger(__name__)

__all__ = ["TESTED_VERSION", "register"]

TESTED_VERSION = "v1.2.4-stable"
STATUS_TIMEOUT = 5.0
QUIT_WAIT = 10.0


def _version_fields(info: dict[str, Any]) -> dict[str, Any]:
    """Return ``version_tested`` (and a ``warning`` when it is false) for an app.info result."""
    version = info.get("pixelorama_version")
    if version == TESTED_VERSION:
        return {"version_tested": True}
    return {
        "version_tested": False,
        "warning": (
            f"Pixelorama {version} is running; this bridge was tested with {TESTED_VERSION}. "
            "Things may not work as described."
        ),
    }


def extension_version_warning(hello: dict[str, Any]) -> str | None:
    """A warning when the running extension reports another version than this server, else None."""
    theirs = hello.get("extension_version")
    if theirs is None or theirs == pixelorama_mcp.__version__:
        return None
    return (
        f"The ClaudeBridge extension in this Pixelorama is version {theirs}; this server is version "
        f"{pixelorama_mcp.__version__}. Have the user close Pixelorama, run "
        "`uv run python scripts/install.py install` in the bridge's folder, then restart Pixelorama."
    )


SPLASH = "SplashDialog"
RESTORE_DIALOG = "RestoreSessionConfirmationDialog"


def dialogs_note(info: dict[str, Any]) -> str | None:
    """Words for the dialogs (other than the start-up splash) Pixelorama shows, else None.

    Bridge commands keep working behind them, so nothing else would tell the assistant that
    the user has a question to answer; after a forced close one of them is the restore offer.
    """
    shown = [str(d) for d in info.get("dialogs") or [] if d != SPLASH]
    if not shown:
        return None
    note = (
        f"Pixelorama is showing dialogs that need an answer: {', '.join(shown)}. Ask the user to "
        "answer them in the Pixelorama window (bridge commands still work behind them)."
    )
    if RESTORE_DIALOG in shown:
        note += (
            " One of them asks whether to restore a previous session, because Pixelorama was "
            "closed without saving last time: the user should answer it before you quit "
            "Pixelorama, because quitting discards that offer (the autosaved files stay in "
            "Pixelorama's backups folder until it rotates them out)."
        )
    return note


def _other_pixelorama(warnings: list[str]) -> bool:
    """True when a Pixelorama process runs although no bridge answered (it is not Claude's)."""
    try:
        return launcher.pixelorama_process_running()
    except BridgeError as error:
        warnings.append(error.message)
        return False


def register(app: MCPServer, client: BridgeClient) -> None:
    """Register the session tools on ``app``, sharing ``client``."""

    @bridge_tool(app)
    def pixelorama_status() -> dict[str, Any]:
        """Report whether Pixelorama is running and the bridge extension is installed.

        Safe to call at any time and never fails when Pixelorama is closed. Call it first
        when you are unsure whether Pixelorama is open.

        Returns:
            running: true when Pixelorama answers through the bridge.
            installed: true when the executable, the ClaudeBridge extension and its
                config entry are all in place.
            version_tested: true when the running Pixelorama is the version this bridge
                was tested with (v1.2.4-stable); false when a different version is
                running (see warning); null when Pixelorama is not running.
            info: Pixelorama's version and its open projects (id, name, size, unsaved
                changes), or null when it is not running.
            unsaved_projects: names of the open projects with unsaved changes (work that
                would be lost if Pixelorama were closed); empty when none or not running.
            storage: "private_store" when Pixelorama's files live in the Claude desktop
                app's private store, else "normal". See storage_note.
            storage_note: present for "private_store": one sentence to explain to the user
                that a Pixelorama they start themselves has no bridge.
            dialogs_note: present when Pixelorama shows dialogs (other than its start-up
                splash) that the user should answer; pass it on to the user.
            other_pixelorama_running: true when a Pixelorama process runs but no bridge
                answers (for example the user's own, which Claude cannot control); running
                stays false. note then explains it in words for the user.
            warning: present when something needs attention (wrong version of Pixelorama or
                of the extension, not installed, not answering).
        """
        warnings: list[str] = []
        try:
            launcher.check_installed()
            installed = True
        except BridgeError as error:
            installed = False
            warnings.append(error.message)
        result: dict[str, Any] = {
            "running": False,
            "installed": installed,
            "version_tested": None,
            "info": None,
            "unsaved_projects": [],
            "storage": storage_kind(),
            "other_pixelorama_running": False,
        }
        if result["storage"] == "private_store":
            result["storage_note"] = STATUS_NOTE
        try:
            info = client.call("app.info", timeout=STATUS_TIMEOUT)
        except BridgeError as error:
            if error.code != "NOT_RUNNING":
                result["running"] = True
                warnings.append(str(error))
            elif _other_pixelorama(warnings):
                result["other_pixelorama_running"] = True
                result["note"] = no_bridge_message()
        else:
            result["running"] = True
            result["info"] = info
            shown = dialogs_note(info)
            if shown is not None:
                result["dialogs_note"] = shown
            result["unsaved_projects"] = [
                str(p.get("name", p.get("id", "?")))
                for p in info.get("projects", [])
                if isinstance(p, dict) and p.get("has_changed")
            ]
            version = _version_fields(info)
            result["version_tested"] = version["version_tested"]
            if "warning" in version:
                warnings.append(version["warning"])
            extension = extension_version_warning(client.hello_info)
            if extension is not None:
                warnings.append(extension)
        if warnings:
            result["warning"] = " ".join(warnings)
        return result

    @bridge_tool(app, hint_launch=False)
    def pixelorama_launch() -> dict[str, Any]:
        """Start Pixelorama if it is not already running, and wait until it is ready.

        This is the only tool that starts Pixelorama; every other tool reports NOT_RUNNING
        when it is closed. If Pixelorama is already running this just reports on it. It can
        take up to about 45 seconds. Pixelorama opens with a default, empty project. Work in
        a Pixelorama that Claude launched should be saved before the session ends, because
        ending the session may close it without asking.

        Returns:
            running: always true on success.
            version_tested: whether this Pixelorama version is the tested one.
            info: Pixelorama's version and its open projects.
            warning: present when the version is not the tested one.
            note: present when this call started Pixelorama and the files are in the Claude
                desktop app's private store: one sentence to pass on to the user.
            dialogs_note: present when Pixelorama shows dialogs (other than its start-up
                splash) that the user should answer, for example the restore offer after a
                forced close; pass it on to the user.
        Fails with NOT_INSTALLED when the extension is not set up (the message says how to
        fix it), NOT_RUNNING when Pixelorama did not become ready in time, or NO_BRIDGE when
        a Pixelorama without a bridge Claude can use is already open (pass the message on;
        it is never closed for you).
        """
        info, started = launcher.start(client=client)
        result = {"running": True, **_version_fields(info), "info": info}
        if started and storage_kind() == "private_store":
            result["note"] = LAUNCH_NOTE
        shown = dialogs_note(info)
        if shown is not None:
            result["dialogs_note"] = shown
        return result

    @bridge_tool(app)
    def pixelorama_quit(discard_unsaved: bool = False) -> dict[str, Any]:
        """Close Pixelorama cleanly.

        Refuses with UNSAVED_CHANGES (listing the projects) when any project has unsaved
        changes. Do not set discard_unsaved to true unless the user has said that losing
        those changes is fine. If pixelorama_status or pixelorama_launch gave a dialogs_note
        about the restore question, let the user answer it first: quitting discards that
        restore offer.

        Args:
            discard_unsaved: Quit even if projects have unsaved changes; their changes are
                lost.

        Returns:
            quitting: true once Pixelorama accepted the request.
            closed: true if Pixelorama had finished exiting when this returned (it can take
                a moment).
        """
        result = client.call("app.quit", {"discard_unsaved": discard_unsaved})
        client.close()
        deadline = time.monotonic() + QUIT_WAIT
        while read_discovery() is not None and time.monotonic() < deadline:
            time.sleep(0.2)
        return {**result, "closed": read_discovery() is None}
