extends RefCounted
## Checks a .pxo file before OpenSave.open_pxo_file sees it.
##
## open_pxo_file shows a popup for some problems, and for others creates the project (which
## adds a tab) and then stops, or fails inside Project.deserialize on data it indexes without
## checking, leaving a tab with no project or even crashing. Every condition found in the
## 1.2.4 source is checked here; problem() returns the error to send, or null when the file
## will open cleanly.

const Util := preload("res://src/Extensions/ClaudeBridge/util.gd")
## Largest canvas side accepted from a file (images of that size are created while loading).
const MAX_SIDE := 16384

var _util: Util


func _init(util: Util) -> void:
	_util = util


## A ZIP .pxo (Pixelorama 1.0+) is checked entry by entry; anything else goes to
## open_v0_pxo_file in the app, so it is checked as that function reads it.
func problem(path: String) -> Variant:
	var zip := ZIPReader.new()
	var err := zip.open(path)
	if err == OK:
		var found: Variant = _zip_problem(zip, path)
		zip.close()
		return found
	if err != FAILED:
		return _util.fail("IO_ERROR", "Cannot open '%s' (%s)." % [path, error_string(err)], {"path": path})
	var file := FileAccess.open_compressed(path, FileAccess.READ, FileAccess.COMPRESSION_ZSTD)
	if FileAccess.get_open_error() == ERR_FILE_UNRECOGNIZED:
		file = FileAccess.open(path, FileAccess.READ)
	if file == null:
		return _util.fail("IO_ERROR", "Cannot read '%s'." % path, {"path": path})
	var json := JSON.new()
	var parsed := json.parse(file.get_line())
	file.close()
	if parsed != OK or typeof(json.data) != TYPE_DICTIONARY:
		return damaged(path)
	return _data_problem(json.data, null, path)


func damaged(path: String) -> Dictionary:
	return _util.fail(
		"IO_ERROR", "'%s' is not a Pixelorama project, or it is damaged." % path, {"path": path}
	)


func _zip_problem(zip: ZIPReader, path: String) -> Variant:
	if not zip.file_exists("data.json"):
		return damaged(path)
	var json := JSON.new()
	if json.parse(zip.read_file("data.json").get_string_from_utf8()) != OK:
		return damaged(path)
	if typeof(json.data) != TYPE_DICTIONARY:
		return damaged(path)
	return _data_problem(json.data, zip, path)


func _is_number(value: Variant) -> bool:
	return typeof(value) in [TYPE_INT, TYPE_FLOAT]


## Checks the parts of the project data that Project.deserialize and the layer, cel and
## tileset classes read without checking. `zip` is null for an old single-file .pxo.
func _data_problem(data: Dictionary, zip: ZIPReader, path: String) -> Variant:
	var layers: Variant = data.get("layers", null)
	var frames: Variant = data.get("frames", null)
	if typeof(layers) != TYPE_ARRAY or typeof(frames) != TYPE_ARRAY or layers.is_empty() or frames.is_empty():
		return damaged(path)
	for key in ["size_x", "size_y"]:  # Without them the cel images get the wrong size.
		var side: Variant = data.get(key, null)
		if not _is_number(side) or int(side) < 1 or int(side) > MAX_SIDE:
			return damaged(path)
	if data.has("color_mode") and not _is_number(data["color_mode"]):
		return damaged(path)
	var tilesets: Variant = data.get("tilesets", [])
	if typeof(tilesets) != TYPE_ARRAY:
		return damaged(path)
	for tileset: Variant in tilesets:
		if typeof(tileset) != TYPE_DICTIONARY or typeof(tileset.get("tile_size", null)) != TYPE_STRING:
			return damaged(path)
		if not _is_number(tileset.get("tile_amount", null)):
			return damaged(path)
	var types: Array[int] = []
	var scenes := 0
	for layer: Variant in layers:
		var layer_problem: Variant = _layer_problem(layer, layers.size(), tilesets.size(), zip, scenes, path)
		if layer_problem != null:
			return layer_problem
		types.append(int(layer.get("type", Global.LayerTypes.PIXEL)))
		if types.back() == Global.LayerTypes.THREE_D:
			scenes += 1
	for f in frames.size():
		var frame: Variant = frames[f]
		if typeof(frame) != TYPE_DICTIONARY or typeof(frame.get("cels", null)) != TYPE_ARRAY:
			return damaged(path)
		if frame["cels"].size() != types.size():
			return damaged(path)
		for cel: Variant in frame["cels"]:
			if typeof(cel) != TYPE_DICTIONARY or not cel.has("opacity"):
				return damaged(path)
		if zip == null:
			continue
		for l in types.size():
			if types[l] == Global.LayerTypes.PIXEL and not zip.file_exists("image_data/frames/%d/layer_%d" % [f + 1, l + 1]):
				return damaged(path)
	var tags: Variant = data.get("tags", [])
	if typeof(tags) != TYPE_ARRAY:
		return damaged(path)
	for tag: Variant in tags:
		if typeof(tag) != TYPE_DICTIONARY or not (tag.has("name") and tag.has("color") and tag.has("from") and tag.has("to")):
			return damaged(path)
	return null


func _layer_problem(layer: Variant, count: int, tileset_count: int, zip: ZIPReader, scene: int, path: String) -> Variant:
	if typeof(layer) != TYPE_DICTIONARY or not _is_number(layer.get("type", 0)):
		return damaged(path)
	var type := int(layer.get("type", Global.LayerTypes.PIXEL))
	if not Global.LayerTypes.values().has(type):
		return damaged(path)  # A layer type this Pixelorama does not know.
	var parent: Variant = layer.get("parent", -1)
	if not _is_number(parent) or int(parent) < -1 or int(parent) >= count:
		return damaged(path)
	match type:
		Global.LayerTypes.PIXEL:
			if not layer.has("new_cels_linked"):
				return damaged(path)
		Global.LayerTypes.GROUP:
			if not layer.has("expanded"):
				return damaged(path)
		Global.LayerTypes.TILEMAP:
			# LayerTileMap.deserialize reads tile_shape with a default, but Project.deserialize
			# reads `dict.layers[cel_i].tile_shape` (typed int) without one for every tilemap
			# cel, as it does tileset_index; LayerTileMap reads new_cels_linked without one.
			var index: Variant = layer.get("tileset_index", null)
			if not layer.has("new_cels_linked") or not _is_number(layer.get("tile_shape", null)):
				return damaged(path)
			if not _is_number(index) or int(index) < 0 or int(index) >= tileset_count:
				return damaged(path)
		Global.LayerTypes.THREE_D:
			# Pixelorama shows a popup for a 3D layer saved before 1.2 (no scene entry).
			if zip == null or not zip.file_exists("scene/%d" % scene):
				return _util.fail(
					"UNSUPPORTED",
					"'%s' has 3D layers saved by a Pixelorama older than 1.2. Open it in Pixelorama itself." % path
				)
		Global.LayerTypes.AUDIO:
			if zip == null:
				return damaged(path)
	return null
