extends RefCounted
## History commands: history.undo and history.redo on the project in front, through
## Project.commit_undo / commit_redo, the same path as Edit > Undo and Edit > Redo.

const Util := preload("res://src/Extensions/ClaudeBridge/util.gd")

var _util: Util


func register(handlers: Dictionary, util: RefCounted) -> void:
	_util = util as Util
	handlers["history.undo"] = _undo
	handlers["history.redo"] = _redo


## {undone: name of the step undone, or null when there is nothing to undo}.
func _undo(params: Dictionary) -> Dictionary:
	var project: Variant = _util.editable_project(params)
	if _util.is_fail(project):
		return project
	var undo_redo: UndoRedo = project.undo_redo
	if not undo_redo.has_undo():
		return _util.ok({"undone": null})
	var name := undo_redo.get_current_action_name()
	var step := undo_redo.get_current_action()
	project.commit_undo()
	if undo_redo.get_current_action() == step:
		return _util.fail("INTERNAL", "Pixelorama did not undo '%s'." % name)
	return _util.ok({"undone": name})


## {redone: name of the step redone, or null when there is nothing to redo}.
func _redo(params: Dictionary) -> Dictionary:
	var project: Variant = _util.editable_project(params)
	if _util.is_fail(project):
		return project
	var undo_redo: UndoRedo = project.undo_redo
	if not undo_redo.has_redo():
		return _util.ok({"redone": null})
	var step := undo_redo.get_current_action()
	project.commit_redo()
	if undo_redo.get_current_action() == step:
		return _util.fail("INTERNAL", "Pixelorama did not redo the next step.")
	return _util.ok({"redone": undo_redo.get_current_action_name()})
