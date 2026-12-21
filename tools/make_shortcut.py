"""Create Bridge.lnk at the repo root targeting `uvw run --project <repo> bridge`.

Uses `uvw.exe` (uv's Windows GUI launcher) so double-clicking Bridge.lnk starts
Bridge with no console window, and stamps `System.AppUserModel.ID`
(`Bridge.Desktop`, matching `bridge.app.APP_ID`) via Windows COM so Windows 11
groups the running window onto the pinned taskbar icon rather than opening a
duplicate taskbar button.

    uv run python tools/make_shortcut.py [--start-menu]
"""
from __future__ import annotations

import argparse
import ctypes
import os
import shutil
import sys
import uuid
from collections.abc import Callable, Mapping
from ctypes import wintypes
from pathlib import Path

from bridge.app import APP_ID

REPO = Path(__file__).resolve().parent.parent
SHORTCUT_NAME = "Bridge.lnk"
DESCRIPTION = "Bridge — desktop app for Claude Code and Antigravity (agy) sessions"

COINIT_APARTMENTTHREADED = 0x2
RPC_E_CHANGED_MODE = -2147417850
CLSCTX_INPROC_SERVER = 0x1
SW_SHOWNORMAL = 1
STGM_READ = 0
VT_LPWSTR = 31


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


CLSID_SHELL_LINK = _GUID.from_text("00021401-0000-0000-C000-000000000046")
IID_ISHELL_LINK_W = _GUID.from_text("000214F9-0000-0000-C000-000000000046")
IID_IPROPERTY_STORE = _GUID.from_text("886D8EEB-8CF2-4446-8D02-CDBA1DBDCF99")
IID_IPERSIST_FILE = _GUID.from_text("0000010B-0000-0000-C000-000000000046")
PKEY_APP_USER_MODEL_ID = _PropertyKey(
    _GUID.from_text("9F4C2855-9F79-4B39-A8D0-E1D42DE1D5F3"), 5
)


def find_uvw(which: Callable[[str], str | None] = shutil.which) -> Path:
    """Locate `uvw.exe` on PATH or alongside `uv.exe`."""
    found = which("uvw")
    if found:
        return Path(found)
    uv_found = which("uv")
    if uv_found:
        candidate = Path(uv_found).with_name("uvw.exe")
        if candidate.is_file():
            return candidate
    raise FileNotFoundError(
        "uvw.exe was not found on PATH. Install uv, then run this script again."
    )


def start_menu_path(environ: Mapping[str, str] = os.environ) -> Path:
    """Return the per-user Start Menu Programs path for `Bridge.lnk`."""
    appdata = environ.get("APPDATA", "").strip()
    if not appdata:
        raise RuntimeError(
            "APPDATA is not set, so the Start Menu Programs folder cannot be located."
        )
    return (
        Path(appdata)
        / "Microsoft"
        / "Windows"
        / "Start Menu"
        / "Programs"
        / SHORTCUT_NAME
    )


def shortcut_spec(
    repo: Path,
    *,
    uvw: Path,
    output: Path | None = None,
) -> dict[str, str]:
    repo_resolved = repo.resolve()
    out_path = (output or (repo_resolved / SHORTCUT_NAME)).resolve()
    icon = repo_resolved / "bridge" / "gui" / "bridge.ico"
    return {
        "path": str(out_path),
        "target": str(uvw),
        "arguments": f'run --project "{repo_resolved}" bridge',
        "working_directory": str(repo_resolved),
        "description": DESCRIPTION,
        "icon": f"{icon},0" if icon.is_file() else "",
        "app_id": APP_ID,
    }


def _vcall(obj: ctypes.c_void_p, index: int, restype, *argtypes):
    vtable = ctypes.cast(obj, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
    return ctypes.WINFUNCTYPE(restype, ctypes.c_void_p, *argtypes)(vtable[index])


def _release(obj: ctypes.c_void_p | None) -> None:
    if obj and obj.value:
        _vcall(obj, 2, wintypes.ULONG)(obj)


def _query_interface(obj: ctypes.c_void_p, iid: _GUID) -> ctypes.c_void_p:
    out = ctypes.c_void_p()
    _vcall(
        obj, 0, ctypes.HRESULT, ctypes.POINTER(_GUID), ctypes.POINTER(ctypes.c_void_p)
    )(obj, ctypes.byref(iid), ctypes.byref(out))
    return out


def _com_open():
    ole32 = ctypes.WinDLL("ole32")
    ole32.CoInitializeEx.argtypes = (ctypes.c_void_p, wintypes.DWORD)
    ole32.CoInitializeEx.restype = ctypes.c_long
    ole32.CoUninitialize.argtypes = ()
    ole32.CoUninitialize.restype = None
    ole32.CoCreateInstance.argtypes = (
        ctypes.POINTER(_GUID),
        ctypes.c_void_p,
        wintypes.DWORD,
        ctypes.POINTER(_GUID),
        ctypes.POINTER(ctypes.c_void_p),
    )
    ole32.CoCreateInstance.restype = ctypes.HRESULT
    ole32.PropVariantClear.argtypes = (ctypes.POINTER(_PropVariant),)
    ole32.PropVariantClear.restype = ctypes.HRESULT

    hr = ole32.CoInitializeEx(None, COINIT_APARTMENTTHREADED)
    if hr < 0 and hr != RPC_E_CHANGED_MODE:
        raise ctypes.WinError(hr)
    return ole32, hr >= 0


def _create_shell_link(ole32) -> ctypes.c_void_p:
    link = ctypes.c_void_p()
    ole32.CoCreateInstance(
        ctypes.byref(CLSID_SHELL_LINK),
        None,
        CLSCTX_INPROC_SERVER,
        ctypes.byref(IID_ISHELL_LINK_W),
        ctypes.byref(link),
    )
    return link


def write_shortcut(spec: Mapping[str, str]) -> Path:
    """Write a Windows `.lnk` file via COM with `System.AppUserModel.ID` stamped."""
    if os.name != "nt":
        raise RuntimeError("Shortcuts can only be created on Windows.")
    out_path = Path(spec["path"])
    try:
        out_path.parent.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise RuntimeError(f"Failed to create directory {out_path.parent}: {exc}") from exc

    ole32, should_uninit = _com_open()
    link = props = persist = None
    try:
        link = _create_shell_link(ole32)
        _vcall(link, 20, ctypes.HRESULT, ctypes.c_wchar_p)(link, spec["target"])
        _vcall(link, 11, ctypes.HRESULT, ctypes.c_wchar_p)(link, spec["arguments"])
        _vcall(link, 9, ctypes.HRESULT, ctypes.c_wchar_p)(link, spec["working_directory"])
        _vcall(link, 7, ctypes.HRESULT, ctypes.c_wchar_p)(link, spec["description"])
        _vcall(link, 15, ctypes.HRESULT, ctypes.c_int)(link, SW_SHOWNORMAL)

        icon_str = spec.get("icon", "")
        if icon_str:
            icon_path, sep, idx_str = icon_str.rpartition(",")
            if sep and idx_str.lstrip("-").isdigit():
                icon_file, icon_idx = icon_path, int(idx_str)
            else:
                icon_file, icon_idx = icon_str, 0
            _vcall(link, 17, ctypes.HRESULT, ctypes.c_wchar_p, ctypes.c_int)(
                link, icon_file, icon_idx
            )

        app_id = spec.get("app_id") or APP_ID
        props = _query_interface(link, IID_IPROPERTY_STORE)
        buf = ctypes.create_unicode_buffer(app_id)
        pv = _PropVariant(vt=VT_LPWSTR, val=ctypes.addressof(buf))
        _vcall(
            props,
            6,
            ctypes.HRESULT,
            ctypes.POINTER(_PropertyKey),
            ctypes.POINTER(_PropVariant),
        )(props, ctypes.byref(PKEY_APP_USER_MODEL_ID), ctypes.byref(pv))
        _vcall(props, 7, ctypes.HRESULT)(props)

        persist = _query_interface(link, IID_IPERSIST_FILE)
        _vcall(persist, 6, ctypes.HRESULT, ctypes.c_wchar_p, wintypes.BOOL)(
            persist, str(out_path), True
        )
    except OSError as exc:
        raise RuntimeError(f"Failed to create shortcut {out_path}: {exc}") from exc
    finally:
        _release(persist)
        _release(props)
        _release(link)
        if should_uninit:
            ole32.CoUninitialize()
    return out_path


def read_app_id(path: Path) -> str | None:
    """Read `System.AppUserModel.ID` back from a `.lnk` file, or `None` when unset."""
    if os.name != "nt":
        return None
    ole32, should_uninit = _com_open()
    link = props = persist = None
    pv = _PropVariant()
    try:
        link = _create_shell_link(ole32)
        persist = _query_interface(link, IID_IPERSIST_FILE)
        _vcall(persist, 5, ctypes.HRESULT, ctypes.c_wchar_p, wintypes.DWORD)(
            persist, str(Path(path).resolve()), STGM_READ
        )
        props = _query_interface(link, IID_IPROPERTY_STORE)
        _vcall(
            props,
            5,
            ctypes.HRESULT,
            ctypes.POINTER(_PropertyKey),
            ctypes.POINTER(_PropVariant),
        )(props, ctypes.byref(PKEY_APP_USER_MODEL_ID), ctypes.byref(pv))
        if pv.vt != VT_LPWSTR or not pv.val:
            return None
        return ctypes.wstring_at(pv.val)
    finally:
        ole32.PropVariantClear(ctypes.byref(pv))
        _release(props)
        _release(persist)
        _release(link)
        if should_uninit:
            ole32.CoUninitialize()


def make_shortcut(
    repo: Path = REPO,
    *,
    output: Path | None = None,
    which: Callable[[str], str | None] = shutil.which,
) -> Path:
    """Write `Bridge.lnk` with `System.AppUserModel.ID` stamped via Windows COM."""
    uvw = find_uvw(which=which)
    spec = shortcut_spec(repo, uvw=uvw, output=output)
    return write_shortcut(spec)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Create Bridge.lnk at the repo root (windowless launch via uvw)."
    )
    parser.add_argument(
        "--repo",
        type=Path,
        default=REPO,
        help="Path to the Bridge checkout (default: repo root)",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=None,
        help="Shortcut file path to write (default: <repo>/Bridge.lnk)",
    )
    parser.add_argument(
        "--start-menu",
        action="store_true",
        help="Also write a shortcut in Start Menu Programs",
    )
    args = parser.parse_args(argv)
    try:
        targets: list[Path | None] = [args.output]
        if args.start_menu:
            targets.append(start_menu_path())
        for target in targets:
            created = make_shortcut(args.repo, output=target)
            print(f"Wrote {created}")
    except (FileNotFoundError, RuntimeError) as exc:
        print(f"make_shortcut: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
