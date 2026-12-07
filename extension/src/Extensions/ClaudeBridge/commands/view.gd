extends RefCounted
## One bridge undo step that keeps the user's view. Use one instance per action:
##     var step := ViewStep.new(project)
##     step.begin("Claude: add frame")   # creates the action
##     ...add the step's own do/undo operations...
##     step.commit()                     # commits it
##
## The view rule: after the do, and after every later undo or redo of this step, the view is
## on the same Frame object and the same layer object it was on just before that run,
## wherever they still exist. Pixelorama's own timeline actions bind change_cel(index) with
## the index captured when the action was made, which moves the view on undo/redo once
## indices have shifted; this step instead records the objects at the start of each run
## (_capture, first operation in both lists) and selects them again at the end (_restore,
## last but one, before Global.undo_or_redo).
##
## When the frame or layer the user was on has been removed by the run, the view moves to
## the nearest survivor: frames prefer the next one, then the previous (as
## AnimationTimeline.delete_frames does); layers prefer the one below, then above (as
## _on_RemoveLayer_pressed does). That move is remembered, and the opposite run of this same
## step moves the view back to the original object when the view is still on the survivor
## it fell to (so undoing a removal returns the user to the restored frame or layer).
##
## Lifetime: the operations are bound with this object as an extra argument, so the
## project's UndoRedo keeps it alive for as long as the step is in the history, even after
## the extension node is freed (Godot's UndoRedo skips operations whose object is gone,
## which would leave the view on a stale index). The project itself is held weakly.

var _project: WeakRef
# Set by _capture, read and cleared by _restore within one run.
var _frames: Array = []
var _layers: Array = []
var _frame_index := -1
var _layer_index := -1
# The fallback the last run made ({from: object, to: object}), or empty.
var _frame_fallback := {}
var _layer_fallback := {}


func _init(project: Project) -> void:
	_project = weakref(project)


func begin(action_name: String) -> void:
	var project: Project = _project.get_ref()
	project.undo_redo.create_action(action_name)
	project.undo_redo.add_do_method(_capture.bind(self))
	project.undo_redo.add_undo_method(_capture.bind(self))


func commit() -> void:
	var project: Project = _project.get_ref()
	project.undo_redo.add_do_method(_restore.bind(self))
	project.undo_redo.add_undo_method(_restore.bind(self))
	project.undo_redo.add_do_method(Global.undo_or_redo.bind(false))
	project.undo_redo.add_undo_method(Global.undo_or_redo.bind(true))
	project.undo_redo.commit_action()


func _capture(_keep_alive: RefCounted) -> void:
	var project: Project = _project.get_ref()
	if project == null:
		return
	_frames = project.frames.duplicate()
	_layers = project.layers.duplicate()
	_frame_index = project.current_frame
	_layer_index = project.current_layer


func _restore(_keep_alive: RefCounted) -> void:
	var project: Project = _project.get_ref()
	if project == null:
		return
	var frame_pick := _pick(project.frames, _frames, _frame_index, true, _frame_fallback)
	var layer_pick := _pick(project.layers, _layers, _layer_index, false, _layer_fallback)
	_frame_fallback = frame_pick["fallback"]
	_layer_fallback = layer_pick["fallback"]
	_frames = []
	_layers = []
	var frame: int = frame_pick["index"]
	var layer: int = layer_pick["index"]
	# Drop selected cels that no longer exist (the timeline primitives clear the list; the
	# property-only steps leave it as the user had it).
	for i in range(project.selected_cels.size() - 1, -1, -1):
		var cel_ref: Array = project.selected_cels[i]
		if cel_ref[0] >= project.frames.size() or cel_ref[1] >= project.layers.size():
			project.selected_cels.remove_at(i)
	if project == Global.current_project:
		# Refreshes the timeline, the layer settings, and redraws every canvas layer.
		project.change_cel(frame, layer)
	else:
		project.current_frame = frame
		project.current_layer = layer
		if project.selected_cels.is_empty():
			project.selected_cels.append([frame, layer])


## {index, fallback}: where `before[index]` is in `now`; when it is gone, the nearest survivor
## (`prefer_after`: next then previous, else previous then next) and the fallback made. If
## the last run fell back from X to the object captured now and X is back, X is chosen.
func _pick(now: Array, before: Array, index: int, prefer_after: bool, last: Dictionary) -> Dictionary:
	var none := {}
	if index < 0 or index >= before.size():
		return {"index": clampi(index, 0, now.size() - 1), "fallback": none}
	var was: Variant = before[index]
	if not last.is_empty() and last["to"] == was and now.has(last["from"]):
		return {"index": now.find(last["from"]), "fallback": none}
	var found := now.find(was)
	if found >= 0:
		return {"index": found, "fallback": none}
	var after := range(index + 1, before.size())
	var earlier := range(index - 1, -1, -1)
	for i in (after + earlier) if prefer_after else (earlier + after):
		found = now.find(before[i])
		if found >= 0:
			return {"index": found, "fallback": {"from": was, "to": before[i]}}
	return {"index": clampi(index, 0, now.size() - 1), "fallback": none}
