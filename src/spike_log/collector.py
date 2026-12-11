"""Sample system and per-app stats."""
from __future__ import annotations

import logging
import os
import time
from dataclasses import dataclass, field

import psutil

from . import mempressure, procinfo
from .apps import app_name

log = logging.getLogger(__name__)


@dataclass
class AppUsage:
    name: str
    cpu: float = 0.0
    rss: int = 0
    procs: int = 0
    owner: str = ""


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
    cpu: float
    mem_percent: float
    mem_total: int
    mem_used: int
    swap_used: int
    pressure: int
    disks: list[DiskUsage] = field(default_factory=list)
    apps: list[AppUsage] = field(default_factory=list)
    by_owner: list[AppUsage] = field(default_factory=list)

    def top_cpu(self, n: int) -> list[AppUsage]:
        return sorted(self.apps, key=lambda a: a.cpu, reverse=True)[:n]

    def top_mem(self, n: int) -> list[AppUsage]:
        return sorted(self.apps, key=lambda a: a.rss, reverse=True)[:n]


OTHER_APP = "(kernel & short-lived)"  # D-005
OTHER_APP_NO_SYSTEM = "(system & short-lived)"
OTHER_APPS = {OTHER_APP, OTHER_APP_NO_SYSTEM}
SELF_APP = "spike-log"
NETWORK_FS = {"smbfs", "nfs", "afpfs", "webdav", "ftp", "cifs", "cd9660", "udf"}
DISK_REFRESH_SECONDS = 60.0


def _volume_space(path: str) -> tuple[int, int] | None:
    """(total, available) bytes of a volume as Finder reports them (D-006)."""
    try:
        from Foundation import NSURL

        url = NSURL.fileURLWithPath_isDirectory_(path, True)
        vals, _err = url.resourceValuesForKeys_error_(
            ["NSURLVolumeTotalCapacityKey", "NSURLVolumeAvailableCapacityForImportantUsageKey"], None)
        if vals is not None:
            total = vals.get("NSURLVolumeTotalCapacityKey")
            avail = vals.get("NSURLVolumeAvailableCapacityForImportantUsageKey")
            if total and avail is not None:
                return int(total), int(avail)
    except Exception:  # noqa: S110
        pass
    try:
        st = os.statvfs(path)
    except OSError:
        return None
    return st.f_blocks * st.f_frsize, st.f_bavail * st.f_frsize


def list_disks() -> list[DiskUsage]:
    """The boot volume plus user-visible local volumes (D-006)."""
    out: list[DiskUsage] = []
    seen: set[tuple[int, int]] = set()
    for part in psutil.disk_partitions(all=False):
        mp, opts = part.mountpoint, part.opts.split(",")
        if part.fstype in NETWORK_FS or "local" not in opts:
            continue
        if mp == "/":
            label = "Macintosh HD"
        elif mp.startswith("/Volumes/") and "dontbrowse" not in opts:
            label = mp.removeprefix("/Volumes/")
        else:
            continue
        space = _volume_space(mp)
        if space is None:
            continue
        total, avail = space
        if total <= 0 or (total, avail) in seen:
            continue
        seen.add((total, avail))
        used_pct = max(0.0, min(100.0, (total - avail) / total * 100))
        out.append(DiskUsage(mount=mp, label=label, total=total, free=avail, percent_used=used_pct))
    return out


def _taskinfo_reader():
    """Fallback read(pid) -> (cpu seconds, rss bytes), or None if unusable (D-007)."""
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
    except Exception:  # noqa: S110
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


def _is_spike_log(p: psutil.Process) -> bool:
    """spike-log's own processes (menu bar app, dashboard) run as `python -m spike_log ...`."""
    try:
        args = p.cmdline()
    except (psutil.Error, OSError):
        return False
    if len(args) >= 3 and args[1] == "-m" and args[2] == "spike_log":
        return True
    return len(args) >= 2 and args[1].endswith("/spike-log")


class Collector:
    """Samples CPU, memory, disks and per-app usage (D-003, D-004)."""

    def __init__(self, system_processes: bool = True) -> None:
        self.system_processes = system_processes
        self._read = procinfo.rusage_reader() or _taskinfo_reader()
        self._procs: dict[int, list] = {}
        self._denied: set[int] = set()
        self._last_mono = time.monotonic()
        self._last_wall: float | None = None
        self._ncpu = psutil.cpu_count() or 1
        self._disks: list[DiskUsage] = []
        self._disks_at = float("-inf")
        self._cpu_times = psutil.cpu_times()
        self._last_cpu = 0.0
        self._refresh_procs(prime=True)

    def _account(self, pid: int, cpu_s: float, mem: int, apps: dict[str, AppUsage],
                 owned: dict[tuple[str, str], AppUsage], elapsed: float, since: float | None,
                 prime: bool) -> None:
        procs = self._procs
        entry = procs.get(pid)
        pid_reused = entry is not None and cpu_s < entry[1] - 0.05
        if pid_reused:
            entry = None
        if entry is None:
            info = self._name_of(pid)
            if info is None:
                return
            name, started, owner = info
            procs[pid] = [name, cpu_s, owner]
            started_this_interval = since is not None and started >= since
            cpu = cpu_s / elapsed * 100 if started_this_interval else 0.0
        else:
            name, owner = entry[0], entry[2]
            cpu = max(0.0, cpu_s - entry[1]) / elapsed * 100
            entry[1] = cpu_s
        if prime:
            return
        a = apps.get(name)
        if a is None:
            a = apps[name] = AppUsage(name)
        a.cpu += cpu
        a.rss += mem
        a.procs += 1
        o = owned.get((name, owner))
        if o is None:
            o = owned[name, owner] = AppUsage(name, owner=owner)
        o.cpu += cpu
        o.rss += mem
        o.procs += 1

    def _refresh_procs(self, prime: bool = False
                       ) -> tuple[dict[str, AppUsage], dict[tuple[str, str], AppUsage]]:
        now = time.monotonic()
        elapsed = max(now - self._last_mono, 1e-6)
        self._last_mono = now
        since, self._last_wall = self._last_wall, time.time()
        apps: dict[str, AppUsage] = {}
        owned: dict[tuple[str, str], AppUsage] = {}
        pids = psutil.pids()
        alive = set(pids)
        read, denied = self._read, self._denied
        for pid in pids:
            if pid in denied:
                continue
            try:
                cpu_s, mem = read(pid)
            except PermissionError:
                denied.add(pid)
                continue
            except OSError:
                continue
            self._account(pid, cpu_s, mem, apps, owned, elapsed, since, prime)
        denied &= alive
        if denied and self.system_processes:
            for pid, (cpu_s, rss) in procinfo.ps_sample().items():
                if pid in denied:
                    self._account(pid, cpu_s, rss, apps, owned, elapsed, since, prime)
        for pid in self._procs.keys() - alive:
            del self._procs[pid]
        return apps, owned

    @staticmethod
    def _name_of(pid: int) -> tuple[str, float, str] | None:
        """Return (app name, start time, owner) of a process."""
        try:
            p = psutil.Process(pid)
            pname = p.name()
            started = p.create_time()
        except (psutil.Error, OSError):
            return None
        try:
            owner = p.username()
        except (psutil.Error, OSError, KeyError):  # D-042
            owner = "?"

        try:
            exe = p.exe()
        except (psutil.Error, OSError):
            exe = None
        if pname and pname.lower().startswith("python") and _is_spike_log(p):
            return SELF_APP, started, owner
        return app_name(exe, pname or f"pid {pid}"), started, owner

    def disks(self) -> list[DiskUsage]:
        now = time.monotonic()
        if now - self._disks_at >= DISK_REFRESH_SECONDS:
            self._disks, self._disks_at = list_disks(), now
        return self._disks

    def _system_cpu(self) -> float:
        """Whole-machine CPU % since the previous sample (D-008)."""
        t1, t2 = self._cpu_times, psutil.cpu_times()
        total = sum(t2) - sum(t1)
        if total <= 0:
            return self._last_cpu
        self._cpu_times = t2
        busy = total - (t2.idle - t1.idle)
        self._last_cpu = max(0.0, min(100.0, busy / total * 100))
        return self._last_cpu

    def sample(self) -> Snapshot:
        cpu = self._system_cpu()
        vm = psutil.virtual_memory()
        sw = psutil.swap_memory()
        apps, owned = self._refresh_procs()
        other = cpu * self._ncpu - sum(a.cpu for a in apps.values())
        if other >= 1.0:
            name = OTHER_APP if self.system_processes else OTHER_APP_NO_SYSTEM
            apps[name] = AppUsage(name, other, 0, 0)
            owned[name, ""] = AppUsage(name, other, 0, 0)  # D-042
        return Snapshot(
            ts=time.time(),
            cpu=cpu,
            mem_percent=vm.percent,
            mem_total=vm.total,
            mem_used=vm.total - vm.available,
            swap_used=sw.used,
            pressure=mempressure.level(),
            disks=self.disks(),
            apps=list(apps.values()),
            by_owner=list(owned.values()),
        )
