extends RefCounted
## Project commands: project.describe (read only).

const Util := preload("res://src/Extensions/ClaudeBridge/util.gd")

var _util: Util


func register(handlers: Dictionary, util: RefCounted) -> void:
	_util = util as Util
	handlers["project.describe"] = _describe


func _describe(params: Dictionary) -> Dictionary:
	var resolved: Variant = _util.resolve_project(params)
	if _util.is_fail(resolved):
		return resolved
	var project: Project = resolved
	var frames := []
	for i in project.frames.size():
		frames.append({"index": i, "duration": project.frames[i].duration})
	var layers := []
	for i in project.layers.size():
		layers.append(_util.describe_layer(project, i))
	var tags := []
	for i in project.animation_tags.size():
		var tag: AnimationTag = project.animation_tags[i]
		# Tags are 1-based internally; the wire is 0-based inclusive.
		tags.append(
			{
				"index": i,
				"name": tag.name,
				"color": _util.color_to_hex(tag.color),
				"from": tag.from - 1,
				"to": tag.to - 1,
			}
		)
	var selected_cels := []
	for cel_ref in project.selected_cels:
		selected_cels.append([int(cel_ref[0]), int(cel_ref[1])])
	return _util.ok(
		{
			"id": str(project.get_instance_id()),
			"index": Global.projects.find(project),
			"name": project.name,
			"width": project.size.x,
			"height": project.size.y,
			"color_mode": "indexed" if project.is_indexed() else "rgba",
			"fps": project.fps,
			"has_changed": project.has_changed,
			"save_path": project.save_path,
			"current_frame": project.current_frame,
			"current_layer": project.current_layer,
			"selected_cels": selected_cels,
			"frames": frames,
			"layers": layers,
			"tags": tags,
			"selection": _util.describe_selection(project),
			"palette": _describe_palette(),
		}
	)


func _describe_palette() -> Variant:
	var palette: Palette = Palettes.current_palette
	if palette == null:
		return null
	return {"name": palette.name, "count": palette.colors.size()}
