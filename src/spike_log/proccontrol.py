"""Quit or force quit an app's processes on the user's request (ARCHITECTURE.md §6.1)."""
from __future__ import annotations

import logging
import os
import signal
import time
from dataclasses import dataclass, field

import psutil

from .apps import app_name
from .collector import OTHER_APPS, SELF_APP, _is_spike_log

log = logging.getLogger(__name__)

PROTECTED = {
    "loginwindow": "ending it logs you out",
    "WindowServer": "it draws the whole screen; ending it logs you out",
    "Dock": "part of the desktop (macOS restarts it)",
    "Finder": "part of the desktop (macOS restarts it)",
    "SystemUIServer": "part of the menu bar",
    "ControlCenter": "part of the menu bar",
    "launchd": "it starts every other process",
    "kernel_task": "it is the kernel",
}


@dataclass(frozen=True)
class Proc:
    pid: int
    started: float
    name: str
    command: str
    own: bool
    main: bool


@dataclass
class Plan:
    app: str
    procs: list[Proc] = field(default_factory=list)
    refusal: str | None = None

    @property
    def own(self) -> list[Proc]:
        return [p for p in self.procs if p.own]

    @property
    def others(self) -> list[Proc]:
        return [p for p in self.procs if not p.own]

    @property
    def mains(self) -> list[Proc]:
        return [p for p in self.own if p.main]


def is_main_executable(exe: str | None) -> bool:
    """True for the main executable of an outermost app bundle (Foo.app/Contents/MacOS/foo)."""
    if not exe:
        return False
    parts = exe.split("/")
    for i, part in enumerate(parts):
        if part.endswith(".app") and len(part) > 4:
            return parts[i + 1:i + 3] == ["Contents", "MacOS"] and len(parts) == i + 4
    return False


def group_of(p: psutil.Process, name: str | None, exe: str | None) -> str:
    """The app name spike-log shows for this process (same grouping as the collector)."""
    if name and name.lower().startswith("python") and _is_spike_log(p):
        return SELF_APP
    return app_name(exe, name or f"pid {p.pid}")


def _dashboard_groups() -> dict[str, str]:
    """Apps this dashboard runs inside (its terminal, shell, ...): quitting them would end it."""
    out: dict[str, str] = {}
    try:
        for p in psutil.Process().parents():
            try:
                name, exe = p.name(), p.exe()
            except (psutil.Error, OSError):
                continue
            out.setdefault(app_name(exe, name), name)
    except (psutil.Error, OSError):
        pass
    return out


def _command(p: psutil.Process, name: str) -> str:
    try:
        args = p.cmdline()
    except (psutil.Error, OSError):
        args = []
    return " ".join(args) if args else name


def plan(app: str) -> Plan:
    """The processes that make up `app` right now, and whether it may be quit."""
    result = Plan(app)
    if app == SELF_APP:
        result.refusal = "spike-log does not quit itself. Use the Menu bar tab to stop the menu bar app."
        return result
    if app in OTHER_APPS:
        result.refusal = "This row is CPU time no single process accounts for; there is nothing to quit."
        return result
    if app in PROTECTED:
        result.refusal = f"{app} is protected: {PROTECTED[app]}."
        return result
    hosts = _dashboard_groups()
    if app in hosts:
        result.refusal = f"{app} is running this dashboard; quitting it would close spike-log too."
        return result
    uid = os.getuid()
    me = os.getpid()
    for p in psutil.process_iter(["pid", "name", "exe", "create_time", "uids"]):
        info = p.info
        if info["pid"] in (0, me):
            continue
        name, exe = info.get("name"), info.get("exe")
        if group_of(p, name, exe) != app:
            continue
        uids = info.get("uids")
        result.procs.append(Proc(
            pid=info["pid"], started=info.get("create_time") or 0.0, name=name or "?",
            command=_command(p, name or "?"), own=bool(uids) and uids.real == uid,
            main=is_main_executable(exe)))
    if not result.procs:
        result.refusal = f"{app} is no longer running."
    elif not result.own:
        result.refusal = (f"{app} runs as another user (system). spike-log runs without admin rights "
                          "and leaves other users' processes alone.")
    return result


def _same(proc: Proc) -> psutil.Process | None:
    """The live process if pid still belongs to the same process (start time unchanged)."""
    try:
        p = psutil.Process(proc.pid)
        if abs(p.create_time() - proc.started) > 0.01 or p.status() == psutil.STATUS_ZOMBIE:
            return None
        return p
    except (psutil.Error, OSError):
        return None


def alive(plan_: Plan) -> list[Proc]:
    """The plan's own processes that are still running (same pid and start time)."""
    return [p for p in plan_.own if _same(p) is not None]


def _ask_app_to_quit(pid: int) -> bool:
    """Ask a GUI app to quit as ⌘Q does (it may ask to save). False if it isn't a running app."""
    try:
        from AppKit import NSRunningApplication

        app = NSRunningApplication.runningApplicationWithProcessIdentifier_(pid)
        return bool(app is not None and app.terminate())
    except Exception:
        return False


def _signal(proc: Proc, sig: int) -> bool:
    p = _same(proc)
    if p is None:
        return False
    try:
        p.send_signal(sig)
        return True
    except (psutil.Error, OSError):
        return False


def request_quit(plan_: Plan) -> str:
    """Ask the app to quit (bundle) or SIGTERM its processes; returns what was done."""
    if plan_.refusal:
        raise ValueError(plan_.refusal)
    mains = plan_.mains
    if mains:
        asked = [p for p in mains if _same(p) is not None and _ask_app_to_quit(p.pid)]
        rest = [p for p in mains if p not in asked]
        termed = [p for p in rest if _signal(p, signal.SIGTERM)]
        desc = "asked the app to quit" if asked else "sent SIGTERM to the app"
        if asked and termed:
            desc += f", SIGTERM to {len(termed)} more"
    else:
        termed = [p for p in plan_.own if _signal(p, signal.SIGTERM)]
        desc = f"sent SIGTERM to {len(termed)} process{'es' if len(termed) != 1 else ''}"
    log.info("Quit %s: %s", plan_.app, desc)
    return desc


def force_quit(plan_: Plan) -> int:
    """SIGKILL every own process of the plan that is still the same process. Returns how many."""
    if plan_.refusal:
        raise ValueError(plan_.refusal)
    n = sum(_signal(p, signal.SIGKILL) for p in plan_.own)
    log.info("Force quit %s: SIGKILL to %d processes", plan_.app, n)
    return n


def wait_gone(plan_: Plan, timeout: float, poll: float = 0.25) -> list[Proc]:
    """Wait up to `timeout` seconds for the plan's own processes to end; returns those still running."""
    deadline = time.monotonic() + timeout
    left = alive(plan_)
    while left and time.monotonic() < deadline:
        time.sleep(poll)
        left = alive(plan_)
    return left
