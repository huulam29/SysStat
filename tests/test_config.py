from spike_log import config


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
    assert cfg.alerts.cpu.threshold == 85, "a value of the wrong type is ignored"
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
    os.utime(p, (1, 1))
    assert w.poll()
    assert w.config.alerts.cpu.threshold == 50


def test_launcher_override(monkeypatch):
    from spike_log import paths

    monkeypatch.delenv("SPIKE_LOG_LAUNCHER", raising=False)
    assert paths.launcher() == paths.project_dir() / "spike-log"
    monkeypatch.setenv("SPIKE_LOG_LAUNCHER", "/opt/homebrew/opt/spike-log/bin/spike-log")
    assert str(paths.launcher()) == "/opt/homebrew/opt/spike-log/bin/spike-log"


def test_out_of_range_values_keep_defaults(tmp_path):
    p = tmp_path / "c.toml"
    p.write_text("[sampling]\nlive_interval = 0\nretention_days = 0\ntop_n = 2.5\nhistory_interval = 60.0\n"
                 "[alerts.cpu]\nthreshold = nan\nduration = -5\n[alerts.memory]\nthreshold = 150\n")
    cfg = config.load(p)
    d = config.Config()
    assert cfg.sampling.live_interval == d.sampling.live_interval, "0 would be a busy loop"
    assert cfg.sampling.retention_days == d.sampling.retention_days, "0 would wipe the history"
    assert cfg.sampling.top_n == d.sampling.top_n, "a fraction broke every history write"
    assert cfg.sampling.history_interval == 60 and isinstance(cfg.sampling.history_interval, int)
    assert cfg.alerts.cpu.threshold == 85 and cfg.alerts.cpu.duration == 30
    assert cfg.alerts.memory.threshold == 90


def test_errors_reports_bad_values():
    cfg = config.Config()
    assert config.errors(cfg) == []
    cfg.sampling.live_interval = 0
    cfg.alerts.cpu.threshold = 300
    msgs = config.errors(cfg)
    assert any("Live sample interval" in m for m in msgs) and any("cpu" in m for m in msgs)
