"""Build dist/ClaudeBridge.zip, the Pixelorama extension package.

Pixelorama loads every .zip in its extensions folder as a resource pack, so the
zip mirrors `res://`: it holds `src/Extensions/ClaudeBridge/...` with forward
slashes.

Usage: uv run python scripts/pack.py [out_dir]
"""

import logging
import sys
import zipfile
from pathlib import Path

logger = logging.getLogger(__name__)

PROJECT_ROOT = Path(__file__).resolve().parent.parent
EXTENSION_ROOT = PROJECT_ROOT / "extension"
EXTENSION_DIR = EXTENSION_ROOT / "src" / "Extensions" / "ClaudeBridge"
ZIP_NAME = "ClaudeBridge.zip"
PACKED_SUFFIXES = frozenset({".gd", ".tscn", ".json"})
# Fixed timestamp so identical sources give an identical zip.
FIXED_DATE_TIME = (2026, 1, 1, 0, 0, 0)


def _packed_files() -> list[Path]:
    """Return the extension source files to pack, in a stable order."""
    return sorted(
        p for p in EXTENSION_DIR.rglob("*") if p.is_file() and p.suffix in PACKED_SUFFIXES
    )


def build_zip(out_dir: Path) -> Path:
    """Write ClaudeBridge.zip into `out_dir` and return its path.

    Args:
        out_dir: Folder to write into; created if missing.

    Returns:
        Path of the written zip.

    Raises:
        FileNotFoundError: When the extension sources are missing.
    """
    files = _packed_files()
    if not files:
        raise FileNotFoundError(f"No extension sources under {EXTENSION_DIR}")
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / ZIP_NAME
    with zipfile.ZipFile(out_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for path in files:
            info = zipfile.ZipInfo(path.relative_to(EXTENSION_ROOT).as_posix(), FIXED_DATE_TIME)
            info.compress_type = zipfile.ZIP_DEFLATED
            zf.writestr(info, path.read_bytes())
    return out_path


def main(argv: list[str]) -> int:
    """Build the zip into argv[0] or dist/ and log where it went."""
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    out_dir = Path(argv[0]) if argv else PROJECT_ROOT / "dist"
    logger.info("Wrote %s", build_zip(out_dir))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
