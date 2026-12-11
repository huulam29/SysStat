"""Map a process to the app it belongs to.

Processes inside a .app bundle are grouped under the outermost bundle's name, so
"Google Chrome Helper (Renderer)" counts as "Google Chrome". Everything else keeps its process name.
"""
from __future__ import annotations


def app_name(exe: str | None, proc_name: str | None) -> str:
    if exe:
        parts = exe.split("/")
        for part in parts:
            if part.endswith(".app") and len(part) > 4:
                return part[:-4]
    return proc_name or "?"
