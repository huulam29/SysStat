"""Carry settings, history, logs and the login item over from the old name, SysStat (D-043)."""
from __future__ import annotations

import fcntl
import os
import time
from collections.abc import Callable
from pathlib import Path

from . import control, paths

OLD_NAME = "sysstat"
OLD_AGENT_LABEL = "com.sysstat.agent"
OVERRIDE_VARS = ("SPIKE_LOG_CONFIG_DIR", "SPIKE_LOG_DATA_DIR", "SPIKE_LOG_LOG_DIR")
OLD_DAEMON_EXIT_SECONDS = 5.0


def folder_pairs(home: Path) -> list[tuple[Path, Path]]:
    """(old, new) for the config, data and log folders under `home`."""
    parents = (home / ".config", home / "Library" / "Application Support", home / "Library" / "Logs")
    return [(parent / OLD_NAME, parent / "spike-log") for parent in parents]


def old_agent_plist(home: Path) -> Path:
    return home / "Library" / "LaunchAgents" / f"{OLD_AGENT_LABEL}.plist"


def _lock_held(lock: Path) -> bool:
    if not lock.exists():
        return False
    with open(lock, "a+") as fh:
        try:
            fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return True
        fcntl.flock(fh, fcntl.LOCK_UN)
    return False


def _wait_for_old_daemon(lock: Path, timeout: float) -> bool:
    """True once no old daemon holds `lock`."""
    deadline = time.monotonic() + timeout
    while _lock_held(lock):
        if time.monotonic() >= deadline:
            return False
        time.sleep(0.1)
    return True


def run(home: Path | None = None,
        launchctl: Callable[..., object] = control._launchctl,
        enable_login: Callable[[], tuple[bool, str]] = control.enable_login,
        old_daemon_timeout: float = OLD_DAEMON_EXIT_SECONDS) -> list[str]:
    """Migrate once from the old name; returns what was done, one line each."""
    if home is None:
        if any(os.environ.get(v) for v in OVERRIDE_VARS):
            return []
        home = paths.HOME
    pairs = folder_pairs(home)
    plist = old_agent_plist(home)
    had_login_item = plist.exists()
    if not had_login_item and not any(old.is_dir() and not new.exists() for old, new in pairs):
        return []

    done = []
    if had_login_item:
        launchctl("bootout", f"gui/{os.getuid()}/{OLD_AGENT_LABEL}")
        plist.unlink(missing_ok=True)
        done.append("Stopped the old SysStat menu bar app and removed its login item.")

    old_data = pairs[1][0]
    if not _wait_for_old_daemon(old_data / "daemon.lock", old_daemon_timeout):
        done.append(f"The old SysStat menu bar app is still running, so {old_data} was not moved. "
                    "Quit it from its menu, then run spike-log again.")
        return done

    for old, new in pairs:
        if old.is_dir() and not new.exists():
            new.parent.mkdir(parents=True, exist_ok=True)
            old.rename(new)
            done.append(f"Moved {old} to {new}.")

    if had_login_item and not (home / "Library" / "LaunchAgents" / f"{paths.AGENT_LABEL}.plist").exists():
        ok, msg = enable_login()
        done.append(msg if ok else f"Could not turn start at login back on: {msg}")
    return done
