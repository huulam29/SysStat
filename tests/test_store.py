import sqlite3

from helpers import snap
from spike_log.store import Store


def test_snapshot_queries_and_prune(tmp_path):
    st = Store(tmp_path / "h.db")
    now = 1_000_000.0
    st.add_snapshot(snap(now - 8 * 86400, cpu=10), top_n=5)
    st.add_snapshot(snap(now - 60, cpu=40), top_n=5)
    st.add_snapshot(snap(now, cpu=80), top_n=1)
    assert [r["cpu"] for r in st.samples(now - 3600)] == [40, 80]
    apps = st.apps_at(now - 5)
    assert {(r["app"], r["kind"]) for r in apps} == {("Safari", "cpu"), ("Xcode", "mem")}
    rank = st.app_ranking(now - 3600, "cpu")
    assert rank[0]["app"] == "Safari" and rank[0]["ticks"] == 2
    st.prune(7, now)
    assert len(st.samples(0)) == 2


def test_spikes_and_alerts(tmp_path):
    st = Store(tmp_path / "h.db")
    sid = st.open_spike("cpu", "system", 100.0, 90.0, [{"app": "A", "cpu": 50, "rss": 1, "kind": "cpu"}])
    st.update_spike(sid, 95.0, [{"app": "B", "cpu": 70, "rss": 1, "kind": "cpu"}])
    st.update_spike(sid, 93.0, [{"app": "C", "cpu": 70, "rss": 1, "kind": "cpu"}])
    sp = st.spikes(0)[0]
    assert sp.peak == 95.0 and sp.top_apps[0]["app"] == "B" and sp.end_ts is None
    st.close_spike(sid, 200.0)
    assert st.spikes(0)[0].end_ts == 200.0
    st.add_alert(150.0, "cpu", "system", 95, 85, "High")
    assert st.alerts(0)[0]["message"] == "High"


def test_reopen_closes_dangling_spike_and_readonly(tmp_path):
    p = tmp_path / "h.db"
    st = Store(p)
    st.open_spike("cpu", "system", 100.0, 90.0, [])
    st.add_snapshot(snap(130.0), top_n=5)
    st.add_snapshot(snap(160.0), top_n=5)
    st.close()
    Store(p, owner=False).close()
    assert Store(p, readonly=True).spikes(0)[0].end_ts is None
    Store(p, owner=True).close()
    assert Store(p, readonly=True).spikes(0)[0].end_ts == 160.0


def test_damaged_database_is_moved_aside(tmp_path):
    import pytest

    p = tmp_path / "h.db"
    p.write_bytes(b"not a database" * 1000)
    with pytest.raises(sqlite3.DatabaseError):
        Store(p)
    st = Store(p, owner=True, recover=True)
    st.add_snapshot(snap(1.0), top_n=5)
    assert len(st.samples(0)) == 1
    assert [q.name for q in tmp_path.glob("h.db.damaged-*")]


def test_schema_version_is_set(tmp_path):
    st = Store(tmp_path / "h.db")
    assert st.db.execute("PRAGMA user_version").fetchone()[0] >= 1


def test_self_samples_summary_and_prune(tmp_path):
    st = Store(tmp_path / "h.db")
    now = 1_000_000.0
    st.add_self_sample(now - 8 * 86400, 9.0, 999, 9.0, 999)
    st.add_self_sample(now - 60, 0.2, 40 * 2**20, 0.5, 90 * 2**20)
    st.add_self_sample(now - 30, 3.0, 45 * 2**20, 4.0, 95 * 2**20)
    st.add_self_sample(now, 0.1, 50 * 2**20, 0.1, 50 * 2**20)
    s = st.self_summary(now - 3600)
    assert s.rows == 3 and s.peak_cpu == 3.0 and s.peak_cpu_ts == now - 30
    assert s.peak_rss == 50 * 2**20 and s.peak_rss_ts == now and s.peak_total_cpu == 4.0
    assert abs(s.avg_cpu - 1.1) < 1e-9
    st.prune(7, now)
    assert len(st.self_series(0)) == 3


def test_old_database_without_self_table(tmp_path):
    import sqlite3

    p = tmp_path / "old.db"
    sqlite3.connect(p).execute("CREATE TABLE samples(ts REAL)").connection.commit()
    ro = Store(p, readonly=True)
    assert ro.self_series(0) == [] and ro.self_summary(0).rows == 0


def test_app_usage_records_active_apps_and_series(tmp_path):
    from helpers import GB
    from spike_log.collector import AppUsage

    st = Store(tmp_path / "h.db")
    apps = [AppUsage("Safari", 5.0, 1 * GB, 3), AppUsage("Xcode", 3.0, 2 * GB, 1),
            AppUsage("idled", 0.1, 10 * 2**20, 1), AppUsage("bigidle", 0.0, 80 * 2**20, 1)]
    for t in (100.0, 130.0, 160.0):
        st.add_snapshot(snap(t, apps=apps if t != 130.0 else apps[1:]), top_n=1)
    names = {r[0] for r in st.db.execute("SELECT DISTINCT app FROM app_usage")}
    assert names == {"Safari", "Xcode", "bigidle"}, "an app below both limits is not recorded"
    assert st.app_series("Safari", 0) == [(100.0, 5.0, GB), (130.0, 0.0, 0), (160.0, 5.0, GB)]
    sid = st.open_spike("cpu", "system", 140.0, 90, [{"app": "Xcode", "cpu": 3, "rss": 1, "kind": "cpu"}])
    st.open_spike("app_cpu", "Safari", 150.0, 99, [])
    assert [s.id for s in st.app_spikes("Xcode", 0)] == [sid]
    assert [s.scope for s in st.app_spikes("Safari", 0)] == ["Safari"]
    assert st.app_spikes("Xcod", 0) == [], "exact app names only"


def test_cleanup_prunes_compacts_and_records_time(tmp_path):
    st = Store(tmp_path / "h.db")
    now = 1_000_000.0
    for i in range(300):
        st.add_snapshot(snap(now - 9 * 86400 + i), top_n=5)
    st.add_snapshot(snap(now), top_n=5)
    res = st.cleanup(7, now)
    assert res["vacuumed"] and res["after"] <= res["before"]
    assert len(st.samples(0)) == 1
    assert float(st.get_meta("last_cleanup")) == now


def test_store_notices_its_file_was_replaced(tmp_path):
    from spike_log.store import Store

    path = tmp_path / "h.db"
    s = Store(path)
    assert not s.replaced()
    path.rename(tmp_path / "moved.db")
    assert s.replaced()
    Store(path).close()
    assert s.replaced(), "a new file at the same path is not the one it has open"
    s.close()


def test_damage_is_told_apart_from_a_full_disk():
    import sqlite3

    from spike_log.store import is_damaged

    corrupt = sqlite3.DatabaseError("database disk image is malformed")
    corrupt.sqlite_errorname = "SQLITE_CORRUPT"
    full = sqlite3.OperationalError("database or disk is full")
    full.sqlite_errorname = "SQLITE_FULL"
    assert is_damaged(corrupt) and not is_damaged(full) and not is_damaged(OSError("x"))
