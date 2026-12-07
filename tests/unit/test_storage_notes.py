"""Where the files live: doctor line, install note, and the status and launch tool fields."""

import logging
from pathlib import Path

import doctor
import install
import pytest
from conftest import call_tool
from fake_bridge import FakeBridge

from pixelorama_mcp import launch as launcher
from pixelorama_mcp import paths

STORE = Path("C:/Users/x/AppData/Local/Packages/Claude_abc/LocalCache/Roaming/pixelorama")


@pytest.fixture
def private(monkeypatch):
    monkeypatch.setattr(paths, "private_store", lambda: STORE)


@pytest.fixture
def normal(monkeypatch):
    monkeypatch.setattr(paths, "private_store", lambda: None)


def _storage(checks):
    return next(c for c in checks if c.name == "storage")


def test_doctor_notes_a_private_store_and_it_is_not_a_problem(tmp_user_dir, private, monkeypatch):
    monkeypatch.setattr(doctor, "pixelorama_process_running", lambda: False)
    check = _storage(doctor.collect())
    assert check.status == "NOTE"
    assert str(STORE) in check.detail and "private store" in check.detail
    assert "Start menu" in check.detail and "will not have the bridge" in check.detail
    assert install.main(["install", "--no-register"]) == 0
    assert install.main(["doctor"]) == 0  # the NOTE itself does not change the exit code


def test_doctor_says_ok_when_not_redirected(tmp_user_dir, normal, monkeypatch):
    monkeypatch.setattr(doctor, "pixelorama_process_running", lambda: False)
    check = _storage(doctor.collect())
    assert check.status == "OK" and check.detail == str(tmp_user_dir)


def test_install_prints_the_note_with_the_zip_location(tmp_user_dir, private, monkeypatch, caplog):
    monkeypatch.setattr(install, "pixelorama_process_running", lambda: False)
    with caplog.at_level(logging.INFO):
        assert install.main(["install", "--no-register"]) == 0
    text = caplog.text
    assert "private store" in text
    assert str(STORE / "extensions" / "ClaudeBridge.zip") in text


def test_install_is_silent_about_storage_when_not_redirected(tmp_user_dir, normal, monkeypatch, caplog):
    monkeypatch.setattr(install, "pixelorama_process_running", lambda: False)
    with caplog.at_level(logging.INFO):
        assert install.main(["install", "--no-register"]) == 0
    assert "private store" not in caplog.text


def _info(*projects):
    return {"pixelorama_version": "v1.2.4-stable", "projects": list(projects)}


def test_status_reports_normal_storage(tmp_user_dir, normal, monkeypatch):
    monkeypatch.setattr(launcher, "check_installed", lambda: None)
    out = call_tool("pixelorama_status", {})
    assert out["storage"] == "normal" and "storage_note" not in out


def test_status_reports_the_private_store_with_a_sentence(tmp_user_dir, private, monkeypatch):
    monkeypatch.setattr(launcher, "check_installed", lambda: None)
    out = call_tool("pixelorama_status", {})
    assert out["storage"] == "private_store"
    assert "private store" in out["storage_note"] and "bridge" in out["storage_note"]
    assert out["storage_note"].count(". ") == 0  # one sentence


def test_status_lists_the_unsaved_projects(tmp_user_dir, normal, monkeypatch):
    monkeypatch.setattr(launcher, "check_installed", lambda: None)
    info = _info(
        {"id": "1", "name": "saved", "has_changed": False},
        {"id": "2", "name": "work in progress", "has_changed": True},
    )
    with FakeBridge(tmp_user_dir, {"app.info": lambda _p: info}):
        out = call_tool("pixelorama_status", {})
    assert out["unsaved_projects"] == ["work in progress"]


def test_status_has_an_empty_unsaved_list_when_running_and_none_when_closed(tmp_user_dir, normal, monkeypatch):
    monkeypatch.setattr(launcher, "check_installed", lambda: None)
    with FakeBridge(tmp_user_dir, {"app.info": lambda _p: _info({"id": "1", "name": "a", "has_changed": False})}):
        assert call_tool("pixelorama_status", {})["unsaved_projects"] == []
    assert call_tool("pixelorama_status", {})["unsaved_projects"] == []


def test_launch_adds_a_sentence_only_in_the_private_store(tmp_user_dir, monkeypatch):
    monkeypatch.setattr(launcher, "start", lambda **_k: (_info(), True))
    monkeypatch.setattr(paths, "private_store", lambda: STORE)
    note = call_tool("pixelorama_launch", {})["note"]
    assert "separate" in note and "save before ending the session" in note
    monkeypatch.setattr(paths, "private_store", lambda: None)
    assert "note" not in call_tool("pixelorama_launch", {})


def test_the_launch_and_save_tools_say_to_save_before_the_session_ends():
    import anyio
    from mcp import Client

    from pixelorama_mcp import server

    async def docs():
        async with Client(server.app) as client:
            return {t.name: " ".join((t.description or "").split()) for t in (await client.list_tools()).tools}

    found = anyio.run(docs)
    for name in ("pixelorama_launch", "pixelorama_save_project"):
        assert "saved before the session ends" in found[name], name
