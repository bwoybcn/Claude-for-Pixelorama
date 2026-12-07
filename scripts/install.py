"""Install, uninstall or check the ClaudeBridge extension and its Claude Code registration.

install [--allow-eval] [--no-register]
    Build the zip and copy it to <user dir>/extensions/ClaudeBridge.zip; back up config.ini
    once to config.ini.claudebridge.bak; set `[extensions] ClaudeBridge=true`; write
    claude_bridge_settings.json (`allow_eval` true only with --allow-eval); then, unless
    --no-register, register the MCP server with Claude Code at user scope.
uninstall [--no-register]
    Remove the zip, the config key, the settings file and a stale claude_bridge.json, and
    (unless --no-register) the Claude Code registration. The config backup is kept.
doctor [--check-registration]
    Read-only checks, one line each; exit code 1 if any line says PROBLEM.

install and uninstall refuse to run while Pixelorama is open, because it rewrites config.ini
on exit. A failed registration never fails the install: the command is printed instead.

Usage: uv run python scripts/install.py install|uninstall|doctor [options]
"""

import argparse
import logging
import re
import shutil
import sys
import tempfile
from pathlib import Path

import doctor
from install_config import (
    ConfigError,
    edit_config,
    read_config,
    remove_extension_key,
    set_extension_enabled,
)
from install_register import claude_command_line, register, unregister
from pack import PROJECT_ROOT, ZIP_NAME, build_zip

from pixelorama_mcp import paths, settings
from pixelorama_mcp.errors import BridgeError
from pixelorama_mcp.launch import pixelorama_process_running
from pixelorama_mcp.settings import write_atomic
from pixelorama_mcp.storage import install_note

logger = logging.getLogger(__name__)

__all__ = ["claude_command_line", "install", "main", "set_extension_enabled", "uninstall"]

EXTENSION_NAME = paths.EXTENSION_NAME
BACKUP_NAME = "config.ini.claudebridge.bak"
_OWN_TEMP = re.compile(r"\.\d+\.tmp")


def install(allow_eval: bool) -> None:
    """Put the extension in place, enable it, and write the eval setting.

    Raises:
        OSError: When a file cannot be built, read or written.
        ConfigError: When config.ini is not UTF-8; checked before anything is written.
    """
    read_config(paths.config_file())  # Fail before any change if config.ini cannot be edited.
    extensions = paths.extension_zip().parent
    extensions.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        write_atomic(paths.extension_zip(), build_zip(Path(tmp)).read_bytes())
    logger.info("Copied %s to %s", ZIP_NAME, extensions)
    config = paths.config_file()
    backup = config.with_name(BACKUP_NAME)
    if config.exists() and not backup.exists():
        shutil.copyfile(config, backup)
        logger.info("Backed up %s to %s (kept; never overwritten)", config.name, backup.name)
    if edit_config(config, lambda text: set_extension_enabled(text, EXTENSION_NAME, True)):
        logger.info("Enabled [extensions] %s in %s", EXTENSION_NAME, config)
    else:
        logger.info("[extensions] %s is already enabled in %s", EXTENSION_NAME, config)
    was_on = settings.eval_allowed()
    path = settings.write_settings(allow_eval)
    if allow_eval:
        logger.warning(
            "The run-GDScript escape hatch is ON (%s). Claude can run any code inside Pixelorama, "
            "outside undo and every other safeguard. Install again without --allow-eval to turn it off.",
            path,
        )
    elif was_on:
        logger.warning(
            "The run-GDScript escape hatch was on and is now turned OFF (%s). Install with "
            "--allow-eval to keep it on.",
            path,
        )
    else:
        logger.info("The run-GDScript escape hatch is off (%s).", path)


def _own_temp_files() -> list[Path]:
    """Temporary files this project's own writers leave behind if interrupted, and nothing else.

    The extension writes ``claude_bridge.json.tmp``; ``settings.write_atomic`` writes
    ``<name>.<pid>.tmp`` beside the zip, config.ini and the settings file.
    """
    found = [paths.discovery_file().with_name(paths.DISCOVERY_NAME + ".tmp")]
    for target in (paths.extension_zip(), paths.config_file(), paths.settings_file()):
        if target.parent.is_dir():
            found += [
                p for p in target.parent.glob(f"{target.name}.*.tmp") if _OWN_TEMP.fullmatch(p.name[len(target.name) :])
            ]
    return found


def uninstall() -> None:
    """Remove the files and the config key that install created; keep the config backup.

    Raises:
        OSError: When a file cannot be removed or written.
        ConfigError: When config.ini is not UTF-8; checked before anything is removed.
    """
    config = paths.config_file()
    read_config(config)
    for path in (paths.extension_zip(), paths.settings_file(), paths.discovery_file(), *_own_temp_files()):
        if path.exists():
            path.unlink()
            logger.info("Removed %s", path)
    if edit_config(config, lambda text: remove_extension_key(text, EXTENSION_NAME)):
        logger.info("Removed [extensions] %s from %s", EXTENSION_NAME, config)
    backup = config.with_name(BACKUP_NAME)
    if backup.exists():
        logger.info("Kept %s (the config.ini from before the first install)", backup)


def _install(args: argparse.Namespace) -> int:
    try:
        install(args.allow_eval)
    except (OSError, ConfigError) as error:
        logger.error("Install failed: %s", error)
        return 1
    if not args.no_register:
        register(PROJECT_ROOT)
    store = paths.private_store()
    if store is not None:
        logger.info("%s", install_note(store))
    logger.info("Done. Start Pixelorama (or ask Claude to launch it) to load the extension.")
    return 0


def _uninstall(args: argparse.Namespace) -> int:
    try:
        uninstall()
    except (OSError, ConfigError) as error:
        logger.error("Uninstall failed: %s", error)
        return 1
    if not args.no_register:
        unregister(PROJECT_ROOT)
    return 0


def _doctor(check_registration: bool) -> int:
    checks = doctor.collect(check_registration)
    for check in checks:
        logger.info("%s", check.line())
    problems = sum(check.status == "PROBLEM" for check in checks)
    logger.info("Doctor found %d problem(s).", problems)
    return 1 if problems else 0


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)
    install_cmd = commands.add_parser("install", help="install or update the extension")
    install_cmd.add_argument("--allow-eval", action="store_true", help="turn on pixelorama_run_gdscript")
    install_cmd.add_argument("--no-register", action="store_true", help="do not run `claude mcp`")
    uninstall_cmd = commands.add_parser("uninstall", help="remove what install added")
    uninstall_cmd.add_argument("--no-register", action="store_true", help="do not run `claude mcp`")
    doctor_cmd = commands.add_parser("doctor", help="check the installation (read-only)")
    doctor_cmd.add_argument(
        "--check-registration", action="store_true", help="run `claude mcp list` to check the registration"
    )
    return parser


def main(argv: list[str]) -> int:
    """Parse the command line and run install, uninstall or doctor."""
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    args = _parser().parse_args(argv)
    try:
        if args.command == "doctor":
            return _doctor(args.check_registration)
        if pixelorama_process_running():
            logger.error("Pixelorama is running. Close it first; it rewrites config.ini on exit.")
            return 1
        return _install(args) if args.command == "install" else _uninstall(args)
    except BridgeError as error:
        logger.error("%s", error.message)
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
