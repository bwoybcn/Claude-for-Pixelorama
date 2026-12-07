"""Palette commands against the real Pixelorama. Only project palettes are ever created here:
a global palette would be a file in the user's own palette folder."""

from pathlib import Path

import pytest

from pixelorama_mcp import paths
from pixelorama_mcp.client import BridgeClient
from pixelorama_mcp.errors import BridgeError

pytestmark = pytest.mark.integration

FOUR = ["#ff0000", "#00FF00", "#00f", "#11223344"]
FOUR_WIRE = ["#ff0000ff", "#00ff00ff", "#0000ffff", "#11223344"]


def palette_folder_state() -> dict[str, tuple[int, int]]:
    """Every file under the user's palette folder with its size and modification time."""
    folder = paths.user_dir() / "Palettes"
    if not folder.is_dir():
        return {}
    return {
        str(p.relative_to(folder)): (p.stat().st_size, p.stat().st_mtime_ns)
        for p in folder.rglob("*")
        if p.is_file()
    }


def listed(bridge: BridgeClient) -> dict[str, dict]:
    return {p["name"]: p for p in bridge.call("palette.list")["palettes"]}


def code_of(bridge: BridgeClient, method: str, params: dict) -> BridgeError:
    with pytest.raises(BridgeError) as error:
        bridge.call(method, params)
    return error.value


def test_project_palette_create_get_list_and_undo(bridge, fresh_project):
    files_before = palette_folder_state()
    previous = bridge.call("palette.list")["current"]
    created = bridge.call("palette.create", {"name": "pytest four", "colors": FOUR})
    expected = {
        "name": "pytest four",
        "width": 4,
        "height": 1,
        "scope": "project",
        "colors": [{"index": i, "color": c} for i, c in enumerate(FOUR_WIRE)],
    }
    assert created == {**expected, "selected": True}
    assert bridge.call("palette.get", {"name": "pytest four"}) == expected
    assert bridge.call("palette.get") == expected  # created palettes are selected by default
    assert listed(bridge)["pytest four"] == {"name": "pytest four", "count": 4, "scope": "project"}
    assert bridge.call("palette.list")["current"] == "pytest four"
    assert bridge.call("project.describe")["palette"] == {"name": "pytest four", "count": 4}
    assert palette_folder_state() == files_before

    assert bridge.call("history.undo")["undone"] == "Claude: add palette"
    assert "pytest four" not in listed(bridge)
    assert bridge.call("palette.list")["current"] == previous
    assert bridge.call("history.redo")["redone"] == "Claude: add palette"
    assert bridge.call("palette.get", {"name": "pytest four"}) == expected
    assert bridge.call("palette.list")["current"] == "pytest four"
    assert palette_folder_state() == files_before


def test_width_and_height(bridge, fresh_project):
    colors = [f"#0000{i:02x}" for i in range(10)]
    made = bridge.call("palette.create", {"name": "pytest ten", "colors": colors})
    assert (made["width"], made["height"]) == (8, 2)
    made = bridge.call("palette.create", {"name": "pytest ten b", "colors": colors, "width": 3})
    assert (made["width"], made["height"]) == (3, 4)
    assert [c["index"] for c in made["colors"]] == list(range(10))


def test_select_false_keeps_the_current_palette_and_select_is_not_a_step(bridge, fresh_project):
    bridge.call("palette.create", {"name": "pytest a", "colors": ["#000"]})
    made = bridge.call("palette.create", {"name": "pytest b", "colors": ["#fff"], "select": False})
    assert made["selected"] is False
    assert bridge.call("palette.list")["current"] == "pytest a"
    assert bridge.call("palette.select", {"name": "pytest b"})["name"] == "pytest b"
    assert bridge.call("palette.list")["current"] == "pytest b"
    assert bridge.call("palette.select", {"name": "pytest b"})["name"] == "pytest b"
    # The last step is still the creation of b: selecting made none.
    assert bridge.call("history.undo")["undone"] == "Claude: add palette"
    assert "pytest b" not in listed(bridge)


@pytest.mark.parametrize(
    ("params", "needle"),
    [
        ({"name": "pytest x", "colors": ["#12345"]}, "#12345"),
        ({"name": "pytest x", "colors": ["#000", "red"]}, "Colour 1"),
        ({"name": "pytest x", "colors": ["#0000"]}, "Colour 0"),
        ({"name": "pytest x", "colors": [7]}, "Colour 0"),
        ({"name": "pytest x", "colors": []}, "1 to 256"),
        ({"name": "pytest x", "colors": ["#000"] * 257}, "1 to 256"),
        ({"name": "pytest x", "colors": ["#000"], "width": 0}, "width"),
        ({"name": "pytest x", "colors": ["#000"], "width": 65}, "width"),
        ({"name": "  ", "colors": ["#000"]}, "name"),
        ({"name": "a/b", "colors": ["#000"]}, "name"),
        ({"name": "pytest copy", "colors": ["#000"]}, "copy"),
        ({"name": "pytest x", "colors": ["#000"], "scope": "user"}, "scope"),
        ({"name": "pytest x", "colors": ["#000"], "select": "yes"}, "select"),
    ],
)
def test_bad_palettes_are_refused_without_a_step(bridge, fresh_project, params, needle):
    error = code_of(bridge, "palette.create", params)
    assert error.code == "BAD_PARAMS" and needle in error.message
    assert bridge.call("history.undo")["undone"] is None


def test_names_must_be_new_and_known(bridge, fresh_project):
    bridge.call("palette.create", {"name": "pytest taken", "colors": ["#000"]})
    error = code_of(bridge, "palette.create", {"name": "pytest taken", "colors": ["#fff"]})
    assert error.code == "BAD_PARAMS" and "already exists" in error.message
    for method in ("palette.get", "palette.select"):
        error = code_of(bridge, method, {"name": "pytest nowhere"})
        assert error.code == "BAD_PARAMS" and "pytest nowhere" in error.message
    assert code_of(bridge, "palette.select", {}).code == "BAD_PARAMS"


def test_global_palettes_are_listed_and_selectable(bridge, fresh_project):
    globals_ = [p for p in bridge.call("palette.list")["palettes"] if p["scope"] == "global"]
    assert globals_, "Pixelorama ships global palettes"
    first = globals_[0]["name"]
    got = bridge.call("palette.select", {"name": first})
    assert got["scope"] == "global" and got["name"] == first
    assert len(got["colors"]) == globals_[0]["count"]


def test_saving_a_project_palette_writes_nothing_to_the_palette_folder(
    bridge, fresh_project, tmp_path: Path
):
    """Saving a project with a project palette writes the .pxo only, nothing in Palettes."""
    before = palette_folder_state()
    bridge.call("palette.create", {"name": "pytest saved", "colors": FOUR})
    bridge.call("project.save", {"path": str(tmp_path / "pal.pxo")})
    assert palette_folder_state() == before
