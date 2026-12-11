import subprocess
import time
import uuid

import psutil
import pytest


@pytest.fixture(autouse=True)
def isolated_dirs(tmp_path, monkeypatch):
    """Keep tests away from the real config, history and logs."""
    monkeypatch.setenv("SYSSTAT_CONFIG_DIR", str(tmp_path / "config"))
    monkeypatch.setenv("SYSSTAT_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("SYSSTAT_LOG_DIR", str(tmp_path / "logs"))
    return tmp_path


@pytest.fixture(autouse=True)
def no_real_notifications(monkeypatch):
    """A test daemon tick can cross a real threshold on the machine running the tests."""
    from sysstat import notify

    monkeypatch.setattr(notify, "send", lambda *a, **k: None)


@pytest.fixture
def sleeper(monkeypatch):
    """Start /bin/sleep children that plan() groups under a unique app name (copies of system binaries
    are killed by code signing, and psutil names a symlinked one "sleep"), so a plan can only ever
    match this test's own processes."""
    name = f"sysstat-test-{uuid.uuid4().hex[:8]}"
    procs: list[subprocess.Popen] = []
    from sysstat import proccontrol

    real_group = proccontrol.group_of

    def group_of(p, pname, exe):
        if any(c.pid == p.pid for c in procs):
            return name
        grp = real_group(p, pname, exe)
        return f"real:{grp}" if grp == name else grp  # never let a real process match

    monkeypatch.setattr(proccontrol, "group_of", group_of)

    def start(ignore_term: bool = False) -> subprocess.Popen:
        # `trap '' TERM` before exec: the ignored signal stays ignored in sleep.
        cmd = ["/bin/sh", "-c", "trap '' TERM; exec /bin/sleep 60"] if ignore_term else ["/bin/sleep", "60"]
        p = subprocess.Popen(cmd)
        procs.append(p)
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:  # until exec has replaced the shell
            try:
                if psutil.Process(p.pid).name() == "sleep":
                    break
            except psutil.Error:
                pass
            time.sleep(0.02)
        return p

    start.name = name
    yield start
    for p in procs:
        if p.poll() is None:
            p.kill()
        p.wait()
