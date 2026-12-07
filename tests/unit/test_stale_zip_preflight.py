"""The integration preflight refuses to test an installed zip that is not the current source."""

import zipfile
from pathlib import Path

import doctor
import install
import pytest


@pytest.fixture(autouse=True)
def _closed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(install, "pixelorama_process_running", lambda: False)
    exe = tmp_path / "Pixelorama.exe"
    exe.write_bytes(b"stand-in")
    monkeypatch.setenv("PIXELORAMA_EXE", str(exe))


def test_a_fresh_install_passes(tmp_user_dir):
    assert install.main(["install", "--no-register"]) == 0
    assert doctor.stale_zip_problem() is None


def test_an_installed_zip_that_differs_from_the_source_is_refused(tmp_user_dir):
    assert install.main(["install", "--no-register"]) == 0
    installed = tmp_user_dir / "extensions" / "ClaudeBridge.zip"
    with zipfile.ZipFile(installed, "a") as archive:
        archive.writestr("src/Extensions/ClaudeBridge/extra.gd", "extends RefCounted\n")
    problem = doctor.stale_zip_problem()
    assert problem is not None
    assert "uv run python scripts/install.py install --no-register" in problem
    assert "Pixelorama closed" in problem and "not the current source" in problem


def test_a_missing_zip_is_refused(tmp_user_dir):
    problem = doctor.stale_zip_problem()
    assert problem is not None and "install" in problem
