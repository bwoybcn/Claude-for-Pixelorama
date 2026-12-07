extends RefCounted
## Selection commands on the project in front: selection.get (read only), selection.set_rect,
## selection.clear and selection.invert. Each returns {active, rect}, as project.describe
## reports the selection (canvas coordinates; rect is [x, y, width, height] or null).
##
## Each change is one undo step built as Pixelorama's SelectionNode.commit_undo builds the
## app's own selection steps: the selection map's data and selection_offset before and after
## (SelectionNode.get_undo_data), restored through Project.deserialize_cel_undo_data, with
## Global.undo_or_redo and Project.selection_map_changed (has_selection, the marching ants,
## the transformation handles) run on do, undo and redo. The steps are named "Claude: ..."
## rather than the app's "Select": Global.undo_or_redo's special case for "Select" only
## re-uploads every cel's texture, which the app needs for its selection steps that also
## move content, and these steps never touch a cel. A change that leaves the selection as it
## was is not a step. BUSY (util.busy_refusal) comes before anything else, so a transform the
## user has in progress is never confirmed or cancelled. Nothing here moves the view.
##
## Like the app's rectangle select tool (which fills the rectangle into the canvas-sized
## selection map), a rectangle partly outside the canvas selects only its part on the canvas.

const Util := preload("res://src/Extensions/ClaudeBridge/util.gd")
const OPERATIONS := ["replace", "add", "subtract", "intersect"]

var _util: Util


func register(handlers: Dictionary, util: RefCounted) -> void:
	_util = util as Util
	handlers["selection.get"] = _get
	handlers["selection.set_rect"] = _set_rect
	handlers["selection.clear"] = _clear
	handlers["selection.invert"] = _invert


func _get(params: Dictionary) -> Dictionary:
	var project: Variant = _util.resolve_project(params)
	if _util.is_fail(project):
		return project
	return _util.ok(_util.describe_selection(project))


## {x, y, width, height, operation?: "replace"|"add"|"subtract"|"intersect"}. Mirrors
## ExtensionsApi.SelectionAPI.select_rect (SelectionNode.select_rect then commit_undo), with
## "replace" clearing first as the rectangle select tool does, all in one step.
func _set_rect(params: Dictionary) -> Dictionary:
	var project: Variant = _util.editable_project(params)
	if _util.is_fail(project):
		return project
	var rect: Variant = _rect_param(params)
	if _util.is_fail(rect):
		return rect
	var operation: Variant = params.get("operation", null)
	if operation == null:
		operation = "replace"
	if typeof(operation) != TYPE_STRING or not OPERATIONS.has(operation):
		return _util.fail("BAD_PARAMS", "'operation' must be one of: %s." % ", ".join(OPERATIONS))
	var canvas := Rect2i(Vector2i.ZERO, project.size)
	var on_canvas: Rect2i = rect.intersection(canvas)
	if not on_canvas.has_area():
		return _util.fail(
			"BAD_PARAMS",
			(
				"The rectangle [%d, %d, %d, %d] is entirely outside the %dx%d canvas; a selection covers canvas pixels only."
				% [rect.position.x, rect.position.y, rect.size.x, rect.size.y, project.size.x, project.size.y]
			)
		)
	var node: SelectionNode = Global.canvas.selection
	var before := node.get_undo_data(false)
	match operation:
		"replace":
			_clear_map(project)
			node.select_rect(on_canvas, SelectionNode.SelectionOperation.ADD)
		"add":
			node.select_rect(on_canvas, SelectionNode.SelectionOperation.ADD)
		"subtract":
			node.select_rect(on_canvas, SelectionNode.SelectionOperation.SUBTRACT)
		"intersect":
			_intersect(project, node, on_canvas)
	return _commit(project, node, before, "Claude: select")


## Mirrors SelectionNode.clear_selection(true). Nothing selected: no step.
func _clear(params: Dictionary) -> Dictionary:
	var project: Variant = _util.editable_project(params)
	if _util.is_fail(project):
		return project
	if not project.has_selection:
		return _util.ok(_util.describe_selection(project))
	var node: SelectionNode = Global.canvas.selection
	var before := node.get_undo_data(false)
	_clear_map(project)
	return _commit(project, node, before, "Claude: clear selection")


## Mirrors SelectionNode.invert: nothing selected becomes everything selected, and back.
func _invert(params: Dictionary) -> Dictionary:
	var project: Variant = _util.editable_project(params)
	if _util.is_fail(project):
		return project
	var node: SelectionNode = Global.canvas.selection
	var before := node.get_undo_data(false)
	project.selection_map.crop(project.size.x, project.size.y)
	project.selection_map.invert()
	project.selection_offset = Vector2i.ZERO
	return _commit(project, node, before, "Claude: invert selection")


## The rectangle from x, y, width, height (whole numbers; sides at least 1), or BAD_PARAMS.
func _rect_param(params: Dictionary) -> Variant:
	var n: Array[int] = []
	for key in ["x", "y", "width", "height"]:
		var value: Variant = _util.as_int(params.get(key, null))
		if value == null or absi(value) > Util.MAX_COORDINATE:
			return _util.fail("BAD_PARAMS", "'%s' must be a whole number within +-%d." % [key, Util.MAX_COORDINATE])
		n.append(value)
	if n[2] < 1 or n[3] < 1:
		return _util.fail("BAD_PARAMS", "'width' and 'height' must be at least 1.")
	return Rect2i(n[0], n[1], n[2], n[3])


## The map emptied and canvas-sized, as SelectionNode.clear_selection leaves it.
func _clear_map(project: Project) -> void:
	project.selection_map.crop(project.size.x, project.size.y)
	project.selection_map.clear()
	project.selection_offset = Vector2i.ZERO


## The selection kept only inside `rect` (canvas space). The same result as
## SelectionNode.select_rect's INTERSECT branch, which visits every pixel of the rectangle in
## script; with the map aligned to the canvas (selection_offset zero, the state outside a
## transform) it is one blit. Otherwise the app's own code does it.
func _intersect(project: Project, node: SelectionNode, rect: Rect2i) -> void:
	if project.selection_offset != Vector2i.ZERO:
		node.select_rect(rect, SelectionNode.SelectionOperation.INTERSECT)
		return
	var previous := Image.new()
	previous.copy_from(project.selection_map)
	project.selection_map.clear()
	project.selection_map.blit_rect(previous, rect, rect.position)


## Registers the step from `before` to the selection as it is now, unless nothing changed.
func _commit(project: Project, node: SelectionNode, before: Dictionary, action: String) -> Dictionary:
	var after := node.get_undo_data(false)
	var map: SelectionMap = project.selection_map
	if after[map] == before[map] and after["outline_offset"] == before["outline_offset"]:
		return _util.ok(_util.describe_selection(project))
	project.undo_redo.create_action(action)
	project.deserialize_cel_undo_data(after, before)
	project.undo_redo.add_do_property(project, "selection_offset", after["outline_offset"])
	project.undo_redo.add_undo_property(project, "selection_offset", before["outline_offset"])
	project.undo_redo.add_do_method(Global.undo_or_redo.bind(false))
	project.undo_redo.add_do_method(project.selection_map_changed)
	project.undo_redo.add_undo_method(Global.undo_or_redo.bind(true))
	project.undo_redo.add_undo_method(project.selection_map_changed)
	project.undo_redo.commit_action()
	return _util.ok(_util.describe_selection(project))
