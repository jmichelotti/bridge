"""Bridge's own place in the Windows taskbar: its icon, and how it is started again when it is pinned."""

from __future__ import annotations

import ctypes
import os
import shutil
import uuid
from collections.abc import Callable
from ctypes import wintypes
from pathlib import Path
from typing import Any

from bridge.flash import find_window
from bridge.names import APP_ID, WINDOW_TITLE

REPO_ROOT = Path(__file__).resolve().parent.parent

_COINIT_APARTMENTTHREADED = 0x2
_RPC_E_CHANGED_MODE = -2147417850
_VT_LPWSTR = 31


class _GUID(ctypes.Structure):
    _fields_ = [
        ("Data1", wintypes.DWORD),
        ("Data2", wintypes.WORD),
        ("Data3", wintypes.WORD),
        ("Data4", ctypes.c_ubyte * 8),
    ]

    @classmethod
    def from_text(cls, text: str) -> _GUID:
        return cls.from_buffer_copy(uuid.UUID(text).bytes_le)


class _PropertyKey(ctypes.Structure):
    _fields_ = [("fmtid", _GUID), ("pid", wintypes.DWORD)]


class _PropVariant(ctypes.Structure):
    _fields_ = [
        ("vt", ctypes.c_ushort),
        ("wReserved1", ctypes.c_ushort),
        ("wReserved2", ctypes.c_ushort),
        ("wReserved3", ctypes.c_ushort),
        ("val", ctypes.c_void_p),
        ("_pad", ctypes.c_void_p),
    ]


_IID_IPROPERTY_STORE = _GUID.from_text("886D8EEB-8CF2-4446-8D02-CDBA1DBDCF99")
_FMTID_APP_USER_MODEL = _GUID.from_text("9F4C2855-9F79-4B39-A8D0-E1D42DE1D5F3")
_PKEY_APP_USER_MODEL_RELAUNCH_COMMAND = _PropertyKey(_FMTID_APP_USER_MODEL, 2)
_PKEY_APP_USER_MODEL_RELAUNCH_ICON = _PropertyKey(_FMTID_APP_USER_MODEL, 3)
_PKEY_APP_USER_MODEL_RELAUNCH_DISPLAY_NAME = _PropertyKey(_FMTID_APP_USER_MODEL, 4)
_PKEY_APP_USER_MODEL_ID = _PropertyKey(_FMTID_APP_USER_MODEL, 5)


def _com_vcall(obj: ctypes.c_void_p, index: int, restype: Any, *argtypes: Any) -> Any:
    vtable = ctypes.cast(obj, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
    return ctypes.WINFUNCTYPE(restype, ctypes.c_void_p, *argtypes)(vtable[index])


def _set_app_id(app_id: str = APP_ID) -> None:
    """Group Bridge under its own Windows taskbar icon rather than Python's."""
    if os.name != "nt":
        return
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(app_id)
    except (AttributeError, OSError):
        pass


def _relaunch_command(
    *,
    repo: Path = REPO_ROOT,
    which: Callable[[str], str | None] = shutil.which,
) -> str | None:
    """Build the Windows taskbar RelaunchCommand for pinning the running window."""
    repo_resolved = Path(repo).resolve()
    if not (repo_resolved / "pyproject.toml").is_file():
        return None
    uvw_path = which("uvw")
    if not uvw_path:
        uv_path = which("uv")
        if uv_path:
            candidate = Path(uv_path).with_name("uvw.exe")
            if candidate.is_file():
                uvw_path = str(candidate)
    if not uvw_path:
        return None
    return f'"{uvw_path}" run --project "{repo_resolved}" bridge'


def _window_hwnd(
    window: Any,
    *,
    finder: Callable[[str], int] = find_window,
) -> int:
    """Extract the native Win32 HWND for the Bridge window, or fall back to title lookup."""
    native = getattr(window, "native", None) if window is not None else None
    handle = getattr(native, "Handle", None) if native is not None else None
    if handle is not None:
        try:
            to_int64 = getattr(handle, "ToInt64", None)
            val = int(to_int64()) if callable(to_int64) else int(handle)
            if val:
                return val
        except (TypeError, ValueError, OSError):
            pass
    try:
        return int(finder(WINDOW_TITLE))
    except Exception:
        return 0


_GWL_EXSTYLE = -20
_WS_EX_TOOLWINDOW = 0x00000080
_WS_EX_APPWINDOW = 0x00040000


def _apply_tool_window_style(hwnd: int) -> bool:
    """Make the window a tool window (no taskbar button). False on any failure."""
    if os.name != "nt" or not hwnd:
        return False
    try:
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        get_long = user32.GetWindowLongPtrW
        get_long.argtypes = (wintypes.HWND, ctypes.c_int)
        get_long.restype = ctypes.c_ssize_t
        set_long = user32.SetWindowLongPtrW
        set_long.argtypes = (wintypes.HWND, ctypes.c_int, ctypes.c_ssize_t)
        set_long.restype = ctypes.c_ssize_t
        handle = wintypes.HWND(hwnd)
        style = get_long(handle, _GWL_EXSTYLE)
        new_style = (style | _WS_EX_TOOLWINDOW) & ~_WS_EX_APPWINDOW
        ctypes.set_last_error(0)
        set_long(handle, _GWL_EXSTYLE, new_style)
        if ctypes.get_last_error() != 0:
            return False
        return bool(get_long(handle, _GWL_EXSTYLE) & _WS_EX_TOOLWINDOW)
    except Exception:
        return False


def _stamp_window_taskbar_props(
    hwnd: int,
    *,
    app_id: str = APP_ID,
    relaunch_command: str | None = None,
    display_name: str = WINDOW_TITLE,
    icon_resource: str | None = None,
) -> bool:
    """Best-effort stamp window-level taskbar AppUserModel properties via COM."""
    if os.name != "nt" or not hwnd:
        return False
    ole32 = None
    should_uninit = False
    props = ctypes.c_void_p()
    try:
        ole32 = ctypes.WinDLL("ole32")
        ole32.CoInitializeEx.argtypes = (ctypes.c_void_p, wintypes.DWORD)
        ole32.CoInitializeEx.restype = ctypes.c_long
        ole32.CoUninitialize.argtypes = ()
        ole32.CoUninitialize.restype = None

        hr = ole32.CoInitializeEx(None, _COINIT_APARTMENTTHREADED)
        if hr < 0 and hr != _RPC_E_CHANGED_MODE:
            return False
        should_uninit = hr >= 0

        shell32 = ctypes.WinDLL("shell32")
        shell32.SHGetPropertyStoreForWindow.argtypes = (
            wintypes.HWND,
            ctypes.POINTER(_GUID),
            ctypes.POINTER(ctypes.c_void_p),
        )
        shell32.SHGetPropertyStoreForWindow.restype = ctypes.HRESULT
        shell32.SHGetPropertyStoreForWindow(
            wintypes.HWND(hwnd),
            ctypes.byref(_IID_IPROPERTY_STORE),
            ctypes.byref(props),
        )
        if not props.value:
            return False

        entries: list[tuple[_PropertyKey, str]] = []
        if app_id:
            entries.append((_PKEY_APP_USER_MODEL_ID, app_id))
        if relaunch_command:
            entries.append((_PKEY_APP_USER_MODEL_RELAUNCH_COMMAND, relaunch_command))
        if display_name:
            entries.append((_PKEY_APP_USER_MODEL_RELAUNCH_DISPLAY_NAME, display_name))
        if icon_resource:
            entries.append((_PKEY_APP_USER_MODEL_RELAUNCH_ICON, icon_resource))

        set_val = _com_vcall(
            props,
            6,
            ctypes.HRESULT,
            ctypes.POINTER(_PropertyKey),
            ctypes.POINTER(_PropVariant),
        )
        buffers = []
        for pkey, text in entries:
            buf = ctypes.create_unicode_buffer(text)
            buffers.append(buf)
            pv = _PropVariant(vt=_VT_LPWSTR, val=ctypes.addressof(buf))
            set_val(props, ctypes.byref(pkey), ctypes.byref(pv))
        _com_vcall(props, 7, ctypes.HRESULT)(props)
        return True
    except Exception:
        return False
    finally:
        if props.value:
            try:
                _com_vcall(props, 2, wintypes.ULONG)(props)
            except Exception:
                pass
        if should_uninit and ole32 is not None:
            try:
                ole32.CoUninitialize()
            except Exception:
                pass


def _read_window_app_id(hwnd: int) -> str | None:
    """Read back `System.AppUserModel.ID` from a window's COM property store."""
    if os.name != "nt" or not hwnd:
        return None
    ole32 = None
    should_uninit = False
    props = ctypes.c_void_p()
    pv = _PropVariant()
    try:
        ole32 = ctypes.WinDLL("ole32")
        ole32.CoInitializeEx.argtypes = (ctypes.c_void_p, wintypes.DWORD)
        ole32.CoInitializeEx.restype = ctypes.c_long
        ole32.CoUninitialize.argtypes = ()
        ole32.CoUninitialize.restype = None
        ole32.PropVariantClear.argtypes = (ctypes.POINTER(_PropVariant),)
        ole32.PropVariantClear.restype = ctypes.HRESULT

        hr = ole32.CoInitializeEx(None, _COINIT_APARTMENTTHREADED)
        if hr < 0 and hr != _RPC_E_CHANGED_MODE:
            return None
        should_uninit = hr >= 0

        shell32 = ctypes.WinDLL("shell32")
        shell32.SHGetPropertyStoreForWindow.argtypes = (
            wintypes.HWND,
            ctypes.POINTER(_GUID),
            ctypes.POINTER(ctypes.c_void_p),
        )
        shell32.SHGetPropertyStoreForWindow.restype = ctypes.HRESULT
        shell32.SHGetPropertyStoreForWindow(
            wintypes.HWND(hwnd),
            ctypes.byref(_IID_IPROPERTY_STORE),
            ctypes.byref(props),
        )
        if not props.value:
            return None

        _com_vcall(
            props,
            5,
            ctypes.HRESULT,
            ctypes.POINTER(_PropertyKey),
            ctypes.POINTER(_PropVariant),
        )(props, ctypes.byref(_PKEY_APP_USER_MODEL_ID), ctypes.byref(pv))
        if pv.vt != _VT_LPWSTR or not pv.val:
            return None
        return ctypes.wstring_at(pv.val)
    except Exception:
        return None
    finally:
        if ole32 is not None:
            try:
                ole32.PropVariantClear(ctypes.byref(pv))
            except Exception:
                pass
        if props.value:
            try:
                _com_vcall(props, 2, wintypes.ULONG)(props)
            except Exception:
                pass
        if should_uninit and ole32 is not None:
            try:
                ole32.CoUninitialize()
            except Exception:
                pass
