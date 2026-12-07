"""The installer's, doctor's and server's source holds only ASCII, so every message prints
correctly on any Windows console code page."""

from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
FILES = sorted([*(ROOT / "scripts").glob("*.py"), *(ROOT / "src" / "pixelorama_mcp").rglob("*.py")])


def test_the_files_were_found():
    assert len(FILES) > 20


@pytest.mark.parametrize("path", FILES, ids=lambda p: str(p.relative_to(ROOT)))
def test_user_facing_source_is_ascii(path: Path):
    text = path.read_text(encoding="utf-8")
    bad = [(n, line) for n, line in enumerate(text.splitlines(), 1) if not line.isascii()]
    assert not bad, f"non-ASCII characters in {path.name}: {bad[:3]}"
