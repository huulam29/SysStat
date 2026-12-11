"""Map a process to the app it belongs to (D-009)."""
from __future__ import annotations


def app_name(exe: str | None, proc_name: str | None) -> str:
    if exe:
        parts = exe.split("/")
        for part in parts:
            if part.endswith(".app") and len(part) > 4:
                return part[:-4]
    return proc_name or "?"
