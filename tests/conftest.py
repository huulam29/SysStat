import subprocess
import time
import uuid

import psutil
import pytest


@pytest.fixture(autouse=True)
def isolated_dirs(tmp_path, monkeypatch):
    """Keep tests away from the real config, history and logs."""
    monkeypatch.setenv("SPIKE_LOG_CONFIG_DIR", str(tmp_path / "config"))
    monkeypatch.setenv("SPIKE_LOG_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("SPIKE_LOG_LOG_DIR", str(tmp_path / "logs"))
    return tmp_path


@pytest.fixture(autouse=True)
def no_real_notifications(monkeypatch):
    """A test daemon tick can cross a real threshold on the machine running the tests."""
    from spike_log import notify

    monkeypatch.setattr(notify, "send", lambda *a, **k: None)


@pytest.fixture
def sleeper(monkeypatch):
    """Start /bin/sleep children grouped under a unique app name (D-040)."""
    name = f"spike-log-test-{uuid.uuid4().hex[:8]}"
    procs: list[subprocess.Popen] = []
    from spike_log import proccontrol

    real_group = proccontrol.group_of

    def group_of(p, pname, exe):
        if any(c.pid == p.pid for c in procs):
            return name
        grp = real_group(p, pname, exe)
        return f"real:{grp}" if grp == name else grp

    monkeypatch.setattr(proccontrol, "group_of", group_of)

    def start(ignore_term: bool = False) -> subprocess.Popen:
        cmd = ["/bin/sh", "-c", "trap '' TERM; exec /bin/sleep 60"] if ignore_term else ["/bin/sleep", "60"]
        p = subprocess.Popen(cmd)
        procs.append(p)
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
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
