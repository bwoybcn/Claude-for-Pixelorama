extends RefCounted
## Frame commands: frame.add, frame.remove, frame.duplicate, frame.move, frame.set_duration.
##
## Each change is one undo step built like Pixelorama's own timeline actions (the function
## each mirrors is named on it; Pixelorama, MIT, see THIRD_PARTY_NOTICES.md), from Project's
## reversible primitives, except that the view is kept by commands/view.gd instead of
## change_cel(index captured at creation).
## Animation tags shift exactly as the app shifts them. Everything is validated before the
## action is created; a request that would change nothing makes no undo step.

const Util := preload("res://src/Extensions/ClaudeBridge/util.gd")
const ViewStep := preload("res://src/Extensions/ClaudeBridge/commands/view.gd")
const MAX_DURATION := 100.0

var _util: Util


func register(handlers: Dictionary, util: RefCounted) -> void:
	_util = util as Util
	handlers["frame.add"] = _add
	handlers["frame.remove"] = _remove
	handlers["frame.duplicate"] = _duplicate
	handlers["frame.move"] = _move
	handlers["frame.set_duration"] = _set_duration


## {after?: int (-1 = at the start; default the current frame)} -> {index}.
## Mirrors AnimationTimeline.add_frame, reusing its undo_redo_add_frames helper (new empty
## frame, linked layers' cels, tag shifting), which binds no change_cel.
func _add(params: Dictionary) -> Dictionary:
	var project: Variant = _util.editable_project(params)
	if _util.is_fail(project):
		return project
	var after: Variant = params.get("after", null)
	if _util.as_int(after) != -1:
		after = _util.index_param(params, "after", project.current_frame, project.frames.size(), "Frame")
		if _util.is_fail(after):
			return after
	else:
		after = -1
	var index: int = after + 1
	var step := ViewStep.new(project)
	step.begin("Claude: add frame")
	# The helper copies linked layers' cels from project.current_frame. Point it, for this
	# synchronous call only, at the frame the new one follows (frame 0 when inserting first).
	var current: int = project.current_frame
	project.current_frame = maxi(after, 0)
	Global.animation_timeline.undo_redo_add_frames(PackedInt32Array([index]))
	project.current_frame = current
	step.commit()
	return _util.ok({"index": index})


## {frames: [int]} (any order, repeats allowed) -> {removed: [int] ascending}.
## Mirrors AnimationTimeline.delete_frames, refusing to remove every frame.
func _remove(params: Dictionary) -> Dictionary:
	var project: Variant = _util.editable_project(params)
	if _util.is_fail(project):
		return project
	var raw: Variant = params.get("frames", null)
	if typeof(raw) != TYPE_ARRAY or raw.is_empty():
		return _util.fail("BAD_PARAMS", "'frames' must be a non-empty list of frame indices.")
	var indices := PackedInt32Array()
	var count: int = project.frames.size()
	for item in raw:
		var f: Variant = _util.as_int(item)
		if f == null:
			return _util.fail("BAD_PARAMS", "'frames' must hold whole numbers, got %s." % str(item))
		if f < 0 or f >= count:
			return _util.fail(
				"OUT_OF_RANGE",
				"Frame %d does not exist: the project has %d (0 to %d)." % [f, count, count - 1],
				{"count": count}
			)
		if not indices.has(f):
			indices.append(f)
	indices.sort()
	if indices.size() >= count:
		return _util.fail("BAD_PARAMS", "A project must keep at least one frame; this would remove all %d." % count)
	var removed: Array[Frame] = []
	for f in indices:
		removed.append(project.frames[f])
	var tags := _tags_after_removal(project, indices)
	var step := ViewStep.new(project)
	step.begin("Claude: remove frame")
	project.undo_redo.add_do_method(project.remove_frames.bind(indices))
	project.undo_redo.add_undo_method(project.add_frames.bind(removed, indices))
	project.undo_redo.add_do_property(project, "animation_tags", tags)
	project.undo_redo.add_undo_property(project, "animation_tags", project.animation_tags)
	step.commit()
	return _util.ok({"removed": Array(indices)})


## {frame: int} -> {index}: a copy directly after the original.
## Mirrors AnimationTimeline.copy_frames for one frame (content copied; cels of layers with
## new_cels_linked linked to the original instead; tags shifted).
func _duplicate(params: Dictionary) -> Dictionary:
	var project: Variant = _util.editable_project(params)
	if _util.is_fail(project):
		return project
	var f: Variant = _util.required_index(params, "frame", project.frames.size(), "Frame")
	if _util.is_fail(f):
		return f
	var index: int = f + 1
	var source: Frame = project.frames[f]
	var copy := Frame.new()
	copy.duration = source.duration
	# Everything is built before the action is opened; only do/undo operations go inside it.
	var links: Array[Callable] = []  # [do, undo, do, undo, ...] for cels linked for the first time
	for l in project.layers.size():
		var src_cel: BaseCel = source.cels[l]
		var new_cel: BaseCel = src_cel.duplicate_cel()
		if project.layers[l].new_cels_linked:
			if src_cel.link_set == null:
				src_cel.link_set = {}
				links.append(project.layers[l].link_cel.bind(src_cel, src_cel.link_set))
				links.append(project.layers[l].link_cel.bind(src_cel, null))
			new_cel.set_content(src_cel.get_content(), src_cel.image_texture)
			new_cel.link_set = src_cel.link_set
		else:
			new_cel.set_content(src_cel.copy_content())
		copy.cels.append(new_cel)
	var tags := _util.copy_tags(project)
	for tag in tags:
		if index >= tag.from and index <= tag.to:
			tag.to += 1
		elif index < tag.from:
			tag.from += 1
			tag.to += 1
	var step := ViewStep.new(project)
	step.begin("Claude: duplicate frame")
	for i in range(0, links.size(), 2):
		project.undo_redo.add_do_method(links[i])
		project.undo_redo.add_undo_method(links[i + 1])
	project.undo_redo.add_do_method(project.add_frames.bind([copy], PackedInt32Array([index])))
	project.undo_redo.add_undo_method(project.remove_frames.bind(PackedInt32Array([index])))
	project.undo_redo.add_do_property(project, "animation_tags", tags)
	project.undo_redo.add_undo_property(project, "animation_tags", project.animation_tags)
	step.commit()
	return _util.ok({"index": index})


## {from: int, to: int} -> {index}: `to` is the frame's index afterwards.
## Mirrors FrameButton._drop_data (move branch) for one frame, tags included.
func _move(params: Dictionary) -> Dictionary:
	var project: Variant = _util.editable_project(params)
	if _util.is_fail(project):
		return project
	var count: int = project.frames.size()
	var from: Variant = _util.required_index(params, "from", count, "Frame")
	if _util.is_fail(from):
		return from
	var to: Variant = _util.required_index(params, "to", count, "Frame")
	if _util.is_fail(to):
		return to
	if from == to:
		return _util.ok({"index": to})
	var drop := PackedInt32Array([from])
	var to_frames := PackedInt32Array([to])
	var tags := _util.copy_tags(project)
	for tag in tags:
		if tag.from - 1 in drop:
			if tag.frames_array().all(func(element): return element in drop):
				tag.from += to_frames[0] - drop[0]
				tag.to += to_frames[0] - drop[0]
				continue
		var new_from := tag.from
		var new_to := tag.to
		for i in drop:  # Frames taken away.
			if tag.has_frame(i):
				new_to -= 1
			elif i < tag.to - 1:
				new_from -= 1
				new_to -= 1
		tag.from = new_from
		tag.to = new_to
		for i in to_frames:  # Frames added back.
			if tag.has_frame(i) or i == tag.to:
				tag.to += 1
			elif i < tag.from - 1:
				tag.from += 1
				tag.to += 1
	var step := ViewStep.new(project)
	step.begin("Claude: move frame")
	project.undo_redo.add_do_property(project, "animation_tags", tags)
	project.undo_redo.add_undo_property(project, "animation_tags", project.animation_tags)
	project.undo_redo.add_do_method(project.move_frames.bind(drop, to_frames))
	project.undo_redo.add_undo_method(project.move_frames.bind(to_frames, drop))
	step.commit()
	return _util.ok({"index": to})


## {frame: int, duration: number (0 < d <= 100)} -> {index, duration}.
## Mirrors FrameProperties._on_FrameProperties_confirmed (duration only).
func _set_duration(params: Dictionary) -> Dictionary:
	var project: Variant = _util.editable_project(params)
	if _util.is_fail(project):
		return project
	var f: Variant = _util.required_index(params, "frame", project.frames.size(), "Frame")
	if _util.is_fail(f):
		return f
	var duration: Variant = params.get("duration", null)
	if typeof(duration) not in [TYPE_INT, TYPE_FLOAT] or not is_finite(duration):
		return _util.fail("BAD_PARAMS", "'duration' must be a number (a multiplier of the frame time).")
	if duration <= 0 or duration > MAX_DURATION:
		return _util.fail("BAD_PARAMS", "'duration' must be greater than 0 and at most %d, got %s." % [MAX_DURATION, str(duration)])
	var frame: Frame = project.frames[f]
	if frame.duration != float(duration):
		var step := ViewStep.new(project)
		step.begin("Claude: frame duration")
		project.undo_redo.add_do_property(frame, "duration", float(duration))
		project.undo_redo.add_undo_property(frame, "duration", frame.duration)
		step.commit()
	return _util.ok({"index": f, "duration": frame.duration})


## The tags after removing the frames at `indices` (ascending). Port of the tag loop in
## AnimationTimeline.delete_frames (Pixelorama, MIT; see THIRD_PARTY_NOTICES.md): a tag
## shrinks, shifts, or goes when its last frame goes.
func _tags_after_removal(project: Project, indices: PackedInt32Array) -> Array[AnimationTag]:
	var tags := _util.copy_tags(project)
	var frame_correction := 0
	for f in indices:
		f -= frame_correction
		var tag_correction := 0
		for tag_ind in tags.size():
			var tag: AnimationTag = tags[tag_ind - tag_correction]
			if f + 1 >= tag.from and f + 1 <= tag.to:
				if tag.from == tag.to:
					tags.erase(tag)
					tag_correction += 1
				else:
					tag.to -= 1
			elif f + 1 < tag.from:
				tag.from -= 1
				tag.to -= 1
		frame_correction += 1
	return tags
