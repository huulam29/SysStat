import time

from sysstat.daemon import Monitor


def test_monitor_records_its_own_usage():
    m = Monitor()
    m.tick()
    for _ in range(2):  # the first interval (start-up) is not recorded
        m.last_history = time.time() - 3600  # force a history row on the next tick
        m.tick()
    rows = m.store.self_series(0)
    assert len(rows) == 1
    r = rows[0]
    assert r["cpu"] >= 0 and r["rss"] > 10 * 2**20
    assert r["total_cpu"] >= r["cpu"] and r["total_rss"] >= r["rss"]
    m.close()


def test_cleanup_runs_at_most_daily(monkeypatch):
    m = Monitor()
    calls = []

    def fake_cleanup(days, now):
        calls.append(now)
        m.store.set_meta("last_cleanup", str(now))
        return {"before": 0, "after": 0, "vacuumed": True}

    monkeypatch.setattr(m.store, "cleanup", fake_cleanup)
    m.maybe_cleanup(1_000_000.0)
    m.maybe_cleanup(1_000_000.0 + 3600)  # same day: skipped
    m.maybe_cleanup(1_000_000.0 + 86400)
    assert calls == [1_000_000.0, 1_000_000.0 + 86400]
    m.close()


def _cpu_only_config():
    from sysstat import config

    cfg = config.Config()
    for name in config.RULE_NAMES:
        getattr(cfg.alerts, name).enabled = False
    cfg.alerts.cpu.enabled, cfg.alerts.cpu.threshold, cfg.alerts.cpu.duration = True, 0.0, 0
    config.save(cfg)


def test_database_failure_does_not_lose_alert_or_spike(monkeypatch):
    import sqlite3

    from sysstat import daemon

    _cpu_only_config()
    sent = []
    monkeypatch.setattr(daemon.notify, "send", lambda t, m: sent.append(t))
    m = Monitor()
    real_open = m.store.open_spike

    def failing(*a, **k):
        raise sqlite3.OperationalError("database or disk is full")

    monkeypatch.setattr(m.store, "open_spike", failing)
    monkeypatch.setattr(m.store, "add_alert", failing)
    time.sleep(1.5)  # system CPU counters update about once a second
    m.tick()  # must not raise
    assert sent == ["High CPU"]  # notified despite the database
    monkeypatch.setattr(m.store, "open_spike", real_open)  # storage recovers
    m.tick()
    assert len(m.store.spikes(0)) == 1  # the spike is written once it can be
    m.close()


def test_lock_survives_status_probes():
    import threading

    from sysstat import control, daemon, paths

    paths.data_dir().mkdir(parents=True, exist_ok=True)
    (paths.data_dir() / "daemon.lock").touch()
    stop = threading.Event()

    def poll():
        while not stop.is_set():
            control._lock_pid()

    t = threading.Thread(target=poll)
    t.start()
    refused = 0
    try:
        for _ in range(300):
            fh = daemon._acquire_lock(attempts=15, delay=0.001)
            if fh is None:
                refused += 1
            else:
                fh.close()
    finally:
        stop.set()
        t.join()
    assert refused == 0


def test_second_daemon_still_refused():
    from sysstat import daemon

    first = daemon._acquire_lock()
    assert first is not None
    assert daemon._acquire_lock(attempts=2, delay=0.01) is None
    first.close()


def test_run_loop_stops_and_survives_errors(monkeypatch):
    import threading

    m = Monitor()
    calls = []

    def flaky():
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError("boom")

    monkeypatch.setattr(m, "tick", flaky)
    m.cfg.sampling.live_interval = 1
    t = threading.Thread(target=m.run)
    t.start()
    time.sleep(1.5)
    m.stop_event.set()
    t.join(timeout=5)
    assert not t.is_alive() and len(calls) >= 2
    m.close()


def test_sleep_gap_starts_a_fresh_history_window():
    m = Monitor()
    m.tick()
    m.last_tick -= 3600  # the Mac slept for an hour
    m.tick()
    assert m.window.n == 1  # samples from before the sleep were not folded into the next row
    m.close()


def test_running_version_is_reported():
    from sysstat import __version__, control, daemon

    fh = daemon._acquire_lock()
    try:
        st = control.status()
        assert st.running and st.version == __version__
    finally:
        fh.close()
    assert control.status().version is None  # nothing running
