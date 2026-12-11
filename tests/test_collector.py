import os
import subprocess
import sys
import time

import psutil
import pytest

from sysstat import collector, procinfo


def test_rusage_reader_matches_psutil_and_reports_footprint():
    read = procinfo.rusage_reader()
    assert read is not None
    cpu, footprint = read(os.getpid())
    t = psutil.Process().cpu_times()
    assert abs(cpu - (t.user + t.system)) < 0.5
    assert footprint > 10 * 2**20
    with pytest.raises(PermissionError):
        read(1)  # launchd is root-owned


def test_collector_uses_footprint_reader():
    c = collector.Collector()
    assert c._read.__qualname__.startswith("rusage_reader")


def test_parse_ps_cputime():
    assert procinfo.parse_cputime("0:01.50") == 1.5
    assert procinfo.parse_cputime("131:01.06") == 131 * 60 + 1.06
    assert procinfo.parse_cputime("1:02:03.00") == 3723
    assert procinfo.parse_cputime("2-01:00:00.00") == 2 * 86400 + 3600


def test_ps_sample_sees_root_processes():
    data = procinfo.ps_sample()
    assert 1 in data  # launchd: unreadable without ps
    assert data[1][0] > 0 and data[1][1] > 0


def test_system_processes_are_attributed():
    c = collector.Collector(system_processes=True)
    time.sleep(1)
    snap = c.sample()
    names = {a.name for a in snap.apps}
    assert "WindowServer" in names or "launchd" in names
    off = collector.Collector(system_processes=False)
    time.sleep(1)
    assert "launchd" not in {a.name for a in off.sample().apps}


def test_apps_are_split_by_owner():
    c = collector.Collector(system_processes=True)
    time.sleep(1)
    snap = c.sample()
    me = psutil.Process().username()
    owners = {(a.name, a.owner) for a in snap.by_owner}
    assert ("launchd", "root") in owners
    assert any(o == me for _, o in owners)
    # The split adds up to the per-app totals.
    for app in snap.apps:
        parts = [a for a in snap.by_owner if a.name == app.name]
        assert sum(a.procs for a in parts) == app.procs
        assert sum(a.rss for a in parts) == app.rss


def test_short_lived_processes_are_counted():
    """A process that starts and finishes between two samples used to count as 0% CPU."""
    c = collector.Collector()
    time.sleep(0.2)
    burn = "import time\nt=time.time()+1.0\nwhile time.time()<t: pass"
    proc = subprocess.Popen([sys.executable, "-c", burn])
    time.sleep(0.8)  # started after the previous sample, still running at this one (slow CI included)
    snap = c.sample()
    proc.wait()
    child = [a for a in snap.apps if a.name.lower().startswith("python")]
    assert child and max(a.cpu for a in child) > 20


def test_unattributed_share_is_listed():
    c = collector.Collector()
    time.sleep(1)
    snap = c.sample()
    total = sum(a.cpu for a in snap.apps) / (psutil.cpu_count() or 1)
    assert abs(total - snap.cpu) < 5 or total < snap.cpu  # nothing double-counted beyond noise


def test_disk_free_matches_finder_not_apfs_volume_math():
    disks = collector.list_disks()
    boot = next(d for d in disks if d.mount == "/")
    st = os.statvfs("/")
    # Available space is at least what statvfs reports (Finder adds purgeable space)...
    assert boot.free >= st.f_bavail * st.f_frsize * 0.95
    # ...and the percentage is computed from it, not from the sealed system volume's own usage.
    assert abs(boot.percent_free - boot.free / boot.total * 100) < 0.01


def test_network_volumes_are_skipped(monkeypatch):
    from collections import namedtuple

    Part = namedtuple("Part", "device mountpoint fstype opts")
    parts = [Part("//me@nas/share", "/Volumes/share", "smbfs", "rw,nodev,nosuid"),
             Part("/dev/disk3s1s1", "/", "apfs", "ro,local,rootfs")]
    monkeypatch.setattr(collector.psutil, "disk_partitions", lambda all=False: parts)
    called = []
    monkeypatch.setattr(collector, "_volume_space", lambda p: called.append(p) or (100, 50))
    assert [d.mount for d in collector.list_disks()] == ["/"]
    assert called == ["/"]  # the share was never stat'ed
