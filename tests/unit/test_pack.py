"""Tests for scripts/pack.py: the extension zip layout Pixelorama expects."""

import json
import zipfile
from pathlib import Path

from pack import build_zip


def test_zip_layout(tmp_path: Path) -> None:
    """The zip holds src/Extensions/ClaudeBridge/ with a valid extension.json."""
    z = zipfile.ZipFile(build_zip(tmp_path))
    names = set(z.namelist())
    assert "src/Extensions/ClaudeBridge/extension.json" in names
    assert "src/Extensions/ClaudeBridge/Main.tscn" in names
    assert all("\\" not in n for n in names)
    meta = json.loads(z.read("src/Extensions/ClaudeBridge/extension.json"))
    assert meta["name"] == "ClaudeBridge"
    assert meta["nodes"] == ["Main.tscn"]
    assert 10 in meta["supported_api_versions"]
