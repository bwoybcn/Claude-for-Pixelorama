extends Node
## ClaudeBridge entry node: owns the server, the handler table and the request queue.
##
## Runs with PROCESS_MODE_ALWAYS (set in Main.tscn) so it keeps answering while
## Pixelorama pauses the tree on focus loss. Requests are handled one at a time,
## in arrival order, so commands never interleave even when a handler awaits.

const Util := preload("res://src/Extensions/ClaudeBridge/util.gd")
const Server := preload("res://src/Extensions/ClaudeBridge/server.gd")
const COMMAND_SCRIPTS := [
	preload("res://src/Extensions/ClaudeBridge/commands/session.gd"),
	preload("res://src/Extensions/ClaudeBridge/commands/project.gd"),
	preload("res://src/Extensions/ClaudeBridge/commands/pixels.gd"),
	preload("res://src/Extensions/ClaudeBridge/commands/history.gd"),
	preload("res://src/Extensions/ClaudeBridge/commands/frames.gd"),
	preload("res://src/Extensions/ClaudeBridge/commands/layers.gd"),
	preload("res://src/Extensions/ClaudeBridge/commands/tags.gd"),
	preload("res://src/Extensions/ClaudeBridge/commands/files.gd"),
	preload("res://src/Extensions/ClaudeBridge/commands/export.gd"),
	preload("res://src/Extensions/ClaudeBridge/commands/palette.gd"),
	preload("res://src/Extensions/ClaudeBridge/commands/selection.gd"),
	preload("res://src/Extensions/ClaudeBridge/commands/debug.gd"),
]

var _util := Util.new()
var _server := Server.new()
var _handlers := {}  ## method name -> Callable(params: Dictionary) -> Dictionary
var _command_objects := []  ## Keeps handler owners alive.
var _queue: Array[Dictionary] = []
var _busy := false


func _ready() -> void:
	_util.load_settings()  # Once, before hello or the discovery file can report eval_enabled.
	for script in COMMAND_SCRIPTS:
		var commands = script.new()
		commands.register(_handlers, _util)
		_command_objects.append(commands)
	var err := _server.start(_util)
	if err != OK:
		push_error("ClaudeBridge: could not start the server: %s" % error_string(err))
		_server.stop()
		set_process(false)


func _process(_delta: float) -> void:
	_queue.append_array(_server.poll())
	if not _busy and not _queue.is_empty():
		_drain_queue()


func _exit_tree() -> void:
	_server.stop()


func _drain_queue() -> void:
	_busy = true
	while not _queue.is_empty():
		var request: Dictionary = _queue.pop_front()
		if not _server.is_open(request["conn"]):
			continue  # Nobody to answer; skip rather than run side effects.
		var response: Dictionary = await _dispatch(request["method"], request["params"])
		_server.send(request["conn"], request["id"], response)
	_busy = false


func _dispatch(method: String, params: Dictionary) -> Dictionary:
	if not _handlers.has(method):
		return _util.fail("UNSUPPORTED", "Unknown method '%s'." % method)
	var handler: Callable = _handlers[method]
	var result: Variant = await handler.call(params)
	if typeof(result) != TYPE_DICTIONARY or not result.has("ok"):
		# A script error aborts the handler and leaves null here; say so in godot.log next to
		# the engine's own error, so the aborted command can be found.
		push_error("ClaudeBridge: the '%s' handler aborted without a reply (got %s)." % [method, type_string(typeof(result))])
		return _util.fail(
			"INTERNAL", "The '%s' handler failed; see Pixelorama's godot.log." % method
		)
	return result
