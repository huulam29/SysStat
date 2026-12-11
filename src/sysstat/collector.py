"""Sample system and per-app stats with psutil."""
from __future__ import annotations

import time
from dataclasses import dataclass, field

import psutil

from . import mempressure
from .apps import app_name


@dataclass
class AppUsage:
    name: str
    cpu: float = 0.0  # percent of one core, summed over processes (can exceed 100)
    rss: int = 0  # bytes
    procs: int = 0


@dataclass
class DiskUsage:
    mount: str
    label: str
    total: int
    free: int
    percent_used: float

    @property
    def percent_free(self) -> float:
        return 100.0 - self.percent_used


@dataclass
class Snapshot:
    ts: float
    cpu: float  # 0-100, whole machine
    mem_percent: float
    mem_total: int
    mem_used: int
    swap_used: int
    pressure: int
    disks: list[DiskUsage] = field(default_factory=list)
    apps: list[AppUsage] = field(default_factory=list)

    def top_cpu(self, n: int) -> list[AppUsage]:
        return sorted(self.apps, key=lambda a: a.cpu, reverse=True)[:n]

    def top_mem(self, n: int) -> list[AppUsage]:
        return sorted(self.apps, key=lambda a: a.rss, reverse=True)[:n]


def list_disks() -> list[DiskUsage]:
    """The boot volume plus user-visible external volumes."""
    out: list[DiskUsage] = []
    seen: set[str] = set()
    for part in psutil.disk_partitions(all=False):
        mp, opts = part.mountpoint, part.opts.split(",")
        if mp == "/":
            label = "Macintosh HD"
        elif mp.startswith("/Volumes/") and "dontbrowse" not in opts:
            label = mp.removeprefix("/Volumes/")
        else:
            continue
        try:
            u = psutil.disk_usage(mp)
        except OSError:
            continue
        key = f"{u.total}:{u.free}:{part.device.rsplit('s', 1)[0]}"
        if key in seen:
            continue
        seen.add(key)
        out.append(DiskUsage(mount=mp, label=label, total=u.total, free=u.free, percent_used=u.percent))
    return out


SELF_APP = "SysStat"


def _taskinfo_reader():
    """Return read(pid) -> (cpu seconds, rss bytes) using a single proc_pidinfo call.

    psutil's public API wraps that call in several Python layers that cost ~5x the call itself, and
    the daemon makes it for every process every few seconds. So we call psutil's C function
    directly, after checking it against the public API; if anything differs, use the public API.
    """
    try:
        from psutil import _psosx
        from psutil import _psutil_osx as cext

        idx = _psosx.pidtaskinfo_map
        iu, isys, irss = idx["cpuutime"], idx["cpustime"], idx["rss"]
        fn = cext.proc_pidtaskinfo_oneshot

        def fast(pid: int) -> tuple[float, int]:
            r = fn(pid)
            return r[iu] + r[isys], r[irss]

        me = psutil.Process()
        cpu, rss = fast(me.pid)
        t, m = me.cpu_times(), me.memory_info()
        if abs(cpu - (t.user + t.system)) < 0.5 and abs(rss - m.rss) < 64 * 1024**2:
            return fast
    except Exception:
        pass

    def public(pid: int) -> tuple[float, int]:
        try:
            p = psutil.Process(pid)
            with p.oneshot():
                t = p.cpu_times()
                return t.user + t.system, p.memory_info().rss
        except psutil.AccessDenied as exc:
            raise PermissionError(str(exc)) from None
        except psutil.Error as exc:
            raise ProcessLookupError(str(exc)) from None

    return public


def _is_sysstat(p: psutil.Process) -> bool:
    """SysStat's own processes (menu bar app, dashboard) run as `python -m sysstat ...`."""
    try:
        args = p.cmdline()
    except (psutil.Error, OSError):
        return False
    if len(args) >= 3 and args[1] == "-m" and args[2] == "sysstat":
        return True
    return len(args) >= 2 and args[1].endswith("/sysstat")


class Collector:
    """Keeps psutil.Process objects across calls so per-process cpu_percent has a baseline."""

    def __init__(self) -> None:
        self._read = _taskinfo_reader()
        # pid -> [app name, cpu seconds at the previous tick]
        self._procs: dict[int, list] = {}
        self._denied: set[int] = set()  # root-owned processes we cannot read; skipped until they exit
        self._last_wall = time.monotonic()
        psutil.cpu_percent(None)  # prime the system-wide counter
        self._refresh_procs(prime=True)

    def _refresh_procs(self, prime: bool = False) -> dict[str, AppUsage]:
        """One pass over all processes: one proc_pidinfo call each, CPU% from cpu-time deltas.
        Name lookups (exe path, cmdline) happen only for processes not seen before."""
        now = time.monotonic()
        elapsed = max(now - self._last_wall, 1e-6)
        self._last_wall = now
        apps: dict[str, AppUsage] = {}
        pids = psutil.pids()
        alive = set(pids)
        read, procs, denied = self._read, self._procs, self._denied
        for pid in pids:
            if pid in denied:
                continue
            try:
                cpu_s, rss = read(pid)
            except PermissionError:
                denied.add(pid)
                continue
            except OSError:  # exited since pids() was read
                continue
            entry = procs.get(pid)
            if entry is not None and cpu_s < entry[1]:  # cpu time went backwards: pid reused
                entry = None
            if entry is None:
                name = self._name_of(pid)
                if name is None:
                    continue
                procs[pid] = [name, cpu_s]
                cpu = 0.0  # no baseline yet; the first real value comes next tick
            else:
                name = entry[0]
                cpu = (cpu_s - entry[1]) / elapsed * 100
                entry[1] = cpu_s
            if prime:
                continue
            a = apps.get(name)
            if a is None:
                a = apps[name] = AppUsage(name)
            a.cpu += cpu
            a.rss += rss
            a.procs += 1
        for pid in procs.keys() - alive:  # exited processes
            del procs[pid]
        denied &= alive
        return apps

    @staticmethod
    def _name_of(pid: int) -> str | None:
        try:
            p = psutil.Process(pid)
            pname = p.name()
        except (psutil.NoSuchProcess, psutil.ZombieProcess):
            return None
        except (psutil.Error, OSError):
            return None
        try:
            exe = p.exe()
        except (psutil.Error, OSError):
            exe = None
        if pname and pname.lower().startswith("python") and _is_sysstat(p):
            return SELF_APP
        return app_name(exe, pname or f"pid {pid}")

    def sample(self) -> Snapshot:
        cpu = psutil.cpu_percent(None)
        vm = psutil.virtual_memory()
        sw = psutil.swap_memory()
        apps = self._refresh_procs()
        return Snapshot(
            ts=time.time(),
            cpu=cpu,
            mem_percent=vm.percent,
            mem_total=vm.total,
            mem_used=vm.total - vm.available,
            swap_used=sw.used,
            pressure=mempressure.level(),
            disks=list_disks(),
            apps=list(apps.values()),
        )
