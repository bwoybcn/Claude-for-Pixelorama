"""Tests for the line-based config.ini editor in scripts/install.py."""

from install import set_extension_enabled

# The real Pixelorama config.ini text, including the multi-line `pencil={ ... }`
# value under [left_tool] that configparser cannot read.
SAMPLE = """[data]

last_palette="DawnBringer 32"

[timeline]

cel_size=40
onion_skinning_opacity=0.6
past_above_canvas=true
future_above_canvas=true

[left_tool]

pencil={
"brush_density": 100,
"brush_index": 0,
"brush_interpolate": 0,
"brush_size": 1,
"brush_type": 0,
"fill_inside": false,
"overwrite": false,
"spacing": Vector2i(0, 0),
"spacing_mode": false
}
color=Color(0, 0, 0, 1)

[color_picker]

color_mode=0
picker_shape=0

[right_tool]

color=Color(1, 1, 1, 1)

[preferences]

startup=true
"""


def test_adds_section_when_missing() -> None:
    """A config without [extensions] gains the section at the end, unchanged above."""
    out = set_extension_enabled(SAMPLE, "ClaudeBridge", True)
    assert out.startswith(SAMPLE.rstrip("\n"))
    assert "[extensions]\n\nClaudeBridge=true\n" in out


def test_updates_existing_key_only() -> None:
    """Toggling an existing key changes that one line and nothing else."""
    once = set_extension_enabled(SAMPLE, "ClaudeBridge", True)
    off = set_extension_enabled(once, "ClaudeBridge", False)
    assert "ClaudeBridge=false" in off and "ClaudeBridge=true" not in off
    assert off.replace("ClaudeBridge=false", "ClaudeBridge=true") == once
