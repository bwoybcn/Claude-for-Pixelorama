"""Small Win32 window helpers for integration tests (ctypes, no extra dependency)."""

import ctypes
import time
from ctypes import wintypes

user32 = ctypes.WinDLL("user32", use_last_error=True)

SW_MINIMIZE = 6
SW_RESTORE = 9

_EnumProc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
user32.EnumWindows.argtypes = [_EnumProc, wintypes.LPARAM]
user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
user32.IsWindowVisible.argtypes = [wintypes.HWND]
user32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
user32.SetForegroundWindow.argtypes = [wintypes.HWND]
user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
user32.IsIconic.argtypes = [wintypes.HWND]
user32.GetForegroundWindow.restype = wintypes.HWND


def _engine_windows(pid: int) -> list[int]:
    """Handles of the process's visible Godot "Engine" class windows."""
    found: list[int] = []

    def visit(hwnd: int, _lparam: int) -> bool:
        owner = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(owner))
        if owner.value == pid and user32.IsWindowVisible(hwnd):
            name = ctypes.create_unicode_buffer(256)
            user32.GetClassNameW(hwnd, name, 256)
            if name.value == "Engine":
                found.append(hwnd)
        return True

    user32.EnumWindows(_EnumProc(visit), 0)
    return found


def find_main_window(pid: int, timeout: float = 10.0) -> int:
    """Return the handle of the process's main (Godot "Engine" class) window."""
    deadline = time.monotonic() + timeout
    while True:
        found = _engine_windows(pid)
        if found:
            return found[0]
        if time.monotonic() > deadline:
            raise RuntimeError(f"No visible Pixelorama window for pid {pid}")
        time.sleep(0.25)


def bring_to_front(hwnd: int, attempts: int = 5) -> bool:
    """Restore (if minimised) and give the window the foreground; return True on success.

    Windows refuses SetForegroundWindow from a background process, so a synthetic Alt
    key press is sent first, which lifts that restriction for this call.
    """
    if user32.IsIconic(hwnd):
        user32.ShowWindow(hwnd, SW_RESTORE)
    for _ in range(attempts):
        user32.keybd_event(0x12, 0, 0, 0)  # VK_MENU down
        user32.SetForegroundWindow(hwnd)
        user32.keybd_event(0x12, 0, 2, 0)  # VK_MENU up (KEYEVENTF_KEYUP)
        time.sleep(0.3)
        if user32.GetForegroundWindow() == hwnd:
            return True
    return False


def minimize(hwnd: int) -> None:
    """Minimise the window."""
    user32.ShowWindow(hwnd, SW_MINIMIZE)


def restore(hwnd: int) -> None:
    """Restore the window from the minimised state."""
    user32.ShowWindow(hwnd, SW_RESTORE)


WM_CLOSE = 0x0010
WM_KEYDOWN = 0x0100
WM_KEYUP = 0x0101
VK_ESCAPE = 0x1B
GENERIC_READ = 0x80000000
FILE_SHARE_READ = 0x1
FILE_SHARE_WRITE = 0x2
OPEN_EXISTING = 3

user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
user32.IsHungAppWindow.argtypes = [wintypes.HWND]
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
kernel32.CreateFileW.argtypes = [
    wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID,
    wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE,
]  # fmt: skip
kernel32.CreateFileW.restype = wintypes.HANDLE
kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
INVALID_HANDLE = wintypes.HANDLE(-1).value


def post_close(hwnd: int) -> None:
    """Post WM_CLOSE, as clicking the window's close button does."""
    user32.PostMessageW(hwnd, WM_CLOSE, 0, 0)


def post_escape(hwnd: int) -> None:
    """Post an Escape key press and release to the window."""
    user32.PostMessageW(hwnd, WM_KEYDOWN, VK_ESCAPE, 0x00010001)
    user32.PostMessageW(hwnd, WM_KEYUP, VK_ESCAPE, 0xC0010001)


def is_hung(hwnd: int) -> bool:
    """True when Windows considers the window not responding (no messages for 5 s)."""
    return bool(user32.IsHungAppWindow(hwnd))


def open_without_delete_share(path: str) -> int:
    """Open `path` for reading, sharing read and write but not delete, so the file cannot be
    deleted or replaced while the handle is open. Close it with close_handle."""
    handle = kernel32.CreateFileW(
        path, GENERIC_READ, FILE_SHARE_READ | FILE_SHARE_WRITE, None, OPEN_EXISTING, 0x80, None
    )
    if handle == INVALID_HANDLE or handle is None:
        raise OSError(ctypes.get_last_error(), f"CreateFileW failed for {path}")
    return handle


def close_handle(handle: int) -> None:
    """Close a handle from open_without_delete_share."""
    kernel32.CloseHandle(handle)
