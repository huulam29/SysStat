import time
from pathlib import Path

import pytest

from spike_log.daemon import Monitor


def test_monitor_records_its_own_usage():
    m = Monitor()
    m.tick()
    for _first_interval_is_not_recorded in range(2):
        m.last_history = time.time() - 3600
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
    same_day = 1_000_000.0 + 3600
    m.maybe_cleanup(same_day)
    m.maybe_cleanup(1_000_000.0 + 86400)
    assert calls == [1_000_000.0, 1_000_000.0 + 86400]
    m.close()


def _cpu_only_config():
    from spike_log import config

    cfg = config.Config()
    for name in config.RULE_NAMES:
        getattr(cfg.alerts, name).enabled = False
    cfg.alerts.cpu.enabled, cfg.alerts.cpu.threshold, cfg.alerts.cpu.duration = True, 0.0, 0
    config.save(cfg)


def test_database_failure_does_not_lose_alert_or_spike(monkeypatch):
    import sqlite3

    from spike_log import daemon

    _cpu_only_config()
    sent = []
    monkeypatch.setattr(daemon.notify, "send", lambda t, m: sent.append(t))
    m = Monitor()
    real_open = m.store.open_spike

    def failing(*a, **k):
        raise sqlite3.OperationalError("database or disk is full")

    monkeypatch.setattr(m.store, "open_spike", failing)
    monkeypatch.setattr(m.store, "add_alert", failing)
    time.sleep(1.5)
    m.tick()
    assert sent == ["High CPU"], "notified although the database failed"
    monkeypatch.setattr(m.store, "open_spike", real_open)
    m.tick()
    assert len(m.store.spikes(0)) == 1, "the spike is written once storage recovers"
    m.close()


def test_lock_survives_status_probes():
    import threading

    from spike_log import control, daemon, paths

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
    from spike_log import daemon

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
    slept_an_hour = 3600
    m.last_tick -= slept_an_hour
    m.tick()
    assert m.window.n == 1, "samples from before the sleep are not folded into the next row"
    m.close()


def test_running_version_is_reported():
    from spike_log import __version__, control, daemon

    fh = daemon._acquire_lock()
    try:
        st = control.status()
        assert st.running and st.version == __version__
    finally:
        fh.close()
    assert control.status().version is None


def _snap(ts: float):
    from spike_log.collector import Snapshot

    return Snapshot(ts=ts, cpu=0.0, mem_percent=0.0, mem_total=1, mem_used=0, swap_used=0, pressure=1)


def test_alert_burst_shows_a_few_then_one_summary():
    from spike_log.alerts import Alert, Result
    from spike_log.daemon import ALERTS_PER_MINUTE

    m = Monitor()
    shown = []
    m.alert_sink = shown.append
    burst = [Alert(1000.0, "app_cpu", f"app{i}", 99.0, 80.0, f"app{i} is busy", "msg") for i in range(12)]
    m._handle(Result(alerts=burst), _snap(1000.0))
    assert len(shown) == ALERTS_PER_MINUTE
    assert len(m.store.alerts(0)) == 12, "every alert is stored"
    m._handle(Result(), _snap(1030.0))
    assert len(shown) == ALERTS_PER_MINUTE, "nothing more within the minute"
    m._handle(Result(), _snap(1061.0))
    assert shown[-1].title == "More alerts" and shown[-1].message.startswith("7 more alerts")
    m._handle(Result(), _snap(1200.0))
    assert len(shown) == ALERTS_PER_MINUTE + 1, "the summary is shown once"
    m.close()


def test_run_loop_ticks_inside_an_autorelease_pool(monkeypatch):
    import contextlib

    m = Monitor()
    inside = []
    depth = [0]

    @contextlib.contextmanager
    def pool():
        depth[0] += 1
        yield
        depth[0] -= 1

    def tick():
        inside.append(depth[0])
        m.stop_event.set()

    m._pool = pool
    monkeypatch.setattr(m, "tick", tick)
    m.run()
    assert inside == [1], "objects Cocoa autoreleases on the monitor thread are freed every tick (D-047)"
    m.close()


def test_slow_ticks_still_wait_half_the_interval(monkeypatch):
    m = Monitor()
    m.cfg.sampling.live_interval = 4
    waits = []
    monkeypatch.setattr(m, "tick", lambda: None)
    clock = iter(range(0, 1000, 10))
    monkeypatch.setattr(time, "monotonic", lambda: float(next(clock)))

    def wait(seconds):
        waits.append(seconds)
        return len(waits) >= 2

    monkeypatch.setattr(m.stop_event, "wait", wait)
    monkeypatch.setattr(m.stop_event, "is_set", lambda: len(waits) >= 2)
    monkeypatch.setattr(m, "check_self", lambda: None)
    m.run()
    assert waits and min(waits) >= 2, "a tick slower than the interval must not make the loop spin"
    m.close()


def test_slowdown_stretches_the_interval():
    m = Monitor()
    m.cfg.sampling.live_interval = 5
    m.guard.slowdown = 4
    assert m.interval == 20
    m.close()


def test_a_trip_ends_the_run_loop(monkeypatch):
    from spike_log.guard import Trip

    m = Monitor()
    trips = []
    monkeypatch.setattr(m, "tick", lambda: None)
    monkeypatch.setattr(m.guard, "check", lambda *a, **k: Trip("memory", "too much"))
    monkeypatch.setattr(m, "on_trip", trips.append)
    m.run()
    assert [t.reason for t in trips] == ["memory"]
    m.close()


class _ExitedError(Exception):
    pass


@pytest.fixture
def trip_env(monkeypatch):
    from spike_log import daemon

    spawned, notes = [], []

    def fake_exit(code):
        raise _ExitedError(code)

    monkeypatch.setattr(daemon, "_exit", fake_exit)
    monkeypatch.setattr(daemon.control, "spawn_detached", lambda: spawned.append(1))
    monkeypatch.setattr(daemon.notify, "send", lambda title, msg: notes.append(msg))
    monkeypatch.delenv("XPC_SERVICE_NAME", raising=False)
    return spawned, notes


def _trip(m, relaunch=True):
    from spike_log import daemon
    from spike_log.guard import Trip

    with pytest.raises(_ExitedError) as exc:
        daemon.handle_trip(Trip("memory", "it used 250 MB of memory (limit 200 MB)"), m, close=True,
                           relaunch=relaunch)
    return exc.value.args[0]


def test_trip_restarts_through_launchd(trip_env, monkeypatch):
    from spike_log import daemon, paths

    spawned, notes = trip_env
    monkeypatch.setenv("XPC_SERVICE_NAME", paths.AGENT_LABEL)
    assert _trip(Monitor()) == daemon.EXIT_RESTART
    assert not spawned and notes[0].startswith("It used 250 MB") and "starts again" in notes[0]


def test_trip_restarts_a_manually_started_copy(trip_env):
    spawned, _ = trip_env
    assert _trip(Monitor()) == 0
    assert spawned == [1]


def test_third_trip_in_an_hour_stays_stopped(trip_env, monkeypatch):
    from spike_log import paths

    _, notes = trip_env
    monkeypatch.setenv("XPC_SERVICE_NAME", paths.AGENT_LABEL)
    codes = [_trip(Monitor()) for _ in range(3)]
    assert codes[-1] == 0, "a clean exit, so launchd does not start it again (D-022)"
    assert "spike-log start" in notes[-1]


def test_headless_trip_exits_with_an_error(trip_env):
    spawned, _ = trip_env
    assert _trip(Monitor(), relaunch=False) == 1
    assert not spawned


def _history_tick(m):
    m.last_history = time.time() - 3600
    m.tick()


def _errors(caplog, text):
    return [r for r in caplog.records if r.levelname == "ERROR" and text in r.getMessage()]


def test_failing_history_is_logged_once_then_its_recovery(monkeypatch, caplog):
    import logging
    import sqlite3

    caplog.set_level(logging.INFO)
    m = Monitor()
    real = m.store.add_snapshot

    def full(*a, **k):
        raise sqlite3.OperationalError("database or disk is full")

    monkeypatch.setattr(m.store, "add_snapshot", full)
    for _ in range(5):
        _history_tick(m)
    assert len(_errors(caplog, "Could not record history")) == 1, "one error, not one per sample (D-048)"
    monkeypatch.setattr(m.store, "add_snapshot", real)
    _history_tick(m)
    assert sum("works again" in r.getMessage() for r in caplog.records) == 1
    assert m.store.samples(0), "history is written again"
    m.close()


def test_the_same_tick_failure_is_logged_in_full_once(monkeypatch, caplog):
    import logging

    caplog.set_level(logging.INFO)
    m = Monitor()
    rounds = []

    def broken():
        raise RuntimeError("boom")

    monkeypatch.setattr(m, "tick", broken)
    monkeypatch.setattr(m, "check_self", lambda: None)
    monkeypatch.setattr(m.stop_event, "wait", rounds.append)
    monkeypatch.setattr(m.stop_event, "is_set", lambda: len(rounds) >= 5)
    m.run()
    assert len(_errors(caplog, "Tick failed")) == 1
    m.close()


def test_a_deleted_database_is_replaced_and_keeps_the_open_spike(monkeypatch):
    from spike_log import paths

    _cpu_only_config()
    m = Monitor()
    m.alert_sink = lambda a: None
    time.sleep(1.5)
    m.tick()
    assert len(m.store.spikes(0)) == 1
    for suffix in ("", "-wal", "-shm"):
        Path(str(paths.db_file()) + suffix).unlink(missing_ok=True)
    m.tick()
    assert paths.db_file().exists(), "a new file is started (D-048)"
    spikes = m.store.spikes(0)
    assert len(spikes) == 1 and spikes[0].end_ts is None, "the spike in progress moves to the new file"
    m.close()


def test_a_damaged_database_is_moved_aside_and_started_again(monkeypatch):
    import sqlite3

    from spike_log import paths
    from spike_log.daemon import DAMAGED_FAILURES

    m = Monitor()

    def malformed(*a, **k):
        exc = sqlite3.DatabaseError("database disk image is malformed")
        exc.sqlite_errorname = "SQLITE_CORRUPT"
        raise exc

    damaged = m.store
    monkeypatch.setattr(damaged, "add_snapshot", malformed)
    for _ in range(DAMAGED_FAILURES):
        _history_tick(m)
    assert m.store is not damaged
    assert list(paths.data_dir().glob("history.db.damaged-*")), "the damaged file is kept for a look"
    _history_tick(m)
    assert m.store.samples(0), "the new file records history"
    m.close()


def test_daemon_runs_without_a_database_and_opens_it_later(monkeypatch):
    import sqlite3

    from spike_log import daemon

    _cpu_only_config()
    real_store = daemon.Store

    def cannot_open(*a, **k):
        raise sqlite3.OperationalError("unable to open database file")

    monkeypatch.setattr(daemon, "Store", cannot_open)
    m = Monitor()
    shown = []
    m.alert_sink = shown.append
    time.sleep(1.5)
    m.tick()
    assert m.store is None and [a.title for a in shown] == ["High CPU"], "alerts work without history"
    monkeypatch.setattr(daemon, "Store", real_store)
    m._next_open = 0.0
    m.tick()
    assert m.store is not None and len(m.store.spikes(0)) == 1, "the open spike is written once it opens"
    m.close()
