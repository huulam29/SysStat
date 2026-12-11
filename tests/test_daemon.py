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
