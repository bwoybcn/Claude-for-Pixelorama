"""Integration fixtures: one shared real Pixelorama per pytest run."""

import json
import logging
import re
import shutil
import time
from collections.abc import Iterator

import doctor
import pytest
import user_files

from pixelorama_mcp import paths
from pixelorama_mcp.client import BridgeClient, pid_alive, read_discovery
from pixelorama_mcp.errors import BridgeError
from pixelorama_mcp.launch import launch, pixelorama_process_running

logger = logging.getLogger(__name__)
QUIT_WAIT = 20.0


@pytest.fixture(scope="session")
def bridge() -> Iterator[BridgeClient]:
    """Launch Pixelorama, yield a connected client, and quit it at teardown.

    Aborts the whole run if a Pixelorama is already open, so tests never drive
    an instance the user started.
    """
    yield from _session()


@pytest.fixture(scope="session")
def bridge_eval() -> Iterator[BridgeClient]:
    """Like ``bridge``, but Pixelorama starts with the run-GDScript escape hatch turned on.

    The settings file's original bytes (or a marker saying there was none) are written to
    ``claude_bridge_settings.json.pytest-backup`` before ``{"allow_eval": true}`` is written,
    and the file is put back and checked in ``finally`` before the backup is deleted. That
    ``finally`` also runs on Ctrl+C: pytest turns KeyboardInterrupt into an interrupted session
    and still tears session fixtures down. A hard kill skips it; the backup then stays on disk,
    both sessions refuse to start while it exists, and ``install.py doctor`` reports it.
    Only the ``integration_eval`` tests use this; they run in their own pytest invocation.
    """
    _preflight()
    settings_path = paths.settings_file()
    saved = user_files.protect_settings(settings_path)
    try:
        settings_path.write_text(json.dumps({"allow_eval": True}), encoding="utf-8")
        yield from _session(checked=True)
    finally:
        user_files.restore_settings(settings_path, saved)
        logger.info("Put the settings file back as it was (%s).", "absent" if saved is None else "restored")


@pytest.fixture
def own_session() -> Iterator[BridgeClient]:
    """For tests that start and stop Pixelorama themselves (``integration_restart``,
    ``integration_mcp``): the same safety as ``bridge``, without launching anything.

    Before the test: refuses to run if a Pixelorama is open or a backup is left over, and
    copies config.ini aside. After it, whatever the test did: a Pixelorama still running is
    quit through the bridge (never killed), config.ini is put back byte for byte and the
    backup folders the run added are removed. Yields a client for the test to use; it is
    closed at the end. Pixelorama must be closed again by the test or this fixture quits it.
    """
    _preflight()
    saved_config = user_files.protect(paths.config_file())
    backups_before = _backup_sessions()
    client = BridgeClient()
    try:
        yield client
    finally:
        try:
            _shutdown(client)
        finally:
            _restore_user_files(saved_config, backups_before)


def _preflight() -> None:
    """Stop the run before anything changes if a Pixelorama is open, a backup is left over, a
    stale .running marker holds a restore offer, or the installed extension is not the
    current source."""
    if read_discovery() is not None:
        pytest.exit(
            "A Pixelorama with the ClaudeBridge extension is already running "
            f"({paths.discovery_file()}). Close it first; integration tests only "
            "drive an instance they launch themselves.",
            returncode=2,
        )
    if pixelorama_process_running():
        pytest.exit(
            "A Pixelorama process is already running. Close it first; integration tests "
            "only drive an instance they launch themselves.",
            returncode=2,
        )
    for leftover in (
        user_files.leftover_backup_problem(paths.config_file(), user_files.backup_path(paths.config_file())),
        user_files.leftover_settings_backup_problem(
            paths.settings_file(), user_files.backup_path(paths.settings_file())
        ),
        user_files.stale_marker_problem(paths.running_marker()),
    ):
        if leftover is not None:
            pytest.exit(leftover, returncode=2)
    stale = doctor.stale_zip_problem()
    if stale is not None:
        pytest.exit(stale, returncode=2)


def _session(checked: bool = False) -> Iterator[BridgeClient]:
    """The shared session body: safety checks (unless already `checked`), config.ini
    protection, launch, clean quit."""
    if not checked:
        _preflight()
    saved_config = user_files.protect(paths.config_file())
    backups_before = _backup_sessions()
    client = BridgeClient()
    try:
        info = launch(client=client)
        logger.info("Launched Pixelorama: %s", info.get("pixelorama_version"))
        logger.info("Dialogs showing at startup: %s", client.call("app.info")["dialogs"])
        yield client
    finally:
        try:
            _shutdown(client)
        finally:
            _restore_user_files(saved_config, backups_before)


def _backup_sessions() -> set[str]:
    """Names of the session folders in Pixelorama's backups folder."""
    folder = paths.user_dir() / "backups"
    return {p.name for p in folder.iterdir() if p.is_dir()} if folder.is_dir() else set()


def _restore_user_files(saved_config: bytes | None, backups_before: set[str]) -> None:
    """Put config.ini back byte for byte and remove the backup folders this run created.

    Opening and saving files adds recent-file entries and other values that Pixelorama
    writes to config.ini, which it also rewrites on exit. Runs only once Pixelorama has quit,
    so nothing rewrites the file afterwards; fails the session if it has not quit (the
    config.ini.pytest-backup copy then stays, and the next run stops and says how to resolve
    it rather than restoring it over settings changed since).
    """
    if pixelorama_process_running():
        pytest.fail(
            "Pixelorama is still running; config.ini was not restored (its original is kept in "
            f"{user_files.backup_path(paths.config_file())}).",
            pytrace=False,
        )
    user_files.restore(paths.config_file(), saved_config)
    logger.info("Restored config.ini and removed its backup.")
    after = _backup_sessions()
    for name in sorted(after - backups_before):
        shutil.rmtree(paths.user_dir() / "backups" / name)
        logger.info("Removed this run's backup session folder %s.", name)
    gone = sorted(backups_before - after)
    if gone:
        logger.warning(
            "Backup session folders present before the run are gone (Pixelorama deletes empty "
            "ones at startup, and the oldest beyond its session limit): %s",
            gone,
        )


@pytest.fixture
def fresh_project(bridge: BridgeClient, request: pytest.FixtureRequest) -> Iterator[dict]:
    """A new 32x32 project in front, named after the test; closed again afterwards.

    At teardown every project the test left open (this one included) is closed with
    discard_unsaved, and the set of open project ids must be what it was before the test.
    A test that opens more projects must close them itself; one it leaves open fails here.
    Yields project.describe of the new project.
    """
    before = _project_ids(bridge)
    name = re.sub(r"[^A-Za-z0-9_.\-\[\]]", "_", request.node.name)[:100]
    created = bridge.call("project.new", {"name": name, "width": 32, "height": 32})
    yield bridge.call("project.describe")
    leaked = [pid for pid in _project_ids(bridge) if pid not in before and pid != created["id"]]
    for pid in [created["id"], *leaked]:
        if pid in _project_ids(bridge):
            bridge.call("project.switch", {"project_id": pid})
            bridge.call("project.close", {"discard_unsaved": True})
    assert not leaked, f"the test left {len(leaked)} project(s) open"
    assert _project_ids(bridge) == before, "fresh_project teardown: open projects differ"


INDEXED_PALETTE = ["#000000", "#ffffff", "#ff0000"]


@pytest.fixture
def indexed_project(bridge: BridgeClient, fresh_project: dict) -> dict:
    """fresh_project with a project palette (black, white, red), switched to indexed mode.

    Returns project.describe afterwards. The palette lives in the project only, so nothing is
    written to the user's palette folder, and it goes when the project is closed.
    """
    name = f"pytest {fresh_project['id']}"
    bridge.call("palette.create", {"name": name, "colors": INDEXED_PALETTE})
    bridge.call("project.set_color_mode", {"mode": "indexed"})
    return bridge.call("project.describe")


@pytest.fixture
def cleanup(bridge: BridgeClient) -> Iterator[None]:
    """Close (discarding changes) every project the test opened that is still open at the end."""
    before = _project_ids(bridge)
    yield
    for pid in _project_ids(bridge):
        if pid not in before:
            bridge.call("project.switch", {"project_id": pid})
            bridge.call("project.close", {"discard_unsaved": True})
    assert set(_project_ids(bridge)) <= set(before)


def _project_ids(bridge: BridgeClient) -> list[str]:
    return [p["id"] for p in bridge.call("app.info")["projects"]]


@pytest.fixture(autouse=True)
def _no_new_dialogs(request: pytest.FixtureRequest) -> Iterator[None]:
    """Fail any test after which a Pixelorama dialog is showing that was not showing before it."""
    name = next((n for n in ("bridge", "bridge_eval") if n in request.fixturenames), None)
    if name is None or request.node.get_closest_marker("dialog_test"):
        yield
        return
    bridge = request.getfixturevalue(name)
    before = bridge.call("app.info")["dialogs"]
    yield
    after = bridge.call("app.info")["dialogs"]
    assert after == before, f"dialogs showing before the test: {before}; after it: {after}"


def _shutdown(client: BridgeClient) -> None:
    """Quit the Pixelorama this run started, through the bridge only; fail loudly if stuck."""
    discovery = read_discovery()
    pid = discovery["pid"] if discovery else None
    if pixelorama_process_running():
        for bridge in (client, BridgeClient()):
            try:
                bridge.call("app.quit", {"discard_unsaved": True}, timeout=10.0)
                break
            except BridgeError as error:
                logger.error("app.quit failed: %s", error)
    client.close()
    deadline = time.monotonic() + QUIT_WAIT
    while time.monotonic() < deadline and (
        pixelorama_process_running() or (pid is not None and pid_alive(pid))
    ):
        time.sleep(0.25)
    if pixelorama_process_running():
        pytest.fail(
            "Pixelorama is still running and could not be quit through the bridge. "
            "Close it by hand (File > Quit); the tests never kill it.",
            pytrace=False,
        )
    assert not paths.running_marker().exists(), ".running marker left behind"
    assert not paths.discovery_file().exists(), "discovery file left behind"
