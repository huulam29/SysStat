import pytest


@pytest.fixture(autouse=True)
def isolated_dirs(tmp_path, monkeypatch):
    """Keep tests away from the real config, history and logs."""
    monkeypatch.setenv("SYSSTAT_CONFIG_DIR", str(tmp_path / "config"))
    monkeypatch.setenv("SYSSTAT_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("SYSSTAT_LOG_DIR", str(tmp_path / "logs"))
    return tmp_path
