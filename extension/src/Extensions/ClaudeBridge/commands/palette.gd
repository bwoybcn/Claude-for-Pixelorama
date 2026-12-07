extends RefCounted
## Palette commands: palette.list and palette.get (read only), palette.select, palette.create;
## and project.set_color_mode, which needs the current palette.
##
## Palettes are global (files in the user's palette folder, Palettes.palettes) or project
## palettes (stored in the project and saved inside its .pxo, Project.palettes). One palette
## is current for the whole app (Palettes.current_palette). In an indexed project every pixel
## is an index into the current palette, so selecting or creating (and selecting) a palette
## recolours indexed projects by index, as choosing one in the palette panel does.
##
## Creating a project palette is one undo step, as Palettes.create_new_palette makes it;
## selecting a palette is not, as in the palette panel. A global palette is written to the
## user's palette folder and is not an undo step, as in the app. Changing the colour mode is
## one undo step built as TopMenuContainer._color_mode_submenu_id_pressed builds it.

const Util := preload("res://src/Extensions/ClaudeBridge/util.gd")
const SCOPES := ["project", "global"]
const MODES := ["rgba", "indexed"]
const MAX_COLORS := 256
const MAX_WIDTH := 64
const DEFAULT_WIDTH := 8
const MAX_NAME_LENGTH := 100
## TopMenuContainer.ColorModes.
const MENU_RGBA := 0
const MENU_INDEXED := 1

var _util: Util


func register(handlers: Dictionary, util: RefCounted) -> void:
	_util = util as Util
	handlers["palette.list"] = _list
	handlers["palette.get"] = _get
	handlers["palette.select"] = _select
	handlers["palette.create"] = _create
	handlers["project.set_color_mode"] = _set_color_mode


## {} -> {current: name|null, palettes: [{name, count, scope}]}: global palettes first.
func _list(params: Dictionary) -> Dictionary:
	var project: Variant = _util.resolve_project(params)
	if _util.is_fail(project):
		return project
	var listed := []
	for name: String in Palettes.palettes:
		listed.append({"name": name, "count": Palettes.palettes[name].colors.size(), "scope": "global"})
	for name: String in project.palettes:
		listed.append({"name": name, "count": project.palettes[name].colors.size(), "scope": "project"})
	var current: Palette = Palettes.current_palette
	return _util.ok({"current": current.name if is_instance_valid(current) else null, "palettes": listed})


## {name?} -> {name, width, height, scope, colors: [{index, color}]} (default: the current one).
func _get(params: Dictionary) -> Dictionary:
	var project: Variant = _util.resolve_project(params)
	if _util.is_fail(project):
		return project
	var palette: Variant = _named_or_current(project, params)
	if _util.is_fail(palette):
		return palette
	return _util.ok(_describe(palette))


## {name} -> as palette.get. Makes that palette current, as choosing it in the palette panel
## does (Palettes.select_palette); not an undo step. Already current: nothing happens.
func _select(params: Dictionary) -> Dictionary:
	var project: Variant = _util.editable_project(params)
	if _util.is_fail(project):
		return project
	if params.get("name", null) == null:
		return _util.fail("BAD_PARAMS", "'name' is required: the palette to select (see palette.list).")
	var palette: Variant = _named_or_current(project, params)
	if _util.is_fail(palette):
		return palette
	if palette != Palettes.current_palette:
		Palettes.select_palette(palette.name)
	return _util.ok(_describe(palette))


## {name, colors: [hex], width?: 1..64, scope?: "project"|"global", select?: true} -> as
## palette.get plus `selected`. A project palette mirrors Palettes.create_new_palette (EMPTY preset, project
## type): one step "Claude: add palette" through Palettes.undo_redo_add_palette. A global one
## mirrors the global branch of undo_redo_add_palette, writing the file itself so that a
## failure is an IO_ERROR instead of Pixelorama's error popup.
func _create(params: Dictionary) -> Dictionary:
	var project: Variant = _util.editable_project(params)
	if _util.is_fail(project):
		return project
	var name: Variant = _new_name(project, params.get("name", null))
	if _util.is_fail(name):
		return name
	var colors: Variant = _colors_param(params.get("colors", null))
	if _util.is_fail(colors):
		return colors
	var count: int = colors.size()
	var width: Variant = params.get("width", null)
	width = mini(DEFAULT_WIDTH, count) if width == null else _util.as_int(width)
	if width == null or width < 1 or width > MAX_WIDTH:
		return _util.fail("BAD_PARAMS", "'width' must be a whole number from 1 to %d." % MAX_WIDTH)
	var scope: Variant = params.get("scope", null)
	if scope == null:
		scope = "project"
	if typeof(scope) != TYPE_STRING or not SCOPES.has(scope):
		return _util.fail("BAD_PARAMS", "'scope' must be \"project\" or \"global\".")
	var select: Variant = _util.bool_param(params, "select", true)
	if _util.is_fail(select):
		return select
	var palette := Palette.new(name, width, ceili(count / float(width)))
	for i in count:
		palette.colors[i] = Palette.PaletteColor.new(colors[i], i)
	var previous: Palette = Palettes.current_palette
	if scope == "global":
		var saved: Variant = _add_global(palette)
		if saved != null:
			return saved
		if not select and is_instance_valid(previous):
			Palettes.select_palette(previous.name)
		return _util.ok(_created(palette))
	project.undo_redo.create_action("Claude: add palette")
	Palettes.undo_redo_add_palette(palette, false)
	if not select and is_instance_valid(previous):
		project.undo_redo.add_do_method(Palettes.select_palette.bind(previous.name))
	project.undo_redo.add_do_method(Global.undo_or_redo.bind(false))
	project.undo_redo.add_undo_method(Global.undo_or_redo.bind(true))
	project.undo_redo.commit_action()
	return _util.ok(_created(palette))


## palette.create's reply: the palette plus `selected`, whether it is current now. With no
## palette current before, Pixelorama makes the added palette current even when `select` is
## false (adding a palette always sets Palettes.current_palette, and there is nothing to go
## back to), so `selected` can be true then.
func _created(palette: Palette) -> Dictionary:
	var reply := _describe(palette)
	reply["selected"] = Palettes.current_palette == palette
	return reply


## {mode: "rgba"|"indexed"} -> {color_mode, palette}. One step "Claude: colour mode", built
## as TopMenuContainer._color_mode_submenu_id_pressed (Project > Color Mode) builds its
## step: every pixel cel before and after the mode change (to indexed, each pixel snaps to the
## nearest colour of the current palette), the color_mode property, and, when the current
## palette is a global one and global palettes are read-only (the default), a project copy
## of it added and made current in the same step, as the app does. The mode it already has:
## nothing happens. Indexed to RGBA keeps the colours the pixels show, with or without a
## current palette; undoing it with no current palette restores the index images and leaves
## the shown colours as they are (ImageExtended skips its palette conversions without one).
func _set_color_mode(params: Dictionary) -> Dictionary:
	var resolved: Variant = _util.editable_project(params)
	if _util.is_fail(resolved):
		return resolved
	var project: Project = resolved
	var mode: Variant = params.get("mode", null)
	if typeof(mode) != TYPE_STRING or not MODES.has(mode):
		return _util.fail("BAD_PARAMS", "'mode' must be \"rgba\" or \"indexed\".")
	if (mode == "indexed") == project.is_indexed():
		return _util.ok(_mode_reply(project))
	# Every decision and every value that could be missing is settled here, before the first
	# change. Back to RGBA needs no palette: PixelCel.set_indexed_mode(false) only clears the
	# flag, so every pixel keeps the RGB it shows now (with no current palette too).
	var to_indexed: bool = mode == "indexed"
	var palette: Palette = Palettes.current_palette
	if to_indexed and (not is_instance_valid(palette) or palette.colors.is_empty()):
		return _util.fail(
			"BAD_PARAMS",
			"Indexed mode needs a current palette with at least one colour: create one with palette.create or choose one with palette.select."
		)
	var palette_copy: Palette = null  # The app's project copy of a read-only global palette.
	if to_indexed and not palette.is_project_palette and Global.global_palettes_readonly:
		palette_copy = palette.duplicate()
	var menu: Node = Global.top_menu_container
	if not is_instance_valid(menu) or not menu.has_method("_check_color_mode_submenu_item"):
		return _util.fail("INTERNAL", "Pixelorama's Project menu was not found; the colour mode was not changed.")
	var menu_check := Callable(menu, "_check_color_mode_submenu_item").bind(project)
	var old_mode: int = project.color_mode
	var undo_data := {}
	var redo_data := {}
	var pixel_cels: Array[BaseCel] = []
	for cel in project.get_all_pixel_cels():
		pixel_cels.append(cel)
	project.serialize_cel_undo_data(pixel_cels, undo_data)
	# The change. Nothing from here to commit_action can fail.
	project.color_mode = Project.INDEXED_MODE if to_indexed else Image.FORMAT_RGBA8
	var used_tilesets: Array[TileSetCustom] = project.update_tilemaps(undo_data, TileSetPanel.TileEditingMode.AUTO)
	var layers_to_update := PackedInt32Array()
	for layer in project.layers:
		if layer is LayerTileMap and layer.tileset in used_tilesets:
			layers_to_update.append(layer.index)
	project.serialize_cel_undo_data(pixel_cels, redo_data)
	project.undo_redo.create_action("Claude: colour mode")
	if palette_copy != null:
		Palettes.undo_redo_add_palette(palette_copy, false)
	project.undo_redo.add_do_property(project, "color_mode", project.color_mode)
	project.undo_redo.add_undo_property(project, "color_mode", old_mode)
	project.deserialize_cel_undo_data(redo_data, undo_data)
	project.undo_redo.add_do_property(Global.canvas, "mandatory_update_layers", layers_to_update)
	project.undo_redo.add_undo_property(Global.canvas, "mandatory_update_layers", layers_to_update)
	project.undo_redo.add_do_method(menu_check)
	project.undo_redo.add_undo_method(menu_check)
	project.undo_redo.add_do_method(Global.undo_or_redo.bind(false))
	project.undo_redo.add_undo_method(Global.undo_or_redo.bind(true))
	project.undo_redo.commit_action()
	return _util.ok(_mode_reply(project))


func _mode_reply(project: Project) -> Dictionary:
	var palette: Palette = Palettes.current_palette
	return {
		"color_mode": "indexed" if project.is_indexed() else "rgba",
		"palette": palette.name if is_instance_valid(palette) else null,
	}


## The palette named by `params.name` (global ones first, as Palettes.select_palette looks),
## or the current palette when no name is given; BAD_PARAMS when there is none.
func _named_or_current(project: Project, params: Dictionary) -> Variant:
	var name: Variant = params.get("name", null)
	if name == null:
		if not is_instance_valid(Palettes.current_palette):
			return _util.fail("BAD_PARAMS", "No palette is selected in Pixelorama; give 'name' (see palette.list).")
		return Palettes.current_palette
	if typeof(name) != TYPE_STRING:
		return _util.fail("BAD_PARAMS", "'name' must be a string (a palette name from palette.list).")
	if Palettes.palettes.has(name):
		return Palettes.palettes[name]
	if project.palettes.has(name):
		return project.palettes[name]
	return _util.fail("BAD_PARAMS", "There is no palette named '%s'; palette.list lists them." % name, {"name": name})


func _describe(palette: Palette) -> Dictionary:
	var indices := palette.colors.keys()
	indices.sort()
	var colors := []
	for index: int in indices:
		colors.append({"index": index, "color": _util.color_to_hex(palette.colors[index].color)})
	return {
		"name": palette.name,
		"width": palette.width,
		"height": palette.height,
		"scope": "project" if palette.is_project_palette else "global",
		"colors": colors,
	}


## A name for a new palette, or BAD_PARAMS: not blank, usable as a file name, not taken (the
## app's create dialog refuses a taken name too), and one Pixelorama keeps as it is (its
## Palettes.get_valid_name drops everything from "copy" on, treating it as a copy marker).
func _new_name(project: Project, raw: Variant) -> Variant:
	if typeof(raw) != TYPE_STRING or raw.strip_edges().is_empty() or raw.length() > MAX_NAME_LENGTH:
		return _util.fail("BAD_PARAMS", "'name' must be a non-blank string of at most %d characters." % MAX_NAME_LENGTH)
	var name: String = raw.strip_edges()
	if not name.is_valid_filename():
		return _util.fail("BAD_PARAMS", "'name' cannot contain any of: : / \\ ? * \" | % < >.")
	if Palettes.does_palette_exist(name, project):
		return _util.fail("BAD_PARAMS", "A palette named '%s' already exists; choose another name." % name, {"name": name})
	var kept := Palettes.get_valid_name(name, project)
	if kept != name:
		return _util.fail(
			"BAD_PARAMS",
			"Pixelorama would rename the palette '%s' to '%s' (it treats \"copy\" as a duplicate marker); choose a name without \"copy\"." % [name, kept]
		)
	return name


## The colours as Color values, or BAD_PARAMS naming the first bad one.
func _colors_param(raw: Variant) -> Variant:
	if typeof(raw) != TYPE_ARRAY or raw.is_empty() or raw.size() > MAX_COLORS:
		return _util.fail("BAD_PARAMS", "'colors' must be a list of 1 to %d colours." % MAX_COLORS)
	var colors: Array[Color] = []
	for i in raw.size():
		var color: Variant = _util.parse_hex_color(raw[i])
		if color == null:
			return _util.fail(
				"BAD_PARAMS",
				"Colour %d (%s) is not #rgb, #rrggbb or #rrggbbaa." % [i, JSON.stringify(raw[i])],
				{"index": i}
			)
		colors.append(color)
	return colors


## Writes `palette` into the user's palette folder and makes it current, as
## Palettes.undo_redo_add_palette(palette, true) does; null, or UNSUPPORTED / FILE_EXISTS /
## IO_ERROR with nothing written.
func _add_global(palette: Palette) -> Variant:
	if Global.global_palettes_readonly:
		return _util.fail(
			"UNSUPPORTED",
			"Global palettes are read-only in this Pixelorama's preferences, so the app does not create them; create a project palette (scope \"project\") instead."
		)
	var folder: String = Palettes.palettes_write_path
	if not DirAccess.dir_exists_absolute(folder):
		var made := DirAccess.make_dir_recursive_absolute(folder)
		if made != OK:
			return _util.fail("IO_ERROR", "Could not create the palette folder '%s' (%s)." % [folder, error_string(made)])
	var path := folder.path_join(palette.name) + ".json"
	if FileAccess.file_exists(path):
		return _util.fail("FILE_EXISTS", "'%s' already exists; choose another palette name." % path, {"path": path})
	palette.path = path
	var err := palette.save_to_file()
	if err != OK:
		return _util.fail("IO_ERROR", "Writing '%s' failed (%s); nothing was added." % [path, error_string(err)], {"path": path})
	Palettes.palettes[palette.name] = palette
	Palettes.current_palette = palette
	Palettes.new_palette_created.emit()
	return null
