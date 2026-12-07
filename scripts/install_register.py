"""Registering the MCP server with Claude Code through the `claude` command line.

Every `claude` argument list lives in this file's ``*_args`` functions. The syntax was taken
from the help text built into Claude Code 2.1.332 (`mcp add <name> <commandOrUrl> [args...]`
with `-s, --scope <scope>`; `mcp remove <name>` with `-s, --scope`; `mcp get <name>`;
`mcp list`). A failure here never fails the install: the exact command is printed for the user.
"""

import logging
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

__all__ = [
    "SERVER_NAME",
    "add_args",
    "claude_command_line",
    "find_registration",
    "listed_in_claude",
    "register",
    "remove_args",
    "server_command",
    "unregister",
]

logger = logging.getLogger(__name__)

SERVER_NAME = "pixelorama"
SCOPE = "user"
CLAUDE_TIMEOUT = 120.0


def server_command(project_root: Path) -> list[str]:
    """The command Claude Code runs to start the MCP server."""
    return ["uv", "run", "--directory", str(project_root), "pixelorama-mcp"]


def add_args(project_root: Path) -> list[str]:
    """`claude` arguments that register the server at user scope."""
    return ["mcp", "add", "--scope", SCOPE, SERVER_NAME, "--", *server_command(project_root)]


def remove_args() -> list[str]:
    """`claude` arguments that remove the user-scope registration."""
    return ["mcp", "remove", "--scope", SCOPE, SERVER_NAME]


def get_args() -> list[str]:
    """`claude` arguments that show the registration named ``pixelorama``."""
    return ["mcp", "get", SERVER_NAME]


def list_args() -> list[str]:
    """`claude` arguments that list every registered server."""
    return ["mcp", "list"]


def claude_command_line(args: list[str]) -> str:
    """The command a user would type, quoted for cmd.exe and PowerShell."""
    return subprocess.list2cmdline(["claude", *args])


@dataclass(frozen=True)
class Registration:
    """What `claude mcp get pixelorama` reported."""

    scope: str
    command: str
    args: str

    @property
    def user_scope(self) -> bool:
        """True when the registration is in the user's own Claude Code config."""
        return self.scope.lower().startswith("user")

    def runs(self, command: list[str]) -> bool:
        """True when this registration starts exactly `command`."""
        return self.command == command[0] and self.args == " ".join(command[1:])


@dataclass(frozen=True)
class ClaudeRun:
    """The outcome of one `claude` invocation."""

    problem: str | None  # why it could not run ("not found on PATH", "timed out ..."), else None
    returncode: int = -1
    stdout: str = ""
    stderr: str = ""

    @property
    def ok(self) -> bool:
        """True when `claude` ran and exited with 0."""
        return self.problem is None and self.returncode == 0

    def why(self) -> str:
        """A short account of what went wrong, for messages."""
        if self.problem is not None:
            return self.problem
        detail = (self.stderr or self.stdout).strip()
        return f"it exited with code {self.returncode}" + (f": {detail}" if detail else "")


def _run_claude(args: list[str]) -> ClaudeRun:
    """Run `claude` with `args` and say what happened; never raises."""
    executable = shutil.which("claude")
    if executable is None:
        return ClaudeRun("the `claude` command was not found on PATH")
    try:
        done = subprocess.run(
            [executable, *args],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=CLAUDE_TIMEOUT,
            check=False,
        )
    except subprocess.TimeoutExpired:
        return ClaudeRun(f"`{claude_command_line(args)}` did not finish within {CLAUDE_TIMEOUT:g} s")
    except OSError as error:
        return ClaudeRun(f"`claude` ({executable}) could not be started: {error}")
    return ClaudeRun(None, done.returncode, done.stdout or "", done.stderr or "")


def _parse_get(output: str) -> Registration | None:
    """Read the Scope, Command and Args lines of `claude mcp get` output (stdio servers only)."""
    fields: dict[str, str] = {}
    for line in output.splitlines():
        key, sep, value = line.strip().partition(":")
        if sep and key in {"Scope", "Command", "Args"} and key not in fields:
            fields[key] = value.strip()
    if "Command" not in fields:
        return None
    return Registration(fields.get("Scope", ""), fields["Command"], fields.get("Args", ""))


def find_registration() -> tuple[ClaudeRun, Registration | None]:
    """Ask `claude mcp get pixelorama`.

    Returns:
        (run, registration). The registration is None unless the command succeeded and showed
        a stdio server. A non-zero exit can mean "not registered" or a failure; callers decide.
    """
    run = _run_claude(get_args())
    return run, (_parse_get(run.stdout) if run.ok else None)


def _tell_user(action: str, args: list[str]) -> None:
    logger.warning(
        "Could not %s the MCP server with Claude Code. Run this yourself:\n    %s",
        action,
        claude_command_line(args),
    )


def register(project_root: Path) -> bool:
    """Register the server at user scope unless the same registration exists already.

    A user-scope registration with a different command is removed and added again; one in
    another scope is left alone. Returns True when the registration is in place.
    """
    wanted = server_command(project_root)
    run, existing = find_registration()
    if run.problem is not None:
        logger.warning("Could not run `claude`: %s.", run.problem)
        _tell_user("register", add_args(project_root))
        return False
    if existing is not None:
        if not existing.user_scope:
            logger.warning(
                "A server named %r is already registered in another scope (%s); it was left "
                "alone and nothing was registered.",
                SERVER_NAME,
                existing.scope,
            )
            _tell_user("register", add_args(project_root))
            return False
        if existing.runs(wanted):
            logger.info("The MCP server %r is already registered with this command.", SERVER_NAME)
            return True
        logger.info("Replacing the %r registration (it ran: %s %s).", SERVER_NAME, existing.command, existing.args)
        removed = _run_claude(remove_args())
        if not removed.ok:
            logger.warning("Removing the old registration failed: %s.", removed.why())
            _tell_user("replace", remove_args())
            _tell_user("register", add_args(project_root))
            return False
    added = _run_claude(add_args(project_root))
    if not added.ok:
        logger.warning("Registering failed: %s.", added.why())
        _tell_user("register", add_args(project_root))
        return False
    logger.info("Registered the MCP server %r with Claude Code (user scope).", SERVER_NAME)
    return True


def unregister(project_root: Path) -> bool:
    """Remove the user-scope registration if it is this bridge's; returns True if gone."""
    run, existing = find_registration()
    if run.problem is not None:
        logger.warning("Could not run `claude`: %s.", run.problem)
        _tell_user("unregister", remove_args())
        return False
    if not run.ok:
        logger.warning(
            "Could not determine whether an MCP server named %r is registered (`%s`: %s).",
            SERVER_NAME,
            claude_command_line(get_args()),
            run.why(),
        )
        _tell_user("unregister", remove_args())
        return False
    if existing is None:
        logger.warning(
            "%r is registered but is not a stdio server this script can read; it was not removed.",
            SERVER_NAME,
        )
        _tell_user("unregister", remove_args())
        return False
    if not (existing.user_scope and existing.runs(server_command(project_root))):
        logger.warning(
            "The %r registration was not removed: it is not this bridge's (%s; runs %s %s). "
            "Remove it yourself if it should go:\n    %s",
            SERVER_NAME,
            existing.scope,
            existing.command,
            existing.args,
            claude_command_line(remove_args()),
        )
        return False
    removed = _run_claude(remove_args())
    if not removed.ok:
        logger.warning("Removing the registration failed: %s.", removed.why())
        _tell_user("unregister", remove_args())
        return False
    logger.info("Removed the MCP server %r from Claude Code.", SERVER_NAME)
    return True


def listed_in_claude() -> tuple[bool | None, str]:
    """Run `claude mcp list`: (whether ``pixelorama`` is listed, or None and why not)."""
    run = _run_claude(list_args())
    if not run.ok:
        return None, run.why()
    return any(line.strip().startswith(f"{SERVER_NAME}:") for line in run.stdout.splitlines()), ""
