"""macOS memory pressure level via sysctl."""
from __future__ import annotations

import ctypes
import ctypes.util

NORMAL, WARN, CRITICAL = 1, 2, 4
LABELS = {NORMAL: "normal", WARN: "warning", CRITICAL: "critical"}

_libc = ctypes.CDLL(ctypes.util.find_library("c"), use_errno=True)


def level() -> int:
    """Return kern.memorystatus_vm_pressure_level (1 normal, 2 warning, 4 critical); 0 if unknown."""
    val = ctypes.c_int(0)
    size = ctypes.c_size_t(ctypes.sizeof(val))
    rc = _libc.sysctlbyname(b"kern.memorystatus_vm_pressure_level", ctypes.byref(val), ctypes.byref(size), None, 0)
    return val.value if rc == 0 else 0


def label(lvl: int) -> str:
    return LABELS.get(lvl, "unknown")
