extends RefCounted
## Layer commands: layer.add, layer.remove, layer.move, layer.set_props; and cel.select.
##
## Each layer change is one undo step built like Pixelorama's own timeline actions (the
## function each mirrors is named on it) from Project.add_layers/remove_layers/move_layers
## and property do/undo, with the view kept by commands/view.gd. cel.select is the one
## command that moves the user's view, and it is not an undo step.

const Util := preload("res://src/Extensions/ClaudeBridge/util.gd")
const ViewStep := preload("res://src/Extensions/ClaudeBridge/commands/view.gd")
const LAYER_TYPES := ["pixel", "group"]
## Every layer type name the bridge reports (util.layer_type_name); the rest are UNSUPPORTED.
const KNOWN_LAYER_TYPES := ["pixel", "group", "3d", "tilemap", "audio"]
const BOOL_PROPS := ["visible", "locked", "new_cels_linked"]
const SET_PROPS_KEYS := ["layer", "project_id", "name", "visible", "locked", "opacity", "blend_mode", "new_cels_linked"]
const MAX_NAME_LENGTH := 200

var _util: Util


func register(handlers: Dictionary, util: RefCounted) -> void:
	_util = util as Util
	handlers["layer.add"] = _add
	handlers["layer.remove"] = _remove
	handlers["layer.move"] = _move
	handlers["layer.set_props"] = _set_props
	handlers["cel.select"] = _select


## {above?: int (default the current layer), name?: String, type?: "pixel"|"group"} -> {index}.
## Mirrors AnimationTimeline.add_layer, except the place: directly above `above`, with the
## same parent as `above` (above a group means above the whole group, not inside it).
func _add(params: Dictionary) -> Dictionary:
	var project: Variant = _util.editable_project(params)
	if _util.is_fail(project):
		return project
	var type: Variant = params.get("type", null)
	if type == null:
		type = "pixel"
	if typeof(type) != TYPE_STRING or not KNOWN_LAYER_TYPES.has(type):
		return _util.fail(
			"BAD_PARAMS",
			"'type' must be one of: %s (lowercase); the bridge adds \"pixel\" and \"group\"." % ", ".join(KNOWN_LAYER_TYPES)
		)
	if not LAYER_TYPES.has(type):
		return _util.fail("UNSUPPORTED", "The bridge adds pixel and group layers only, not '%s'." % type)
	var above: Variant = _util.index_param(params, "above", project.current_layer, project.layers.size(), "Layer")
	if _util.is_fail(above):
		return above
	var name: Variant = params.get("name", null)
	if name != null:
		var bad: Variant = _name_refusal(name)
		if bad != null:
			return bad
	var layer: BaseLayer = PixelLayer.new(project) if type == "pixel" else GroupLayer.new(project)
	if name != null:
		layer.name = name  # Otherwise project_layer_added gives Pixelorama's default name.
	layer.parent = project.layers[above].parent
	var cels := []
	for frame in project.frames:
		cels.append(layer.new_empty_cel())
	var index: int = above + 1
	var step := ViewStep.new(project)
	step.begin("Claude: add layer")
	project.undo_redo.add_do_method(project.add_layers.bind([layer], PackedInt32Array([index]), [cels]))
	project.undo_redo.add_undo_method(project.remove_layers.bind(PackedInt32Array([index])))
	step.commit()
	return _util.ok({"index": index})


## {layer: int} -> {removed: [int]}: the layer and, for a group, everything inside it.
## Mirrors AnimationTimeline._on_RemoveLayer_pressed, refusing to remove every layer.
func _remove(params: Dictionary) -> Dictionary:
	var project: Variant = _util.editable_project(params)
	if _util.is_fail(project):
		return project
	var index: Variant = _util.required_index(params, "layer", project.layers.size(), "Layer")
	if _util.is_fail(index):
		return index
	var indices := _block(project, index)
	if indices.size() >= project.layers.size():
		return _util.fail(
			"BAD_PARAMS",
			"Removing layer %d would leave the project without layers (a group takes its children with it)." % index
		)
	var layers: Array[BaseLayer] = []
	var cels := []
	for i in indices:
		layers.append(project.layers[i])
		var column := []
		for frame in project.frames:
			column.append(frame.cels[i])
		cels.append(column)
	var step := ViewStep.new(project)
	step.begin("Claude: remove layer")
	project.undo_redo.add_do_method(project.remove_layers.bind(indices))
	project.undo_redo.add_undo_method(project.add_layers.bind(layers, indices, cels))
	step.commit()
	return _util.ok({"removed": Array(indices)})


## {from: int, to: int, parent?: int|null} -> {index}. `to` is the layer's index afterwards; a
## group moves with everything inside it. `parent` (index before the move of a group, or
## null/-1 for the top level) sets the layer's group; absent, the layer keeps its group.
## The result must be a valid hierarchy (every layer directly inside its group's run), else
## BAD_PARAMS. Mirrors LayerMainButton._drop_data (move branch) for one layer.
func _move(params: Dictionary) -> Dictionary:
	var project: Variant = _util.editable_project(params)
	if _util.is_fail(project):
		return project
	var count: int = project.layers.size()
	var from: Variant = _util.required_index(params, "from", count, "Layer")
	if _util.is_fail(from):
		return from
	var to: Variant = _util.required_index(params, "to", count, "Layer")
	if _util.is_fail(to):
		return to
	var block := _block(project, from)
	var size := block.size()
	if to < size - 1:
		return _util.fail(
			"OUT_OF_RANGE",
			"Layer %d moves with the %d layers inside it, so it cannot end below index %d." % [from, size - 1, size - 1]
		)
	var root: BaseLayer = project.layers[from]
	var parent: Variant = _parent_param(project, params, block, root)
	if _util.is_fail(parent):
		return parent
	var new_parent: BaseLayer = parent
	var rest: Array = []
	for i in count:
		if not block.has(i):
			rest.append(project.layers[i])
	var order: Array = rest.slice(0, to - size + 1)
	for i in block:
		order.append(project.layers[i])
	order.append_array(rest.slice(to - size + 1))
	var parents := {}
	for layer in project.layers:
		parents[layer] = layer.parent
	parents[root] = new_parent
	if order == Array(project.layers) and new_parent == root.parent:
		return _util.ok({"index": to})
	if not _hierarchy_ok(order, parents):
		return _util.fail(
			"BAD_PARAMS",
			(
				"Layer %d at index %d with parent %s would split a group from its children; give 'parent' (a group's index, or -1 for the top level) to say where it belongs."
				% [from, to, "none" if new_parent == null else "'%s'" % new_parent.name]
			)
		)
	var from_parents := []
	for i in block:
		from_parents.append(project.layers[i].parent)
	var to_parents := from_parents.duplicate()
	to_parents[-1] = new_parent
	var to_indices := PackedInt32Array(range(to - size + 1, to + 1))
	var step := ViewStep.new(project)
	step.begin("Claude: move layer")
	project.undo_redo.add_do_method(project.move_layers.bind(block, to_indices, to_parents))
	project.undo_redo.add_undo_method(project.move_layers.bind(to_indices, block, from_parents))
	step.commit()
	return _util.ok({"index": to})


## {layer: int, name?, visible?, locked?, opacity? (0..1), blend_mode?, new_cels_linked?}
## -> the layer's describe entry. All given properties change in one step; values equal to
## the current ones are skipped, and nothing left to change makes no step. Mirrors the
## property actions of LayerButton (rename, visibility, lock) and AnimationTimeline
## (opacity slider, blend mode menu).
func _set_props(params: Dictionary) -> Dictionary:
	var project: Variant = _util.editable_project(params)
	if _util.is_fail(project):
		return project
	var index: Variant = _util.required_index(params, "layer", project.layers.size(), "Layer")
	if _util.is_fail(index):
		return index
	for key in params:
		if not SET_PROPS_KEYS.has(key):
			return _util.fail("BAD_PARAMS", "Unknown layer property '%s'; use name, visible, locked, opacity, blend_mode or new_cels_linked." % key)
	var layer: BaseLayer = project.layers[index]
	var wanted: Variant = _wanted_props(params, layer)
	if _util.is_fail(wanted):
		return wanted
	if wanted.is_empty():
		return _util.fail("BAD_PARAMS", "Nothing to change: give at least one of name, visible, locked, opacity, blend_mode, new_cels_linked.")
	var changes := {}
	for key in wanted:
		if layer.get(key) != wanted[key]:
			changes[key] = wanted[key]
	if not changes.is_empty():
		var step := ViewStep.new(project)
		step.begin("Claude: layer properties")
		for key in changes:
			project.undo_redo.add_do_property(layer, key, changes[key])
			project.undo_redo.add_undo_property(layer, key, layer.get(key))
		# Every layer button (its own and its children's eye/lock look, the link icon); the
		# view step's change_cel then refreshes the canvas and the opacity/blend controls.
		var buttons := Callable(Global.animation_timeline, "update_layer_expanded_status")
		project.undo_redo.add_do_method(buttons)
		project.undo_redo.add_undo_method(buttons)
		step.commit()
	return _util.ok(_util.describe_layer(project, index))


## {frame?: int, layer?: int} (default: the current one) -> {current_frame, current_layer}.
## Selects that one cel, as clicking it in the timeline does. Not an undo step.
func _select(params: Dictionary) -> Dictionary:
	var project: Variant = _util.editable_project(params)
	if _util.is_fail(project):
		return project
	var target: Variant = _util.resolve_cel(project, params)
	if _util.is_fail(target):
		return target
	project.selected_cels.clear()
	project.change_cel(target["frame"], target["layer"])
	return _util.ok({"current_frame": project.current_frame, "current_layer": project.current_layer})


## Validated {property: value} from the request, or BAD_PARAMS / UNSUPPORTED.
func _wanted_props(params: Dictionary, layer: BaseLayer) -> Variant:
	var wanted := {}
	if params.get("name", null) != null:
		var bad: Variant = _name_refusal(params["name"])
		if bad != null:
			return bad
		wanted["name"] = params["name"]
	for key in BOOL_PROPS:
		var value: Variant = params.get(key, null)
		if value == null:
			continue
		if typeof(value) != TYPE_BOOL:
			return _util.fail("BAD_PARAMS", "'%s' must be true or false." % key)
		if key == "new_cels_linked" and layer is not PixelLayer:
			return _util.fail("BAD_PARAMS", "'new_cels_linked' applies to pixel layers only.")
		wanted[key] = value
	var opacity: Variant = params.get("opacity", null)
	if opacity != null:
		if typeof(opacity) not in [TYPE_INT, TYPE_FLOAT] or not (opacity >= 0.0 and opacity <= 1.0):
			return _util.fail("BAD_PARAMS", "'opacity' must be a number from 0 to 1.")
		if not layer.animated_params.get("opacity", {}).is_empty():
			return _util.fail("UNSUPPORTED", "Layer '%s' has opacity keyframes; change its opacity in Pixelorama." % layer.name)
		wanted["opacity"] = float(opacity)
	var blend: Variant = params.get("blend_mode", null)
	if blend != null:
		var names := []
		for key in BaseLayer.BlendModes.keys():
			if key != "PASS_THROUGH" or layer is GroupLayer:
				names.append(key.to_lower())
		if typeof(blend) != TYPE_STRING or not names.has(blend):
			return _util.fail("BAD_PARAMS", "'blend_mode' must be one of: %s." % ", ".join(names))
		wanted["blend_mode"] = BaseLayer.BlendModes[blend.to_upper()]
	return wanted


func _name_refusal(name: Variant) -> Variant:
	if typeof(name) != TYPE_STRING or name.strip_edges().is_empty() or name.length() > MAX_NAME_LENGTH:
		return _util.fail("BAD_PARAMS", "'name' must be a non-blank string of at most %d characters." % MAX_NAME_LENGTH)
	return null


## The indices of layer `index` and everything inside it, ascending (the layer last). A
## group's descendants sit directly below it in a valid hierarchy.
func _block(project: Project, index: int) -> PackedInt32Array:
	var layer: BaseLayer = project.layers[index]
	var block := PackedInt32Array()
	for i in index:
		if layer.is_ancestor_of(project.layers[i]):
			block.append(i)
	block.append(index)
	return block


## The layer's new parent from `params.parent` (a group outside the moving block; null or
## -1 for the top level; absent: unchanged), or BAD_PARAMS / OUT_OF_RANGE.
func _parent_param(project: Project, params: Dictionary, block: PackedInt32Array, root: BaseLayer) -> Variant:
	if not params.has("parent"):
		return root.parent
	var raw: Variant = params["parent"]
	if raw == null or _util.as_int(raw) == -1:
		return null
	var index: Variant = _util.index_param(params, "parent", 0, project.layers.size(), "Layer")
	if _util.is_fail(index):
		return index
	if block.has(index):
		return _util.fail("BAD_PARAMS", "A layer cannot be put inside itself or inside a layer it contains.")
	var group: BaseLayer = project.layers[index]
	if not group.accepts_child(root):
		return _util.fail("BAD_PARAMS", "Layer %d ('%s') is not a group, so it cannot hold layers." % [index, group.name])
	return group


## True when every layer in `order` (bottom to top) sits directly inside its parent's run:
## scanning from the top, a layer's parent must be one of the groups still open above it.
func _hierarchy_ok(order: Array, parents: Dictionary) -> bool:
	var open: Array = []  # Enclosing groups, outermost first.
	for i in range(order.size() - 1, -1, -1):
		var layer: BaseLayer = order[i]
		var parent: Variant = parents[layer]
		if parent == null:
			open.clear()
		else:
			var at := open.rfind(parent)
			if at < 0:
				return false
			open.resize(at + 1)
		if layer is GroupLayer:
			open.append(layer)
	return true
