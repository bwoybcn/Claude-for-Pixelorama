"""Start Pixelorama and wait until its bridge answers."""

import logging
import re
import subprocess
import time
from typing import Any

from pixelorama_mcp import paths, storage
from pixelorama_mcp.client import BridgeClient, read_discovery
from pixelorama_mcp.errors import BridgeError

logger = logging.getLogger(__name__)

POLL_INTERVAL = 0.25
_DETACHED_PROCESS = 0x00000008
_CREATE_NEW_PROCESS_GROUP = 0x00000200


TASKLIST_TIMEOUT = 30.0
# How long launch waits for the bridge of a Pixelorama that was already running when it was
# called (it may still be starting) before failing with NO_BRIDGE.
OTHER_PROCESS_GRACE = 10.0


def process_name() -> str:
    """The image name ``tasklist`` lists Pixelorama under: the configured executable's file name."""
    return paths.exe_path().name


def pixelorama_process_running() -> bool:
    """Return True if any Pixelorama process exists (via ``tasklist``).

    Fails closed: when the check cannot be made, it raises rather than answering "not running",
    so callers never start a second Pixelorama or rewrite config.ini under a running one.

    Raises:
        BridgeError: ``INTERNAL`` when ``tasklist`` cannot be run, times out or fails.
    """
    name = process_name()
    command = ["tasklist", "/FI", f"IMAGENAME eq {name}", "/FO", "CSV", "/NH"]
    try:
        result = subprocess.run(
            command, capture_output=True, text=True, check=False, timeout=TASKLIST_TIMEOUT
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        raise BridgeError(
            "INTERNAL", f"Could not check whether Pixelorama is running (tasklist: {error})."
        ) from error
    if result.returncode != 0:
        detail = (result.stderr or result.stdout).strip()
        raise BridgeError(
            "INTERNAL",
            f"Could not check whether Pixelorama is running (tasklist exited with "
            f"{result.returncode}: {detail}).",
        )
    return f'"{name.lower()}"' in result.stdout.lower()


def _is_running_or_explain() -> bool:
    """``pixelorama_process_running()``, with a failure turned into advice for the assistant.

    Raises:
        BridgeError: ``INTERNAL`` saying what could not be checked, that nothing was started,
            and what to do instead.
    """
    try:
        return pixelorama_process_running()
    except BridgeError as error:
        raise BridgeError(
            error.code,
            f"{error.message} Pixelorama was not started, because starting a second copy by "
            "mistake could damage its files. Ask the user to start Pixelorama themselves "
            "(open it as usual), then call pixelorama_status to confirm that the bridge "
            "answers. If this keeps happening, the Windows `tasklist` command may be blocked or "
            "broken on this machine; ask the user to check that.",
            error.data,
        ) from error


def _extension_enabled(config_text: str) -> bool:
    """Return True if config.ini has ``ClaudeBridge=true`` under ``[extensions]``."""
    in_section = False
    for line in config_text.splitlines():
        stripped = line.strip()
        if re.match(r"^\[[^\]=]+\]$", stripped):
            in_section = stripped == "[extensions]"
        elif in_section and stripped.replace(" ", "").lower() == f"{paths.EXTENSION_NAME}=true".lower():
            return True
    return False


def check_installed() -> None:
    """Raise ``NOT_INSTALLED`` unless the executable, zip and config key are all present."""
    install_hint = "Run `uv run python scripts/install.py install` with Pixelorama closed."
    if not paths.exe_path().is_file():
        raise BridgeError(
            "NOT_INSTALLED",
            f"Pixelorama was not found at {paths.exe_path()}. Install it, or set PIXELORAMA_EXE.",
        )
    if not paths.extension_zip().is_file():
        raise BridgeError(
            "NOT_INSTALLED", f"The ClaudeBridge extension zip is missing. {install_hint}"
        )
    try:
        text = paths.config_file().read_text(encoding="utf-8")
    except UnicodeDecodeError as error:
        raise BridgeError(
            "NOT_INSTALLED",
            f"Pixelorama's config file {paths.config_file()} is not valid UTF-8 text, so it cannot "
            "be checked whether the ClaudeBridge extension is enabled. Ask the user to open "
            "Pixelorama once and close it again (it rewrites the file), or to repair the file "
            "by hand; then run `uv run python scripts/install.py install` with Pixelorama closed.",
        ) from error
    except OSError:
        text = ""
    if not _extension_enabled(text):
        raise BridgeError(
            "NOT_INSTALLED",
            f"The ClaudeBridge extension is not enabled in Pixelorama's config. {install_hint}",
        )


RETRYABLE = ("NOT_RUNNING", "BUSY", "TIMEOUT", "IO_ERROR")
POLL_CALL_TIMEOUT = 5.0
SPAWN_GRACE = 5.0
EXIT_WAIT = 15.0


def wait_for_bridge(
    bridge: BridgeClient, deadline: float, process: "subprocess.Popen[bytes] | None" = None
) -> dict[str, Any]:
    """Poll ``app.info`` until it answers or the monotonic `deadline` passes.

    ``app.info`` is a read, so retrying after a timeout or dropped connection is safe.
    ``VERSION_MISMATCH`` and other definite errors are raised at once.

    Raises:
        BridgeError: ``NOT_RUNNING`` on deadline or if `process` exits; others as above.
    """
    while True:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise BridgeError(
                "NOT_RUNNING",
                "Pixelorama did not open its bridge in time. Check that the ClaudeBridge "
                "extension is enabled and look at Pixelorama's logs folder.",
            )
        if process is not None and process.poll() is not None:
            raise BridgeError(
                "NOT_RUNNING", f"Pixelorama exited immediately (code {process.returncode})."
            )
        try:
            return bridge.call("app.info", timeout=min(POLL_CALL_TIMEOUT, remaining))
        except BridgeError as error:
            if error.code not in RETRYABLE:
                raise
        time.sleep(min(POLL_INTERVAL, max(0.0, deadline - time.monotonic())))


def _shutdown_spawned(process: "subprocess.Popen[bytes]") -> bool:
    """Best-effort clean quit of a Pixelorama we started. Returns True if it is gone."""
    deadline = time.monotonic() + SPAWN_GRACE
    quitter = BridgeClient()
    try:
        while process.poll() is None and time.monotonic() < deadline:
            info = read_discovery()
            if info is not None and info["pid"] == process.pid:
                try:
                    quitter.call("app.quit", {"discard_unsaved": True}, timeout=5.0)
                    break
                except BridgeError as error:
                    logger.warning("app.quit during launch cleanup failed: %s", error)
            time.sleep(POLL_INTERVAL)
    finally:
        quitter.close()
    try:
        process.wait(timeout=EXIT_WAIT)
    except subprocess.TimeoutExpired:
        return False
    return True


def launch(timeout: float = 45.0, client: BridgeClient | None = None) -> dict[str, Any]:
    """Start Pixelorama (if needed) and wait for the bridge; return the ``app.info`` result.

    Same as :func:`start` without the "started" flag.
    """
    return start(timeout=timeout, client=client)[0]


def start(timeout: float = 45.0, client: BridgeClient | None = None) -> tuple[dict[str, Any], bool]:
    """Start Pixelorama (if needed) and wait for the bridge.

    Args:
        timeout: Seconds to wait for the bridge to answer.
        client: Client to use for the check; a private one is made if omitted.
            It is left connected when this returns.

    Returns:
        The ``app.info`` result, and whether this call started the process.

    Raises:
        BridgeError: ``NO_BRIDGE`` if a Pixelorama process was already running and its
            bridge did not answer within ``OTHER_PROCESS_GRACE`` seconds (it is left
            alone); ``NOT_INSTALLED`` if the extension is not installed; ``NOT_RUNNING``
            if Pixelorama exits or the bridge does not appear in time; ``VERSION_MISMATCH``.
            If Pixelorama was started here and launch gives up, it first tries a clean
            ``app.quit``, and the message says if a Pixelorama may still be running.
    """
    check_installed()
    own_client = client is None
    bridge = client or BridgeClient()
    try:
        if bridge.is_running():
            return bridge.call("app.info"), False
        process = None
        if not _is_running_or_explain():
            logger.info("Starting %s", paths.exe_path())
            process = subprocess.Popen(
                [str(paths.exe_path())],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=_DETACHED_PROCESS | _CREATE_NEW_PROCESS_GROUP,
                close_fds=True,
            )
        else:
            logger.info("Pixelorama is already starting or running; waiting for its bridge")
        wait = timeout if process is not None else min(timeout, OTHER_PROCESS_GRACE)
        try:
            return wait_for_bridge(bridge, time.monotonic() + wait, process), process is not None
        except BridgeError as error:
            if process is None and error.code == "NOT_RUNNING":
                raise BridgeError("NO_BRIDGE", storage.no_bridge_message()) from error
            if process is None or process.poll() is not None:
                raise
            bridge.close()
            gone = _shutdown_spawned(process)
            note = (
                " Pixelorama was started by this call and has been closed."
                if gone
                else " Pixelorama was started by this call and may still be running; close it by hand."
            )
            raise BridgeError(error.code, error.message + note, error.data) from error
    finally:
        if own_client:
            bridge.close()
