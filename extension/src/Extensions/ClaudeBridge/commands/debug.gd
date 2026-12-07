extends RefCounted
## debug.eval: the opt-in escape hatch that compiles and runs a GDScript snippet.
##
## Off unless claude_bridge_settings.json said "allow_eval": true when Pixelorama started
## (util.load_settings). It bypasses every guarantee the other commands give: no undo step,
## no overwrite check, no dialog check, no view stability. When off, nothing is compiled.

const Util := preload("res://src/Extensions/ClaudeBridge/util.gd")

const MAX_CODE_BYTES := 65536
## Longer results are cut to this many characters and flagged `truncated` (the code has already
## run, so refusing the reply would hide that it did). The whole value goes through var_to_str
## first, so a very large value costs its full size in time and memory before it is cut.
const MAX_RESULT_CHARS := 1048576
## At most this much of godot.log is returned as `log` / `log_tail`.
const MAX_LOG_BYTES := 16384
const DEFAULT_LOG_PATH := "user://logs/godot.log"
## The wrapper adds two lines before the snippet; error line numbers count them.
const WRAPPER_LINES := 2
const OFF_MESSAGE := (
	"Running GDScript is turned off. To turn it on, close Pixelorama, run "
	+ "`uv run python scripts/install.py install --allow-eval`, then start Pixelorama again."
)

var _util: Util
## Godot's prefixes for logged errors and warnings ("ERROR:", "SCRIPT ERROR:", "USER WARNING:"...).
var _problem_line := RegEx.create_from_string("^(USER |SCRIPT |USER SCRIPT |SHADER )?(ERROR|WARNING):")


func register(handlers: Dictionary, util: RefCounted) -> void:
	_util = util as Util
	handlers["debug.eval"] = _eval


## {code} -> {result: var_to_str(value), truncated?, result_length?, log?}.
func _eval(params: Dictionary) -> Dictionary:
	if not _util.eval_enabled:
		return _util.fail("UNSUPPORTED", OFF_MESSAGE)
	var code: Variant = params.get("code")
	if typeof(code) != TYPE_STRING or (code as String).strip_edges().is_empty():
		return _util.fail("BAD_PARAMS", "'code' must be a non-empty string of GDScript.")
	if (code as String).to_utf8_buffer().size() > MAX_CODE_BYTES:
		return _util.fail("BAD_PARAMS", "'code' is longer than %d bytes." % MAX_CODE_BYTES)
	var log_path := str(ProjectSettings.get_setting("debug/file_logging/log_path", DEFAULT_LOG_PATH))
	var log_start := _log_length(log_path)
	var script := GDScript.new()
	script.source_code = _wrap(code)
	var err := script.reload()
	if err != OK:
		var tail := _log_since(log_path, log_start)
		if tail.is_empty():
			tail = _log_since(log_path, -1)
		return _util.fail(
			"BAD_PARAMS",
			"The script did not compile (%s). Line numbers in the log count %d wrapper lines before the code." % [error_string(err), WRAPPER_LINES],
			{"log_tail": tail, "line_offset": WRAPPER_LINES}
		)
	var instance: Variant = script.new()
	var value: Variant = await instance.run()
	var text := var_to_str(value)
	var result := {"result": text}
	if text.length() > MAX_RESULT_CHARS:
		result = {"result": text.left(MAX_RESULT_CHARS), "truncated": true, "result_length": text.length()}
	var log_text := _log_since(log_path, log_start) if log_start >= 0 else ""
	if not log_text.is_empty():
		result["log"] = log_text
	return _util.ok(result)


## The snippet as the body of `func run()`, every line prefixed with the snippet's own indent
## character (GDScript refuses a file that mixes tabs and spaces): a tab, or one space when the
## snippet indents its blocks with spaces.
func _wrap(code: String) -> String:
	var lines := code.replace("\r\n", "\n").replace("\r", "\n").split("\n")
	var prefix := "\t" if _indent_char(lines) != " " else " "
	var body := PackedStringArray()
	for line in lines:
		body.append(prefix + line)
	return "extends RefCounted\nfunc run():\n" + "\n".join(body) + "\n"


## The character ("\t" or " ") that indents the snippet's blocks: taken from the first indented
## line that follows a line ending in ":" (a block body), else from the first indented line, so
## a space-led continuation line inside brackets does not decide it. "" when nothing is indented.
func _indent_char(lines: PackedStringArray) -> String:
	var first := ""
	var previous := ""
	for line in lines:
		if line.strip_edges().is_empty():
			continue
		var lead := line[0]
		if lead == " " or lead == "\t":
			if previous.ends_with(":"):
				return lead
			if first.is_empty():
				first = lead
		previous = line.strip_edges()
	return first


## Current length of the log file, or -1 when it cannot be opened.
func _log_length(path: String) -> int:
	var file := FileAccess.open(path, FileAccess.READ)
	if file == null:
		return -1
	return file.get_length()


## The errors and warnings logged since `start` (within its last MAX_LOG_BYTES), or, with
## start -1, those in the last MAX_LOG_BYTES of the whole log. Empty when there are none or the
## log is unreadable.
func _log_since(path: String, start: int) -> String:
	var file := FileAccess.open(path, FileAccess.READ)
	if file == null:
		return ""
	var length := file.get_length()
	var wanted := start
	if start < 0 or start > length:  # Unknown start, or the log was replaced: take its end.
		wanted = 0
	var from := maxi(wanted, length - MAX_LOG_BYTES)
	if from >= length:
		return ""
	file.seek(from)
	var bytes := file.get_buffer(length - from)
	if from > wanted:  # Cut mid-log: start at a line boundary so no UTF-8 sequence is split.
		bytes = bytes.slice(bytes.find(10) + 1)
	return _from_first_problem(bytes.get_string_from_utf8())


## `text` from its first error or warning line on, or "" when it has none. Godot writes errors
## and warnings to the log at once but holds back plain print() lines, so lines before the first
## problem may be older output that was only written out now; they are dropped.
func _from_first_problem(text: String) -> String:
	var lines := text.split("\n")
	for i in lines.size():
		if _problem_line.search(lines[i]) != null:
			return "\n".join(lines.slice(i)).strip_edges()
	return ""
