"""Tests for `scripts/install.py doctor`: read-only checks against a temp user folder."""

import logging
import os
import zipfile
from pathlib import Path

import doctor
import install
import pytest
from fake_bridge import FakeBridge
from test_install import FakeClaude

from pixelorama_mcp.errors import BridgeError


@pytest.fixture(autouse=True)
def _isolated(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture) -> Path:
    """Pixelorama closed, no real claude on PATH, and a stand-in executable file."""
    caplog.set_level(logging.INFO)
    empty = tmp_path / "empty-path"
    empty.mkdir()
    monkeypatch.setenv("PATH", str(empty))
    monkeypatch.setenv("NoDefaultCurrentDirectoryInExePath", "1")
    monkeypatch.setattr(install, "pixelorama_process_running", lambda: False)
    monkeypatch.setattr(doctor, "pixelorama_process_running", lambda: False)
    exe = tmp_path / "Pixelorama.exe"
    exe.write_bytes(b"stand-in")
    monkeypatch.setenv("PIXELORAMA_EXE", str(exe))
    return exe


def _by_name(checks: list[doctor.Check]) -> dict[str, doctor.Check]:
    return {check.name: check for check in checks}


def _snapshot(folder: Path) -> dict[str, bytes]:
    return {str(p.relative_to(folder)): p.read_bytes() for p in folder.rglob("*") if p.is_file()}


def test_an_empty_user_folder_names_each_missing_piece(tmp_user_dir, monkeypatch):
    monkeypatch.setenv("PIXELORAMA_EXE", str(tmp_user_dir / "missing.exe"))
    checks = _by_name(doctor.collect())
    for name in ("executable", "extension zip", "config key"):
        assert checks[name].status == "PROBLEM", name
    assert "missing.exe" in checks["executable"].detail
    assert "install" in checks["extension zip"].detail
    assert checks["bridge"].status == "SKIP"
    assert checks["MCP registration"].status == "SKIP"
    assert "claude mcp list" in checks["MCP registration"].detail
    assert install.main(["doctor"]) == 1


def test_a_fresh_install_has_no_problems_and_doctor_writes_nothing(tmp_user_dir):
    assert install.main(["install", "--no-register"]) == 0
    before = _snapshot(tmp_user_dir)
    checks = doctor.collect()
    assert [c for c in checks if c.status == "PROBLEM"] == []
    assert _by_name(checks)["installed zip up to date"].status == "OK"
    assert "off" in _by_name(checks)["run-GDScript"].detail
    assert install.main(["doctor"]) == 0
    assert _snapshot(tmp_user_dir) == before


def test_a_quarantined_zip_says_to_install_again(tmp_user_dir):
    assert install.main(["install", "--no-register"]) == 0
    quarantine = tmp_user_dir / "give_in_bug_report"
    quarantine.mkdir()
    (tmp_user_dir / "extensions" / "ClaudeBridge.zip").rename(quarantine / "ClaudeBridge.zip")
    check = _by_name(doctor.collect())["extension zip"]
    assert check.status == "PROBLEM"
    assert "give_in_bug_report" in check.detail and "install" in check.detail


def test_a_stale_installed_zip_is_reported(tmp_user_dir):
    assert install.main(["install", "--no-register"]) == 0
    installed = tmp_user_dir / "extensions" / "ClaudeBridge.zip"
    with zipfile.ZipFile(installed, "a") as archive:  # an older build: one more file
        archive.writestr("src/Extensions/ClaudeBridge/old.gd", "extends RefCounted\n")
    check = _by_name(doctor.collect())["installed zip up to date"]
    assert check.status == "PROBLEM" and "differs" in check.detail and "install" in check.detail
    installed.write_bytes(b"PK not a zip")
    check = _by_name(doctor.collect())["installed zip up to date"]
    assert check.status == "PROBLEM" and "could not compare" in check.detail


def test_a_disabled_config_key_is_reported(tmp_user_dir):
    assert install.main(["install", "--no-register"]) == 0
    config = tmp_user_dir / "config.ini"
    config.write_text(config.read_text().replace("ClaudeBridge=true", "ClaudeBridge=false"))
    assert _by_name(doctor.collect())["config key"].status == "PROBLEM"


def test_a_stale_running_marker_without_pixelorama_is_explained(tmp_user_dir):
    (tmp_user_dir / ".running").write_text("")
    check = _by_name(doctor.collect())["crash marker"]
    # Not a fault to fix: deleting the marker would suppress Pixelorama's restore offer.
    assert check.status == "NOTE"
    assert "Do not delete it" in check.detail and "crash" in check.detail
    assert "restore a previous session" in check.detail and "Help > Restore Backup" in check.detail
    assert "stays installed and enabled" in check.detail
    assert check.detail.isascii()


def test_a_leftover_pytest_backup_is_explained(tmp_user_dir):
    (tmp_user_dir / "config.ini.pytest-backup").write_text("[data]\n")
    check = _by_name(doctor.collect())["test backup"]
    assert check.status == "PROBLEM" and "interrupted" in check.detail


def test_eval_setting_is_shown(tmp_user_dir):
    assert install.main(["install", "--no-register", "--allow-eval"]) == 0
    check = _by_name(doctor.collect())["run-GDScript"]
    assert check.status == "NOTE"
    assert "arbitrary code" in check.detail and "scripts/install.py install" in check.detail
    assert install.main(["doctor"]) == 0  # a note is not a problem


@pytest.mark.parametrize(("listing", "status"), [("pixelorama: uv run ... - Connected\n", "OK"), ("other: x\n", "PROBLEM")])
def test_check_registration_runs_claude_mcp_list(tmp_user_dir, tmp_path, monkeypatch, listing, status):
    claude = FakeClaude(tmp_path / "fake-claude", monkeypatch)
    claude.list_file.write_text(listing, encoding="utf-8")
    assert _by_name(doctor.collect())["MCP registration"].status == "SKIP"
    assert claude.calls() == []  # never runs claude unless asked
    assert _by_name(doctor.collect(check_registration=True))["MCP registration"].status == status
    assert claude.calls() == [["mcp", "list"]]


@pytest.mark.parametrize(("version", "status"), [("v1.2.4-stable", "OK"), ("v1.3.0-stable", "PROBLEM")])
def test_a_running_pixelorama_is_asked_through_the_bridge(tmp_user_dir, monkeypatch, version, status):
    assert install.main(["install", "--no-register"]) == 0
    monkeypatch.setattr(doctor, "pixelorama_process_running", lambda: True)
    (tmp_user_dir / ".running").write_text("")  # a live instance keeps one; not a problem then
    info = {"pixelorama_version": version, "projects": [], "eval_enabled": False}
    with FakeBridge(tmp_user_dir, {"app.info": lambda _p: info}):
        checks = _by_name(doctor.collect())
    assert checks["bridge"].status == "OK"
    assert checks["version"].status == status
    assert checks["crash marker"].status == "OK"


def test_a_running_pixelorama_without_a_bridge_is_a_problem(tmp_user_dir, monkeypatch):
    monkeypatch.setattr(doctor, "pixelorama_process_running", lambda: True)
    checks = _by_name(doctor.collect())
    assert checks["bridge"].status == "PROBLEM"
    assert checks["version"].status == "SKIP"


def test_doctor_output_has_one_line_per_check(tmp_user_dir, caplog):
    install.main(["doctor"])
    lines = [r.getMessage() for r in caplog.records if r.getMessage().split(" ")[0] in {"OK", "NOTE", "PROBLEM", "SKIP"}]
    assert len(lines) == len(doctor.collect())
    assert all(os.linesep not in line and "\n" not in line for line in lines)


def test_a_leftover_eval_settings_backup_is_a_problem(tmp_user_dir):
    (tmp_user_dir / "claude_bridge_settings.json.pytest-backup").write_text('{"allow_eval": false}')
    check = _by_name(doctor.collect())["eval test backup"]
    assert check.status == "PROBLEM" and "interrupted" in check.detail and "ON" in check.detail
    assert install.main(["doctor"]) == 1


def test_a_config_that_is_not_utf8_is_a_clear_problem_line(tmp_user_dir):
    (tmp_user_dir / "config.ini").write_bytes(b"\xff\xfe[extensions]\n")
    check = _by_name(doctor.collect())["config key"]
    assert check.status == "PROBLEM" and "not valid UTF-8" in check.detail


def test_when_the_process_check_fails_doctor_says_so(tmp_user_dir, monkeypatch):
    def cannot_tell() -> bool:
        raise BridgeError("INTERNAL", "Could not check whether Pixelorama is running (tasklist: boom).")

    monkeypatch.setattr(doctor, "pixelorama_process_running", cannot_tell)
    (tmp_user_dir / ".running").write_text("")
    checks = _by_name(doctor.collect())
    assert checks["process check"].status == "PROBLEM" and "tasklist" in checks["process check"].detail
    assert checks["crash marker"].status == "SKIP" and checks["bridge"].status == "SKIP"


def test_check_registration_says_why_claude_could_not_run(tmp_user_dir):
    check = _by_name(doctor.collect(check_registration=True))["MCP registration"]
    assert check.status == "PROBLEM" and "not found on PATH" in check.detail
