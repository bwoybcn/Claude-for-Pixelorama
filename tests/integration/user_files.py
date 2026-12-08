"""Protecting the user's Pixelorama config.ini from the integration tests.

The session copies config.ini to config.ini.pytest-backup before launching Pixelorama and
puts it back byte for byte after Pixelorama has quit, deleting the backup only once the
restore is verified. A backup still present when a session starts means an earlier run was
interrupted; the user may have changed settings since, so the backup is never restored
automatically: the session stops and says how to resolve it.
"""

import datetime
import json
from pathlib import Path

__all__ = [
    "ABSENT_MARKER",
    "SETTINGS_ABSENT_MARKER",
    "backup_path",
    "leftover_backup_problem",
    "leftover_settings_backup_problem",
    "protect",
    "protect_settings",
    "restore",
    "restore_settings",
    "stale_marker_problem",
]

ABSENT_MARKER = b"# pytest: there was no config.ini before the run"


def backup_path(config: Path) -> Path:
    """Where the session keeps the original config.ini while it runs."""
    return config.with_name(config.name + ".pytest-backup")


def _ps(path: Path) -> str:
    """`path` as a single-quoted PowerShell literal."""
    return "'" + str(path).replace("'", "''") + "'"


def _describe(path: Path) -> str:
    if not path.exists():
        return f"{path} (does not exist)"
    stat = path.stat()
    modified = datetime.datetime.fromtimestamp(stat.st_mtime).strftime("%Y-%m-%d %H:%M:%S")
    return f"{path} ({stat.st_size} bytes, last modified {modified})"


def leftover_backup_problem(config: Path, backup: Path) -> str | None:
    """The message to stop the session with when `backup` exists, else None. Reads only."""
    if not backup.exists():
        return None
    if backup.read_bytes() == ABSENT_MARKER:
        restore_hint = (
            "  There was no config.ini before that run. To go back to that, delete the "
            "config.ini Pixelorama created and the backup:\n"
            f"    Remove-Item -LiteralPath {_ps(config)} -ErrorAction SilentlyContinue; "
            f"Remove-Item -LiteralPath {_ps(backup)}\n"
            "  (config.ini did not exist before the interrupted run.)"
        )
    else:
        restore_hint = (
            "  To go back to the settings from before the interrupted run (this loses settings "
            "changed since):\n"
            f"    Copy-Item -LiteralPath {_ps(backup)} -Destination {_ps(config)} -Force; "
            f"Remove-Item -LiteralPath {_ps(backup)}"
        )
    return (
        "An earlier integration test run was interrupted before it could put Pixelorama's "
        "config.ini back, and left its copy of the original. Nothing was changed and no test "
        "was run. The two files:\n"
        f"  current settings: {_describe(config)}\n"
        f"  copy from before the interrupted run: {_describe(backup)}\n"
        "Resolve it, then run the tests again (PowerShell commands):\n"
        "  To keep the current settings, delete the copy:\n"
        f"    Remove-Item -LiteralPath {_ps(backup)}\n"
        f"{restore_hint}"
    )


def stale_marker_problem(marker: Path) -> str | None:
    """The message to stop a session with when Pixelorama's `.running` marker is present while
    no Pixelorama runs (check that first), else None. Reads only.

    The marker means the last Pixelorama of this profile did not close cleanly; at its next
    start Pixelorama offers to restore the autosaved session, and a test run's clean quit would
    throw that offer away.
    """
    if not marker.exists():
        return None
    return (
        f"Pixelorama's .running marker is in {marker.parent}, but no Pixelorama is running: the "
        "last Pixelorama using this profile did not close cleanly (a crash or a forced close). "
        "Its autosaved work may be recoverable, and a test run would show Pixelorama's restore "
        "question and then discard it when the run quits Pixelorama. Nothing was changed and no "
        "test was run.\n"
        "First, launch Pixelorama through Claude, answer the restore question (and any other "
        "dialog) in the Pixelorama window, then quit it normally; then run the tests again.\n"
        "Or, to discard the restore offer knowingly, delete the marker (PowerShell):\n"
        f"    Remove-Item -LiteralPath {_ps(marker)}"
    )


def protect(config: Path) -> bytes | None:
    """Write config.ini's bytes (or a marker when it is absent) to the backup; return them."""
    saved = config.read_bytes() if config.exists() else None
    backup_path(config).write_bytes(ABSENT_MARKER if saved is None else saved)
    return saved


def restore(config: Path, saved: bytes | None) -> None:
    """Put config.ini back as `saved` (remove it when it did not exist), verify, then delete the
    backup. Call only after Pixelorama has quit."""
    if saved is None:
        config.unlink(missing_ok=True)
        assert not config.exists(), "the config.ini Pixelorama created was not removed"
    else:
        config.write_bytes(saved)
        assert config.read_bytes() == saved, "config.ini was not restored"
    backup_path(config).unlink()


# --- the bridge's settings file (claude_bridge_settings.json), used by the eval session -------
#
# The integration_eval session turns the run-GDScript escape hatch on for its own launch. The
# original file (or a marker saying there was none) is kept on disk beside it until it has been
# put back and checked, so an interrupted run cannot leave the escape hatch silently on: both
# sessions stop before launching while that backup exists, and doctor reports it.

SETTINGS_ABSENT_MARKER = b"# pytest: there was no claude_bridge_settings.json before the run"


def allow_eval_says(data: bytes | None) -> str:
    """What a settings file's bytes (None: no file) mean for the escape hatch, in words."""
    if data is None:
        return "no file (escape hatch off)"
    if data == SETTINGS_ABSENT_MARKER:
        return "a marker: there was no settings file before the run (escape hatch off)"
    try:
        value = json.loads(data)
    except ValueError:
        return "not readable JSON (escape hatch off)"
    if isinstance(value, dict) and value.get("allow_eval") is True:
        return '"allow_eval": true (escape hatch ON)'
    return '"allow_eval" is not true (escape hatch off)'


def leftover_settings_backup_problem(settings: Path, backup: Path) -> str | None:
    """The message to stop a session with when the settings `backup` exists, else None. Reads only."""
    if not backup.exists():
        return None
    saved = backup.read_bytes()
    current = settings.read_bytes() if settings.exists() else None
    if saved == SETTINGS_ABSENT_MARKER:
        back = (
            f"    Remove-Item -LiteralPath {_ps(settings)} -ErrorAction SilentlyContinue; "
            f"Remove-Item -LiteralPath {_ps(backup)}"
        )
    else:
        back = (
            f"    Copy-Item -LiteralPath {_ps(backup)} -Destination {_ps(settings)} -Force; "
            f"Remove-Item -LiteralPath {_ps(backup)}"
        )
    return (
        "An earlier integration_eval run was interrupted before it could put the bridge's "
        "settings file back, so the run-GDScript escape hatch may have been left on. Nothing was "
        "changed and no test was run. The two files:\n"
        f"  current settings: {_describe(settings)}: {allow_eval_says(current)}\n"
        f"  copy from before the interrupted run: {_describe(backup)}: {allow_eval_says(saved)}\n"
        "Resolve it, then run the tests again (PowerShell commands):\n"
        "  To go back to the settings from before the interrupted run (usually what you want):\n"
        f"{back}\n"
        "  To keep the current settings file as it is, delete the copy:\n"
        f"    Remove-Item -LiteralPath {_ps(backup)}"
    )


def protect_settings(settings: Path) -> bytes | None:
    """Write the settings file's bytes (or a marker when it is absent) to its backup; return them."""
    saved = settings.read_bytes() if settings.exists() else None
    backup_path(settings).write_bytes(SETTINGS_ABSENT_MARKER if saved is None else saved)
    return saved


def restore_settings(settings: Path, saved: bytes | None) -> None:
    """Put the settings file back as `saved` (remove it when it did not exist), verify, then
    delete the backup. A failed check raises and leaves the backup in place."""
    if saved is None:
        settings.unlink(missing_ok=True)
    else:
        settings.write_bytes(saved)
    restored = settings.read_bytes() if settings.exists() else None
    if restored != saved:
        raise AssertionError(f"{settings} was not put back as it was; its backup is kept")
    backup_path(settings).unlink()
