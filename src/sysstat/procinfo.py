"""Per-process CPU time and memory on macOS (D-003)."""
from __future__ import annotations

import ctypes
import errno as errno_mod
import logging
import os
import subprocess

log = logging.getLogger(__name__)

RUSAGE_INFO_V2 = 2
PS = "/bin/ps"


class _RusageV2(ctypes.Structure):
    _fields_ = [("uuid", ctypes.c_uint8 * 16)] + [
        (name, ctypes.c_uint64)
        for name in ("user_time", "system_time", "pkg_idle_wkups", "interrupt_wkups", "pageins",
                     "wired_size", "resident_size", "phys_footprint", "proc_start_abstime",
                     "proc_exit_abstime", "child_user_time", "child_system_time",
                     "child_pkg_idle_wkups", "child_interrupt_wkups", "child_pageins",
                     "child_elapsed_abstime", "diskio_bytesread", "diskio_byteswritten")
    ]


class _Timebase(ctypes.Structure):
    _fields_ = [("numer", ctypes.c_uint32), ("denom", ctypes.c_uint32)]


def rusage_reader():
    """read(pid) -> (cpu seconds, footprint bytes), or None if proc_pid_rusage is unusable."""
    try:
        libproc = ctypes.CDLL("/usr/lib/libproc.dylib", use_errno=True)
        libsys = ctypes.CDLL("/usr/lib/libSystem.B.dylib")
        fn = libproc.proc_pid_rusage
        fn.argtypes = [ctypes.c_int, ctypes.c_int, ctypes.c_void_p]
        fn.restype = ctypes.c_int
        tb = _Timebase()
        libsys.mach_timebase_info(ctypes.byref(tb))
        to_sec = tb.numer / tb.denom / 1e9 if tb.denom else 1e-9
    except (OSError, AttributeError):
        return None
    buf = _RusageV2()
    ref = ctypes.byref(buf)
    get_errno = ctypes.get_errno

    def read(pid: int) -> tuple[float, int]:
        if fn(pid, RUSAGE_INFO_V2, ref) != 0:
            err = get_errno()
            if err == errno_mod.EPERM:
                raise PermissionError(err, "proc_pid_rusage")
            raise ProcessLookupError(err, "proc_pid_rusage")
        return (buf.user_time + buf.system_time) * to_sec, buf.phys_footprint

    try:
        import psutil

        me = psutil.Process()
        cpu, footprint = read(os.getpid())
        t = me.cpu_times()
        if abs(cpu - (t.user + t.system)) < 0.5 and footprint > 0:
            return read
        log.warning("proc_pid_rusage disagrees with psutil (%.2fs vs %.2fs); not using it", cpu, t.user + t.system)
    except Exception as exc:
        log.warning("proc_pid_rusage unusable: %s", exc)
    return None


def footprint(pid: int | None = None) -> int | None:
    """Physical footprint of one process (default: this one), or None if it can't be read."""
    read = _own_reader()
    if read is None:
        return None
    try:
        return read(os.getpid() if pid is None else pid)[1]
    except OSError:
        return None


_READER: list = []


def _own_reader():
    if not _READER:
        _READER.append(rusage_reader())
    return _READER[0]


def parse_cputime(s: str) -> float:
    """`ps -o time` value ("[dd-][hh:]mm:ss.ss") -> seconds."""
    days = 0
    if "-" in s:
        d, s = s.split("-", 1)
        days = int(d)
    secs = 0.0
    for part in s.split(":"):
        secs = secs * 60 + float(part)
    return days * 86400 + secs


def ps_sample(timeout: float = 5.0) -> dict[int, tuple[float, int]]:
    """{pid: (cpu seconds, rss bytes)} for every process via /bin/ps; empty on failure."""
    try:
        out = subprocess.run([PS, "-axo", "pid=,time=,rss="], capture_output=True, text=True,
                             timeout=timeout, check=False).stdout
    except (OSError, subprocess.SubprocessError) as exc:
        log.warning("ps failed: %s", exc)
        return {}
    res: dict[int, tuple[float, int]] = {}
    for line in out.splitlines():
        parts = line.split()
        if len(parts) != 3:
            continue
        try:
            res[int(parts[0])] = (parse_cputime(parts[1]), int(parts[2]) * 1024)
        except ValueError:
            continue
    return res
