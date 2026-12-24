from __future__ import annotations

import ctypes
import os
from ctypes import wintypes

_FLASHW_ALL = 0x3
_FLASHW_TIMERNOFG = 0xC
_SW_RESTORE = 9

_ENUM_WINDOWS_PROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)


class _FLASHWINFO(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.UINT),
        ("hwnd", wintypes.HWND),
        ("dwFlags", wintypes.DWORD),
        ("uCount", wintypes.UINT),
        ("dwTimeout", wintypes.DWORD),
    ]


def _user32() -> ctypes.WinDLL:
    u32 = ctypes.WinDLL("user32", use_last_error=True)
    u32.EnumWindows.argtypes = (_ENUM_WINDOWS_PROC, wintypes.LPARAM)
    u32.EnumWindows.restype = wintypes.BOOL
    u32.GetWindowThreadProcessId.argtypes = (wintypes.HWND, ctypes.POINTER(wintypes.DWORD))
    u32.GetWindowThreadProcessId.restype = wintypes.DWORD
    u32.GetWindowTextLengthW.argtypes = (wintypes.HWND,)
    u32.GetWindowTextLengthW.restype = ctypes.c_int
    u32.GetWindowTextW.argtypes = (wintypes.HWND, wintypes.LPWSTR, ctypes.c_int)
    u32.GetWindowTextW.restype = ctypes.c_int
    u32.GetForegroundWindow.argtypes = ()
    u32.GetForegroundWindow.restype = wintypes.HWND
    u32.FlashWindowEx.argtypes = (ctypes.POINTER(_FLASHWINFO),)
    u32.FlashWindowEx.restype = wintypes.BOOL
    for name in ("IsWindowVisible", "IsHungAppWindow", "IsIconic", "SetForegroundWindow"):
        getattr(u32, name).argtypes = (wintypes.HWND,)
        getattr(u32, name).restype = wintypes.BOOL
    u32.ShowWindow.argtypes = (wintypes.HWND, ctypes.c_int)
    u32.ShowWindow.restype = wintypes.BOOL
    return u32


def find_window(title: str, pid: int | None = None) -> int:
    """Return the HWND of a process's (this one's by default) top-level window with exact `title`, or 0."""
    u32 = _user32()
    my_pid = os.getpid() if pid is None else pid
    found = 0

    def _cb(hwnd: int, _lparam: int) -> bool:
        nonlocal found
        pid = wintypes.DWORD()
        u32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if pid.value != my_pid:
            return True
        length = u32.GetWindowTextLengthW(hwnd)
        if length <= 0:
            return True
        buf = ctypes.create_unicode_buffer(length + 1)
        u32.GetWindowTextW(hwnd, buf, length + 1)
        if buf.value == title:
            found = int(hwnd)
            return False
        return True

    u32.EnumWindows(_ENUM_WINDOWS_PROC(_cb), 0)
    return found


def show_window(title: str, pid: int) -> bool:
    """Bring another process's window to the front. False if it shows none, or one that hangs."""
    hwnd = find_window(title, pid)
    u32 = _user32()
    if not hwnd or not u32.IsWindowVisible(hwnd) or u32.IsHungAppWindow(hwnd):
        return False
    if u32.IsIconic(hwnd):
        u32.ShowWindow(hwnd, _SW_RESTORE)
    u32.SetForegroundWindow(hwnd)
    return True


def is_foreground(hwnd: int) -> bool:
    if not hwnd:
        return False
    u32 = _user32()
    fg = u32.GetForegroundWindow()
    return bool(fg) and int(fg) == int(hwnd)


def flash_window(hwnd: int) -> None:
    if not hwnd:
        return
    u32 = _user32()
    info = _FLASHWINFO(
        cbSize=ctypes.sizeof(_FLASHWINFO),
        hwnd=hwnd,
        dwFlags=_FLASHW_ALL | _FLASHW_TIMERNOFG,
        uCount=0,
        dwTimeout=0,
    )
    u32.FlashWindowEx(ctypes.byref(info))
