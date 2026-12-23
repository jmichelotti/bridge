"""One harness session's processes, held in a Windows job object of their own (ON-037).

Killing a process on Windows leaves its children running, and once their parent is gone nothing says whose they were.
A job remembers. The process must be created with ``CREATE_SUSPENDED`` and adopted before it runs, so nothing it starts
can be outside. The job ends everything in it when it is closed, or when Bridge itself dies.
"""
from __future__ import annotations

import ctypes
import logging
from collections.abc import Iterable
from ctypes import wintypes

from bridge.jobobject import (
    _JOB_OBJECT_EXTENDED_LIMIT_INFORMATION,
    _JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE,
    _JOBOBJECT_EXTENDED_LIMIT_INFORMATION,
)

logger = logging.getLogger(__name__)

CREATE_SUSPENDED = 0x00000004

_JOB_OBJECT_BASIC_PROCESS_ID_LIST = 3
_ERROR_MORE_DATA = 234
_TH32CS_SNAPPROCESS = 0x00000002
_INVALID_HANDLE = ctypes.c_void_p(-1).value
_PROCESS_TERMINATE = 0x0001
_PROCESS_SET_QUOTA = 0x0100
_PROCESS_SUSPEND_RESUME = 0x0800
_PROCESS_QUERY_LIMITED_INFORMATION = 0x1000


class _PROCESSENTRY32W(ctypes.Structure):
    _fields_ = [
        ("dwSize", wintypes.DWORD),
        ("cntUsage", wintypes.DWORD),
        ("th32ProcessID", wintypes.DWORD),
        ("th32DefaultHeapID", ctypes.c_size_t),
        ("th32ModuleID", wintypes.DWORD),
        ("cntThreads", wintypes.DWORD),
        ("th32ParentProcessID", wintypes.DWORD),
        ("pcPriClassBase", wintypes.LONG),
        ("dwFlags", wintypes.DWORD),
        ("szExeFile", wintypes.WCHAR * 260),
    ]


def _api():
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    n = ctypes.WinDLL("ntdll")
    H, D, B, P = wintypes.HANDLE, wintypes.DWORD, wintypes.BOOL, ctypes.c_void_p
    for fn, args, result in (
        (k.CreateJobObjectW, (P, wintypes.LPCWSTR), H),
        (k.SetInformationJobObject, (H, ctypes.c_int, P, D), B),
        (k.QueryInformationJobObject, (H, ctypes.c_int, P, D, P), B),
        (k.AssignProcessToJobObject, (H, H), B),
        (k.IsProcessInJob, (H, H, ctypes.POINTER(B)), B),
        (k.OpenProcess, (D, B, D), H),
        (k.TerminateProcess, (H, wintypes.UINT), B),
        (k.CreateToolhelp32Snapshot, (D, D), H),
        (k.Process32FirstW, (H, P), B),
        (k.Process32NextW, (H, P), B),
        (k.GetProcessTimes, (H, P, P, P, P), B),
        (k.CloseHandle, (H,), B),
        (n.NtResumeProcess, (H,), wintypes.LONG),
    ):
        fn.argtypes, fn.restype = args, result
    return k, n


def _parents(k) -> dict[int, int]:
    """Every process's parent id. A parent that has ended leaves its id behind."""
    snapshot = k.CreateToolhelp32Snapshot(_TH32CS_SNAPPROCESS, 0)
    if not snapshot or snapshot == _INVALID_HANDLE:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        entry = _PROCESSENTRY32W()
        entry.dwSize = ctypes.sizeof(entry)
        found: dict[int, int] = {}
        more = k.Process32FirstW(snapshot, ctypes.byref(entry))
        while more:
            found[entry.th32ProcessID] = entry.th32ParentProcessID
            more = k.Process32NextW(snapshot, ctypes.byref(entry))
        return found
    finally:
        k.CloseHandle(snapshot)


class ProcessJob:
    def __init__(self) -> None:
        self._k, self._n = _api()
        self._job = self._k.CreateJobObjectW(None, None)
        if not self._job:
            raise ctypes.WinError(ctypes.get_last_error())
        info = _JOBOBJECT_EXTENDED_LIMIT_INFORMATION()
        info.BasicLimitInformation.LimitFlags = _JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        if not self._k.SetInformationJobObject(
            self._job, _JOB_OBJECT_EXTENDED_LIMIT_INFORMATION, ctypes.byref(info), ctypes.sizeof(info)
        ):
            error = ctypes.WinError(ctypes.get_last_error())
            self.close()
            raise error

    def adopt(self, pid: int) -> None:
        """Put a process created suspended into the job and let it run."""
        if not self._job:
            raise OSError("The job is closed.")
        access = _PROCESS_SET_QUOTA | _PROCESS_TERMINATE | _PROCESS_SUSPEND_RESUME
        handle = self._k.OpenProcess(access, False, pid)
        if not handle:
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            if not self._k.AssignProcessToJobObject(self._job, handle):
                raise ctypes.WinError(ctypes.get_last_error())
            status = self._n.NtResumeProcess(handle)
            if status < 0:
                raise OSError(f"NtResumeProcess failed (0x{status & 0xFFFFFFFF:08X})")
        finally:
            self._k.CloseHandle(handle)

    def pids(self) -> list[int]:
        """Every process in the job now."""
        room = 64
        while self._job:

            class _List(ctypes.Structure):
                _fields_ = [
                    ("assigned", wintypes.DWORD),
                    ("count", wintypes.DWORD),
                    ("ids", ctypes.c_size_t * room),
                ]

            found = _List()
            if self._k.QueryInformationJobObject(
                self._job, _JOB_OBJECT_BASIC_PROCESS_ID_LIST, ctypes.byref(found), ctypes.sizeof(found), None
            ):
                return [int(p) for p in found.ids[: found.count]]
            if ctypes.get_last_error() != _ERROR_MORE_DATA:
                raise ctypes.WinError(ctypes.get_last_error())
            room = max(room * 2, int(found.assigned) + 16)
        return []

    def strays(self, root: int, since: float | None = None, until: float | None = None) -> set[int]:
        """The processes in the job that no longer hang under ``root``, because a parent on the way has ended.

        With ``since`` or ``until`` (a ``time.time()``), only those created after or before it.
        """
        members = set(self.pids())
        parents = _parents(self._k) if members else {}
        strays: set[int] = set()
        for pid in members:
            seen: set[int] = set()
            at = pid
            while at != root and at in members and at not in seen:
                seen.add(at)
                at = parents.get(at, 0)
            if at == root:
                continue
            created = self._created(pid) if since is not None or until is not None else 0.0
            if (since is None or created >= since) and (until is None or created <= until):
                strays.add(pid)
        return strays

    def _created(self, pid: int) -> float:
        """When a process was created; 0 when that cannot be told, so it counts as old."""
        handle = self._k.OpenProcess(_PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        if not handle:
            return 0.0
        try:
            times = [wintypes.FILETIME() for _ in range(4)]
            if not self._k.GetProcessTimes(handle, *(ctypes.byref(t) for t in times)):
                return 0.0
            ticks = (times[0].dwHighDateTime << 32) | times[0].dwLowDateTime
            return ticks / 1e7 - 11644473600  # 100 ns steps since 1601 -> seconds since 1970
        finally:
            self._k.CloseHandle(handle)

    def end(self, pids: Iterable[int]) -> None:
        """End these processes, each only if it is in the job: an id may have been reused since."""
        for pid in pids:
            if not self._job:
                return
            handle = self._k.OpenProcess(_PROCESS_TERMINATE | _PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
            if not handle:
                continue
            try:
                inside = wintypes.BOOL()
                if self._k.IsProcessInJob(handle, self._job, ctypes.byref(inside)) and inside:
                    self._k.TerminateProcess(handle, 1)
            finally:
                self._k.CloseHandle(handle)

    def close(self) -> None:
        """End everything still in the job."""
        job, self._job = self._job, None
        if job:
            self._k.CloseHandle(job)
