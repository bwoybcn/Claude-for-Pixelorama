extends RefCounted
## Path checks and careful writes shared by the file commands (project.open/save, export.run).
##
## Wire paths are absolute OS paths. They are normalised to forward slashes, as Pixelorama's
## own file dialogs give them, and returned that way. Every check here runs before anything
## is written; writes go to a temporary file beside the target and are renamed into place
## only when complete, so a failed write never leaves a half-written file under its final name.

const Util := preload("res://src/Extensions/ClaudeBridge/util.gd")
const TEMP_SUFFIX := ".claude-tmp"

var _util: Util
var _windows := OS.get_name() == "Windows"
var _drive := RegEx.create_from_string("^[A-Za-z]:/")


func _init(util: Util) -> void:
	_util = util


## `raw` as an absolute path with forward slashes, or BAD_PARAMS. Relative paths, Godot
## virtual paths (res://, user://) and paths with "." or ".." segments are refused.
func absolute_path(raw: Variant, key: String) -> Variant:
	if typeof(raw) != TYPE_STRING or raw.strip_edges().is_empty():
		return _util.fail("BAD_PARAMS", "'%s' must be an absolute file path." % key)
	var path: String = raw.replace("\\", "/")
	var absolute := false
	if path.contains("://"):
		absolute = false
	elif _windows:
		absolute = _drive.search(path) != null or (path.begins_with("//") and path.length() > 2)
	else:
		absolute = path.begins_with("/")
	if not absolute:
		return _util.fail(
			"BAD_PARAMS",
			"'%s' must be an absolute path (such as C:/Users/me/art/sprite.pxo), got '%s'." % [key, raw]
		)
	for segment in path.split("/"):
		if segment == "." or segment == "..":
			return _util.fail("BAD_PARAMS", "'%s' must not contain '.' or '..' folders: '%s'." % [key, raw])
	return path


## The path's extension in lowercase when it is one of `allowed`, else BAD_PARAMS.
func extension_in(path: String, allowed: Array, key: String) -> Variant:
	var ext := path.get_extension().to_lower()
	if allowed.has(ext):
		return ext
	var listed := ", ".join(PackedStringArray(allowed.map(func(e: String) -> String: return "." + e)))
	return _util.fail("BAD_PARAMS", "'%s' must end in %s: '%s'." % [key, listed, path])


## Null when `path` can name a new or replaced file: a valid file name (BAD_PARAMS), not a
## folder (BAD_PARAMS), in a folder that exists (IO_ERROR).
func output_place(path: String) -> Variant:
	var file_name := path.get_file()
	if file_name.is_empty() or not file_name.is_valid_filename():
		return _util.fail(
			"BAD_PARAMS", "'%s' is not a valid file name (it may not contain : ? * \" | < > %%)." % file_name
		)
	if DirAccess.dir_exists_absolute(path):
		return _util.fail("BAD_PARAMS", "'%s' is a folder, not a file." % path)
	var folder := path.get_base_dir()
	if not DirAccess.dir_exists_absolute(folder):
		return _util.fail("IO_ERROR", "The folder '%s' does not exist." % folder, {"path": path})
	return null


## Null when a new file can be created in `folder` (a probe file is created and removed),
## else IO_ERROR.
func folder_writable(folder: String) -> Variant:
	var probe := temp_path_for(folder.path_join(".claude-bridge-probe"))
	var file := FileAccess.open(probe, FileAccess.WRITE)
	if file == null:
		var err := FileAccess.get_open_error()
		return _util.fail(
			"IO_ERROR", "Cannot write in the folder '%s' (%s)." % [folder, error_string(err)], {"path": folder}
		)
	file.close()
	DirAccess.remove_absolute(probe)
	return null


## Null when the existing file at `path` can be replaced (it opens for writing), else IO_ERROR.
func file_replaceable(path: String) -> Variant:
	var file := FileAccess.open(path, FileAccess.READ_WRITE)
	if file == null:
		var err := FileAccess.get_open_error()
		return _util.fail(
			"IO_ERROR", "Cannot replace '%s' (%s); it may be read-only or in use." % [path, error_string(err)], {"path": path}
		)
	file.close()
	return null


## Null when `path` exists and can be read, else IO_ERROR.
func file_readable(path: String) -> Variant:
	if not FileAccess.file_exists(path):
		return _util.fail("IO_ERROR", "No file at '%s'." % path, {"path": path})
	var file := FileAccess.open(path, FileAccess.READ)
	if file == null:
		var err := FileAccess.get_open_error()
		return _util.fail("IO_ERROR", "Cannot read '%s' (%s)." % [path, error_string(err)], {"path": path})
	file.close()
	return null


## Whether two normalised paths name the same file (case-insensitively on Windows).
func same_path(a: String, b: String) -> bool:
	if a.is_empty() or b.is_empty():
		return false
	a = a.replace("\\", "/")
	b = b.replace("\\", "/")
	return a.nocasecmp_to(b) == 0 if _windows else a == b


## A path beside `path` that does not exist yet, for writing before the final rename.
func temp_path_for(path: String) -> String:
	while true:
		var candidate := "%s.%08x%s" % [path, randi(), TEMP_SUFFIX]
		if not FileAccess.file_exists(candidate) and not DirAccess.dir_exists_absolute(candidate):
			return candidate
	return ""


## Whether anything (a file or a folder) is at `path`.
func taken(path: String) -> bool:
	return FileAccess.file_exists(path) or DirAccess.dir_exists_absolute(path)


## Moves each [temp, final] pair into place, in order. Null on success. On a failure IO_ERROR
## names the path, and the temp file that could not be moved is kept (a failed rename may
## already have removed the old file, so it may hold the only copy) and its path is returned;
## the temps after it, whose targets were not touched, are removed; files already moved stay.
func commit_temps(pairs: Array) -> Variant:
	for i in pairs.size():
		var err := DirAccess.rename_absolute(pairs[i][0], pairs[i][1])
		if err != OK:
			discard_temps(pairs.slice(i + 1))
			var written := pairs.slice(0, i).map(func(pair: Array) -> String: return pair[1])
			return _util.fail(
				"IO_ERROR",
				(
					"Could not move the finished file into place at '%s' (%s). It was left at '%s'; if '%s' is now missing, that file holds its data, so rename it by hand."
					% [pairs[i][1], error_string(err), pairs[i][0], pairs[i][1]]
				),
				{"path": pairs[i][1], "temp": pairs[i][0], "written": written}
			)
	return null


## Removes the temp file of every [temp, final] pair, where it exists.
func discard_temps(pairs: Array) -> void:
	for pair in pairs:
		if FileAccess.file_exists(pair[0]):
			DirAccess.remove_absolute(pair[0])
