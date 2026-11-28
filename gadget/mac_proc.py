"""macOS process and system helpers (POSIX).

* boot_id: an id for this boot (kern.boottime), for upstream error_report,
  which reads /proc on Linux. is_running stays upstream's (os.kill(pid, 0) only
  asks on POSIX; it never ends the process).
* run_fixed: run a fixed program without a shell, in a new session (its own
  process group), so a timeout ends the whole tree, not just bash.
* device_health: uptime, memory and free disk space (read-only).

Nothing here changes the system. The only programs run are /usr/bin/vm_stat
(read-only) and, when sysctlbyname can't be called, /usr/sbin/sysctl -n.
"""

from __future__ import annotations

import ctypes
import ctypes.util
import os
import re
import shutil
import signal
import socket
import struct
import subprocess
import time

TERM_GRACE_S = 2.0       # after SIGTERM to the group, wait this long before SIGKILL
SYSCTL = "/usr/sbin/sysctl"
VM_STAT = "/usr/bin/vm_stat"

_libc = None


def _sysctl_bytes(name: str, size: int) -> bytes | None:
    """sysctlbyname(name) as raw bytes, or None. Read-only."""
    global _libc
    try:
        if _libc is None:
            _libc = ctypes.CDLL(ctypes.util.find_library("c"), use_errno=True)
        buf = ctypes.create_string_buffer(size)
        length = ctypes.c_size_t(size)
        if _libc.sysctlbyname(name.encode(), buf, ctypes.byref(length), None, ctypes.c_size_t(0)) != 0:
            return None
        return buf.raw[:length.value]
    except (OSError, AttributeError, TypeError):
        return None


def _sysctl_text(name: str) -> str | None:
    try:
        out = subprocess.run([SYSCTL, "-n", name], capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return out.stdout.strip() if out.returncode == 0 else None


def boot_seconds() -> int | None:
    """When this Mac booted (epoch seconds), from kern.boottime."""
    raw = _sysctl_bytes("kern.boottime", 16)           # struct timeval: tv_sec (8), tv_usec (4 + pad)
    if raw and len(raw) >= 8:
        sec = struct.unpack("<q", raw[:8])[0]
        if sec > 0:
            return sec
    text = _sysctl_text("kern.boottime")               # "{ sec = 1764300000, usec = 123 } Fri Nov ..."
    m = re.search(r"sec\s*=\s*(\d+)", text or "")
    return int(m.group(1)) if m else None


def boot_id() -> str:
    """An id for this boot (replaces upstream error_report._boot_id, which reads /proc)."""
    sec = boot_seconds()
    return f"mac-{sec}" if sec else ""


def is_running(pid: int) -> bool:
    """Whether ``pid`` is a live process. Signal 0 only asks; it never ends the process."""
    if pid <= 0:
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True                                    # exists, another account's
    return True


# -- run_fixed -------------------------------------------------------------------

def _kill_group(pgid: int, sig: int) -> bool:
    """Signal every process in the group. False once the group is gone."""
    killpg = getattr(os, "killpg", None)
    if killpg is None:                                 # not POSIX (only in tests on Windows)
        return False
    try:
        killpg(pgid, sig)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True


def _end_group(proc: subprocess.Popen) -> None:
    """SIGTERM to the whole group, then SIGKILL to what is left.

    The leader is not reaped here (no poll/wait), so even if it has exited it
    stays a zombie that keeps the group id reserved: the signals can only
    reach this group.
    """
    if not _kill_group(proc.pid, signal.SIGTERM):
        return
    deadline = time.monotonic() + TERM_GRACE_S
    while time.monotonic() < deadline:
        time.sleep(0.05)
        if not _kill_group(proc.pid, 0):
            return
    _kill_group(proc.pid, getattr(signal, "SIGKILL", signal.SIGTERM))


def run_fixed(argv: list[str], stdin: bytes, timeout_s: float, env: dict,
              max_out: int) -> tuple[bytes, bytes, int, bool]:
    """Run a fixed program without a shell. Returns stdout, stderr, exit code, timed out.

    The child starts a new session, so its process group id is its pid: on a
    timeout the whole group (bash, front.sh and whatever they started) ends,
    while the leader is still unreaped, so the group id can't belong to anyone
    else. After a normal exit nothing is signalled: the leader is reaped by
    then, and its id may be reused (front.sh --quick/--result leave nothing).
    """
    proc = subprocess.Popen(
        argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env,
        start_new_session=True, close_fds=True,
    )
    try:
        out, err = proc.communicate(stdin, timeout=timeout_s)
    except subprocess.TimeoutExpired:
        _end_group(proc)
        try:
            out, err = proc.communicate(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
            out, err = b"", b""
        return (out or b"")[:max_out + 1], (err or b"")[-8192:], -1, True
    return out[:max_out + 1], err[-8192:], proc.returncode, False


# -- device_health ---------------------------------------------------------------

def _memory_mb() -> dict | None:
    raw = _sysctl_bytes("hw.memsize", 8)
    total = struct.unpack("<Q", raw[:8])[0] if raw and len(raw) >= 8 else None
    if total is None:
        text = _sysctl_text("hw.memsize")
        total = int(text) if text and text.isdigit() else None
    if not total:
        return None
    memory = {"total": total // 2**20}
    try:
        out = subprocess.run([VM_STAT], capture_output=True, text=True, timeout=5).stdout
    except (OSError, subprocess.TimeoutExpired):
        return memory
    available = parse_vm_stat(out)
    if available is not None:
        memory["available"] = available // 2**20
    return memory


def parse_vm_stat(text: str) -> int | None:
    """Free + inactive + speculative pages from vm_stat's output, in bytes."""
    m = re.search(r"page size of (\d+) bytes", text)
    if not m:
        return None
    page = int(m.group(1))
    pages = 0
    found = False
    for key in ("Pages free", "Pages inactive", "Pages speculative"):
        km = re.search(rf"^{key}:\s+(\d+)\.?$", text, re.M)
        if km:
            pages += int(km.group(1))
            found = True
    return pages * page if found else None


def device_health() -> dict:
    health: dict = {"platform": "macos", "hostname": socket.gethostname()}
    booted = boot_seconds()
    if booted:
        health["uptime_s"] = max(0, int(time.time()) - booted)
    memory = _memory_mb()
    if memory:
        health["memory_mb"] = memory
    try:
        disk = shutil.disk_usage("/")       # APFS volumes of one container share the free space
        health["disk_gb"] = {"drive": "/", "total": round(disk.total / 1e9, 1), "free": round(disk.free / 1e9, 1)}
    except OSError:
        pass
    return health
