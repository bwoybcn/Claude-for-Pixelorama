extends RefCounted
## Shared helpers for ClaudeBridge handlers: response builders and version facts.

const PROTOCOL := 1
const EXTENSION_VERSION := "0.1.0"
## Largest coordinate or image side the bridge accepts (keeps Rect2i arithmetic far from overflow).
const MAX_COORDINATE := 100000000
## Most pixels one image read may return (2048x2048): 16 MiB of raw pixels, about 22 MB of
## base64 in one reply.
const MAX_READ_PIXELS := 4194304
const MAX_READ_SIDE_HINT := 2048
## Most pixels one cel.put_image may carry (1024x1024). Measured on the development machine, a
## write of this size clipped by a selection took 2.5 to 4.9 s, during which Pixelorama does not
## respond; 2048x2048 took about 10 s.
const MAX_WRITE_PIXELS := 1048576
const MAX_WRITE_SIDE_HINT := 1024

const SETTINGS_PATH := "user://claude_bridge_settings.json"

## Whether debug.eval is allowed: read once at startup by load_settings().
var eval_enabled := false
## Standard base64 alphabet with at most two padding characters at the end.
var _base64 := RegEx.create_from_string("^[A-Za-z0-9+/]*={0,2}$")
var _hex_color := RegEx.create_from_string("^#([0-9A-Fa-f]{3}|[0-9A-Fa-f]{6}|[0-9A-Fa-f]{8})$")


## Reads the bridge's settings file once. Only a JSON object with "allow_eval": true (a boolean)
## turns debug.eval on; a missing or unreadable file leaves it off.
func load_settings() -> void:
	eval_enabled = false
	if not FileAccess.file_exists(SETTINGS_PATH):
		return
	var parsed: Variant = JSON.parse_string(FileAccess.get_file_as_string(SETTINGS_PATH))
	if typeof(parsed) == TYPE_DICTIONARY:
		var allow: Variant = parsed.get("allow_eval")
		eval_enabled = typeof(allow) == TYPE_BOOL and allow


func ok(result: Dictionary) -> Dictionary:
	return {"ok": true, "result": result}


func fail(code: String, message: String, data := {}) -> Dictionary:
	return {"ok": false, "error": {"code": code, "message": message, "data": data}}


func pixelorama_version() -> String:
	return str(ProjectSettings.get_setting("application/config/version", ""))


func api_version() -> int:
	return int(ProjectSettings.get_setting("application/config/ExtensionsAPI_Version", 0))


## The facts every client wants first: returned by hello and written to the discovery file.
func version_info() -> Dictionary:
	return {
		"protocol": PROTOCOL,
		"extension_version": EXTENSION_VERSION,
		"pixelorama_version": pixelorama_version(),
		"api_version": api_version(),
		"eval_enabled": eval_enabled,
	}


## True for a reply built by fail(). Handlers use it to pass a failed lookup straight back.
func is_fail(value: Variant) -> bool:
	return typeof(value) == TYPE_DICTIONARY and value.has("ok") and value["ok"] == false


## Returns `value` as an int when it is a whole number (JSON numbers arrive as floats), else null.
func as_int(value: Variant) -> Variant:
	if typeof(value) == TYPE_INT:
		return value
	if typeof(value) == TYPE_FLOAT and is_finite(value) and value == floorf(value):
		if absf(value) < 9.0e15:
			return int(value)
	return null


## An optional true/false parameter: `default_value` when absent or null, BAD_PARAMS when it is
## anything but a boolean.
func bool_param(params: Dictionary, key: String, default_value: bool) -> Variant:
	var raw: Variant = params.get(key, null)
	if raw == null:
		return default_value
	if typeof(raw) != TYPE_BOOL:
		return fail("BAD_PARAMS", "'%s' must be true or false." % key)
	return raw


## Reads an optional index parameter. Returns the int (`default_value` when the key is absent
## or null), BAD_PARAMS when it is not a whole number, OUT_OF_RANGE when outside 0..count-1.
func index_param(
	params: Dictionary, key: String, default_value: int, count: int, noun: String
) -> Variant:
	var raw: Variant = params.get(key, null)
	if raw == null:
		return default_value
	var value: Variant = as_int(raw)
	if value == null:
		return fail("BAD_PARAMS", "'%s' must be a whole number, got %s." % [key, str(raw)])
	if value < 0 or value >= count:
		return fail(
			"OUT_OF_RANGE",
			"%s %d does not exist: the project has %d (0 to %d)." % [noun, value, count, count - 1],
			{"count": count}
		)
	return value


## The project in front, or NO_PROJECT / NOT_CURRENT_PROJECT. A `project_id` parameter, when
## given, must be the id of the project in front: the bridge never switches tabs for a command.
func resolve_project(params: Dictionary) -> Variant:
	var project: Project = Global.current_project
	if not is_instance_valid(project) or Global.projects.is_empty():
		return fail("NO_PROJECT", "Pixelorama has no project open.")
	var wanted: Variant = params.get("project_id", null)
	if wanted == null:
		return project
	if typeof(wanted) != TYPE_STRING:
		return fail("BAD_PARAMS", "'project_id' must be a string (an id from project.describe).")
	var front_id := str(project.get_instance_id())
	if wanted != front_id:
		return fail(
			"NOT_CURRENT_PROJECT",
			"Project '%s' is not the project in front (that is '%s'). Switch to it first." % [wanted, front_id],
			{"requested": wanted, "current": front_id}
		)
	return project


## Why the history cannot take a step now (BUSY), or null when it can: during a selection
## transform (commit_undo would cancel the transform instead of undoing) or a stroke in
## progress (can_undo is false, and commit_undo/redo would silently do nothing).
func busy_refusal(project: Project) -> Variant:
	if Global.canvas.selection.transformation_handles.is_transforming():
		return fail("BUSY", "A selection is being transformed in Pixelorama; apply or cancel it first.")
	if not project.can_undo:
		return fail("BUSY", "Pixelorama is in the middle of a stroke; try again when it ends.")
	return null


## The project in front when it may be edited now: resolve_project, then busy_refusal.
func editable_project(params: Dictionary) -> Variant:
	var project: Variant = resolve_project(params)
	if is_fail(project):
		return project
	var busy: Variant = busy_refusal(project)
	return busy if busy != null else project


## A required index parameter: BAD_PARAMS when absent or not a whole number, OUT_OF_RANGE
## when outside 0..count-1.
func required_index(params: Dictionary, key: String, count: int, noun: String) -> Variant:
	if params.get(key, null) == null:
		return fail("BAD_PARAMS", "'%s' is required (a %s index from 0 to %d)." % [key, noun.to_lower(), count - 1])
	return index_param(params, key, 0, count, noun)


## The frame index from `params.frame`, defaulting to the current frame.
func resolve_frame(project: Project, params: Dictionary) -> Variant:
	return index_param(params, "frame", project.current_frame, project.frames.size(), "Frame")


## {"frame": int, "layer": int, "cel": BaseCel} from `params.frame` / `params.layer`
## (default: the current cel), or OUT_OF_RANGE / BAD_PARAMS.
func resolve_cel(project: Project, params: Dictionary) -> Variant:
	var frame: Variant = resolve_frame(project, params)
	if is_fail(frame):
		return frame
	var layer: Variant = index_param(
		params, "layer", project.current_layer, project.layers.size(), "Layer"
	)
	if is_fail(layer):
		return layer
	return {"frame": frame, "layer": layer, "cel": project.frames[frame].cels[layer]}


## The canvas rectangle to read: `params.rect` ([x, y, w, h]) clipped to the canvas, or the whole
## canvas without it. BAD_PARAMS for a malformed rect, a size under 1, no overlap, or an area
## over MAX_READ_PIXELS.
func read_rect(project: Project, params: Dictionary) -> Variant:
	var canvas := Rect2i(Vector2i.ZERO, project.size)
	var raw: Variant = params.get("rect", null)
	if raw == null:
		return _within_read_budget(canvas)
	if typeof(raw) != TYPE_ARRAY or raw.size() != 4:
		return fail("BAD_PARAMS", "'rect' must be [x, y, width, height].")
	var n: Array[int] = []
	for item in raw:
		var value: Variant = as_int(item)
		if value == null or absi(value) > MAX_COORDINATE:
			return fail("BAD_PARAMS", "'rect' values must be whole numbers within +-%d." % MAX_COORDINATE)
		n.append(value)
	if n[2] < 1 or n[3] < 1:
		return fail("BAD_PARAMS", "'rect' width and height must be at least 1.")
	var clipped := Rect2i(n[0], n[1], n[2], n[3]).intersection(canvas)
	if not clipped.has_area():
		return fail(
			"BAD_PARAMS",
			"'rect' [%d, %d, %d, %d] does not overlap the %dx%d canvas." % [n[0], n[1], n[2], n[3], canvas.size.x, canvas.size.y]
		)
	return _within_read_budget(clipped)


## `rect`, or BAD_PARAMS when it holds more pixels than one read may return.
func _within_read_budget(rect: Rect2i) -> Variant:
	if rect.get_area() <= MAX_READ_PIXELS:
		return rect
	return fail(
		"BAD_PARAMS",
		(
			"Reading %dx%d pixels at once is over the %d-pixel limit for one read. Pass a 'rect' of at most %dx%d and read the area in parts."
			% [rect.size.x, rect.size.y, MAX_READ_PIXELS, MAX_READ_SIDE_HINT, MAX_READ_SIDE_HINT]
		),
		{"max_pixels": MAX_READ_PIXELS}
	)


## One project as app.info lists it; project.new, project.open and project.switch return it.
func project_summary(project: Project) -> Dictionary:
	return {
		"id": str(project.get_instance_id()),
		"index": Global.projects.find(project),
		"name": project.name,
		"width": project.size.x,
		"height": project.size.y,
		"has_changed": project.has_changed,
		"save_path": project.save_path,
	}


## Fresh copies of the project's tags (separate objects, so undo keeps the old ones intact).
func copy_tags(project: Project) -> Array[AnimationTag]:
	var tags: Array[AnimationTag] = []
	for tag in project.animation_tags:
		tags.append(tag.duplicate())
	return tags


func layer_type_name(layer: BaseLayer) -> String:
	match layer.get_layer_type():
		Global.LayerTypes.PIXEL:
			return "pixel"
		Global.LayerTypes.GROUP:
			return "group"
		Global.LayerTypes.THREE_D:
			return "3d"
		Global.LayerTypes.TILEMAP:
			return "tilemap"
		Global.LayerTypes.AUDIO:
			return "audio"
	return "unknown"


## One entry of project.describe's `layers` list.
func describe_layer(project: Project, index: int) -> Dictionary:
	var layer: BaseLayer = project.layers[index]
	var parent_index: Variant = null
	if layer.parent != null:
		parent_index = project.layers.find(layer.parent)
	var blend_name: Variant = BaseLayer.BlendModes.find_key(layer.blend_mode)
	return {
		"index": index,
		"name": layer.name,
		"type": layer_type_name(layer),
		"visible": layer.visible,
		"locked": layer.locked,
		"opacity": layer.opacity,
		"blend_mode": str(blend_name).to_lower() if blend_name != null else "normal",
		"clipping_mask": layer.clipping_mask,
		"parent": parent_index,
	}


## `#rrggbbaa`, lowercase.
func color_to_hex(c: Color) -> String:
	return "#" + c.to_html(true)


## The colour of a strict `#rgb`, `#rrggbb` or `#rrggbbaa` string (any case), or null for
## anything else (Color.html_is_valid alone would also take `#rgba` and no `#`). Every command
## that takes a colour uses this, as the Python side's codec.parse_color does.
func parse_hex_color(value: Variant) -> Variant:
	if typeof(value) != TYPE_STRING or _hex_color.search(value) == null:
		return null
	return Color.html(value)


## {active, rect: [x, y, width, height] | null}: the selection in canvas coordinates, as
## project.describe and the selection commands report it.
func describe_selection(project: Project) -> Dictionary:
	if not project.has_selection:
		return {"active": false, "rect": null}
	var rect := project.selection_map.get_selection_rect(project)
	return {"active": true, "rect": [rect.position.x, rect.position.y, rect.size.x, rect.size.y]}


## An image as {x, y, width, height, rgba}: raw RGBA8, base64. `img` is never modified; a copy is
## converted when it is not RGBA8 already.
func image_to_wire(img: Image, origin: Vector2i) -> Dictionary:
	var rgba := img
	if img.get_format() != Image.FORMAT_RGBA8:
		rgba = Image.new()
		rgba.copy_from(img)
		rgba.convert(Image.FORMAT_RGBA8)
	return {
		"x": origin.x,
		"y": origin.y,
		"width": rgba.get_width(),
		"height": rgba.get_height(),
		"rgba": Marshalls.raw_to_base64(rgba.get_data()),
	}


## Builds an RGBA8 Image from {width, height, rgba}, or BAD_PARAMS when a side is under 1, `rgba`
## is not standard padded base64, or the byte count is not width * height * 4.
func wire_to_image(d: Dictionary) -> Variant:
	var w: Variant = as_int(d.get("width", null))
	var h: Variant = as_int(d.get("height", null))
	if w == null or h == null or w < 1 or h < 1 or w > MAX_COORDINATE or h > MAX_COORDINATE:
		return fail("BAD_PARAMS", "Pixel data needs a whole-number width and height of at least 1.")
	var encoded: Variant = d.get("rgba", null)
	# Checked before decoding: Marshalls.base64_to_raw logs an engine error on bad input.
	if typeof(encoded) != TYPE_STRING or encoded.length() % 4 != 0 or _base64.search(encoded) == null:
		return fail("BAD_PARAMS", "Pixel data 'rgba' must be a standard, padded base64 string.")
	var raw := Marshalls.base64_to_raw(encoded)
	if raw.size() != w * h * 4:
		return fail(
			"BAD_PARAMS",
			"Pixel data is %d bytes but %dx%d needs %d (width x height x 4)." % [raw.size(), w, h, w * h * 4]
		)
	var img := Image.create_from_data(w, h, false, Image.FORMAT_RGBA8, raw)
	if img == null or img.is_empty():
		return fail("BAD_PARAMS", "Pixel data of %dx%d is too large for an image." % [w, h])
	return img
