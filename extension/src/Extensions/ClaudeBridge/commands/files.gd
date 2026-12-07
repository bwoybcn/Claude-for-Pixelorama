extends RefCounted
## Project file commands: project.new, project.open, project.save, project.switch, project.close.
##
## None is an undo step, and none opens a dialog. Pixelorama's own open/save functions answer
## some problems with a popup (OpenSave.open_pxo_file, open_v0_pxo_file, save_pxo_file,
## Project.deserialize for pre-1.2 3D layers); every one of those conditions is checked here
## first and answered with an error instead. The functions that always may open a dialog
## (OpenSave.handle_loading_file: the import dialog; Tabs._on_tab_close_pressed: the unsaved
## changes dialog) are never called. Each command refuses with BUSY during a stroke or a
## selection transform in the project in front, because it changes which project is in front.

const Util := preload("res://src/Extensions/ClaudeBridge/util.gd")
const FileIO := preload("res://src/Extensions/ClaudeBridge/fileio.gd")
const PxoCheck := preload("res://src/Extensions/ClaudeBridge/pxocheck.gd")
const MAX_SIDE := 8192
const MAX_NAME_LENGTH := 200
const IMAGE_EXTENSIONS := ["png", "jpg", "jpeg", "webp", "bmp"]

var _util: Util
var _io: FileIO
var _pxo: PxoCheck


func register(handlers: Dictionary, util: RefCounted) -> void:
	_util = util as Util
	_io = FileIO.new(_util)
	_pxo = PxoCheck.new(_util)
	handlers["project.new"] = _new
	handlers["project.open"] = _open
	handlers["project.save"] = _save
	handlers["project.switch"] = _switch
	handlers["project.close"] = _close


## {width, height, name?, fill_color?} -> project summary. Built as File > New builds it
## (CreateNewImage._on_confirmed), without the dialog: one pixel layer, one frame whose canvas
## is filled with fill_color (default transparent), brought to the front. The camera fits itself
## (Canvas listens to project_created) and autosave covers it (it saves every open project).
func _new(params: Dictionary) -> Dictionary:
	var busy: Variant = _front_busy()
	if busy != null:
		return busy
	var size := Vector2i.ZERO
	for axis in 2:
		var key: String = ["width", "height"][axis]
		var value: Variant = _util.as_int(params.get(key, null))
		if value == null or value < 1 or value > MAX_SIDE:
			return _util.fail("BAD_PARAMS", "'%s' must be a whole number from 1 to %d." % [key, MAX_SIDE])
		size[axis] = value
	var name: Variant = params.get("name", null)
	if name == null:
		name = tr("untitled")
	elif typeof(name) != TYPE_STRING or not name.is_valid_filename() or name.length() > MAX_NAME_LENGTH:
		return _util.fail(
			"BAD_PARAMS",
			(
				"'name' must be usable as a file name: not blank, no leading or trailing spaces, none of : / \\ ? * \" | < > %%, at most %d characters."
				% MAX_NAME_LENGTH
			)
		)
	var fill := Color(0, 0, 0, 0)
	var raw_fill: Variant = params.get("fill_color", null)
	if raw_fill != null:
		var parsed: Variant = _util.parse_hex_color(raw_fill)
		if parsed == null:
			return _util.fail("BAD_PARAMS", "'fill_color' must be #rgb, #rrggbb or #rrggbbaa.")
		fill = parsed
	var project := Project.new([], name, size)
	project.layers.append(PixelLayer.new(project))
	project.frames.append(project.new_empty_frame())
	if fill.a > 0:
		# Project.new_empty_frame fills the new 1x1 cel image (cels are content-sized in 1.2.4),
		# which colours one pixel; fill the whole canvas instead. project.fill_color stays
		# transparent so later frames are not given that one-pixel fill either.
		var cel: PixelCel = project.frames[0].cels[0]
		cel.ensure_canvas_rect_in_bounds(Vector2i.ZERO, size)
		cel.image.fill_rect(Rect2i(-cel.offset, size), fill)
		cel.shrink_to_content()
		cel.update_texture()
	Global.projects.append(project)
	Global.tabs.current_tab = Global.tabs.get_tab_count() - 1
	return _front_reply(project, {})


## {path} -> project summary + {already_open}. A .pxo opens through OpenSave.open_pxo_file in a
## new tab (replace_empty false: an empty project in front is kept, not replaced); an image
## opens as a new one-frame project, as OpenSave.open_image_as_new_tab does except that it
## does not close an empty project that was in front. A file already open (same save path)
## is brought to the front instead of being opened twice.
func _open(params: Dictionary) -> Dictionary:
	var busy: Variant = _front_busy()
	if busy != null:
		return busy
	var path: Variant = _io.absolute_path(params.get("path", null), "path")
	if _util.is_fail(path):
		return path
	var ext: String = path.get_extension().to_lower()
	if ext != "pxo" and not IMAGE_EXTENSIONS.has(ext):
		return _util.fail(
			"UNSUPPORTED",
			"Cannot open '.%s' files; the bridge opens .pxo, .png, .jpg, .jpeg, .webp and .bmp." % ext
		)
	if DirAccess.dir_exists_absolute(path):
		return _util.fail("BAD_PARAMS", "'%s' is a folder, not a file." % path)
	var readable: Variant = _io.file_readable(path)
	if readable != null:
		return readable
	for project: Project in Global.projects:
		if _io.same_path(project.save_path, path):
			Global.tabs.current_tab = Global.projects.find(project)
			return _front_reply(project, {"already_open": true})
	var count := Global.projects.size()
	if ext == "pxo":
		var problem: Variant = _pxo.problem(path)
		if problem != null:
			return problem
		var created: Array[Project] = []
		var record := func(project: Project) -> void: created.append(project)
		Global.project_created.connect(record)
		OpenSave.open_pxo_file(path, false, false)
		Global.project_created.disconnect(record)
		if Global.projects.size() != count + 1:
			_discard_half_made(created)
			return _pxo.damaged(path)
	else:
		var image := Image.load_from_file(path)
		if image == null or image.is_empty():
			return _util.fail("IO_ERROR", "'%s' could not be read as an image." % path, {"path": path})
		if image.get_width() > MAX_SIDE or image.get_height() > MAX_SIDE:
			return _util.fail(
				"BAD_PARAMS",
				"'%s' is %dx%d pixels; the bridge opens images of at most %d on a side, as for a new project." % [path, image.get_width(), image.get_height(), MAX_SIDE],
				{"path": path}
			)
		_open_image(path, image)
	if Global.projects.size() != count + 1:
		return _util.fail("IO_ERROR", "Pixelorama did not open '%s'; see its godot.log." % path, {"path": path})
	return _front_reply(Global.projects.back(), {"already_open": false})


## Backstop for a .pxo open that stopped part-way (checks in pxocheck.gd should prevent it):
## removes what Project.new set up for a project that never reached Global.projects (its
## canvas guides and history) and any tab left without a project, so tabs and projects agree.
func _discard_half_made(created: Array[Project]) -> void:
	for project in created:
		if Global.projects.has(project):
			continue
		for node: Node in [
			project.x_symmetry_axis, project.y_symmetry_axis,
			project.diagonal_xy_symmetry_axis, project.diagonal_x_minus_y_symmetry_axis,
		]:  # fmt: skip
			if is_instance_valid(node):
				node.queue_free()
		for guide in project.guides:
			if is_instance_valid(guide):
				guide.queue_free()
		for reference in project.reference_images:
			if is_instance_valid(reference):
				reference.queue_free()
	while Global.tabs.tab_count > Global.projects.size():
		Global.tabs.remove_tab(Global.tabs.tab_count - 1)
	push_warning("ClaudeBridge project.open: a .pxo stopped loading part-way; its tab was removed.")


## {path?, overwrite?: false} -> {path, name, has_changed}. Saves the project in front through
## OpenSave.save_pxo_file, which renames the project after the file, clears has_changed, sets
## save_path and adds the file to the recent list, as File > Save does.
func _save(params: Dictionary) -> Dictionary:
	var resolved: Variant = _util.resolve_project(params)
	if _util.is_fail(resolved):
		return resolved
	var project: Project = resolved
	var busy: Variant = _util.busy_refusal(project)
	if busy != null:
		return busy
	var overwrite: Variant = _util.bool_param(params, "overwrite", false)
	if _util.is_fail(overwrite):
		return overwrite
	var path: Variant = params.get("path", null)
	var own := true
	if path == null:
		if project.save_path.is_empty():
			return _util.fail("BAD_PARAMS", "The project has never been saved; give 'path' (an absolute .pxo path).")
		path = project.save_path.replace("\\", "/")
	else:
		path = _io.absolute_path(path, "path")
		if _util.is_fail(path):
			return path
		own = _io.same_path(path, project.save_path)
	# save_pxo_file names the project after the file minus a lowercase ".pxo" only.
	if path.get_extension() != "pxo":
		return _util.fail("BAD_PARAMS", "'path' must end in lowercase .pxo: '%s'." % path)
	var place: Variant = _io.output_place(path)
	if place != null:
		return place
	var exists := FileAccess.file_exists(path)
	if exists and not own and not overwrite:
		return _util.fail(
			"FILE_EXISTS", "'%s' already exists. Pass overwrite to replace it." % path, {"path": path}
		)
	var writable: Variant = _io.folder_writable(path.get_base_dir())
	if writable != null:
		return writable
	var side_file: String = path + "1"  # save_pxo_file writes here first when `path` exists.
	if exists:
		var replaceable: Variant = _io.file_replaceable(path)
		if replaceable != null:
			return replaceable
		if FileAccess.file_exists(side_file) or DirAccess.dir_exists_absolute(side_file):
			return _util.fail(
				"IO_ERROR",
				"Pixelorama saves over an existing file by writing '%s' first, and something already exists there. Move or rename it, then save again." % side_file,
				{"path": side_file}
			)
	var before := {
		"name": project.name,
		"save_path": project.save_path,
		"file_name": project.export_profile.file_name,
		"directory_path": project.export_profile.directory_path,
	}
	if not OpenSave.save_pxo_file(path, false, project):
		return _save_failed(project, before, path, exists, "write")
	if exists and FileAccess.file_exists(side_file):
		return _save_failed(project, before, path, exists, "move")
	var check := ZIPReader.new()
	if check.open(path) != OK or not check.file_exists("data.json"):
		return _save_failed(project, before, path, exists, "read back")
	check.close()
	return _util.ok({"path": path, "name": project.name, "has_changed": project.has_changed})


## After save_pxo_file has run but the save failed: puts back what it changed (name, save_path,
## export file name and folder, the window title and Save menu text) and marks the project
## changed again, so neither the bridge nor the app closes it later without asking. Nothing on
## disk is deleted. `existed`: whether a file was at `path` before; `stage`: "write"
## (save_pxo_file returned false: its ZIP could not be opened, so nothing was written),
## "move" (the new file stayed in <path>1, the only copy of this save's data), or "read back"
## (the file now at `path` is the new one but cannot be read as a project).
func _save_failed(project: Project, before: Dictionary, path: String, existed: bool, stage: String) -> Dictionary:
	project.name = before["name"]
	project.save_path = before["save_path"]
	project.export_profile.file_name = before["file_name"]
	project.export_profile.directory_path = before["directory_path"]
	project.has_changed = true
	if project == Global.current_project:
		Global.get_window().title = "%s - Pixelorama %s(*)" % [project.name, Global.current_version]
	var save_text := tr("Save")
	if not project.save_path.is_empty():
		save_text += " %s" % project.save_path.uri_decode().get_file()
	Global.top_menu_container.file_menu.set_item_text(Global.FileMenu.SAVE, save_text)
	var path_exists := FileAccess.file_exists(path)
	var data := {"path": path, "path_exists": path_exists, "stage": stage}
	var what := ""
	match stage:
		"write":
			what = "Pixelorama could not write the file, so nothing was written; %s" % (
				"the file at '%s' is unchanged." % path if existed else "there is still no file at '%s'." % path
			)
		"move":
			data["side_file"] = path + "1"
			what = "the new file could not be moved into place. It is in '%s'; keep it until the work is saved elsewhere. %s" % [
				data["side_file"],
				"The old file at '%s' is unchanged." % path if path_exists else "There is no file at '%s' now." % path,
			]
		_:
			what = "the file now at '%s' cannot be read back as a project%s." % [
				path, ", and it replaced the file that was there" if existed else ""
			]
	return _util.fail(
		"IO_ERROR",
		"Saving to '%s' failed: %s The project still has unsaved changes." % [path, what],
		data
	)


## {project_id? | index?} (exactly one) -> project summary of the project now in front.
func _switch(params: Dictionary) -> Dictionary:
	var busy: Variant = _front_busy()
	if busy != null:
		return busy
	var wanted_id: Variant = params.get("project_id", null)
	var has_index: bool = params.get("index", null) != null
	if (wanted_id != null) == has_index:
		return _util.fail("BAD_PARAMS", "Give exactly one of 'project_id' or 'index'.")
	var target: Variant
	if has_index:
		target = _util.index_param(params, "index", 0, Global.projects.size(), "Project")
		if _util.is_fail(target):
			return target
	else:
		if typeof(wanted_id) != TYPE_STRING:
			return _util.fail("BAD_PARAMS", "'project_id' must be a string (an id from app.info).")
		target = -1
		for i in Global.projects.size():
			if str(Global.projects[i].get_instance_id()) == wanted_id:
				target = i
		if target < 0:
			return _util.fail("OUT_OF_RANGE", "No open project has the id '%s'." % wanted_id)
	if Global.current_project_index != target:
		Global.tabs.current_tab = target
	return _front_reply(Global.projects[target], {})


## {project_id?, discard_unsaved?: false} -> {closed, current_project_id}. Closes the project in
## front with Tabs.delete_tab (no dialog); the app then picks the project in front.
func _close(params: Dictionary) -> Dictionary:
	var resolved: Variant = _util.resolve_project(params)
	if _util.is_fail(resolved):
		return resolved
	var project: Project = resolved
	var busy: Variant = _util.busy_refusal(project)
	if busy != null:
		return busy
	var discard: Variant = _util.bool_param(params, "discard_unsaved", false)
	if _util.is_fail(discard):
		return discard
	var id := str(project.get_instance_id())
	if Global.projects.size() == 1:
		return _util.fail(
			"UNSUPPORTED", "'%s' is the only open project, and Pixelorama always keeps one open. Open or create another first." % project.name
		)
	if project.has_changed and not discard:
		return _util.fail(
			"UNSAVED_CHANGES",
			"'%s' has unsaved changes. Save it, or close it with discard_unsaved." % project.name,
			{"projects": [project.name], "project_ids": [id]}
		)
	Global.tabs.delete_tab(Global.projects.find(project))
	if Global.projects.has(project):
		return _util.fail("INTERNAL", "Pixelorama did not close '%s'." % project.name)
	return _util.ok({"closed": id, "current_project_id": str(Global.current_project.get_instance_id())})


## BUSY when the project in front is mid-stroke or mid-transform, else null.
func _front_busy() -> Variant:
	if not is_instance_valid(Global.current_project) or Global.projects.is_empty():
		return null
	return _util.busy_refusal(Global.current_project)


## The summary of `project`, which must now be in front, merged with `extra`.
func _front_reply(project: Project, extra: Dictionary) -> Dictionary:
	if Global.current_project != project:
		return _util.fail("INTERNAL", "'%s' was opened but did not come to the front." % project.name)
	var summary := _util.project_summary(project)
	summary.merge(extra)
	return _util.ok(summary)


## OpenSave.open_image_as_new_tab and set_new_imported_tab, without closing an empty project
## that was in front.
func _open_image(path: String, image: Image) -> void:
	var file_name := path.uri_decode().get_file()
	var project := Project.new([], file_name, image.get_size())
	var layer := PixelLayer.new(project)
	project.layers.append(layer)
	Global.projects.append(project)
	var frame := Frame.new()
	image.convert(project.get_image_format())
	frame.cels.append(layer.new_cel_from_image(image))
	project.frames.append(frame)
	project.export_profile.directory_path = path.get_base_dir()
	project.export_profile.file_name = file_name.get_basename()
	project.was_exported = true
	if path.get_extension().to_lower() == "png":
		project.export_overwrite = true
	Global.tabs.current_tab = Global.tabs.get_tab_count() - 1
