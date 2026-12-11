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
