"""A process tree created inside a kill-on-close Job Object (ON-025).

The job is created first and the main process is created *into* it
(PROC_THREAD_ATTRIBUTE_JOB_LIST), so no descendant can ever exist outside
it. Closing the last handle to the job, including by the driver dying
without cleanup, kills the whole tree. No breakaway flag is set.

A tree can be started on a hidden ``Desktop`` of its own (``spawn(...,
desktop=d.path)``): its windows then never reach the operator's desktop,
so they cannot take the foreground or show a taskbar button, whether the
operator is typing or idle. The desktop object disappears once its last
handle is closed and no process runs on it.
"""

from __future__ import annotations

import ctypes
import secrets
import socket
import struct
import subprocess
from collections.abc import Mapping
from ctypes import wintypes
from pathlib import Path

from bridge.jobobject import (
    _JOB_OBJECT_EXTENDED_LIMIT_INFORMATION,
    _JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE,
    _JOBOBJECT_EXTENDED_LIMIT_INFORMATION,
)

__all__ = ["ENGINE_VARIABLES", "Desktop", "JobError", "JobProcess", "debugging", "debugging_port", "listeners"]

# Variables that begin like this could point Bridge's window elsewhere.
ENGINE_VARIABLES = ("WEBVIEW2_",)


def debugging_port() -> int:
    """0: WebView2 takes a free one and writes it into its profile."""
    return 0


def debugging(port: int) -> dict[str, str]:
    """What makes the window's engine listen for the test kit, on this PC only."""
    return {"WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS": f"--remote-debugging-port={port}"}


_PROC_THREAD_ATTRIBUTE_JOB_LIST = 0x0002000D
_EXTENDED_STARTUPINFO_PRESENT = 0x00080000
_CREATE_UNICODE_ENVIRONMENT = 0x00000400
_CREATE_NO_WINDOW = 0x08000000
_JOB_OBJECT_BASIC_PROCESS_ID_LIST = 3
_ERROR_MORE_DATA = 234
_STILL_ACTIVE = 259
_WAIT_OBJECT_0 = 0
_WAIT_TIMEOUT = 258
_WM_CLOSE = 0x0010
_CONSOLE_CLASS = "ConsoleWindowClass"
_UOI_NAME = 2
# Enough to enumerate the desktop's windows (EnumDesktopWindows). Processes
# started on it are the same user, so the desktop's default security (from
# this process's token) lets them run there whatever this handle may do.
_DESKTOP_READOBJECTS = 0x0001
# CreateDesktopW fails with ERROR_NOT_ENOUGH_MEMORY unless the mask also
# holds DESKTOP_CREATEWINDOW (measured on Windows 10 19045); nothing more.
_DESKTOP_CREATE_ACCESS = _DESKTOP_READOBJECTS | 0x0002


class JobError(OSError):
    """A Win32 call needed to build or query the job failed."""


class _STARTUPINFOW(ctypes.Structure):
    _fields_ = [
        ("cb", wintypes.DWORD),
        ("lpReserved", wintypes.LPWSTR),
        ("lpDesktop", wintypes.LPWSTR),
        ("lpTitle", wintypes.LPWSTR),
        ("dwX", wintypes.DWORD),
        ("dwY", wintypes.DWORD),
        ("dwXSize", wintypes.DWORD),
        ("dwYSize", wintypes.DWORD),
        ("dwXCountChars", wintypes.DWORD),
        ("dwYCountChars", wintypes.DWORD),
        ("dwFillAttribute", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD),
        ("wShowWindow", wintypes.WORD),
        ("cbReserved2", wintypes.WORD),
        ("lpReserved2", ctypes.c_void_p),
        ("hStdInput", wintypes.HANDLE),
        ("hStdOutput", wintypes.HANDLE),
        ("hStdError", wintypes.HANDLE),
    ]


class _STARTUPINFOEXW(ctypes.Structure):
    _fields_ = [
        ("StartupInfo", _STARTUPINFOW),
        ("lpAttributeList", ctypes.c_void_p),
    ]


class _PROCESS_INFORMATION(ctypes.Structure):
    _fields_ = [
        ("hProcess", wintypes.HANDLE),
        ("hThread", wintypes.HANDLE),
        ("dwProcessId", wintypes.DWORD),
        ("dwThreadId", wintypes.DWORD),
    ]


_WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)


def _load():
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    u = ctypes.WinDLL("user32", use_last_error=True)

    def sig(fn, argtypes, restype):
        fn.argtypes = argtypes
        fn.restype = restype

    sig(k.CreateJobObjectW, (ctypes.c_void_p, wintypes.LPCWSTR), wintypes.HANDLE)
    sig(
        k.SetInformationJobObject,
        (wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD),
        wintypes.BOOL,
    )
    sig(
        k.QueryInformationJobObject,
        (
            wintypes.HANDLE,
            ctypes.c_int,
            ctypes.c_void_p,
            wintypes.DWORD,
            ctypes.POINTER(wintypes.DWORD),
        ),
        wintypes.BOOL,
    )
    sig(
        k.InitializeProcThreadAttributeList,
        (ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD, ctypes.POINTER(ctypes.c_size_t)),
        wintypes.BOOL,
    )
    sig(
        k.UpdateProcThreadAttribute,
        (
            ctypes.c_void_p,
            wintypes.DWORD,
            ctypes.c_size_t,
            ctypes.c_void_p,
            ctypes.c_size_t,
            ctypes.c_void_p,
            ctypes.c_void_p,
        ),
        wintypes.BOOL,
    )
    sig(k.DeleteProcThreadAttributeList, (ctypes.c_void_p,), None)
    sig(
        k.CreateProcessW,
        (
            wintypes.LPCWSTR,
            wintypes.LPWSTR,
            ctypes.c_void_p,
            ctypes.c_void_p,
            wintypes.BOOL,
            wintypes.DWORD,
            ctypes.c_void_p,
            wintypes.LPCWSTR,
            ctypes.c_void_p,
            ctypes.POINTER(_PROCESS_INFORMATION),
        ),
        wintypes.BOOL,
    )
    sig(k.TerminateJobObject, (wintypes.HANDLE, wintypes.UINT), wintypes.BOOL)
    sig(k.WaitForSingleObject, (wintypes.HANDLE, wintypes.DWORD), wintypes.DWORD)
    sig(
        k.GetExitCodeProcess,
        (wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)),
        wintypes.BOOL,
    )
    sig(k.CloseHandle, (wintypes.HANDLE,), wintypes.BOOL)
    sig(u.EnumWindows, (_WNDENUMPROC, wintypes.LPARAM), wintypes.BOOL)
    sig(
        u.GetWindowThreadProcessId,
        (wintypes.HWND, ctypes.POINTER(wintypes.DWORD)),
        wintypes.DWORD,
    )
    sig(u.IsWindowVisible, (wintypes.HWND,), wintypes.BOOL)
    sig(u.GetClassNameW, (wintypes.HWND, wintypes.LPWSTR, ctypes.c_int), ctypes.c_int)
    sig(
        u.PostMessageW,
        (wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM),
        wintypes.BOOL,
    )
    sig(
        u.CreateDesktopW,
        (
            wintypes.LPCWSTR,
            wintypes.LPCWSTR,
            ctypes.c_void_p,
            wintypes.DWORD,
            wintypes.DWORD,
            ctypes.c_void_p,
        ),
        wintypes.HANDLE,
    )
    sig(
        u.OpenDesktopW,
        (wintypes.LPCWSTR, wintypes.DWORD, wintypes.BOOL, wintypes.DWORD),
        wintypes.HANDLE,
    )
    sig(u.CloseDesktop, (wintypes.HANDLE,), wintypes.BOOL)
    sig(u.EnumDesktopWindows, (wintypes.HANDLE, _WNDENUMPROC, wintypes.LPARAM), wintypes.BOOL)
    sig(u.GetProcessWindowStation, (), wintypes.HANDLE)
    sig(
        u.GetUserObjectInformationW,
        (
            wintypes.HANDLE,
            ctypes.c_int,
            ctypes.c_void_p,
            wintypes.DWORD,
            ctypes.POINTER(wintypes.DWORD),
        ),
        wintypes.BOOL,
    )
    return k, u


_K, _U = _load()


def _err(what: str) -> JobError:
    code = ctypes.get_last_error()
    return JobError(code, f"{what} failed: {ctypes.FormatError(code).strip()}")


def _env_block(env: Mapping[str, str]) -> ctypes.Array:
    # Windows wants the block sorted case-insensitively, double-NUL ended.
    items = sorted(env.items(), key=lambda kv: kv[0].upper())
    text = "".join(f"{k}={v}\0" for k, v in items) + "\0"
    if not items:
        text = "\0\0"
    return ctypes.create_unicode_buffer(text, len(text))


def _is_console(hwnd) -> bool:
    buf = ctypes.create_unicode_buffer(256)
    _U.GetClassNameW(hwnd, buf, 256)
    return buf.value == _CONSOLE_CLASS


def _station_name() -> str:
    """This process's window station (``WinSta0`` in a user's session)."""
    # The handle from GetProcessWindowStation must not be closed.
    station = _U.GetProcessWindowStation()
    if not station:
        raise _err("GetProcessWindowStation")
    buf = ctypes.create_unicode_buffer(256)
    if not _U.GetUserObjectInformationW(
        station, _UOI_NAME, buf, ctypes.sizeof(buf), None
    ):
        raise _err("GetUserObjectInformationW")
    return buf.value


def _open_desktop(path: str) -> int:
    """A read handle to a desktop of this window station, named as
    ``<station>\\<desktop>`` (the form ``STARTUPINFO.lpDesktop`` takes)."""
    station, _, name = path.rpartition("\\")
    if not name or (station and station.casefold() != _station_name().casefold()):
        raise JobError(87, f"OpenDesktopW failed: not a desktop of this window station: {path}")
    handle = _U.OpenDesktopW(name, 0, False, _DESKTOP_READOBJECTS)
    if not handle:
        raise _err(f"OpenDesktopW({path})")
    return handle


class Desktop:
    """A hidden desktop of the sandbox's own in this window station.

    Nothing on it is ever shown to the operator: Windows shows only the
    input desktop, and this one is never switched to. Its handle is not
    inheritable. ``close()`` is idempotent; the desktop disappears once
    every handle to it is closed and no process runs on it.
    """

    def __init__(self, handle: int, name: str, station: str) -> None:
        self.handle: int | None = handle
        self.name = name
        self.path = f"{station}\\{name}"

    @classmethod
    def create(cls, prefix: str = "bridge-sandbox") -> Desktop:
        station = _station_name()
        name = f"{prefix}-{secrets.token_hex(4)}"
        # No security attributes: the default DACL, and a handle no child
        # inherits.
        handle = _U.CreateDesktopW(name, None, None, 0, _DESKTOP_CREATE_ACCESS, None)
        if not handle:
            raise _err(f"CreateDesktopW({name})")
        return cls(handle, name, station)

    @property
    def closed(self) -> bool:
        return self.handle is None

    def close(self) -> None:
        handle, self.handle = self.handle, None
        if handle is not None:
            _U.CloseDesktop(handle)


class JobProcess:
    """The main process of a tree that lives inside its own kill-on-close job."""

    def __init__(
        self,
        job: int,
        process: int,
        pid: int,
        *,
        desktop: str | None = None,
        desktop_handle: int | None = None,
    ) -> None:
        self._job: int | None = job
        self._process: int | None = process
        self.pid = pid
        self.desktop = desktop  # ``<station>\\<desktop>`` the tree started on, or None
        self._desktop: int | None = desktop_handle

    @classmethod
    def spawn(
        cls,
        argv: list[str],
        *,
        env: Mapping[str, str],
        cwd: Path,
        desktop: str | None = None,
    ) -> JobProcess:
        """Start ``argv`` inside a new kill-on-close job; on ``desktop``
        (``Desktop.path``) when given, else on the caller's desktop."""
        # Opened first, so a desktop that is not there fails before any
        # process exists; kept to find the tree's windows for post_close().
        desk_handle = _open_desktop(desktop) if desktop is not None else None
        job = _K.CreateJobObjectW(None, None)
        if not job:
            err = _err("CreateJobObjectW")
            if desk_handle is not None:
                _U.CloseDesktop(desk_handle)
            raise err
        attr_buf = None
        attr_ready = False
        try:
            info = _JOBOBJECT_EXTENDED_LIMIT_INFORMATION()
            info.BasicLimitInformation.LimitFlags = _JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
            if not _K.SetInformationJobObject(
                job,
                _JOB_OBJECT_EXTENDED_LIMIT_INFORMATION,
                ctypes.byref(info),
                ctypes.sizeof(info),
            ):
                raise _err("SetInformationJobObject")

            size = ctypes.c_size_t(0)
            _K.InitializeProcThreadAttributeList(None, 1, 0, ctypes.byref(size))
            attr_buf = ctypes.create_string_buffer(size.value)
            if not _K.InitializeProcThreadAttributeList(
                attr_buf, 1, 0, ctypes.byref(size)
            ):
                raise _err("InitializeProcThreadAttributeList")
            attr_ready = True
            job_list = (wintypes.HANDLE * 1)(job)
            if not _K.UpdateProcThreadAttribute(
                attr_buf,
                0,
                _PROC_THREAD_ATTRIBUTE_JOB_LIST,
                job_list,
                ctypes.sizeof(job_list),
                None,
                None,
            ):
                raise _err("UpdateProcThreadAttribute")

            si = _STARTUPINFOEXW()
            si.StartupInfo.cb = ctypes.sizeof(si)
            si.lpAttributeList = ctypes.addressof(attr_buf)
            # Kept alive in this frame until CreateProcessW has returned.
            desk_buf = ctypes.create_unicode_buffer(desktop) if desktop is not None else None
            if desk_buf is not None:
                si.StartupInfo.lpDesktop = ctypes.cast(desk_buf, wintypes.LPWSTR)
            pi = _PROCESS_INFORMATION()
            cmd = ctypes.create_unicode_buffer(subprocess.list2cmdline(argv))
            env_block = _env_block(env)
            flags = (
                _EXTENDED_STARTUPINFO_PRESENT
                | _CREATE_UNICODE_ENVIRONMENT
                | _CREATE_NO_WINDOW
            )
            if not _K.CreateProcessW(
                None,
                cmd,
                None,
                None,
                False,
                flags,
                ctypes.addressof(env_block),
                str(cwd),
                ctypes.byref(si),
                ctypes.byref(pi),
            ):
                raise _err("CreateProcessW")
            _K.CloseHandle(pi.hThread)
            return cls(
                job,
                pi.hProcess,
                pi.dwProcessId,
                desktop=desktop,
                desktop_handle=desk_handle,
            )
        except BaseException:
            _K.CloseHandle(job)  # kill-on-close: nothing outlives a failure
            if desk_handle is not None:
                _U.CloseDesktop(desk_handle)
            raise
        finally:
            if attr_ready:
                _K.DeleteProcThreadAttributeList(attr_buf)

    def pids(self) -> list[int]:
        if self._job is None:
            return []
        capacity = 64
        while True:
            class _List(ctypes.Structure):
                _fields_ = [
                    ("NumberOfAssignedProcesses", wintypes.DWORD),
                    ("NumberOfProcessIdsInList", wintypes.DWORD),
                    ("ProcessIdList", ctypes.c_size_t * capacity),
                ]

            buf = _List()
            ok = _K.QueryInformationJobObject(
                self._job,
                _JOB_OBJECT_BASIC_PROCESS_ID_LIST,
                ctypes.byref(buf),
                ctypes.sizeof(buf),
                None,
            )
            if ok:
                return [int(buf.ProcessIdList[i]) for i in range(buf.NumberOfProcessIdsInList)]
            if ctypes.get_last_error() != _ERROR_MORE_DATA:
                raise _err("QueryInformationJobObject")
            capacity *= 4

    def _exit_code(self) -> int | None:
        if self._process is None:
            return None
        code = wintypes.DWORD()
        if not _K.GetExitCodeProcess(self._process, ctypes.byref(code)):
            raise _err("GetExitCodeProcess")
        return None if code.value == _STILL_ACTIVE else int(code.value)

    def alive(self) -> bool:
        if self._process is None:
            return False
        # Alive means the main process runs; an exit code of 259 is
        # indistinguishable via GetExitCodeProcess, so confirm by wait.
        if _K.WaitForSingleObject(self._process, 0) == _WAIT_OBJECT_0:
            return False
        return self._exit_code() is None

    def post_close(self) -> int:
        """Post WM_CLOSE to visible app windows of job processes (not consoles),
        looking on the tree's own desktop when it was started on one."""
        pids = set(self.pids())
        if not pids:
            return 0
        posted = 0

        @_WNDENUMPROC
        def visit(hwnd, _lparam):
            nonlocal posted
            owner = wintypes.DWORD()
            _U.GetWindowThreadProcessId(hwnd, ctypes.byref(owner))
            if owner.value in pids and _U.IsWindowVisible(hwnd) and not _is_console(hwnd):
                if _U.PostMessageW(hwnd, _WM_CLOSE, 0, 0):
                    posted += 1
            return True

        if self._desktop is not None:
            # EnumWindows sees only the caller's desktop.
            _U.EnumDesktopWindows(self._desktop, visit, 0)
        else:
            _U.EnumWindows(visit, 0)
        return posted

    def wait_exit(self, timeout: float) -> int | None:
        if self._process is None:
            return None
        ms = max(0, int(timeout * 1000))
        if _K.WaitForSingleObject(self._process, ms) == _WAIT_TIMEOUT:
            return None
        return self._exit_code()

    def terminate(self) -> None:
        if self._job is not None:
            _K.TerminateJobObject(self._job, 1)

    def close(self) -> None:
        if self._job is None and self._process is None and self._desktop is None:
            return
        self.terminate()
        if self._process is not None:
            _K.WaitForSingleObject(self._process, 5000)
            _K.CloseHandle(self._process)
            self._process = None
        if self._job is not None:
            _K.CloseHandle(self._job)
            self._job = None
        if self._desktop is not None:
            _U.CloseDesktop(self._desktop)
            self._desktop = None


# --- who listens on the debugging port ----------------------------------

_AF_INET = 2
_TCP_TABLE_OWNER_PID_LISTENER = 3
_ERROR_INSUFFICIENT_BUFFER = 122


class _TcpRowOwnerPid(ctypes.Structure):
    _fields_ = [
        ("dwState", wintypes.DWORD),
        ("dwLocalAddr", wintypes.DWORD),
        ("dwLocalPort", wintypes.DWORD),
        ("dwRemoteAddr", wintypes.DWORD),
        ("dwRemotePort", wintypes.DWORD),
        ("dwOwningPid", wintypes.DWORD),
    ]


def listeners(port: int) -> list[tuple[str, int]]:
    """IPv4 listeners on ``port`` as (address, owning pid)."""
    fn = ctypes.WinDLL("iphlpapi").GetExtendedTcpTable
    fn.argtypes = (
        ctypes.c_void_p,
        ctypes.POINTER(wintypes.DWORD),
        wintypes.BOOL,
        wintypes.ULONG,
        ctypes.c_int,
        wintypes.ULONG,
    )
    fn.restype = wintypes.DWORD
    size = wintypes.DWORD(0)
    buf = None
    for _ in range(8):
        buf = ctypes.create_string_buffer(max(size.value, 4))
        rc = fn(buf, ctypes.byref(size), False, _AF_INET, _TCP_TABLE_OWNER_PID_LISTENER, 0)
        if rc == 0:
            break
        if rc != _ERROR_INSUFFICIENT_BUFFER:
            raise JobError(f"GetExtendedTcpTable failed with {rc}")
    else:
        raise JobError("GetExtendedTcpTable kept growing")
    count = wintypes.DWORD.from_buffer(buf).value
    rows = (_TcpRowOwnerPid * count).from_buffer(buf, ctypes.sizeof(wintypes.DWORD))
    found = []
    for row in rows:
        if socket.ntohs(row.dwLocalPort & 0xFFFF) == port:
            addr = socket.inet_ntoa(struct.pack("<I", row.dwLocalAddr))
            found.append((addr, int(row.dwOwningPid)))
    return found
