import contextlib
import time

from sysstat import collector
from sysstat.selfusage import ProcUsage


class FakeProc:
    def __init__(self, args):
        self.args = args

    def cmdline(self):
        return self.args


def test_sysstat_processes_are_recognised():
    assert collector._is_sysstat(FakeProc(["/x/.venv/bin/python", "-m", "sysstat", "daemon"]))
    assert collector._is_sysstat(FakeProc(["python3", "/Users/me/SysStat/sysstat", "tui"]))
    assert not collector._is_sysstat(FakeProc(["python3", "-m", "http.server"]))
    assert not collector._is_sysstat(FakeProc(["python3", "manage.py", "sysstat"]))  # only argv[1:3]


def test_proc_usage_measures_own_cpu():
    u = ProcUsage(min_span=0)
    assert u.cpu_percent is None
    end = time.time() + 0.3
    while time.time() < end:
        pass  # burn CPU
    u.update()
    assert u.cpu_percent is not None and u.cpu_percent > 50
    assert u.rss > 0
    assert "CPU" in u.summary()


def test_collector_cpu_from_deltas():
    c = collector.Collector()
    end = time.time() + 0.3
    while time.time() < end:
        pass
    snap = c.sample()
    assert snap.apps and max(a.cpu for a in snap.apps) > 20  # this test process shows up busy


def test_fast_reader_matches_public_api():
    import os

    import psutil

    read = collector._taskinfo_reader()
    cpu, rss = read(os.getpid())
    t = psutil.Process().cpu_times()
    assert abs(cpu - (t.user + t.system)) < 0.5
    assert rss > 0
    with contextlib.suppress(PermissionError):
        read(1)  # launchd is root-owned
