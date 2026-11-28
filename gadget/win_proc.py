"""Windows process and system helpers.

* boot_id / is_running: read-only stand-ins for upstream error_report's /proc
  and os.kill(pid, 0) use (on Windows os.kill *terminates* the process).
* run_fixed: run a fixed program without a shell, inside a job object, so a
  timeout ends the whole process tree, not just bash.
* device_health: uptime, memory and free disk space (read-only).
"""

from __future__ import annotations

import ctypes
import os
import shutil
import subprocess
import time
from ctypes import wintypes

_PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
_STILL_ACTIVE = 259
_ERROR_ACCESS_DENIED = 5

_k32 = ctypes.WinDLL("kernel32", use_last_error=True)
_k32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
_k32.OpenProcess.restype = wintypes.HANDLE
_k32.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
_k32.GetExitCodeProcess.restype = wintypes.BOOL
_k32.CloseHandle.argtypes = [wintypes.HANDLE]
_k32.CloseHandle.restype = wintypes.BOOL
_k32.GetTickCount64.argtypes = []
_k32.GetTickCount64.restype = ctypes.c_ulonglong


def boot_id() -> str:
    """An id for this Windows boot: the boot time to the minute (epoch minutes)."""
    try:
        booted = time.time() - _k32.GetTickCount64() / 1000.0
    except OSError:
        return ""
    return f"win-{int(booted // 60)}"


def is_running(pid: int) -> bool:
    """Whether ``pid`` is a live process. Never signals or ends it."""
    if pid <= 0:
        return False
    if pid == os.getpid():
        return True
    handle = _k32.OpenProcess(_PROCESS_QUERY_LIMITED_INFORMATION, False, int(pid))
    if not handle:
        return ctypes.get_last_error() == _ERROR_ACCESS_DENIED   # exists, another account's
    try:
        code = wintypes.DWORD()
        if not _k32.GetExitCodeProcess(handle, ctypes.byref(code)):
            return True
        return code.value == _STILL_ACTIVE
    finally:
        _k32.CloseHandle(handle)


# -- run_fixed -------------------------------------------------------------------

CREATE_SUSPENDED = 0x00000004
CREATE_NEW_PROCESS_GROUP = 0x00000200
CREATE_NO_WINDOW = 0x08000000
_JOB_OBJECT_EXTENDED_LIMIT_INFORMATION = 9
_JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x2000
_JOB_OBJECT_LIMIT_BREAKAWAY_OK = 0x0800    # a child that detaches on purpose may leave the job


class _IoCounters(ctypes.Structure):
    _fields_ = [(n, ctypes.c_ulonglong) for n in (
        "ReadOperationCount", "WriteOperationCount", "OtherOperationCount",
        "ReadTransferCount", "WriteTransferCount", "OtherTransferCount")]


class _BasicLimits(ctypes.Structure):
    _fields_ = [("PerProcessUserTimeLimit", ctypes.c_longlong), ("PerJobUserTimeLimit", ctypes.c_longlong),
                ("LimitFlags", ctypes.c_ulong), ("MinimumWorkingSetSize", ctypes.c_size_t),
                ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", ctypes.c_ulong),
                ("Affinity", ctypes.c_size_t), ("PriorityClass", ctypes.c_ulong),
                ("SchedulingClass", ctypes.c_ulong)]


class _ExtendedLimits(ctypes.Structure):
    _fields_ = [("BasicLimitInformation", _BasicLimits), ("IoInfo", _IoCounters),
                ("ProcessMemoryLimit", ctypes.c_size_t), ("JobMemoryLimit", ctypes.c_size_t),
                ("PeakProcessMemoryUsed", ctypes.c_size_t), ("PeakJobMemoryUsed", ctypes.c_size_t)]


class _Job:
    """A Windows job object: every process the child starts belongs to it and ends with it."""

    def __init__(self) -> None:
        k = ctypes.WinDLL("kernel32", use_last_error=True)
        k.CreateJobObjectW.restype = ctypes.c_void_p
        k.AssignProcessToJobObject.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        k.TerminateJobObject.argtypes = [ctypes.c_void_p, ctypes.c_uint]
        k.CloseHandle.argtypes = [ctypes.c_void_p]
        k.SetInformationJobObject.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p, ctypes.c_ulong]
        self._k = k
        self.handle = k.CreateJobObjectW(None, None)
        if not self.handle:
            raise OSError(ctypes.get_last_error(), "CreateJobObject failed")
        info = _ExtendedLimits()
        info.BasicLimitInformation.LimitFlags = _JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE | _JOB_OBJECT_LIMIT_BREAKAWAY_OK
        k.SetInformationJobObject(self.handle, _JOB_OBJECT_EXTENDED_LIMIT_INFORMATION,
                                  ctypes.byref(info), ctypes.sizeof(info))

    def adopt_and_resume(self, proc: subprocess.Popen) -> None:
        handle = int(proc._handle)
        if not self._k.AssignProcessToJobObject(self.handle, handle):
            raise OSError(ctypes.get_last_error(), "AssignProcessToJobObject failed")
        ntdll = ctypes.WinDLL("ntdll")
        ntdll.NtResumeProcess.argtypes = [ctypes.c_void_p]
        ntdll.NtResumeProcess(handle)

    def terminate(self) -> None:
        self._k.TerminateJobObject(self.handle, 1)

    def close(self) -> None:
        if self.handle:
            self._k.CloseHandle(self.handle)   # KILL_ON_JOB_CLOSE ends anything left
            self.handle = None


def run_fixed(argv: list[str], stdin: bytes, timeout_s: float, env: dict,
              max_out: int) -> tuple[bytes, bytes, int, bool]:
    """Run a fixed program without a shell. Returns stdout, stderr, exit code, timed out."""
    job = _Job()
    try:
        proc = subprocess.Popen(
            argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env,
            creationflags=CREATE_NEW_PROCESS_GROUP | CREATE_NO_WINDOW | CREATE_SUSPENDED,
        )
        try:
            job.adopt_and_resume(proc)
        except OSError:
            proc.kill()
            proc.communicate()
            raise
        try:
            out, err = proc.communicate(stdin, timeout=timeout_s)
            return out[:max_out + 1], err[-8192:], proc.returncode, False
        except subprocess.TimeoutExpired:
            job.terminate()
            try:
                out, err = proc.communicate(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()
                out, err = b"", b""
            return (out or b"")[:max_out + 1], (err or b"")[-8192:], -1, True
    finally:
        job.close()


# -- device_health ---------------------------------------------------------------

class _MemoryStatus(ctypes.Structure):
    _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]


def device_health() -> dict:
    # No PC name here: commands.py adds it only when the owner opted in (config.json show_pc_name).
    health: dict = {"platform": "windows"}
    try:
        health["uptime_s"] = int(_k32.GetTickCount64() // 1000)
    except OSError:
        pass
    try:
        status = _MemoryStatus()
        status.dwLength = ctypes.sizeof(_MemoryStatus)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
            health["memory_mb"] = {"total": status.ullTotalPhys // 2**20, "available": status.ullAvailPhys // 2**20}
    except (AttributeError, OSError):
        pass
    drive = (os.environ.get("SystemDrive") or "C:") + "\\"
    try:
        disk = shutil.disk_usage(drive)
        health["disk_gb"] = {"drive": drive, "total": round(disk.total / 1e9, 1), "free": round(disk.free / 1e9, 1)}
    except OSError:
        pass
    return health
