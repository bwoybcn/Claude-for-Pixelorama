"""`install.py doctor`: read-only checks of the installation, one line each.

Each check is OK, NOTE (worth knowing, not a fault), PROBLEM (with what to do) or SKIP (could
not be checked now); only PROBLEM makes the exit code 1. Nothing in Pixelorama's user folder is
written: to compare the installed zip with the source, a fresh zip is built in a folder under
the system temp directory and deleted again. `claude` is run only with --check-registration.
"""

import hashlib
import tempfile
import zipfile
from dataclasses import dataclass
from pathlib import Path

from install_config import ConfigError, extension_key_enabled, read_config
from install_register import claude_command_line, list_args, listed_in_claude
from pack import build_zip

from pixelorama_mcp import paths, settings
from pixelorama_mcp.client import BridgeClient, read_discovery
from pixelorama_mcp.errors import BridgeError
from pixelorama_mcp.launch import pixelorama_process_running
from pixelorama_mcp.paths import EXTENSION_NAME
from pixelorama_mcp.storage import doctor_detail, no_bridge_message, storage_kind
from pixelorama_mcp.tools.session import TESTED_VERSION, extension_version_warning

__all__ = ["Check", "collect", "stale_zip_problem", "zip_digest"]

INSTALL = "uv run python scripts/install.py install"
HELLO_TIMEOUT = 5.0


@dataclass(frozen=True)
class Check:
    """One doctor line."""

    status: str  # "OK", "NOTE", "PROBLEM" or "SKIP"
    name: str
    detail: str

    def line(self) -> str:
        """The printed line."""
        return f"{self.status:<7} {self.name}: {self.detail}"


def zip_digest(path: Path) -> str:
    """SHA-256 over the zip's entry names and contents (not its timestamps or compression)."""
    digest = hashlib.sha256()
    with zipfile.ZipFile(path) as archive:
        for name in sorted(archive.namelist()):
            digest.update(name.encode("utf-8") + b"\0")
            digest.update(archive.read(name) + b"\0")
    return digest.hexdigest()


def _storage() -> Check:
    store = paths.private_store()
    if store is None:
        return Check("OK", "storage", str(paths.user_dir()))
    return Check("NOTE", "storage", doctor_detail(store))


def _executable() -> Check:
    exe = paths.exe_path()
    if exe.is_file():
        return Check("OK", "executable", str(exe))
    return Check("PROBLEM", "executable", f"{exe} not found. Install Pixelorama there, or set PIXELORAMA_EXE.")


def _zip() -> Check:
    if paths.extension_zip().is_file():
        return Check("OK", "extension zip", str(paths.extension_zip()))
    if paths.quarantined_zip().is_file():
        return Check(
            "PROBLEM",
            "extension zip",
            f"Pixelorama moved it to {paths.quarantined_zip().parent} after a crash. With "
            f"Pixelorama closed, run `{INSTALL}` again.",
        )
    return Check("PROBLEM", "extension zip", f"{paths.extension_zip()} is missing. Run `{INSTALL}`.")


def _config_key() -> Check:
    try:
        text = read_config(paths.config_file())
    except ConfigError as error:
        return Check("PROBLEM", "config key", str(error))
    except OSError as error:
        return Check("PROBLEM", "config key", f"{paths.config_file()} could not be read ({error}).")
    if extension_key_enabled(text, EXTENSION_NAME):
        return Check("OK", "config key", f"[extensions] {EXTENSION_NAME}=true")
    return Check(
        "PROBLEM",
        "config key",
        f"[extensions] {EXTENSION_NAME}=true is not set in {paths.config_file()} (for example, "
        "the extension was turned off in Preferences > Extensions). Run "
        f"`{INSTALL}` with Pixelorama closed.",
    )


def _crash_marker(running: bool | None) -> Check:
    marker = paths.running_marker()
    if not marker.exists():
        return Check("OK", "crash marker", "no .running file")
    if running is None:
        return Check("SKIP", "crash marker", ".running exists, but whether Pixelorama runs is unknown")
    if running and read_discovery() is not None:
        return Check("OK", "crash marker", ".running present because Pixelorama is running")
    if running:
        return Check(
            "NOTE",
            "crash marker",
            f"{marker} is present and a Pixelorama is running, but no bridge answers for this "
            "profile: the marker may be stale (left by a forced close), and the running "
            "Pixelorama may be a different profile's (for example one started from the Start "
            "menu). Close that Pixelorama and run doctor again.",
        )
    return Check("NOTE", "crash marker", _stale_marker_detail(marker))


def _stale_marker_detail(marker: Path) -> str:
    """What a stale .running marker means and how to get the autosaved work back.

    The dialogs, the extension staying loaded and the bridge answering were observed once on
    purpose (a forced close of a Claude-launched Pixelorama v1.2.4); what answering OK does
    comes from Pixelorama's source. See the README's Safety notes.
    """
    if storage_kind() == "private_store":
        start = (
            "Ask Claude to launch Pixelorama. A Pixelorama you start from the Start menu uses your "
            "normal profile and cannot see these backups or the restore offer."
        )
    else:
        start = "Start Pixelorama yourself or ask Claude to launch it."
    return (
        f"{marker} is left from a session that did not exit cleanly (a crash or a forced close). "
        "Do not delete it: at the next start Pixelorama uses it to offer the work it autosaved "
        f"(every minute by default). {start} Pixelorama then shows an error about a faulty "
        "extension (ClaudeBridge.pck); that is harmless here, the extension stays installed and "
        "enabled and the bridge answers. It also asks whether to restore a previous session: "
        "answer it in the Pixelorama window before anything quits Pixelorama, because a quit "
        "discards the offer. By Pixelorama's source, OK opens its backup dialog, where you pick "
        "the session (Help > Restore Backup opens the same dialog later). Nothing needs to be "
        "reinstalled. The integration tests refuse to run while this marker is here."
    )


def _test_backup() -> Check:
    backup = paths.config_file().with_name("config.ini.pytest-backup")
    if not backup.exists():
        return Check("OK", "test backup", "no config.ini.pytest-backup")
    return Check(
        "PROBLEM",
        "test backup",
        f"{backup} was left by an interrupted integration test run; it is the config.ini from "
        "before that run. Keep your current settings by deleting it, or copy it over config.ini "
        "to go back to them. The integration tests refuse to run until it is gone.",
    )


def _eval_test_backup() -> Check:
    backup = paths.settings_file().with_name(paths.SETTINGS_NAME + ".pytest-backup")
    if not backup.exists():
        return Check("OK", "eval test backup", f"no {backup.name}")
    return Check(
        "PROBLEM",
        "eval test backup",
        f"{backup} was left by an interrupted integration_eval run, which may have left the "
        "run-GDScript escape hatch ON. It holds the settings from before that run. Run "
        "`uv run pytest -m integration_eval` to see both files and the commands to resolve it, "
        f"or run `{INSTALL}` (escape hatch off) and delete the backup.",
    )


def _bridge(running: bool | None) -> tuple[Check, Check]:
    """The bridge check and the version check (both need a running Pixelorama)."""
    if running is None:
        unknown = "whether Pixelorama is running could not be checked"
        return Check("SKIP", "bridge", unknown), Check("SKIP", "version", unknown)
    if not running:
        skip = "Pixelorama is not running; start it and run doctor again to check this."
        return Check("SKIP", "bridge", skip), Check("SKIP", "version", skip)
    no_version = Check("SKIP", "version", "the bridge did not answer, so the version is unknown")
    if read_discovery() is None:
        return Check("PROBLEM", "bridge", _no_bridge_detail()), no_version
    client = BridgeClient()
    try:
        info = client.call("app.info", timeout=HELLO_TIMEOUT)
    except BridgeError as error:
        return Check("PROBLEM", "bridge", f"the bridge did not answer: {error}"), no_version
    finally:
        client.close()
    bridge = Check("OK", "bridge", f"answered hello (eval_enabled={info.get('eval_enabled')})")
    mismatch = extension_version_warning(client.hello_info)
    if mismatch is not None:
        bridge = Check("PROBLEM", "bridge", f"answered hello, but: {mismatch}")
    version = info.get("pixelorama_version")
    if version == TESTED_VERSION:
        return bridge, Check("OK", "version", f"Pixelorama {version} (the tested version)")
    return bridge, Check(
        "PROBLEM",
        "version",
        f"Pixelorama {version} is running; this bridge was tested with {TESTED_VERSION}. Run the "
        "four integration test runs before relying on it (see the README).",
    )


def _no_bridge_detail() -> str:
    """Why a running Pixelorama has no live discovery file, and what to do, by storage case
    (the advice is the NO_BRIDGE text of pixelorama_launch)."""
    return (
        f"Pixelorama is running but {paths.discovery_file()} is missing or stale, so no bridge "
        f"answers for this profile. {no_bridge_message()}"
    )


def _zip_current() -> Check:
    installed = paths.extension_zip()
    if not installed.is_file():
        return Check("SKIP", "installed zip up to date", "no installed zip to compare")
    try:
        with tempfile.TemporaryDirectory() as tmp:
            fresh = zip_digest(build_zip(Path(tmp)))
        current = zip_digest(installed)
    except (OSError, zipfile.BadZipFile) as error:
        return Check("PROBLEM", "installed zip up to date", f"could not compare ({error}). Run `{INSTALL}`.")
    if current == fresh:
        return Check("OK", "installed zip up to date", "matches the extension source")
    return Check(
        "PROBLEM",
        "installed zip up to date",
        f"differs from the extension source (an older build). Run `{INSTALL}` with Pixelorama closed.",
    )


def stale_zip_problem() -> str | None:
    """Why the installed zip must not be tested (missing, or not the current source), or None.

    The integration sessions call this before launching anything, so that they never test an
    older build than the source tree. Uses the same comparison as doctor's zip check.
    """
    check = _zip_current()
    if check.status == "OK":
        return None
    return (
        f"The installed ClaudeBridge extension ({paths.extension_zip()}) is not the current source "
        f"in extension/ ({check.detail}), so the integration tests would test an older build. "
        "Nothing was launched. With Pixelorama closed, run "
        "`uv run python scripts/install.py install --no-register`, then run the tests again."
    )


def _eval_setting() -> Check:
    if settings.eval_allowed():
        return Check(
            "NOTE",
            "run-GDScript",
            "ON - Claude can run arbitrary code inside Pixelorama. Turn off with: "
            "uv run python scripts/install.py install",
        )
    return Check("OK", "run-GDScript", "off (the default)")


def _registration(check: bool) -> Check:
    command = claude_command_line(list_args())
    if not check:
        return Check("SKIP", "MCP registration", f"not checked: run `{command}` to confirm 'pixelorama' is listed")
    listed, why = listed_in_claude()
    if listed is None:
        return Check("PROBLEM", "MCP registration", f"`{command}` did not work: {why}")
    if listed:
        return Check("OK", "MCP registration", "'pixelorama' is listed by claude mcp list")
    return Check("PROBLEM", "MCP registration", f"'pixelorama' is not registered. Run `{INSTALL}`.")


def collect(check_registration: bool = False) -> list[Check]:
    """Run every check and return them in display order.

    Args:
        check_registration: Run `claude mcp list` to check the MCP registration.
    """
    process: list[Check] = []
    running: bool | None
    try:
        running = pixelorama_process_running()
    except BridgeError as error:
        running = None
        process = [Check("PROBLEM", "process check", error.message)]
    bridge, version = _bridge(running)
    return [
        *process,
        _storage(),
        _executable(),
        _zip(),
        _config_key(),
        _crash_marker(running),
        _test_backup(),
        _eval_test_backup(),
        bridge,
        version,
        _zip_current(),
        _eval_setting(),
        _registration(check_registration),
    ]
