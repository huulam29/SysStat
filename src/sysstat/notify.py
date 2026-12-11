"""macOS Notification Center via osascript."""
from __future__ import annotations

import logging
import subprocess

log = logging.getLogger(__name__)


def applescript_quote(s: str) -> str:
    """Quote a string for AppleScript."""
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'


def send(title: str, message: str, subtitle: str = "SysStat") -> None:
    script = (f"display notification {applescript_quote(message)} with title {applescript_quote(title)} "
              f"subtitle {applescript_quote(subtitle)}")
    try:  # don't block the menu bar's main thread waiting for osascript
        subprocess.Popen(["osascript", "-e", script], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError as exc:
        log.error("Notification failed: %s", exc)
