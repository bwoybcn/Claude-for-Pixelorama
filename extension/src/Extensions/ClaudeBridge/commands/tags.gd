extends RefCounted
## Animation tag commands: tag.add and tag.remove, each one undo step.
##
## Pixelorama stores tag frames 1-based; the wire is 0-based inclusive. Both commands mirror
## TagProperties (_on_confirmed for a new tag, _on_custom_action "delete_tag"): the whole
## animation_tags array is swapped by property do/undo, with fresh tag objects so undo
## keeps the old ones intact. Unlike the dialog, they mark the project changed
## (Global.undo_or_redo, through the view step), as every other bridge change does.

const Util := preload("res://src/Extensions/ClaudeBridge/util.gd")
const ViewStep := preload("res://src/Extensions/ClaudeBridge/commands/view.gd")
const MAX_NAME_LENGTH := 200

var _util: Util


func register(handlers: Dictionary, util: RefCounted) -> void:
	_util = util as Util
	handlers["tag.add"] = _add
	handlers["tag.remove"] = _remove


## {name: String, from: int, to: int, color?: "#rgb"|"#rrggbb"|"#rrggbbaa"} -> {index}.
## `from` and `to` are 0-based and inclusive. Without `color`, a random opaque colour, as
## Pixelorama's new-tag dialog picks.
func _add(params: Dictionary) -> Dictionary:
	var project: Variant = _util.editable_project(params)
	if _util.is_fail(project):
		return project
	var name: Variant = params.get("name", null)
	if typeof(name) != TYPE_STRING or name.strip_edges().is_empty() or name.length() > MAX_NAME_LENGTH:
		return _util.fail("BAD_PARAMS", "'name' must be a non-blank string of at most %d characters." % MAX_NAME_LENGTH)
	var count: int = project.frames.size()
	var from: Variant = _util.required_index(params, "from", count, "Frame")
	if _util.is_fail(from):
		return from
	var to: Variant = _util.required_index(params, "to", count, "Frame")
	if _util.is_fail(to):
		return to
	if from > to:
		return _util.fail("BAD_PARAMS", "'from' (%d) must not be after 'to' (%d)." % [from, to])
	var color := Color(randf(), randf(), randf())
	var raw_color: Variant = params.get("color", null)
	if raw_color != null:
		var parsed: Variant = _util.parse_hex_color(raw_color)
		if parsed == null:
			return _util.fail("BAD_PARAMS", "'color' must be #rgb, #rrggbb or #rrggbbaa.")
		color = parsed
	var tags := _util.copy_tags(project)
	tags.append(AnimationTag.new(name, color, from + 1, to + 1))
	_commit(project, "Claude: add tag", tags)
	return _util.ok({"index": tags.size() - 1})


## {index: int} -> {removed: index}.
func _remove(params: Dictionary) -> Dictionary:
	var project: Variant = _util.editable_project(params)
	if _util.is_fail(project):
		return project
	var count: int = project.animation_tags.size()
	if count == 0:
		return _util.fail("OUT_OF_RANGE", "The project has no tags.", {"count": 0})
	var index: Variant = _util.required_index(params, "index", count, "Tag")
	if _util.is_fail(index):
		return index
	var tags := _util.copy_tags(project)
	tags.remove_at(index)
	_commit(project, "Claude: remove tag", tags)
	return _util.ok({"removed": index})


func _commit(project: Project, action_name: String, tags: Array[AnimationTag]) -> void:
	var step := ViewStep.new(project)
	step.begin(action_name)
	project.undo_redo.add_do_property(project, "animation_tags", tags)
	project.undo_redo.add_undo_property(project, "animation_tags", project.animation_tags)
	step.commit()
