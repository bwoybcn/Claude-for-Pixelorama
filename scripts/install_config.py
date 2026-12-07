"""Line-based editing of Pixelorama's config.ini for the installer.

Line-based on purpose: Godot's config file holds multi-line values that configparser cannot
parse. Only the one key line is added, changed or removed; every other byte is kept.
"""

import re
from collections.abc import Callable
from pathlib import Path

from pixelorama_mcp.settings import write_atomic

__all__ = [
    "ConfigError",
    "edit_config",
    "extension_key_enabled",
    "read_config",
    "remove_extension_key",
    "set_extension_enabled",
]

SECTION = "[extensions]"
_SECTION_HEADER = re.compile(r"^\[[^\]=]+\]\s*$")


def _ends_with_newline(text: str) -> str:
    return text if text.endswith("\n") else text + "\n"


def _section_bounds(lines: list[str]) -> tuple[int, int] | None:
    """Return (header index, end index) of the [extensions] section, or None."""
    try:
        header = next(i for i, line in enumerate(lines) if line.strip() == SECTION)
    except StopIteration:
        return None
    end = next(
        (i for i in range(header + 1, len(lines)) if _SECTION_HEADER.match(lines[i])),
        len(lines),
    )
    return header, end


def _is_key(line: str, name: str) -> bool:
    return "=" in line and line.split("=", 1)[0].strip() == name


def set_extension_enabled(config_text: str, name: str, enabled: bool) -> str:
    """Return `config_text` with `[extensions] <name>=<enabled>` set.

    Args:
        config_text: Current config.ini text.
        name: Extension key under [extensions].
        enabled: Value to write.

    Returns:
        The edited config text, ending with a newline.
    """
    entry = f"{name}={'true' if enabled else 'false'}"
    if not config_text.strip():
        return f"{SECTION}\n\n{entry}\n"
    lines = config_text.split("\n")
    bounds = _section_bounds(lines)
    if bounds is None:
        return config_text.rstrip("\n") + f"\n\n{SECTION}\n\n{entry}\n"
    header, end = bounds
    for i in range(header + 1, end):
        if _is_key(lines[i], name):
            lines[i] = entry
            return _ends_with_newline("\n".join(lines))
    insert_at = header + 1
    if insert_at < len(lines) and not lines[insert_at].strip():
        insert_at += 1
    lines.insert(insert_at, entry)
    return _ends_with_newline("\n".join(lines))


def remove_extension_key(config_text: str, name: str) -> str:
    """Return `config_text` without the `[extensions] <name>=...` line (unchanged if absent)."""
    lines = config_text.split("\n")
    bounds = _section_bounds(lines)
    if bounds is None:
        return config_text
    header, end = bounds
    kept = [line for i, line in enumerate(lines) if not (header < i < end and _is_key(line, name))]
    return "\n".join(kept)


def extension_key_enabled(config_text: str, name: str) -> bool:
    """Return True if `[extensions] <name>=true` is set."""
    lines = config_text.splitlines()
    bounds = _section_bounds(lines)
    if bounds is None:
        return False
    header, end = bounds
    return any(
        _is_key(line, name) and line.split("=", 1)[1].strip().lower() == "true"
        for line in lines[header + 1 : end]
    )


class ConfigError(ValueError):
    """config.ini exists but cannot be edited safely (it is not UTF-8 text)."""


def read_config(config_path: Path) -> str:
    """Return config.ini's text, or "" when it does not exist.

    Raises:
        ConfigError: When the file is not valid UTF-8 (it is then left alone).
        OSError: When it cannot be read.
    """
    if not config_path.exists():
        return ""
    try:
        return config_path.read_bytes().decode("utf-8")
    except UnicodeDecodeError as error:
        raise ConfigError(
            f"{config_path} is not valid UTF-8 text ({error.reason} at byte {error.start}), so it "
            "was not changed. Open Pixelorama once so it rewrites the file, or fix it by hand."
        ) from error


def edit_config(config_path: Path, edit: Callable[[str], str]) -> bool:
    """Apply `edit` to config.ini's text and write it back atomically when it changed.

    A missing config.ini is treated as empty text, and created only if `edit` adds something.

    Returns:
        True if the file was written.

    Raises:
        ConfigError: When the file is not valid UTF-8.
    """
    text = read_config(config_path)
    edited = edit(text)
    if edited == text:
        return False
    write_atomic(config_path, edited.encode("utf-8"))
    return True
