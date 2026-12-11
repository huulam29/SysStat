from sysstat import config


def test_defaults_round_trip(tmp_path):
    p = tmp_path / "c.toml"
    cfg = config.Config()
    cfg.alerts.cpu.threshold = 70
    cfg.sampling.live_interval = 3
    config.save(cfg, p)
    loaded = config.load(p)
    assert loaded.alerts.cpu.threshold == 70
    assert loaded.sampling.live_interval == 3
    assert loaded.alerts.memory.threshold == 90


def test_partial_and_bad_values_fall_back(tmp_path):
    p = tmp_path / "c.toml"
    p.write_text('[alerts.cpu]\nthreshold = "high"\nduration = 5\n[unknown]\nx = 1\n')
    cfg = config.load(p)
    assert cfg.alerts.cpu.threshold == 85  # bad type ignored
    assert cfg.alerts.cpu.duration == 5


def test_broken_toml_uses_defaults(tmp_path):
    p = tmp_path / "c.toml"
    p.write_text("[[[")
    assert config.load(p).alerts.cpu.threshold == 85


def test_watcher_reloads(tmp_path):
    import os
    p = tmp_path / "c.toml"
    config.save(config.Config(), p)
    w = config.Watcher(p)
    assert not w.poll()
    cfg = config.Config()
    cfg.alerts.cpu.threshold = 50
    config.save(cfg, p)
    os.utime(p, (1, 1))  # force a different mtime
    assert w.poll()
    assert w.config.alerts.cpu.threshold == 50


def test_launcher_override(monkeypatch):
    from sysstat import paths

    monkeypatch.delenv("SYSSTAT_LAUNCHER", raising=False)
    assert paths.launcher() == paths.project_dir() / "sysstat"
    monkeypatch.setenv("SYSSTAT_LAUNCHER", "/opt/homebrew/opt/sysstat/bin/sysstat")
    assert str(paths.launcher()) == "/opt/homebrew/opt/sysstat/bin/sysstat"
