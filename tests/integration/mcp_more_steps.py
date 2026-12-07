"""More steps of the MCP end-to-end run: the frame, layer, palette, fill/erase/paste,
switch and project_id tools, each called through MCP against the real Pixelorama with checks
on what it did, so a parameter name that drifts between tool and extension fails a test."""

from pathlib import Path

from PIL import Image

from mcp_driver import Driver

__all__ = ["frames_and_layers", "palettes_and_pixels", "projects_and_ids"]


async def frames_and_layers(mcp: Driver) -> str:
    """Frame and layer tools on a new 8x8 project; returns its id."""
    created = await mcp.data("pixelorama_new_project", width=8, height=8, name="mcp_more")
    pid = created["id"]
    await mcp.data("pixelorama_add_frame", project_id=pid)
    await mcp.data("pixelorama_add_frame", project_id=pid)
    timed = await mcp.data("pixelorama_set_frame_duration", frame=0, duration=2.0, project_id=pid)
    assert [f["duration"] for f in timed["frames"]] == [2.0, 1.0, 1.0], timed
    copied = await mcp.data("pixelorama_duplicate_frame", frame=0)
    assert copied["index"] == 1 and [f["duration"] for f in copied["frames"]] == [2.0, 2.0, 1.0, 1.0], copied
    moved = await mcp.data("pixelorama_move_frame", frame=1, to=3)
    assert moved["index"] == 3 and [f["duration"] for f in moved["frames"]] == [2.0, 1.0, 1.0, 2.0], moved
    removed = await mcp.data("pixelorama_remove_frame", frames=[3])
    assert removed["removed"] == [3] and len(removed["frames"]) == 3, removed

    await mcp.data("pixelorama_add_layer", name="Top")
    updated = await mcp.data("pixelorama_update_layer", layer=1, name="Renamed", opacity=0.5, visible=False)
    entry = updated["layers"][1]
    assert (entry["name"], entry["opacity"], entry["visible"]) == ("Renamed", 0.5, False), updated
    moved_layer = await mcp.data("pixelorama_move_layer", layer=1, to=0)
    assert moved_layer["index"] == 0 and moved_layer["layers"][0]["name"] == "Renamed", moved_layer
    gone = await mcp.data("pixelorama_remove_layer", layer=0)
    assert [layer["name"] for layer in gone["layers"]] != ["Renamed"] and len(gone["layers"]) == 1, gone
    selected = await mcp.data("pixelorama_select_cel", frame=2, layer=0, project_id=pid)
    assert (selected["current_frame"], selected["current_layer"]) == (2, 0), selected
    assert len(selected["frames"]) == 3 and len(selected["layers"]) == 1, selected
    return pid


async def palettes_and_pixels(mcp: Driver, folder: Path, pid: str) -> None:
    """Fill, erase, paste and the palette and colour-mode tools on the project ``pid``."""
    filled = await mcp.says("pixelorama_fill", x=0, y=0, color="#123456", frame=0, layer=0, project_id=pid)
    assert "64 pixels changed" in filled, filled
    erased = await mcp.says("pixelorama_erase", region=[0, 0, 2, 2], frame=0, layer=0)
    assert "4 pixels changed" in erased, erased
    png = folder / "dot.png"
    Image.new("RGBA", (2, 2), (255, 255, 0, 255)).save(png)
    pasted = await mcp.says("pixelorama_paste_image", path=str(png), x=6, y=6, frame=0, layer=0)
    assert "4 pixels changed" in pasted, pasted
    back = await mcp.data("pixelorama_read_pixels", frame=0, layer=0, project_id=pid)
    legend = {v: k for k, v in back["legend"].items()}
    assert back["rows"][0][:3] == "..{}".format(legend["#123456ff"]), back
    assert back["rows"][7][7] == legend["#ffff00ff"], back

    listed = await mcp.data("pixelorama_list_palettes", project_id=pid)
    assert listed["palettes"] and all(p["scope"] in ("global", "project") for p in listed["palettes"]), listed
    made = await mcp.data("pixelorama_set_palette", name="mcp palette", colors=["#000000", "#ffffff"])
    assert made["created"] is True and made["scope"] == "project", made
    read = await mcp.data("pixelorama_get_palette", name="mcp palette", project_id=pid)
    assert [c["color"] for c in read["colors"]][:2] == ["#000000ff", "#ffffffff"], read
    indexed = await mcp.data("pixelorama_set_color_mode", mode="indexed", project_id=pid)
    assert indexed["color_mode"] == "indexed", indexed
    rgba = await mcp.data("pixelorama_set_color_mode", mode="rgba")
    assert rgba["color_mode"] == "rgba", rgba


async def projects_and_ids(mcp: Driver, pid: str) -> None:
    """switch_project by id and index, the wrong-project guard, and closing by id."""
    status = await mcp.data("pixelorama_status")
    others = [p for p in status["info"]["projects"] if p["id"] != pid]
    assert others, status
    other = others[0]
    switched = await mcp.data("pixelorama_switch_project", project_id=other["id"])
    assert switched["id"] == other["id"]
    refused = await mcp.error("pixelorama_draw_pixels", rows=["#"], legend={"#": "#ff0000"}, project_id=pid)
    assert refused.startswith("NOT_CURRENT_PROJECT"), refused
    index = next(p["index"] for p in status["info"]["projects"] if p["id"] == pid)
    back = await mcp.data("pixelorama_switch_project", index=index)
    assert back["id"] == pid
    closed = await mcp.data("pixelorama_close_project", discard_unsaved=True, project_id=pid)
    assert closed["closed"] == pid
