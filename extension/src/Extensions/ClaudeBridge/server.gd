extends RefCounted
## TCP server for ClaudeBridge: connections, newline framing, hello/token auth,
## and the discovery file that tells clients where to connect.
##
## Owned and polled by Main.gd on the main thread. `poll()` returns authenticated
## requests; Main dispatches them and replies with `send()`.

const Util := preload("res://src/Extensions/ClaudeBridge/util.gd")

const DISCOVERY_PATH := "user://claude_bridge.json"
const BIND_ADDRESS := "127.0.0.1"
const MAX_MESSAGE_BYTES := 64 * 1024 * 1024
const IDLE_TIMEOUT_MS := 10 * 60 * 1000
const NEWLINE := 10


class Connection:
	extends RefCounted
	var peer: StreamPeerTCP
	var inbox := PackedByteArray()
	var outbox := PackedByteArray()
	var authenticated := false
	var closing := false  ## Close once the outbox has been flushed.
	var closed := false  ## Set by _close(); nothing more is read or queued.
	var last_activity_ms := 0

	func _init(p_peer: StreamPeerTCP) -> void:
		peer = p_peer
		last_activity_ms = Time.get_ticks_msec()


var _util: Util
var _tcp := TCPServer.new()
var _token := ""
var _connections: Array[Connection] = []


func start(util: Util) -> Error:
	_util = util
	var err := _tcp.listen(0, BIND_ADDRESS)
	if err != OK:
		return err
	_token = Crypto.new().generate_random_bytes(32).hex_encode()
	return _write_discovery_file()


func stop() -> void:
	for conn in _connections:
		_flush(conn)
		conn.peer.disconnect_from_host()
	_connections.clear()
	_tcp.stop()
	if FileAccess.file_exists(DISCOVERY_PATH):
		DirAccess.remove_absolute(DISCOVERY_PATH)


## Accepts connections, moves bytes, and returns new authenticated requests as
## dictionaries {conn, id, method, params}.
func poll() -> Array[Dictionary]:
	var requests: Array[Dictionary] = []
	while _tcp.is_connection_available():
		var peer := _tcp.take_connection()
		peer.set_no_delay(true)
		_connections.append(Connection.new(peer))
	for conn in _connections.duplicate():
		_poll_connection(conn, requests)
	return requests


## True while `conn` is open; Main skips queued requests from closed connections.
func is_open(conn: Connection) -> bool:
	return not conn.closed and conn in _connections


## Queues a response for `conn`. Silently dropped if the connection has gone.
func send(conn: Connection, id: Variant, response: Dictionary) -> void:
	if not conn in _connections:
		return
	var message := {"id": id}
	message.merge(response)
	conn.outbox.append_array((JSON.stringify(message) + "\n").to_utf8_buffer())
	_flush(conn)


func _poll_connection(conn: Connection, requests: Array[Dictionary]) -> void:
	conn.peer.poll()
	if conn.peer.get_status() != StreamPeerTCP.STATUS_CONNECTED:
		_close(conn)
		return
	_flush(conn)
	if conn.closing:
		if conn.outbox.is_empty():
			_close(conn)
		return
	var available := conn.peer.get_available_bytes()
	if available > 0:
		var chunk: Array = conn.peer.get_partial_data(available)
		if chunk[0] != OK:
			_close(conn)
			return
		conn.inbox.append_array(chunk[1])
		conn.last_activity_ms = Time.get_ticks_msec()
	while not conn.closing and not conn.closed:
		var end := conn.inbox.find(NEWLINE)
		if end < 0:
			break
		var line := conn.inbox.slice(0, end)
		conn.inbox = conn.inbox.slice(end + 1)
		if line.size() > MAX_MESSAGE_BYTES:
			_close(conn)
			return
		_handle_line(conn, line, requests)
	if conn.closed:
		return
	if conn.inbox.size() > MAX_MESSAGE_BYTES:
		_close(conn)
	elif Time.get_ticks_msec() - conn.last_activity_ms > IDLE_TIMEOUT_MS:
		_close(conn)


func _handle_line(conn: Connection, line: PackedByteArray, requests: Array[Dictionary]) -> void:
	var text := line.get_string_from_utf8().strip_edges()
	if text.is_empty():
		return
	var json := JSON.new()
	var parsed: Variant = null
	if json.parse(text) == OK:
		parsed = json.data
	if typeof(parsed) != TYPE_DICTIONARY:
		if conn.authenticated:
			send(conn, null, _util.fail("BAD_PARAMS", "Message is not a JSON object."))
		else:
			_close(conn)
		return
	var message: Dictionary = parsed
	var id: Variant = _normalise_id(message.get("id"))
	var method: Variant = message.get("method")
	var params: Variant = message.get("params", {})
	if not conn.authenticated:
		_handle_hello(conn, id, method, params)
		return
	if typeof(method) != TYPE_STRING or typeof(params) != TYPE_DICTIONARY:
		send(conn, id, _util.fail("BAD_PARAMS", "Need a string 'method' and an object 'params'."))
		return
	if method == "hello":
		send(conn, id, _util.ok(_util.version_info()))
		return
	requests.append({"conn": conn, "id": id, "method": method, "params": params})


## The first message must be hello with the right token, or the connection is
## closed without a reply. A right token with the wrong protocol gets an error
## naming the protocol this extension speaks, then the connection closes.
func _handle_hello(conn: Connection, id: Variant, method: Variant, params: Variant) -> void:
	if typeof(method) != TYPE_STRING or method != "hello" or typeof(params) != TYPE_DICTIONARY:
		_close(conn)
		return
	var token: Variant = params.get("token")
	if typeof(token) != TYPE_STRING or token != _token:
		_close(conn)
		return
	var protocol: Variant = params.get("protocol")
	if not (typeof(protocol) in [TYPE_INT, TYPE_FLOAT]) or int(protocol) != Util.PROTOCOL:
		send(
			conn,
			id,
			_util.fail(
				"UNSUPPORTED",
				"This extension speaks protocol %d." % Util.PROTOCOL,
				{"protocol": Util.PROTOCOL}
			)
		)
		conn.closing = true
		return
	conn.authenticated = true
	send(conn, id, _util.ok(_util.version_info()))


func _flush(conn: Connection) -> void:
	if conn.outbox.is_empty():
		return
	var result: Array = conn.peer.put_partial_data(conn.outbox)
	if result[0] != OK:
		_close(conn)
		return
	conn.outbox = conn.outbox.slice(result[1])


func _close(conn: Connection) -> void:
	conn.closed = true
	conn.peer.disconnect_from_host()
	_connections.erase(conn)


## JSON numbers arrive as floats; echo whole-number ids back as ints.
func _normalise_id(id: Variant) -> Variant:
	if typeof(id) == TYPE_FLOAT and id == floorf(id) and absf(id) < 9007199254740992.0:
		return int(id)
	return id


func _write_discovery_file() -> Error:
	var info: Dictionary = _util.version_info()
	var discovery := {
		"port": _tcp.get_local_port(),
		"token": _token,
		"pid": OS.get_process_id(),
		"protocol": info["protocol"],
		"extension_version": info["extension_version"],
		"pixelorama_version": info["pixelorama_version"],
	}
	var text := JSON.stringify(discovery, "  ")
	# A stale file (left by a crash) is removed first, so the rename below never has to replace
	# an existing file; a reader sees no file, then the whole new one, never half of one.
	if FileAccess.file_exists(DISCOVERY_PATH):
		DirAccess.remove_absolute(DISCOVERY_PATH)
	var temp_path := DISCOVERY_PATH + ".tmp"
	var file := FileAccess.open(temp_path, FileAccess.WRITE)
	if file != null:
		file.store_string(text)
		file.close()
		var err := DirAccess.rename_absolute(temp_path, DISCOVERY_PATH)
		if err == OK:
			return OK
		push_warning("ClaudeBridge: could not rename %s (%s); writing the discovery file directly." % [temp_path, error_string(err)])
		DirAccess.remove_absolute(temp_path)
	else:
		push_warning("ClaudeBridge: could not write %s (%s); writing the discovery file directly." % [temp_path, error_string(FileAccess.get_open_error())])
	var direct := FileAccess.open(DISCOVERY_PATH, FileAccess.WRITE)
	if direct == null:
		return FileAccess.get_open_error()  # Nothing could find the server; Main stops it.
	direct.store_string(text)
	direct.close()
	return OK
