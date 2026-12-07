extends RefCounted
## Session commands: ping, app.info, app.quit. (hello is answered by server.gd.)

const Util := preload("res://src/Extensions/ClaudeBridge/util.gd")

var _util: Util


func register(handlers: Dictionary, util: RefCounted) -> void:
	_util = util as Util
	handlers["ping"] = _ping
	handlers["app.info"] = _app_info
	handlers["app.quit"] = _app_quit


func _ping(_params: Dictionary) -> Dictionary:
	var tree := Engine.get_main_loop() as SceneTree
	return _util.ok(
		{"pong": true, "frames": Engine.get_process_frames(), "paused": tree.paused}
	)


func _app_info(_params: Dictionary) -> Dictionary:
	var projects := []
	for project: Project in Global.projects:
		projects.append(_util.project_summary(project))
	var current_id := ""
	if is_instance_valid(Global.current_project):
		current_id = str(Global.current_project.get_instance_id())
	return _util.ok(
		{
			"pixelorama_version": _util.pixelorama_version(),
			"api_version": _util.api_version(),
			"extension_version": Util.EXTENSION_VERSION,
			"eval_enabled": _util.eval_enabled,
			"current_project_id": current_id,
			"projects": projects,
			"tabs": Global.tabs.tab_count,
			"dialogs": _visible_dialogs(),
		}
	)


## Names of the dialogs showing now, sorted: every visible window under Pixelorama's Dialogs
## node, and every visible AcceptDialog (ConfirmationDialog, FileDialog) anywhere. Menus and
## tooltips are not counted. Lets a client check that a command opened no dialog.
func _visible_dialogs() -> Array:
	var names := []
	var dialogs_node: Node = Global.control.get_node_or_null("Dialogs")
	_collect_dialogs((Engine.get_main_loop() as SceneTree).root, dialogs_node, names)
	names.sort()
	return names


func _collect_dialogs(node: Node, dialogs_node: Node, names: Array) -> void:
	for child in node.get_children(true):
		if child is Window and (child as Window).visible:
			if child is AcceptDialog or (dialogs_node != null and dialogs_node.is_ancestor_of(child)):
				names.append(str(child.name))
		_collect_dialogs(child, dialogs_node, names)


## Quits through get_tree().quit(), the same clean path as Pixelorama's own quit,
## so Main._exit_tree removes the .running marker. Refuses when projects have
## unsaved changes unless discard_unsaved is true.
func _app_quit(params: Dictionary) -> Dictionary:
	var discard: Variant = params.get("discard_unsaved", false)
	if typeof(discard) != TYPE_BOOL:
		return _util.fail("BAD_PARAMS", "'discard_unsaved' must be a boolean.")
	if not discard:
		var unsaved: Array[String] = []
		var ids: Array[String] = []
		for project: Project in Global.projects:
			if project.has_changed:
				unsaved.append(project.name)
				ids.append(str(project.get_instance_id()))
		if not unsaved.is_empty():
			var names := ", ".join(PackedStringArray(unsaved))
			return _util.fail(
				"UNSAVED_CHANGES",
				"Unsaved changes in: %s. Save them, or quit with discard_unsaved." % names,
				{"projects": unsaved, "project_ids": ids}
			)
	_quit_after_reply()
	return _util.ok({"quitting": true})


## Waits a few frames so the reply is flushed before the tree shuts down.
func _quit_after_reply() -> void:
	var tree := Engine.get_main_loop() as SceneTree
	await tree.process_frame
	await tree.process_frame
	await tree.create_timer(0.2, true, false, true).timeout
	tree.quit()
