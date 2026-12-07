"""A fake ClaudeBridge: a real TCP server speaking the wire protocol, for unit tests."""

import json
import os
import secrets
import socket
import subprocess
import sys
import threading
from collections.abc import Callable
from pathlib import Path
from types import TracebackType
from typing import Any

import pixelorama_mcp

Handler = Callable[[dict[str, Any]], dict[str, Any]]
# The extension version the fake reports in hello: the server's own, read once at import, so a
# test can patch pixelorama_mcp.__version__ to make the two differ.
EXTENSION_VERSION = pixelorama_mcp.__version__


class FakeError(Exception):
    """Raise from a handler to send an ``ok: false`` reply."""

    def __init__(self, code: str, message: str = "", data: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.data = data or {}


class DropConnection(Exception):
    """Raise from a handler to close the connection without replying."""


def _dead_pid() -> int:
    """Return the pid of a subprocess that has already exited."""
    process = subprocess.Popen([sys.executable, "-c", "pass"])
    process.wait()
    return process.pid


DEAD_PID = _dead_pid()


def write_discovery(user_dir: Path, port: int, token: str, pid: int) -> None:
    """Write a discovery file like the extension does."""
    user_dir.mkdir(parents=True, exist_ok=True)
    info = {
        "port": port,
        "token": token,
        "pid": pid,
        "protocol": 1,
        "extension_version": "test",
        "pixelorama_version": "v-test",
    }
    (user_dir / "claude_bridge.json").write_text(json.dumps(info), encoding="utf-8")


class FakeBridge:
    """Context manager running a fake bridge on 127.0.0.1 with a discovery file.

    The discovery file carries this test process's own pid, so it counts as alive.
    """

    def __init__(
        self, user_dir: Path, handlers: dict[str, Handler], protocol: int = 1
    ) -> None:
        self.user_dir = user_dir
        self.handlers = handlers
        self.protocol = protocol
        self.token = ""
        self.port = 0
        self.connections_accepted = 0
        self.reply_id_offset = 0  # test hook: corrupts reply ids after hello
        self._server: socket.socket | None = None
        self._clients: list[socket.socket] = []
        self._lock = threading.Lock()

    def __enter__(self) -> "FakeBridge":
        self.start()
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self.stop()

    def start(self) -> None:
        """Bind a new port, pick a new token and write the discovery file."""
        server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        server.bind(("127.0.0.1", 0))
        server.listen(8)
        self._server = server
        self.port = server.getsockname()[1]
        self.token = secrets.token_hex(16)
        write_discovery(self.user_dir, self.port, self.token, os.getpid())
        threading.Thread(target=self._accept_loop, args=(server,), daemon=True).start()

    def stop(self) -> None:
        """Close the listener and all connections, and remove the discovery file."""
        server, self._server = self._server, None
        if server is not None:
            server.close()
        with self._lock:
            clients, self._clients = self._clients, []
        for client in clients:
            try:
                client.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            client.close()
        (self.user_dir / "claude_bridge.json").unlink(missing_ok=True)

    def close_idle_connections(self) -> None:
        """Close every client connection but keep listening and keep the discovery file."""
        with self._lock:
            clients, self._clients = self._clients, []
        for client in clients:
            try:
                client.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            client.close()

    def restart(self) -> None:
        """Simulate Pixelorama restarting: new port, new token, old connections dead."""
        self.stop()
        self.start()

    def _accept_loop(self, server: socket.socket) -> None:
        while True:
            try:
                client, _ = server.accept()
            except OSError:
                return
            with self._lock:
                self._clients.append(client)
                self.connections_accepted += 1
            threading.Thread(target=self._serve, args=(client, self.token), daemon=True).start()

    def _serve(self, client: socket.socket, token: str) -> None:
        reader = client.makefile("rb")
        try:
            authenticated = False
            for line in reader:
                if not line.strip():
                    continue
                message = json.loads(line)
                if not authenticated:
                    params = message.get("params", {})
                    if message.get("method") != "hello" or params.get("token") != token:
                        return
                    if params.get("protocol") != self.protocol:
                        self._send(client, message["id"], error=FakeError(
                            "UNSUPPORTED",
                            f"This extension speaks protocol {self.protocol}.",
                            {"protocol": self.protocol},
                        ))
                        return
                    authenticated = True
                    self._send(client, message["id"], result={
                        "protocol": self.protocol,
                        "extension_version": EXTENSION_VERSION,
                        "pixelorama_version": "v-test",
                        "api_version": 10,
                        "eval_enabled": False,
                    })
                    continue
                self._dispatch(client, message)
        except (OSError, ValueError):
            pass
        finally:
            reader.close()
            client.close()

    def _dispatch(self, client: socket.socket, message: dict[str, Any]) -> None:
        handler = self.handlers.get(message.get("method", ""))
        if handler is None:
            self._send(client, message.get("id"), error=FakeError(
                "UNSUPPORTED", f"Unknown method {message.get('method')!r}."))
            return
        try:
            result = handler(message.get("params", {}))
        except FakeError as error:
            self._send(client, message.get("id"), error=error)
            return
        except DropConnection:
            client.shutdown(socket.SHUT_RDWR)
            client.close()
            return
        self._send(client, message.get("id") + self.reply_id_offset, result=result)

    @staticmethod
    def _send(
        client: socket.socket,
        request_id: Any,
        result: dict[str, Any] | None = None,
        error: FakeError | None = None,
    ) -> None:
        if error is not None:
            reply: dict[str, Any] = {"id": request_id, "ok": False, "error": {
                "code": error.code, "message": error.message, "data": error.data}}
        else:
            reply = {"id": request_id, "ok": True, "result": result or {}}
        client.sendall(json.dumps(reply).encode("utf-8") + b"\n")
