"""Tests for scripts/install.py: install, uninstall and registration, against temp folders.

Every test runs with PIXELORAMA_USER_DIR pointing at a temp folder, with "is Pixelorama
running" answered by the test, and with PATH holding at most a fake `claude` that records its
arguments. The real user folder and the real `claude` are never touched.
"""

import json
import logging
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

import install
import install_register
from install_config import remove_extension_key, set_extension_enabled
from pack import PROJECT_ROOT

from pixelorama_mcp import paths
from pixelorama_mcp.errors import BridgeError

FAKE_CLAUDE = r'''
import json, os, sys
sys.stdout.reconfigure(encoding="utf-8")
args = sys.argv[1:]
with open(os.environ["FAKE_CLAUDE_LOG"], "a", encoding="utf-8") as log:
    log.write(json.dumps(args) + "\n")
if os.environ.get("FAKE_CLAUDE_FAIL"):
    print("simulated failure", file=sys.stderr)
    sys.exit(1)
if args[:2] == ["mcp", "get"]:
    path = os.environ.get("FAKE_CLAUDE_GET", "")
    if not path or not os.path.exists(path):
        print('No MCP server named "pixelorama".', file=sys.stderr)
        sys.exit(1)
    sys.stdout.write(open(path, encoding="utf-8").read())
elif args[:2] == ["mcp", "list"]:
    sys.stdout.write(open(os.environ["FAKE_CLAUDE_LIST"], encoding="utf-8").read())
'''

OURS = ["uv", "run", "--directory", str(PROJECT_ROOT), "pixelorama-mcp"]
ADD = ["mcp", "add", "--scope", "user", "pixelorama", "--", *OURS]
REMOVE = ["mcp", "remove", "--scope", "user", "pixelorama"]
GET = ["mcp", "get", "pixelorama"]


def get_output(command: str, args: str, scope: str = "User config (available in all your projects)") -> str:
    """What `claude mcp get pixelorama` prints for a stdio server."""
    return (
        f"pixelorama:\n  Scope: {scope}\n  Status: \u2713 Connected\n  Type: stdio\n"
        f"  Command: {command}\n  Args: {args}\n\n"
        'To remove this server, run: claude mcp remove "pixelorama" -s user\n'
    )


OURS_GET = get_output("uv", " ".join(OURS[1:]))


class FakeClaude:
    """A `claude.cmd` first (and only) on PATH that logs its arguments."""

    def __init__(self, folder: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        folder.mkdir()
        script = folder / "fake_claude.py"
        script.write_text(FAKE_CLAUDE, encoding="utf-8")
        (folder / "claude.cmd").write_text(f'@"{sys.executable}" "{script}" %*\r\n', encoding="utf-8")
        self.log = folder / "calls.jsonl"
        self.get_file = folder / "get.txt"
        self.list_file = folder / "list.txt"
        self.list_file.write_text("", encoding="utf-8")
        monkeypatch.setenv("PATH", str(folder))
        found = shutil.which("claude")
        assert found is not None and Path(found).parent == folder, found
        monkeypatch.setenv("FAKE_CLAUDE_LOG", str(self.log))
        monkeypatch.setenv("FAKE_CLAUDE_GET", str(self.get_file))
        monkeypatch.setenv("FAKE_CLAUDE_LIST", str(self.list_file))
        self._monkeypatch = monkeypatch

    def registered(self, text: str) -> None:
        self.get_file.write_text(text, encoding="utf-8")

    def fail(self) -> None:
        self._monkeypatch.setenv("FAKE_CLAUDE_FAIL", "1")

    def calls(self) -> list[list[str]]:
        if not self.log.exists():
            return []
        return [json.loads(line) for line in self.log.read_text(encoding="utf-8").splitlines()]


@pytest.fixture(autouse=True)
def _isolated(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture) -> None:
    """No real claude on PATH, and Pixelorama reported closed, for every test here."""
    caplog.set_level(logging.INFO)
    empty = tmp_path / "empty-path"
    empty.mkdir()
    monkeypatch.setenv("PATH", str(empty))
    # Windows would otherwise also look for `claude` in the current directory.
    monkeypatch.setenv("NoDefaultCurrentDirectoryInExePath", "1")
    assert shutil.which("claude") is None
    monkeypatch.setattr(install, "pixelorama_process_running", lambda: False)


@pytest.fixture
def claude(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> FakeClaude:
    return FakeClaude(tmp_path / "fake-claude", monkeypatch)


ORIGINAL_CONFIG = "[data]\n\nlast_palette=\"DawnBringer 32\"\n\n[extensions]\n\nOther=true\n"


def _settings(user_dir: Path) -> dict:
    return json.loads((user_dir / "claude_bridge_settings.json").read_text(encoding="utf-8"))


def _messages(caplog: pytest.LogCaptureFixture) -> str:
    return "\n".join(record.getMessage() for record in caplog.records)


# --- config.ini editing -----------------------------------------------------------------


def test_inserts_into_an_existing_extensions_section_with_other_keys():
    out = set_extension_enabled(ORIGINAL_CONFIG, "ClaudeBridge", True)
    assert out == ORIGINAL_CONFIG.replace("Other=true\n", "ClaudeBridge=true\nOther=true\n")


@pytest.mark.parametrize("text", ["[extensions]\n", "[data]\n\nx=1\n\n[extensions]\n", "[extensions]"])
def test_inserting_into_a_last_extensions_section_keeps_a_final_newline(text):
    out = set_extension_enabled(text, "ClaudeBridge", True)
    assert out.endswith("ClaudeBridge=true\n")
    assert out.count("[extensions]") == 1


def test_remove_key_takes_out_only_that_line():
    once = set_extension_enabled(ORIGINAL_CONFIG, "ClaudeBridge", True)
    assert remove_extension_key(once, "ClaudeBridge") == ORIGINAL_CONFIG
    assert remove_extension_key(ORIGINAL_CONFIG, "ClaudeBridge") == ORIGINAL_CONFIG


# --- install ----------------------------------------------------------------------------


def test_install_refuses_while_pixelorama_runs(tmp_user_dir, monkeypatch, caplog):
    monkeypatch.setattr(install, "pixelorama_process_running", lambda: True)
    (tmp_user_dir / "config.ini").write_text(ORIGINAL_CONFIG, encoding="utf-8")
    assert install.main(["install", "--no-register"]) == 1
    assert "Pixelorama is running" in _messages(caplog)
    assert sorted(p.name for p in tmp_user_dir.iterdir()) == ["config.ini"]
    assert (tmp_user_dir / "config.ini").read_text(encoding="utf-8") == ORIGINAL_CONFIG


def test_install_puts_everything_in_place_and_backs_up_config_once(tmp_user_dir):
    config = tmp_user_dir / "config.ini"
    config.write_text(ORIGINAL_CONFIG, encoding="utf-8")
    assert install.main(["install", "--no-register"]) == 0
    assert (tmp_user_dir / "extensions" / "ClaudeBridge.zip").is_file()
    assert "ClaudeBridge=true" in config.read_text(encoding="utf-8")
    backup = tmp_user_dir / "config.ini.claudebridge.bak"
    assert backup.read_text(encoding="utf-8") == ORIGINAL_CONFIG
    assert _settings(tmp_user_dir) == {"allow_eval": False}
    config.write_text(ORIGINAL_CONFIG + "\n[later]\n\nchanged=1\n", encoding="utf-8")
    assert install.main(["install", "--no-register"]) == 0
    assert backup.read_text(encoding="utf-8") == ORIGINAL_CONFIG  # never overwritten
    leftovers = [p.name for p in tmp_user_dir.iterdir() if "tmp" in p.name]
    assert leftovers == []  # the atomic writes cleaned up after themselves


def test_install_without_a_config_creates_one_and_no_backup(tmp_user_dir):
    assert install.main(["install", "--no-register"]) == 0
    text = (tmp_user_dir / "config.ini").read_text(encoding="utf-8")
    assert text == "[extensions]\n\nClaudeBridge=true\n"
    assert not (tmp_user_dir / "config.ini.claudebridge.bak").exists()


def test_install_with_allow_eval_turns_it_on_and_plain_install_turns_it_off(tmp_user_dir, caplog):
    assert install.main(["install", "--no-register", "--allow-eval"]) == 0
    assert _settings(tmp_user_dir) == {"allow_eval": True}
    assert "ON" in _messages(caplog)
    caplog.clear()
    assert install.main(["install", "--no-register"]) == 0
    assert _settings(tmp_user_dir) == {"allow_eval": False}
    assert "turned OFF" in _messages(caplog)


def test_install_registers_the_server_when_absent(tmp_user_dir, claude):
    assert install.main(["install"]) == 0
    assert claude.calls() == [GET, ADD]


def test_install_leaves_an_identical_registration_alone(tmp_user_dir, claude, caplog):
    claude.registered(OURS_GET)
    assert install.main(["install"]) == 0
    assert claude.calls() == [GET]
    assert "already registered" in _messages(caplog)


def test_install_replaces_a_registration_with_another_command(tmp_user_dir, claude):
    claude.registered(get_output("uv", "run --directory C:\\old\\place pixelorama-mcp"))
    assert install.main(["install"]) == 0
    assert claude.calls() == [GET, REMOVE, ADD]


def test_install_does_not_replace_a_server_of_that_name_in_another_scope(tmp_user_dir, claude, caplog):
    claude.registered(get_output("node", "other.js", scope="Local config (private to you in this project)"))
    assert install.main(["install"]) == 0
    assert claude.calls() == [GET]
    assert "claude mcp add --scope user pixelorama --" in _messages(caplog)


def test_install_without_claude_on_path_prints_the_command_and_succeeds(tmp_user_dir, caplog):
    assert install.main(["install"]) == 0
    text = _messages(caplog)
    assert "claude mcp add --scope user pixelorama -- uv run --directory" in text
    assert str(PROJECT_ROOT) in text and "pixelorama-mcp" in text
    assert (tmp_user_dir / "extensions" / "ClaudeBridge.zip").is_file()


def test_install_when_claude_fails_prints_the_command_and_succeeds(tmp_user_dir, claude, caplog):
    claude.fail()
    assert install.main(["install"]) == 0
    assert ADD in claude.calls()
    assert "claude mcp add --scope user pixelorama --" in _messages(caplog)


def test_install_no_register_never_runs_claude(tmp_user_dir, claude):
    assert install.main(["install", "--no-register"]) == 0
    assert claude.calls() == []


def test_install_fails_when_the_extension_part_fails(tmp_user_dir, claude, monkeypatch, caplog):
    def broken(_out_dir: Path) -> Path:
        raise FileNotFoundError("no extension sources")

    monkeypatch.setattr(install, "build_zip", broken)
    assert install.main(["install"]) == 1
    assert "no extension sources" in _messages(caplog)
    assert claude.calls() == []  # nothing registered for a broken install


def test_missing_appdata_is_a_clear_error(monkeypatch, caplog):
    monkeypatch.delenv("PIXELORAMA_USER_DIR", raising=False)
    monkeypatch.delenv("APPDATA", raising=False)
    with pytest.raises(BridgeError) as error:
        paths.user_dir()
    assert "PIXELORAMA_USER_DIR" in error.value.message
    assert install.main(["install", "--no-register"]) == 1
    assert "PIXELORAMA_USER_DIR" in _messages(caplog)


# --- uninstall --------------------------------------------------------------------------


def _installed(user_dir: Path) -> None:
    (user_dir / "config.ini").write_text(ORIGINAL_CONFIG, encoding="utf-8")
    assert install.main(["install", "--no-register", "--allow-eval"]) == 0
    (user_dir / "extensions" / "Someone else's.zip").write_bytes(b"not ours")
    (user_dir / "claude_bridge.json").write_text("{}", encoding="utf-8")  # stale discovery file


def test_uninstall_removes_only_what_install_created(tmp_user_dir, claude):
    _installed(tmp_user_dir)
    claude.registered(OURS_GET)
    assert install.main(["uninstall"]) == 0
    assert not (tmp_user_dir / "extensions" / "ClaudeBridge.zip").exists()
    assert (tmp_user_dir / "extensions" / "Someone else's.zip").read_bytes() == b"not ours"
    assert (tmp_user_dir / "config.ini").read_text(encoding="utf-8") == ORIGINAL_CONFIG
    assert (tmp_user_dir / "config.ini.claudebridge.bak").read_text(encoding="utf-8") == ORIGINAL_CONFIG
    assert not (tmp_user_dir / "claude_bridge_settings.json").exists()
    assert not (tmp_user_dir / "claude_bridge.json").exists()
    assert claude.calls() == [GET, REMOVE]


def test_uninstall_leaves_a_registration_that_is_not_ours(tmp_user_dir, claude, caplog):
    _installed(tmp_user_dir)
    claude.registered(get_output("node", "something-else.js"))
    assert install.main(["uninstall"]) == 0
    assert claude.calls() == [GET]
    assert "not removed" in _messages(caplog)


def test_uninstall_without_claude_prints_the_command(tmp_user_dir, caplog):
    _installed(tmp_user_dir)
    assert install.main(["uninstall"]) == 0
    assert "claude mcp remove --scope user pixelorama" in _messages(caplog)


def test_uninstall_refuses_while_pixelorama_runs(tmp_user_dir, monkeypatch):
    _installed(tmp_user_dir)
    monkeypatch.setattr(install, "pixelorama_process_running", lambda: True)
    assert install.main(["uninstall", "--no-register"]) == 1
    assert (tmp_user_dir / "extensions" / "ClaudeBridge.zip").exists()
    assert (tmp_user_dir / "claude_bridge_settings.json").exists()


def test_uninstall_on_an_empty_folder_changes_nothing(tmp_user_dir, claude):
    assert install.main(["uninstall", "--no-register"]) == 0
    assert list(tmp_user_dir.iterdir()) == []
    assert claude.calls() == []


def test_printed_command_lines_quote_arguments_with_spaces():
    assert install.claude_command_line(["mcp", "add", "--", "a b"]) == 'claude mcp add -- "a b"'


# --- process check failures, refusals and leftovers -------------------------------------


def test_install_refuses_when_it_cannot_tell_whether_pixelorama_runs(tmp_user_dir, monkeypatch, caplog):
    def cannot_tell() -> bool:
        raise BridgeError("INTERNAL", "Could not check whether Pixelorama is running (tasklist: boom).")

    monkeypatch.setattr(install, "pixelorama_process_running", cannot_tell)
    assert install.main(["install", "--no-register"]) == 1
    assert install.main(["uninstall", "--no-register"]) == 1
    assert "Could not check whether Pixelorama is running" in _messages(caplog)
    assert list(tmp_user_dir.iterdir()) == []


BAD_CONFIG = b"[data]\nname=\xff\xfe\n"


def test_a_config_that_is_not_utf8_stops_install_before_anything_changes(tmp_user_dir, caplog):
    config = tmp_user_dir / "config.ini"
    config.write_bytes(BAD_CONFIG)
    assert install.main(["install", "--no-register"]) == 1
    assert "not valid UTF-8" in _messages(caplog) and "Traceback" not in _messages(caplog)
    assert sorted(p.name for p in tmp_user_dir.iterdir()) == ["config.ini"]
    assert config.read_bytes() == BAD_CONFIG
    assert install.main(["uninstall", "--no-register"]) == 1


def test_uninstall_removes_this_projects_temp_leftovers_only(tmp_user_dir):
    _installed(tmp_user_dir)
    ours = [
        tmp_user_dir / "claude_bridge.json.tmp",
        tmp_user_dir / "extensions" / "ClaudeBridge.zip.1234.tmp",
        tmp_user_dir / "config.ini.99.tmp",
        tmp_user_dir / "claude_bridge_settings.json.5.tmp",
    ]
    theirs = [
        tmp_user_dir / "extensions" / "Other.zip.1234.tmp",
        tmp_user_dir / "config.ini.backup.tmp",
        tmp_user_dir / "notes.tmp",
    ]
    for path in ours + theirs:
        path.write_bytes(b"x")
    assert install.main(["uninstall", "--no-register"]) == 0
    assert [p for p in ours if p.exists()] == []
    assert all(p.exists() for p in theirs)


def test_uninstall_does_not_claim_absence_when_claude_mcp_get_fails(tmp_user_dir, claude, caplog):
    _installed(tmp_user_dir)
    claude.fail()
    assert install.main(["uninstall"]) == 0
    text = _messages(caplog)
    assert claude.calls() == [GET]
    assert "No MCP server named" not in text
    assert "Could not determine whether" in text
    assert "claude mcp remove --scope user pixelorama" in text


@pytest.mark.parametrize(
    ("raised", "said"),
    [
        (subprocess.TimeoutExpired(["claude"], 120), "did not finish within"),
        (PermissionError("access denied"), "could not be started"),
    ],
)
def test_claude_that_times_out_or_cannot_start_is_reported_as_such(tmp_user_dir, claude, monkeypatch, caplog, raised, said):
    def broken(*_args, **_kwargs):
        raise raised

    monkeypatch.setattr(install_register.subprocess, "run", broken)
    assert install.main(["install"]) == 0
    text = _messages(caplog)
    assert said in text and "not found on PATH" not in text
    assert "claude mcp add --scope user pixelorama --" in text
