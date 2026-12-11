"""Start, stop and inspect the menu bar app, and turn start-at-login (launchd agent) on or off.

Functions return a message for the caller (CLI prints it, the dashboard shows it).
"""
from __future__ import annotations

import fcntl
import os
import plistlib
import signal
import subprocess
import time
from dataclasses import dataclass

from . import paths


@dataclass
class Status:
    running: bool
    pid: int | None
    started: float | None  # epoch seconds, if known
    login_enabled: bool  # LaunchAgent plist installed
    managed_by_launchd: bool  # the running process was started by launchd
    version: str | None = None  # the running daemon's version, if known


def _launchctl(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["launchctl", *args], capture_output=True, text=True, check=False)  # callers read returncode


def _domain() -> str:
    return f"gui/{os.getuid()}"


def _target() -> str:
    return f"{_domain()}/{paths.AGENT_LABEL}"


def _lock_pid() -> int | None:
    """PID of the daemon holding the lock, or None if no daemon is running."""
    lock = paths.data_dir() / "daemon.lock"
    if not lock.exists():
        return None
    with open(lock, "a+") as fh:
        try:
            fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            fh.seek(0)
            try:
                return int(fh.read().strip() or 0) or None
            except ValueError:
                return None
        fcntl.flock(fh, fcntl.LOCK_UN)
    return None


def is_running() -> bool:
    return _lock_pid() is not None


def _process_start(pid: int) -> float | None:
    try:
        import psutil

        return psutil.Process(pid).create_time()
    except Exception:
        return None


def _launchd_pid() -> int | None:
    res = _launchctl("print", _target())
    if res.returncode != 0:
        return None
    for raw in res.stdout.splitlines():
        ln = raw.strip()
        if ln.startswith("pid ="):
            try:
                return int(ln.split("=", 1)[1])
            except ValueError:
                return None
    return None


def status() -> Status:
    pid = _lock_pid()
    login = paths.agent_plist().exists()
    return Status(
        running=pid is not None,
        pid=pid,
        started=_process_start(pid) if pid else None,
        login_enabled=login,
        managed_by_launchd=bool(pid and login and _launchd_pid() == pid),
        version=_running_version() if pid else None,
    )


def _running_version() -> str | None:
    try:
        return (paths.data_dir() / "daemon.version").read_text().strip() or None
    except OSError:
        return None  # started by a version before 0.2.0


def _spawn_detached() -> None:
    subprocess.Popen(
        [str(paths.launcher()), "daemon", "--log-file"],
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        start_new_session=True,
    )


def _wait(running: bool, timeout: float = 5.0) -> bool:
    end = time.time() + timeout
    while time.time() < end:
        if is_running() == running:
            return True
        time.sleep(0.2)
    return is_running() == running


def start() -> tuple[bool, str]:
    if is_running():
        return True, "SysStat is already running in the menu bar."
    if paths.agent_plist().exists():
        if _launchctl("print", _target()).returncode != 0:  # installed but not loaded
            _launchctl("bootstrap", _domain(), str(paths.agent_plist()))
        if _launchctl("kickstart", _target()).returncode != 0:
            _spawn_detached()
    else:
        _spawn_detached()
    if _wait(True):
        return True, "Started SysStat in the menu bar."
    return False, f"SysStat did not start. See the logs in {paths.log_dir()}."


def stop() -> tuple[bool, str]:
    pid = _lock_pid()
    if pid is None:
        return True, "SysStat is not running."
    try:
        # The daemon exits cleanly on SIGTERM, so launchd does not restart it.
        os.kill(pid, signal.SIGTERM)
    except ProcessLookupError:
        pass
    except PermissionError as exc:
        return False, f"Could not stop process {pid}: {exc}"
    if _wait(False, 10.0):
        return True, "Stopped SysStat. The menu bar icon is gone and no history or alerts are recorded."
    return False, f"Process {pid} did not stop."


def _write_plist() -> None:
    plist = {
        "Label": paths.AGENT_LABEL,
        "ProgramArguments": [str(paths.launcher()), "daemon", "--log-file"],
        "RunAtLoad": True,
        # Restart after a crash, but not after "Quit SysStat" or Stop (clean exit).
        "KeepAlive": {"SuccessfulExit": False},
        # If it keeps failing at start-up, retry every 30 s instead of launchd's default 10 s.
        "ThrottleInterval": 30,
        "LimitLoadToSessionType": "Aqua",
        # Standard (not Interactive) lets macOS throttle us under load; the daemon also lowers its own QoS.
        "ProcessType": "Standard",
        "StandardOutPath": str(paths.log_dir() / "stdout.log"),
        "StandardErrorPath": str(paths.log_dir() / "stderr.log"),
    }
    paths.log_dir().mkdir(parents=True, exist_ok=True)
    target = paths.agent_plist()
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("wb") as fh:
        plistlib.dump(plist, fh)


def enable_login() -> tuple[bool, str]:
    """Install the LaunchAgent. Loading it also starts the app now (RunAtLoad)."""
    was_running = is_running()
    if was_running:
        stop()  # hand the running copy over to launchd so there is only one
    _launchctl("bootout", _target())  # ignore "not loaded"
    _write_plist()
    res = _launchctl("bootstrap", _domain(), str(paths.agent_plist()))
    if res.returncode != 0:
        if was_running:
            _spawn_detached()
        return False, f"launchctl bootstrap failed: {res.stderr.strip()}"
    _wait(True)
    return True, "SysStat now starts at login, and is running in the menu bar."


def disable_login() -> tuple[bool, str]:
    """Remove the LaunchAgent. A running app keeps running for this session."""
    st = status()
    _launchctl("bootout", _target())  # stops the copy launchd started, if any
    if paths.agent_plist().exists():
        paths.agent_plist().unlink()
    if st.managed_by_launchd:
        _wait(False, 10.0)
        _spawn_detached()
        _wait(True)
    tail = " It is still running for this session." if st.running else ""
    return True, "SysStat no longer starts at login." + tail
