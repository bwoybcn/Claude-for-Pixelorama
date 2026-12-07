extends RefCounted
## Pixel commands: cel.get_image and frame.get_image (reads), and cel.put_image, the one
## pixel-write primitive.
##
## Reads never change the project, the selection, the current cel, tools or colours.
##
## A write is one undo step (or none, when nothing changes) and never changes the current
## frame, layer, selected cels or selection, in the do step or in undo/redo. Every check and
## the whole `after` image are computed before the cel is touched; the mutation section is
## short, and restores the cel from its snapshot if a postcondition fails, so a failed call
## never leaves a change outside the undo history.

const Util := preload("res://src/Extensions/ClaudeBridge/util.gd")
const Remaps := preload("res://src/Extensions/ClaudeBridge/remaps.gd")
const MODES := ["replace", "blend", "mask", "erase"]
const DEFAULT_UNDO_NAME := "Claude: draw"
const MAX_UNDO_NAME_LENGTH := 99
## Indexed + no current palette: the index image is not updated, so pixels would revert later.
const NO_PALETTE_MESSAGE := "The project is in indexed colour mode and Pixelorama has no current palette, so the drawing would not be kept. Select or create a palette first (pixelorama_set_palette)."
## Action names Global.undo_or_redo special-cases (texture refreshes for every cel, selection
## and resize work); a write under one of them would run that work on undo/redo.
const RESERVED_UNDO_NAMES := [
	"Draw", "Draw Shape", "Select", "Move Selection", "Scale", "Merge Layer", "Link Cel", "Unlink Cel"
]

var _util: Util


func register(handlers: Dictionary, util: RefCounted) -> void:
	_util = util as Util
	handlers["cel.get_image"] = _cel_get_image
	handlers["frame.get_image"] = _frame_get_image
	handlers["cel.put_image"] = _cel_put_image


## One cel placed at its offset, cropped to the canvas (or to `rect`, clipped to the canvas).
func _cel_get_image(params: Dictionary) -> Dictionary:
	var resolved: Variant = _util.resolve_project(params)
	if _util.is_fail(resolved):
		return resolved
	var project: Project = resolved
	var target: Variant = _util.resolve_cel(project, params)
	if _util.is_fail(target):
		return target
	var rect: Variant = _util.read_rect(project, params)
	if _util.is_fail(rect):
		return rect
	var cel: BaseCel = target["cel"]
	var source: Image = cel.get_image()
	if source == null:
		var layer: BaseLayer = project.layers[target["layer"]]
		return _util.fail(
			"UNSUPPORTED",
			(
				"Layer %d ('%s') is a %s layer and has no pixel image to read."
				% [target["layer"], layer.name, _util.layer_type_name(layer)]
			)
		)
	if source.get_format() != Image.FORMAT_RGBA8:
		var converted := Image.new()
		converted.copy_from(source)
		converted.convert(Image.FORMAT_RGBA8)
		source = converted
	var out := Image.create(rect.size.x, rect.size.y, false, Image.FORMAT_RGBA8)
	out.blit_rect(source, Rect2i(Vector2i.ZERO, source.get_size()), cel.offset - rect.position)
	var wire: Dictionary = _util.image_to_wire(out, rect.position)
	var size := source.get_size()
	wire["cel"] = {"offset": [cel.offset.x, cel.offset.y], "size": [size.x, size.y]}
	return _util.ok(wire)


## All visible layers of one frame blended, cropped to the canvas (or to `rect`).
func _frame_get_image(params: Dictionary) -> Dictionary:
	var resolved: Variant = _util.resolve_project(params)
	if _util.is_fail(resolved):
		return resolved
	var project: Project = resolved
	var frame_index: Variant = _util.resolve_frame(project, params)
	if _util.is_fail(frame_index):
		return frame_index
	var rect: Variant = _util.read_rect(project, params)
	if _util.is_fail(rect):
		return rect
	var image := project.new_empty_image()
	# blend_layers reorders project.ordered_layers while it works and restores it itself
	# before returning, so the read leaves the project unchanged.
	DrawingAlgos.blend_layers(image, project.frames[frame_index], Vector2i.ZERO, project)
	return _util.ok(_util.image_to_wire(image.get_region(rect), rect.position))


func _cel_put_image(params: Dictionary) -> Dictionary:
	var resolved: Variant = _util.resolve_project(params)
	if _util.is_fail(resolved):
		return resolved
	var project: Project = resolved
	var target: Variant = _util.resolve_cel(project, params)
	if _util.is_fail(target):
		return target
	var opts: Variant = _read_options(params)
	if _util.is_fail(opts):
		return opts
	var patch: Variant = _util.wire_to_image(params)
	if _util.is_fail(patch):
		return patch
	if patch.get_width() * patch.get_height() > _util.MAX_WRITE_PIXELS:
		return _util.fail(
			"BAD_PARAMS",
			(
				"A %dx%d patch is over the %d-pixel limit for one write. Write at most %dx%d at a time."
				% [patch.get_width(), patch.get_height(), _util.MAX_WRITE_PIXELS, _util.MAX_WRITE_SIDE_HINT, _util.MAX_WRITE_SIDE_HINT]
			),
			{"max_pixels": _util.MAX_WRITE_PIXELS}
		)
	var refusal: Variant = _refusal(project, target, opts["force"])
	if refusal != null:
		return refusal

	var patch_rect := Rect2i(opts["position"], patch.get_size())
	var rect := patch_rect.intersection(Rect2i(Vector2i.ZERO, project.size))
	var on_canvas := rect.get_area() if rect.has_area() else 0
	var result := {
		"pixels_changed": 0,
		"pixels_clipped_by_selection": 0,
		"pixels_outside_canvas": patch_rect.get_area() - on_canvas,
		"pixels_remapped": 0,
		"remapped": [],
		"bounds": null,
		"linked_frames": _linked_frames(project, target),
	}
	if on_canvas == 0:
		return _util.ok(result)

	var cel: PixelCel = target["cel"]
	var before := _region_of(cel, rect)
	# The patch cropped to the canvas, with every fully transparent pixel zeroed, so that no
	# mode can leave RGB residue in a transparent pixel.
	var source := Image.create(rect.size.x, rect.size.y, false, Image.FORMAT_RGBA8)
	source.blit_rect_mask(patch, patch, Rect2i(rect.position - patch_rect.position, rect.size), Vector2i.ZERO)
	var after := _apply_mode(before, source, opts["mode"])
	if opts["clip_to_selection"] and project.has_selection:
		var unclipped: int = _diff(before, after)["count"]
		after = _keep_selected(project, rect, before, after)
		result["pixels_clipped_by_selection"] = unclipped - _diff(before, after)["count"]
	var changed := _diff(before, after)
	if changed["count"] == 0:
		return _util.ok(result)

	var written: Variant = _write(project, target, rect, before, after, opts["undo_name"])
	if _util.is_fail(written):
		return written
	if written.get_data() != after.get_data():  # Indexed mode snapped colours to the palette.
		changed = _diff(before, written)
	result["pixels_changed"] = changed["count"]
	if changed["count"] > 0:
		var low: Vector2i = changed["low"]
		var high: Vector2i = changed["high"]
		result["bounds"] = [rect.position.x + low.x, rect.position.y + low.y, high.x - low.x + 1, high.y - low.y + 1]
	var remaps := Remaps.remaps(after, written)
	result["pixels_remapped"] = remaps["count"]
	result["remapped"] = remaps["entries"]
	return _util.ok(result)


## {mode, position, clip_to_selection, force, undo_name}, or BAD_PARAMS. Optional keys that are
## absent or null take their defaults; any other wrong value is refused, never defaulted.
func _read_options(params: Dictionary) -> Variant:
	var mode: Variant = params.get("mode", null)
	if typeof(mode) != TYPE_STRING or not MODES.has(mode):
		return _util.fail("BAD_PARAMS", "'mode' must be one of: %s." % ", ".join(MODES))
	var position := Vector2i.ZERO
	for axis in 2:
		var key: String = ["x", "y"][axis]
		var value: Variant = _util.as_int(params.get(key, null))
		if value == null or absi(value) > Util.MAX_COORDINATE:
			return _util.fail(
				"BAD_PARAMS", "'%s' must be a whole number within +-%d." % [key, Util.MAX_COORDINATE]
			)
		position[axis] = value
	var opts := {"mode": mode, "position": position}
	for key in ["clip_to_selection", "force"]:
		var flag: Variant = params.get(key, null)
		if flag == null:
			flag = key == "clip_to_selection"
		if typeof(flag) != TYPE_BOOL:
			return _util.fail("BAD_PARAMS", "'%s' must be true or false." % key)
		opts[key] = flag
	var undo_name: Variant = params.get("undo_name", null)
	if undo_name == null:
		undo_name = DEFAULT_UNDO_NAME
	if (
		typeof(undo_name) != TYPE_STRING
		or undo_name.strip_edges().is_empty()
		or undo_name.length() > MAX_UNDO_NAME_LENGTH
	):
		return _util.fail(
			"BAD_PARAMS",
			"'undo_name' must be a non-blank string of at most %d characters." % MAX_UNDO_NAME_LENGTH
		)
	if RESERVED_UNDO_NAMES.has(undo_name):
		return _util.fail(
			"BAD_PARAMS",
			"'undo_name' cannot be '%s': Pixelorama gives that name special handling. Use another name." % undo_name
		)
	opts["undo_name"] = undo_name
	return opts


## Why the cel cannot be written now, or null when it can.
func _refusal(project: Project, target: Dictionary, force: bool) -> Variant:
	var index: int = target["layer"]
	var layer: BaseLayer = project.layers[index]
	var cel: BaseCel = target["cel"]
	if cel is not PixelCel or cel is CelTileMap or layer is not PixelLayer or layer is LayerTileMap:
		return _util.fail(
			"NOT_PIXEL_LAYER",
			"Layer %d ('%s') is a %s layer; only pixel layers can be drawn on." % [index, layer.name, _util.layer_type_name(layer)]
		)
	if not force and not layer.can_layer_get_drawn():
		var why := "locked" if layer.is_locked_in_hierarchy() else "hidden"
		return _util.fail(
			"LAYER_LOCKED",
			"Layer %d ('%s') is %s (itself or through a parent group). Unlock or show it, or pass force." % [index, layer.name, why]
		)
	var busy: Variant = _util.busy_refusal(project)
	if busy != null:
		return busy
	if project.is_indexed() and not is_instance_valid(Palettes.current_palette):
		return _util.fail("BAD_PARAMS", NO_PALETTE_MESSAGE)
	var image: Image = cel.get_image()
	if image == null or image.get_format() != Image.FORMAT_RGBA8:
		return _util.fail("UNSUPPORTED", "Layer %d's image is not in RGBA8 format." % index)
	return null


## Frames whose cel on the target layer shares the target cel's image through its link set
## (the target frame included), ascending; empty when the cel is not linked.
func _linked_frames(project: Project, target: Dictionary) -> Array:
	var cel: BaseCel = target["cel"]
	var frames := []
	if cel.link_set == null or not cel.link_set.has("cels"):
		return frames
	for f in project.frames.size():
		if cel.link_set["cels"].has(project.frames[f].cels[target["layer"]]):
			frames.append(f)
	return frames


## The canvas-space `rect` of the cel as a new RGBA8 image (transparent where the cel has none).
func _region_of(cel: PixelCel, rect: Rect2i) -> Image:
	var out := Image.create(rect.size.x, rect.size.y, false, Image.FORMAT_RGBA8)
	var image: Image = cel.get_image()
	out.blit_rect(image, Rect2i(Vector2i.ZERO, image.get_size()), cel.offset - rect.position)
	return out


## `before` with `source` applied by mode, as a new image. `source` has no transparent residue.
func _apply_mode(before: Image, source: Image, mode: String) -> Image:
	var whole := Rect2i(Vector2i.ZERO, source.get_size())
	var after := Image.new()
	after.copy_from(before)
	match mode:
		"replace":
			after.copy_from(source)
		"blend":  # Source-over alpha compositing (Color.blend).
			after.blend_rect(source, whole, Vector2i.ZERO)
		"mask":
			after.blit_rect_mask(source, source, whole, Vector2i.ZERO)
		"erase":
			var clear := Image.create(whole.size.x, whole.size.y, false, Image.FORMAT_RGBA8)
			after.blit_rect_mask(clear, source, whole, Vector2i.ZERO)
	return after


## `after` where the canvas pixel is selected, `before` elsewhere. The selection map is in
## selection space: canvas = map + project.selection_offset (offset <= 0 when the selection
## extends left of or above the canvas). This is where the marching ants are drawn (their
## sprite offset is selection_offset) and what SelectionMap.return_cropped_copy (bucket fill,
## delete, image effects, moving the selection) uses. SelectionMap.is_pixel_selected (the
## brush tools) shifts by the selection rectangle's position instead, which differs only
## when the offset is negative and the map's used rectangle does not start at its origin, a
## state select_rect's move_bitmap_values never leaves and that exists only mid-transform,
## when writes are refused with BUSY.
func _keep_selected(project: Project, rect: Rect2i, before: Image, after: Image) -> Image:
	var map: SelectionMap = project.selection_map
	var mask := Image.create(rect.size.x, rect.size.y, false, map.get_format())
	mask.blit_rect(map, Rect2i(rect.position - project.selection_offset, rect.size), Vector2i.ZERO)
	var kept := Image.new()
	kept.copy_from(before)
	kept.blit_rect_mask(after, mask, Rect2i(Vector2i.ZERO, rect.size), Vector2i.ZERO)
	return kept


## The one mutation: snapshot, grow, blit, (index), shrink, snapshot, register the undo step.
## Returns the region as it now reads back, or INTERNAL after restoring the cel.
func _write(
	project: Project, target: Dictionary, rect: Rect2i, before: Image, after: Image, undo_name: String
) -> Variant:
	var cel: PixelCel = target["cel"]
	var cels: Array[BaseCel] = [cel]
	if cel.link_set != null:  # Linked cels share one image; keep their offsets together.
		cels.assign(cel.link_set["cels"])
	var undo_data := {}
	project.serialize_cel_undo_data(cels, undo_data)

	cel.ensure_canvas_rect_in_bounds(rect.position, rect.size)
	if not cel.get_cel_rect().encloses(rect):
		return _restore(undo_data, "the cel image could not be grown to the write rectangle")
	cel.image.blit_rect(after, Rect2i(Vector2i.ZERO, rect.size), rect.position - cel.offset)
	if cel.image.is_indexed:
		# Snaps to the palette, as Pixelorama does. This re-indexes the whole cel, not only the
		# written rectangle: where the palette holds the same colour twice, an index outside the
		# rectangle may change to the other duplicate while its RGB stays the same.
		cel.image.convert_rgb_to_indexed()
	cel.shrink_to_content()
	for other in cels:
		other.change_offset(cel.offset)
	var written := _region_of(cel, rect)
	if not cel.image.is_indexed and _diff(after, written)["count"] != 0:
		return _restore(undo_data, "the cel did not read back what was written")
	if cel.image.is_indexed and _diff(before, written)["count"] == 0:
		_restore(undo_data, "")  # Palette snapping put every pixel back: nothing to record.
		return written
	var redo_data := {}
	project.serialize_cel_undo_data(cels, redo_data)
	# Global.undo_or_redo refreshes textures only for its own action names, so refresh the
	# cel (timeline thumbnail) and its canvas layer here, in both directions. Built before
	# the action is opened: nothing between create_action and commit_action can fail.
	var refreshes: Array[Callable] = []
	for linked in cels:
		var frame_index := project.frames.find(linked.get_frame(project))
		if frame_index >= 0:
			refreshes.append(Global.canvas.update_texture.bind(target["layer"], frame_index, project))

	project.undo_redo.create_action(undo_name)
	project.deserialize_cel_undo_data(redo_data, undo_data)
	for refresh in refreshes:
		project.undo_redo.add_do_method(refresh)
		project.undo_redo.add_undo_method(refresh)
	project.undo_redo.add_do_method(Global.undo_or_redo.bind(false, target["frame"], target["layer"], project))
	project.undo_redo.add_undo_method(Global.undo_or_redo.bind(true, target["frame"], target["layer"], project))
	project.undo_redo.commit_action()
	return written


## Puts every image and offset in `undo_data` back, then fails with INTERNAL (`why` non-empty).
func _restore(undo_data: Dictionary, why: String) -> Variant:
	for key in undo_data:
		if key is Image:
			var d: Dictionary = undo_data[key]
			(key as Image).set_data(d["width"], d["height"], d["mipmaps"], (key as Image).get_format(), d["data"])
	for key in undo_data:
		if key is PixelCel:
			(key as PixelCel).change_offset(undo_data[key]["offset"])
			(key as PixelCel).update_texture()
	if why.is_empty():
		return null
	push_error("ClaudeBridge cel.put_image: %s; the cel was restored." % why)
	return _util.fail("INTERNAL", "The write failed (%s); the cel was left unchanged." % why)


## Pixels that differ between two same-size RGBA8 images, and their bounding box
## ({count, low, high}). Two fully transparent pixels are equal whatever their RGB. Identical
## rows are skipped with a native comparison; only differing rows are walked per pixel.
func _diff(a: Image, b: Image) -> Dictionary:
	var w := a.get_width()
	var da := a.get_data()
	var db := b.get_data()
	var count := 0
	var low := Vector2i(w, a.get_height())
	var high := Vector2i(-1, -1)
	if da != db:
		var row := w * 4
		for y in a.get_height():
			var start := y * row
			if da.slice(start, start + row) == db.slice(start, start + row):
				continue
			for x in w:
				var i := start + x * 4
				if da[i + 3] == 0 and db[i + 3] == 0:
					continue
				if da[i] == db[i] and da[i + 1] == db[i + 1] and da[i + 2] == db[i + 2] and da[i + 3] == db[i + 3]:
					continue
				count += 1
				low = Vector2i(mini(low.x, x), mini(low.y, y))
				high = Vector2i(maxi(high.x, x), maxi(high.y, y))
	return {"count": count, "low": low, "high": high}

