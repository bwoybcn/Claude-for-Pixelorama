"""Client for the ClaudeBridge wire protocol (newline-delimited JSON over TCP)."""

import json
import logging
import os
import select
import socket
import threading
import time
from typing import Any

from pixelorama_mcp import paths
from pixelorama_mcp.errors import BridgeError

logger = logging.getLogger(__name__)

PROTOCOL = 1
CONNECT_TIMEOUT = 3.0
HELLO_TIMEOUT = 10.0
RECV_CHUNK = 1 << 20
NOT_RUNNING_MESSAGE = (
    "Pixelorama is not running, or its ClaudeBridge extension is not enabled. "
    "Start Pixelorama (the launch tool does this) and try again."
)


def pid_alive(pid: int) -> bool:
    """Return True if a process with this id is still running."""
    if pid <= 0:
        return False
    if os.name != "nt":
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return False
        except PermissionError:
            return True
        return True
    import ctypes
    from ctypes import wintypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel32.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    handle = kernel32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not handle:
        return ctypes.get_last_error() == 5  # ERROR_ACCESS_DENIED: exists, not ours
    try:
        code = wintypes.DWORD()
        if not kernel32.GetExitCodeProcess(handle, ctypes.byref(code)):
            return False
        return code.value == 259  # STILL_ACTIVE
    finally:
        kernel32.CloseHandle(handle)


def read_discovery() -> dict[str, Any] | None:
    """Return the discovery file's contents if it exists and its pid is alive."""
    try:
        text = paths.discovery_file().read_text(encoding="utf-8")
        info = json.loads(text)
    except (OSError, ValueError):
        return None
    if not isinstance(info, dict):
        return None
    port, token, pid = info.get("port"), info.get("token"), info.get("pid")
    if not isinstance(port, int) or not isinstance(token, str) or not isinstance(pid, int):
        return None
    if not pid_alive(pid):
        return None
    return info


class _Dropped(Exception):
    """Internal: failure before a complete request line was sent; safe to retry."""


class _Lost(Exception):
    """Internal: the connection failed after the request was sent; never retry."""


def _peer_closed(sock: socket.socket) -> bool:
    """Return True if the socket is readable while idle: peer closed, reset, or stray data."""
    try:
        readable, _, _ = select.select([sock], [], [], 0)
        if not readable:
            return False
        # Readable with nothing pending means a close (or a reset); stray data is also unusable.
        return True
    except OSError:
        return True


class BridgeClient:
    """Synchronous, thread-safe client for one Pixelorama bridge.

    Connects lazily and authenticates with the token from the discovery file. A connection
    found stale or dropped before a request is sent is replaced once (re-reading that file,
    for example after Pixelorama restarts with a new port and token); a request that may have
    reached Pixelorama is never sent again.
    """

    def __init__(self) -> None:
        """Create a disconnected client."""
        self._lock = threading.RLock()
        self._sock: socket.socket | None = None
        self._buffer = bytearray()
        self._next_id = 1
        self._conn_key: tuple[Any, Any, Any] | None = None
        self.hello_info: dict[str, Any] = {}

    def is_running(self) -> bool:
        """Return True if a live Pixelorama bridge accepts TCP connections."""
        info = read_discovery()
        if info is None:
            return False
        try:
            with socket.create_connection(("127.0.0.1", info["port"]), timeout=CONNECT_TIMEOUT):
                return True
        except OSError:
            return False

    def close(self) -> None:
        """Close the connection, if any. The client can be used again afterwards."""
        with self._lock:
            self._drop()

    def call(
        self, method: str, params: dict[str, Any] | None = None, timeout: float = 30.0
    ) -> dict[str, Any]:
        """Send one request and return its ``result``.

        Args:
            method: Wire method name, for example ``"ping"``.
            params: Request parameters.
            timeout: Seconds to wait for the reply.

        Returns:
            The ``result`` object of an ``ok`` reply.

        Raises:
            BridgeError: For every failure, including an ``ok: false`` reply.
        """
        with self._lock:
            for attempt in (1, 2):
                try:
                    self._ensure_usable(timeout, method)
                    return self._request(method, params or {}, timeout)
                except _Dropped as dropped:
                    logger.info("Bridge connection unusable (%s); attempt %d", dropped, attempt)
                    self._drop()
                    if attempt == 2:
                        raise BridgeError("NOT_RUNNING", NOT_RUNNING_MESSAGE) from dropped
                except _Lost as lost:
                    self._drop()
                    raise BridgeError(
                        "IO_ERROR",
                        "Connection to Pixelorama was lost after the request was sent; "
                        "the command may or may not have been applied.",
                        {"method": method},
                    ) from lost
        raise AssertionError("unreachable")  # pragma: no cover

    def _ensure_usable(self, timeout: float, method: str) -> None:
        """Drop a stale connection, then connect if there is none (nothing sent yet)."""
        if self._sock is not None:
            info = read_discovery()
            key = (info["port"], info["token"], info["pid"]) if info else None
            if key != self._conn_key or _peer_closed(self._sock):
                logger.info("Dropping stale bridge connection")
                self._drop()
        self._ensure_connected(timeout, method)

    def _ensure_connected(self, timeout: float, method: str) -> None:
        """Open and authenticate a connection if there is none (bounded by `timeout`)."""
        if self._sock is not None:
            return
        info = read_discovery()
        if info is None:
            raise BridgeError("NOT_RUNNING", NOT_RUNNING_MESSAGE)
        try:
            sock = socket.create_connection(
                ("127.0.0.1", info["port"]), timeout=min(CONNECT_TIMEOUT, timeout)
            )
        except OSError as error:
            raise _Dropped(f"connect failed: {error}") from error
        sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        self._sock = sock
        self._buffer.clear()
        try:
            self.hello_info = self._request(
                "hello", {"token": info["token"], "protocol": PROTOCOL}, min(HELLO_TIMEOUT, timeout)
            )
        except BridgeError as error:
            self._drop()
            if error.code == "TIMEOUT":
                raise BridgeError(
                    "TIMEOUT",
                    f"Pixelorama's bridge did not answer the connection handshake within "
                    f"{min(HELLO_TIMEOUT, timeout):g} s, so '{method}' was not sent. Pixelorama may "
                    "be busy; try again in a moment.",
                    {"method": method, "sent": False},
                ) from error
            if error.code == "UNSUPPORTED":
                theirs = error.data.get("protocol")
                raise BridgeError(
                    "VERSION_MISMATCH",
                    f"The ClaudeBridge extension speaks protocol {theirs}; this server "
                    f"speaks protocol {PROTOCOL}. Reinstall the extension from this release.",
                    {"extension_protocol": theirs, "client_protocol": PROTOCOL},
                ) from error
            raise
        except (_Dropped, _Lost) as failure:
            self._drop()
            raise _Dropped(str(failure)) from failure
        self._conn_key = (info["port"], info["token"], info["pid"])

    def _request(self, method: str, params: dict[str, Any], timeout: float) -> dict[str, Any]:
        """Send a request on the open connection and wait for the matching reply."""
        sock = self._sock
        if sock is None:
            raise _Dropped("not connected")
        request_id = self._next_id
        self._next_id += 1
        payload = json.dumps({"id": request_id, "method": method, "params": params})
        deadline = time.monotonic() + timeout
        try:
            sock.settimeout(timeout)
            sock.sendall(payload.encode("utf-8") + b"\n")
        except TimeoutError as error:
            raise self._timed_out(method, timeout) from error
        except OSError as error:
            raise _Dropped(str(error)) from error
        try:
            reply = self._read_message(sock, deadline)
        except TimeoutError as error:
            raise self._timed_out(method, timeout) from error
        except OSError as error:
            raise _Lost(str(error)) from error
        if reply.get("id") != request_id:
            self._drop()
            raise BridgeError(
                "IO_ERROR",
                f"Pixelorama answered with an unexpected reply id {reply.get('id')!r}; "
                "the connection was reset.",
                {"method": method},
            )
        if reply.get("ok") is True:
            result = reply.get("result")
            return result if isinstance(result, dict) else {}
        error_info = reply.get("error")
        if not isinstance(error_info, dict):
            error_info = {}
        data = error_info.get("data")
        raise BridgeError(
            str(error_info.get("code", "INTERNAL")),
            str(error_info.get("message", "Pixelorama reported an error.")),
            data if isinstance(data, dict) else None,
        )

    def _timed_out(self, method: str, timeout: float) -> BridgeError:
        """Reset the connection and build the TIMEOUT error."""
        self._drop()
        return BridgeError(
            "TIMEOUT",
            f"Pixelorama did not answer '{method}' within {timeout:g} s; the command may or "
            "may not have been applied.",
            {"method": method, "timeout": timeout},
        )

    def _read_message(self, sock: socket.socket, deadline: float) -> dict[str, Any]:
        """Read one newline-terminated JSON object, honouring the deadline."""
        while True:
            end = self._buffer.find(b"\n")
            if end >= 0:
                line = bytes(self._buffer[:end])
                del self._buffer[: end + 1]
                if not line.strip():
                    continue
                try:
                    message = json.loads(line)
                except ValueError as error:
                    self._drop()
                    raise BridgeError("INTERNAL", "Pixelorama sent an unreadable reply.") from error
                if not isinstance(message, dict):
                    self._drop()
                    raise BridgeError("INTERNAL", "Pixelorama sent a reply that is not an object.")
                return message
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError
            sock.settimeout(remaining)
            chunk = sock.recv(RECV_CHUNK)
            if not chunk:
                raise ConnectionError("connection closed by Pixelorama")
            self._buffer.extend(chunk)

    def _drop(self) -> None:
        """Close the socket and forget buffered bytes."""
        if self._sock is not None:
            try:
                self._sock.close()
            except OSError:
                logger.debug("Error while closing socket", exc_info=True)
        self._sock = None
        self._conn_key = None
        self._buffer.clear()
