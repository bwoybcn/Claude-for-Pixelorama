extends RefCounted
## export.run: PNG frames, a PNG spritesheet, or a GIF/APNG animation of the project in front.
##
## The bridge composes the images itself, frame by frame with DrawingAlgos.blend_layers (as
## frame.get_image reads them) and nearest-neighbour scaling, rather than through
## Export.external_export: that path opens the export progress popup, may write a GIF/APNG on
## a thread after it has returned, awaits drawn frames (which never come while Pixelorama is
## minimised), and reports file errors with a popup. GIF uses the app's own encoder
## (gdgifexporter, median-cut quantisation, as File > Export does); APNG is written as the
## app's AImgIOAPNGExporter writes it. For an animation every frame is composed first, then
## encoded one frame at a time with a wait for the next process frame in between (which comes
## even while Pixelorama is minimised), so the window keeps responding and nothing after the
## first wait reads the project. The reply comes only once the file is complete. Kind `frames`
## works the same way: every frame is composed first, then one PNG is written per process frame.
##
## The export reads only: the project's export_profile, was_exported and export_overwrite are
## not touched, and the project is not marked changed. Every output path is checked before
## anything is written. Each file is written under a temporary name beside its target and all
## of them are moved into place only once every one is complete.

const Util := preload("res://src/Extensions/ClaudeBridge/util.gd")
const FileIO := preload("res://src/Extensions/ClaudeBridge/fileio.gd")
const GIFExporter := preload("res://addons/gdgifexporter/exporter.gd")
const MedianCutQuantization := preload("res://addons/gdgifexporter/quantization/median_cut.gd")
const KINDS := ["frame", "frames", "spritesheet", "animation"]
const MAX_SCALE := 16
## Largest output image: 16384 on a side and 4096x4096 pixels in all. Pixelorama does not
## respond while one image is written, so this bounds that pause.
const MAX_OUTPUT_SIDE := 16384
const MAX_OUTPUT_PIXELS := 16777216
## Most output pixels (frames x width x height) one kind "frames" export may write.
const MAX_FRAMES_PIXELS := 134217728
## Most output pixels (frames x width x height) one animation may encode. The GIF encoder runs
## at about 2 s per million pixels on Pixelorama's main thread; the limits keep one export
## well inside the client's 120 s timeout (APNG is about 12 times faster).
const MAX_ANIMATION_PIXELS := {"gif": 16777216, "apng": 134217728}
## Most output pixels in one animation frame: one frame is encoded without a pause, so this
## bounds how long Pixelorama goes without processing (about 4 s for a GIF frame).
const MAX_ANIMATION_FRAME_PIXELS := {"gif": 2097152, "apng": 16777216}

var _util: Util
var _io: FileIO


func register(handlers: Dictionary, util: RefCounted) -> void:
	_util = util as Util
	_io = FileIO.new(_util)
	handlers["export.run"] = _run


## {kind, path, frame?, scale?: 1, columns?, overwrite?: false} -> {kind, paths, width, height}.
func _run(params: Dictionary) -> Dictionary:
	# BUSY mid-stroke or mid-transform: the export would include a half-drawn stroke.
	var resolved: Variant = _util.editable_project(params)
	if _util.is_fail(resolved):
		return resolved
	var project: Project = resolved
	var opts: Variant = _options(project, params)
	if _util.is_fail(opts):
		return opts
	var paths := _output_paths(project, opts)
	var refusal: Variant = _check_outputs(paths, opts["overwrite"])
	if refusal != null:
		return refusal
	var pairs := []
	for path: String in paths:
		pairs.append([_io.temp_path_for(path), path])
	var written: Variant = await _write_all(project, opts, pairs)
	if written != null:
		_io.discard_temps(pairs)
		return written
	if not opts["overwrite"]:  # Something may have appeared while the files were written.
		for pair: Array in pairs:
			if _io.taken(pair[1]):
				_io.discard_temps(pairs)
				return _util.fail(
					"FILE_EXISTS",
					"'%s' appeared while the export was running; nothing was written. Pass overwrite to replace it." % pair[1],
					{"path": pair[1], "existing": [pair[1]]}
				)
	var committed: Variant = _io.commit_temps(pairs)
	if committed != null:
		return committed
	var size: Vector2i = opts["size"]
	return _util.ok({"kind": opts["kind"], "paths": paths, "width": size.x, "height": size.y})


## The validated request: {kind, path, ext, frame, scale, columns, overwrite, size}, where
## size is one output image's size. Or BAD_PARAMS / OUT_OF_RANGE.
func _options(project: Project, params: Dictionary) -> Variant:
	var kind: Variant = params.get("kind", null)
	if typeof(kind) != TYPE_STRING or not KINDS.has(kind):
		return _util.fail("BAD_PARAMS", "'kind' must be one of: %s." % ", ".join(KINDS))
	var path: Variant = _io.absolute_path(params.get("path", null), "path")
	if _util.is_fail(path):
		return path
	var ext: Variant = _io.extension_in(path, ["gif", "apng"] if kind == "animation" else ["png"], "path")
	if _util.is_fail(ext):
		return ext
	var scale: Variant = _util.as_int(_or_default(params, "scale", 1))
	if scale == null or scale < 1 or scale > MAX_SCALE:
		return _util.fail("BAD_PARAMS", "'scale' must be a whole number from 1 to %d." % MAX_SCALE)
	var overwrite: Variant = _util.bool_param(params, "overwrite", false)
	if _util.is_fail(overwrite):
		return overwrite
	var count := project.frames.size()
	if kind != "frame" and params.get("frame", null) != null:
		return _util.fail("BAD_PARAMS", "'frame' only applies to kind 'frame'.")
	var frame: Variant = _util.resolve_frame(project, params)
	if _util.is_fail(frame):
		return frame
	if kind != "spritesheet" and params.get("columns", null) != null:
		return _util.fail("BAD_PARAMS", "'columns' only applies to kind 'spritesheet'.")
	var columns: Variant = _util.as_int(_or_default(params, "columns", count))
	if columns == null or columns < 1 or columns > count:
		return _util.fail(
			"BAD_PARAMS", "'columns' must be a whole number from 1 to %d (the frame count)." % count
		)
	var size: Vector2i = project.size * scale
	if kind == "spritesheet":
		size = Vector2i(size.x * columns, size.y * ceili(count / float(columns)))
	var image_over: bool = size.x * size.y > MAX_OUTPUT_PIXELS and kind != "animation"  # animations: per-frame caps below
	if size.x > MAX_OUTPUT_SIDE or size.y > MAX_OUTPUT_SIDE or image_over:
		return _util.fail(
			"BAD_PARAMS",
			(
				"The output image would be %dx%d, %d pixels, over the limit for one image (at most %d on a side and %d pixels; Pixelorama does not respond while it writes one). Use a smaller scale%s."
				% [
					size.x, size.y, size.x * size.y, MAX_OUTPUT_SIDE, MAX_OUTPUT_PIXELS,
					", fewer columns, or kind 'frames'" if kind == "spritesheet" else "",
				]
			),
			{"image_pixels": size.x * size.y, "max_image_pixels": MAX_OUTPUT_PIXELS}
		)
	if kind == "frames" and count * size.x * size.y > MAX_FRAMES_PIXELS:
		return _util.fail(
			"BAD_PARAMS",
			(
				"This is %d frames of %dx%d, %d output pixels in all; kind 'frames' may write at most %d. Use a smaller scale, or export single frames with kind 'frame'."
				% [count, size.x, size.y, count * size.x * size.y, MAX_FRAMES_PIXELS]
			),
			{"total_pixels": count * size.x * size.y, "max_pixels": MAX_FRAMES_PIXELS}
		)
	if kind == "animation":
		var refusal: Variant = _animation_refusal(count, size, ext)
		if refusal != null:
			return refusal
	return {
		"kind": kind, "path": path, "ext": ext, "frame": frame, "scale": scale,
		"columns": columns, "overwrite": overwrite, "size": size,
	}


## BAD_PARAMS when an animation of `count` frames of output `size` is over the per-frame cap
## or the total budget for its format (`ext`), else null.
func _animation_refusal(count: int, size: Vector2i, ext: String) -> Variant:
	var alternatives := "Use a smaller scale, %s, or kind 'frames' or 'spritesheet'." % (
		".apng (up to %d pixels a frame, %d in all)" % [MAX_ANIMATION_FRAME_PIXELS["apng"], MAX_ANIMATION_PIXELS["apng"]]
		if ext == "gif" else "a smaller canvas"
	)
	var per_frame: int = size.x * size.y
	if per_frame > MAX_ANIMATION_FRAME_PIXELS[ext]:
		return _util.fail(
			"BAD_PARAMS",
			(
				"Each frame of this animation would be %dx%d, %d output pixels per frame; a .%s export allows at most %d per frame (Pixelorama does not respond while it encodes a frame). %s"
				% [size.x, size.y, per_frame, ext, MAX_ANIMATION_FRAME_PIXELS[ext], alternatives]
			),
			{"frame_pixels": per_frame, "max_frame_pixels": MAX_ANIMATION_FRAME_PIXELS[ext]}
		)
	var total: int = count * per_frame
	if total > MAX_ANIMATION_PIXELS[ext]:
		return _util.fail(
			"BAD_PARAMS",
			(
				"This animation is %d frames of %dx%d, %d output pixels in all; a .%s export may encode at most %d. Use fewer frames, or: %s"
				% [count, size.x, size.y, total, ext, MAX_ANIMATION_PIXELS[ext], alternatives]
			),
			{"total_pixels": total, "max_pixels": MAX_ANIMATION_PIXELS[ext]}
		)
	return null


func _or_default(params: Dictionary, key: String, default_value: Variant) -> Variant:
	var value: Variant = params.get(key, null)
	return default_value if value == null else value


## Every file the export writes, in order. `frames` names them <stem>_0001.png upward.
func _output_paths(project: Project, opts: Dictionary) -> Array:
	var path: String = opts["path"]
	if opts["kind"] != "frames":
		return [path]
	var stem := path.get_basename()
	var paths := []
	for f in project.frames.size():
		paths.append("%s_%s.png" % [stem, str(f + 1).pad_zeros(4)])
	return paths


## Null when every path can be written: valid names in an existing, writable folder, none a
## folder, and none existing unless `overwrite` (then each must be replaceable).
func _check_outputs(paths: Array, overwrite: bool) -> Variant:
	var existing := []
	for path: String in paths:
		var place: Variant = _io.output_place(path)
		if place != null:
			return place
		if FileAccess.file_exists(path):
			existing.append(path)
	if not existing.is_empty() and not overwrite:
		var more := "" if existing.size() == 1 else " (and %d more)" % (existing.size() - 1)
		return _util.fail(
			"FILE_EXISTS",
			"'%s' already exists%s. Pass overwrite to replace it." % [existing[0], more],
			{"path": existing[0], "existing": existing}
		)
	var writable: Variant = _io.folder_writable(paths[0].get_base_dir())
	if writable != null:
		return writable
	for path: String in existing:
		var replaceable: Variant = _io.file_replaceable(path)
		if replaceable != null:
			return replaceable
	return null


## Writes every output to its temp path. Null on success, else IO_ERROR / INTERNAL.
func _write_all(project: Project, opts: Dictionary, pairs: Array) -> Variant:
	var scale: int = opts["scale"]
	match opts["kind"]:
		"frame":
			return _save_png(_frame_image(project, opts["frame"], scale), pairs[0])
		"frames":
			# Compose every frame first (nothing after the first wait reads the project), then
			# write one PNG per process frame so the window keeps responding.
			var composed: Array[Image] = []
			for f in project.frames.size():
				composed.append(_frame_image(project, f, 1))
			for f in composed.size():
				if f > 0:
					await _breathe()
				var saved: Variant = _save_png(_scaled(composed[f], scale), pairs[f])
				if saved != null:
					return saved
			return null
		"spritesheet":
			return _save_png(_sheet(project, opts["columns"], scale), pairs[0])
	# Snapshot everything the encoders need before their first await.
	var frames: Array[Image] = []
	var durations: Array[float] = []
	for f in project.frames.size():
		frames.append(_frame_image(project, f, 1))
		durations.append(_duration(project, f))
	var fps: float = project.fps
	var data: Variant
	if opts["ext"] == "gif":
		data = await _gif(frames, durations, scale)
	else:
		data = await _apng(frames, durations, fps, scale)
	if _util.is_fail(data):
		return data
	return _save_bytes(data, pairs[0])


## Frame `index` with all visible layers blended, as frame.get_image reads it, scaled.
func _frame_image(project: Project, index: int, scale: int) -> Image:
	var image := project.new_empty_image()
	DrawingAlgos.blend_layers(image, project.frames[index], Vector2i.ZERO, project)
	if image.get_format() != Image.FORMAT_RGBA8:
		image.convert(Image.FORMAT_RGBA8)
	return _scaled(image, scale)


## `image` enlarged `scale` times, nearest-neighbour (the same image when scale is 1).
func _scaled(image: Image, scale: int) -> Image:
	if scale > 1:
		var big := Image.new()
		big.copy_from(image)
		big.resize(image.get_width() * scale, image.get_height() * scale, Image.INTERPOLATE_NEAREST)
		return big
	return image


## Lets Pixelorama process one frame (input, drawing) between two encoded frames.
func _breathe() -> void:
	await (Engine.get_main_loop() as SceneTree).process_frame


## Every frame left to right, then top to bottom, `columns` to a row.
func _sheet(project: Project, columns: int, scale: int) -> Image:
	var count := project.frames.size()
	var cell := project.size * scale
	var rows := ceili(count / float(columns))
	var sheet := Image.create(cell.x * columns, cell.y * rows, false, Image.FORMAT_RGBA8)
	for f in count:
		var origin := Vector2i((f % columns) * cell.x, (f / columns) * cell.y)
		sheet.blit_rect(_frame_image(project, f, scale), Rect2i(Vector2i.ZERO, cell), origin)
	return sheet


func _duration(project: Project, index: int) -> float:
	return project.frames[index].get_duration_in_seconds(project.fps)


func _gif(frames: Array[Image], durations: Array[float], scale: int) -> Variant:
	var size: Vector2i = frames[0].get_size() * scale
	var gif = GIFExporter.new(size.x, size.y)
	for f in frames.size():
		var err: int = gif.add_frame(_scaled(frames[f], scale), durations[f], MedianCutQuantization)
		if err != 0:
			return _util.fail("INTERNAL", "The GIF encoder refused frame %d (error %d)." % [f, err])
		await _breathe()
	return gif.export_file_data()


## Adapted from AImgIOAPNGExporter.export_animation (aimg_io by 20kdc, Unlicense; see
## THIRD_PARTY_NOTICES.md), waiting for a process frame (not a drawn frame)
## after each frame.
func _apng(frames: Array[Image], durations: Array[float], fps: float, scale: int) -> Variant:
	var helper := AImgIOAPNGExporter.new()  # Supplies write_delay and write_padded_lines.
	var size: Vector2i = frames[0].get_size() * scale
	var count := frames.size()
	var stream := AImgIOAPNGStream.new()
	stream.write_magic()
	var chunk := stream.start_chunk()
	chunk.put_32(size.x)
	chunk.put_32(size.y)
	chunk.put_32(0x08060000)
	chunk.put_8(0)
	stream.write_chunk("IHDR", chunk.data_array)
	chunk = stream.start_chunk()
	chunk.put_32(count)
	chunk.put_32(0)
	stream.write_chunk("acTL", chunk.data_array)
	var sequence := 0
	for f in count:
		chunk = stream.start_chunk()
		chunk.put_32(sequence)
		sequence += 1
		chunk.put_32(size.x)
		chunk.put_32(size.y)
		chunk.put_32(0)
		chunk.put_32(0)
		helper.write_delay(chunk, durations[f], fps)
		chunk.put_8(0)
		chunk.put_8(0)
		stream.write_chunk("fcTL", chunk.data_array)
		chunk = stream.start_chunk()
		if f != 0:
			chunk.put_32(sequence)
			sequence += 1
		var pixels := stream.start_chunk()
		helper.write_padded_lines(pixels, _scaled(frames[f], scale))
		chunk.put_data(pixels.data_array.compress(FileAccess.COMPRESSION_DEFLATE))
		stream.write_chunk("IDAT" if f == 0 else "fdAT", chunk.data_array)
		await _breathe()
	stream.write_chunk("IEND", PackedByteArray())
	return stream.finish()


## Writes `image` as PNG to the pair's temp path. Null, or IO_ERROR naming the final path.
func _save_png(image: Image, pair: Array) -> Variant:
	var err := image.save_png(pair[0])
	if err != OK:
		return _write_failed(pair[1], err)
	return null


func _save_bytes(data: PackedByteArray, pair: Array) -> Variant:
	var file := FileAccess.open(pair[0], FileAccess.WRITE)
	if file == null:
		return _write_failed(pair[1], FileAccess.get_open_error())
	file.store_buffer(data)
	var err := file.get_error()
	file.close()
	if err != OK:
		return _write_failed(pair[1], err)
	return null


func _write_failed(path: String, err: Error) -> Dictionary:
	return _util.fail(
		"IO_ERROR", "Writing '%s' failed (%s); nothing was written." % [path, error_string(err)], {"path": path}
	)
