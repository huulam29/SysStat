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
    cpu: float = 0.0  # percent of one core, summed over processes (can exceed 100)
    rss: int = 0  # memory in bytes: physical footprint (as in Activity Monitor); RSS for system processes
    procs: int = 0
    owner: str = ""  # user the processes run as; set only in Snapshot.by_owner


@dataclass
class DiskUsage:
    mount: str
    label: str
    total: int
    free: int  # space available to the user, as Finder reports it (includes purgeable space)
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
    # The same usage split by the user each app's processes run as: one entry per (app, owner).
    by_owner: list[AppUsage] = field(default_factory=list)

    def top_cpu(self, n: int) -> list[AppUsage]:
        return sorted(self.apps, key=lambda a: a.cpu, reverse=True)[:n]

    def top_mem(self, n: int) -> list[AppUsage]:
        return sorted(self.apps, key=lambda a: a.rss, reverse=True)[:n]


# CPU the machine used that no listed process accounts for: the kernel, and processes that started
# and ended between two samples (e.g. compiler runs during a build). Shown like an app so a spike is
# never silently pinned on whichever visible app happened to be busiest.
OTHER_APP = "(kernel & short-lived)"
OTHER_APP_NO_SYSTEM = "(system & short-lived)"  # same, when other users' processes aren't read
OTHER_APPS = {OTHER_APP, OTHER_APP_NO_SYSTEM}
SELF_APP = "SysStat"
NETWORK_FS = {"smbfs", "nfs", "afpfs", "webdav", "ftp", "cifs", "cd9660", "udf"}
DISK_REFRESH = 60.0  # seconds; free space changes slowly and each lookup costs ~10 ms


def _volume_space(path: str) -> tuple[int, int] | None:
    """(total, available) as Finder reports them: available includes purgeable space macOS frees on
    demand. Falls back to statvfs (available to the user, without purgeable space)."""
    try:
        from Foundation import NSURL  # pyobjc, installed with rumps

        url = NSURL.fileURLWithPath_isDirectory_(path, True)
        vals, _err = url.resourceValuesForKeys_error_(
            ["NSURLVolumeTotalCapacityKey", "NSURLVolumeAvailableCapacityForImportantUsageKey"], None)
        if vals is not None:
            total = vals.get("NSURLVolumeTotalCapacityKey")
            avail = vals.get("NSURLVolumeAvailableCapacityForImportantUsageKey")
            if total and avail is not None:
                return int(total), int(avail)
    except Exception:  # noqa: S110 (no pyobjc, or the volume went away: fall back to statvfs below)
        pass
    try:
        st = os.statvfs(path)
    except OSError:
        return None
    return st.f_blocks * st.f_frsize, st.f_bavail * st.f_frsize


def list_disks() -> list[DiskUsage]:
    """The boot volume plus user-visible local volumes. Network shares are skipped: statfs on a share
    whose server has gone away can block for minutes."""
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
        if total <= 0 or (total, avail) in seen:  # APFS volumes of one container share their space
            continue
        seen.add((total, avail))
        used_pct = max(0.0, min(100.0, (total - avail) / total * 100))
        out.append(DiskUsage(mount=mp, label=label, total=total, free=avail, percent_used=used_pct))
    return out


def _taskinfo_reader():
    """Fallback reader: read(pid) -> (cpu seconds, rss bytes) using psutil's C call for
    proc_pidtaskinfo, checked against the public API; the public API if anything differs."""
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
    except Exception:  # noqa: S110 (the fast reader is unusable here: use psutil)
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
    """Per-process CPU % from CPU-time deltas between calls; one syscall per own process per sample,
    plus one `ps` run for other users' processes when `system_processes` is on."""

    def __init__(self, system_processes: bool = True) -> None:
        self.system_processes = system_processes
        self._read = procinfo.rusage_reader() or _taskinfo_reader()
        # pid -> [app name, cpu seconds at the previous sample, owner]
        self._procs: dict[int, list] = {}
        self._denied: set[int] = set()  # other users' processes: read through ps
        self._last_mono = time.monotonic()
        self._last_wall: float | None = None
        self._ncpu = psutil.cpu_count() or 1
        self._disks: list[DiskUsage] = []
        self._disks_at = float("-inf")
        self._cpu_times = psutil.cpu_times()  # baseline for system CPU %
        self._last_cpu = 0.0
        self._refresh_procs(prime=True)

    def _account(self, pid: int, cpu_s: float, mem: int, apps: dict[str, AppUsage],
                 owned: dict[tuple[str, str], AppUsage], elapsed: float, since: float | None,
                 prime: bool) -> None:
        procs = self._procs
        entry = procs.get(pid)
        if entry is not None and cpu_s < entry[1] - 0.05:  # cpu time went backwards: pid reused
            entry = None
        if entry is None:
            info = self._name_of(pid)
            if info is None:
                return
            name, started, owner = info
            procs[pid] = [name, cpu_s, owner]
            # Started since the previous sample: all of its CPU time was spent in this interval.
            cpu = cpu_s / elapsed * 100 if since is not None and started >= since else 0.0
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
            except OSError:  # exited since pids() was read
                continue
            self._account(pid, cpu_s, mem, apps, owned, elapsed, since, prime)
        denied &= alive
        if denied and self.system_processes:
            for pid, (cpu_s, rss) in procinfo.ps_sample().items():
                if pid in denied:
                    self._account(pid, cpu_s, rss, apps, owned, elapsed, since, prime)
        for pid in self._procs.keys() - alive:  # exited processes
            del self._procs[pid]
        return apps, owned

    @staticmethod
    def _name_of(pid: int) -> tuple[str, float, str] | None:
        """(app name, start time, owner) of a process."""
        try:
            p = psutil.Process(pid)
            pname = p.name()
            started = p.create_time()
        except (psutil.Error, OSError):
            return None
        try:
            owner = p.username()
        except (psutil.Error, OSError, KeyError):  # KeyError: a uid with no user name
            owner = "?"

        try:
            exe = p.exe()
        except (psutil.Error, OSError):
            exe = None
        if pname and pname.lower().startswith("python") and _is_sysstat(p):
            return SELF_APP, started, owner
        return app_name(exe, pname or f"pid {pid}"), started, owner

    def disks(self) -> list[DiskUsage]:
        now = time.monotonic()
        if now - self._disks_at >= DISK_REFRESH:
            self._disks, self._disks_at = list_disks(), now
        return self._disks

    def _system_cpu(self) -> float:
        """Whole-machine CPU % since the previous sample. Computed here rather than with
        psutil.cpu_percent(), whose baseline is per thread and shared by every caller."""
        t1, t2 = self._cpu_times, psutil.cpu_times()
        total = sum(t2) - sum(t1)
        if total <= 0:  # the kernel's counters haven't moved yet (they update about once a second)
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
            owned[name, ""] = AppUsage(name, other, 0, 0)  # no owner: not one user's processes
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
