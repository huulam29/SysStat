"""SQLite history store (WAL mode so the daemon writes while the TUI reads)."""
from __future__ import annotations

import contextlib
import json
import logging
import sqlite3
import time
from dataclasses import dataclass
from pathlib import Path

from . import paths
from .collector import Snapshot

log = logging.getLogger(__name__)
SCHEMA_VERSION = 2  # PRAGMA user_version; bump with a migration in _migrate() when tables change

SCHEMA = """
CREATE TABLE IF NOT EXISTS samples(
    ts REAL PRIMARY KEY, cpu REAL, mem_pct REAL, mem_used INTEGER, swap_used INTEGER, pressure INTEGER);
CREATE TABLE IF NOT EXISTS disk_samples(
    ts REAL, mount TEXT, label TEXT, pct_used REAL, free_bytes INTEGER);
CREATE INDEX IF NOT EXISTS disk_ts ON disk_samples(ts);
CREATE TABLE IF NOT EXISTS app_samples(
    ts REAL, app TEXT, cpu REAL, rss INTEGER, kind TEXT);
CREATE INDEX IF NOT EXISTS app_ts ON app_samples(ts);
CREATE INDEX IF NOT EXISTS app_name_ts ON app_samples(app, ts);
CREATE TABLE IF NOT EXISTS alerts(
    id INTEGER PRIMARY KEY, ts REAL, rule TEXT, scope TEXT, value REAL, threshold REAL, message TEXT);
CREATE INDEX IF NOT EXISTS alerts_ts ON alerts(ts);
CREATE TABLE IF NOT EXISTS spikes(
    id INTEGER PRIMARY KEY, rule TEXT, scope TEXT, start_ts REAL, end_ts REAL, peak REAL, top_apps TEXT);
CREATE INDEX IF NOT EXISTS spikes_start ON spikes(start_ts);
CREATE TABLE IF NOT EXISTS app_usage(
    ts REAL, app TEXT, cpu REAL, rss INTEGER);
CREATE INDEX IF NOT EXISTS app_usage_app_ts ON app_usage(app, ts);
CREATE INDEX IF NOT EXISTS app_usage_ts ON app_usage(ts);
CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS self_samples(
    ts REAL PRIMARY KEY, cpu REAL, rss INTEGER, total_cpu REAL, total_rss INTEGER);
"""
# Quit / Force Quit requests made from the dashboard. Also created by record_process_action(), since
# the dashboard may write it before the daemon has upgraded the database.
PROCESS_ACTIONS = """
CREATE TABLE IF NOT EXISTS process_actions(
    id INTEGER PRIMARY KEY, ts REAL, app TEXT, action TEXT, pids TEXT, result TEXT);
CREATE INDEX IF NOT EXISTS process_actions_ts ON process_actions(ts);
"""
SCHEMA += PROCESS_ACTIONS


@dataclass
class SelfSummary:
    """SysStat's own usage over a time range (from self_samples)."""

    rows: int
    avg_cpu: float
    peak_cpu: float
    peak_cpu_ts: float | None
    peak_rss: int
    peak_rss_ts: float | None
    peak_total_cpu: float


@dataclass
class Spike:
    id: int
    rule: str
    scope: str
    start_ts: float
    end_ts: float | None
    peak: float
    top_apps: list[dict]


class Store:
    """owner=True: the daemon, the one process that records. Only it closes spikes left open by a
    previous run (another writer, e.g. `sysstat cleanup`, must not end the daemon's live spikes) and,
    with recover=True, moves a damaged database aside and starts a new one instead of failing."""

    def __init__(self, path: Path | None = None, readonly: bool = False, owner: bool = False,
                 recover: bool = False):
        self.path = path or paths.db_file()
        if readonly:
            if not self.path.exists():
                self.path.parent.mkdir(parents=True, exist_ok=True)
                Store(self.path).close()  # create the schema so the viewer has tables to read
            self.db = sqlite3.connect(f"file:{self.path}?mode=ro", uri=True, check_same_thread=False)
        else:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            try:
                self._open_rw(check=recover)
            except sqlite3.OperationalError:
                raise  # locked, disk full, permissions: not damage, don't throw the history away
            except sqlite3.DatabaseError as exc:
                if not recover:
                    raise
                self._quarantine(exc)
                self._open_rw(check=False)
            if owner:
                # Spikes still open from a previous run end at the last record before it stopped.
                self.db.execute("""UPDATE spikes SET end_ts=MAX(start_ts, COALESCE(
                                       (SELECT MAX(ts) FROM samples WHERE samples.ts>=spikes.start_ts), start_ts))
                                   WHERE end_ts IS NULL""")
                self.db.commit()
        self.db.row_factory = sqlite3.Row

    def _open_rw(self, check: bool) -> None:
        self.db = sqlite3.connect(self.path, check_same_thread=False)
        try:
            if check:
                res = self.db.execute("PRAGMA quick_check").fetchone()[0]
                if res != "ok":
                    raise sqlite3.DatabaseError(f"integrity check failed: {res}")
            self.db.execute("PRAGMA journal_mode=WAL")
            self.db.execute("PRAGMA synchronous=NORMAL")  # safe with WAL; one fsync per checkpoint
            self.db.executescript(SCHEMA)
            self._migrate()
            self.db.commit()
        except BaseException:
            self.db.close()
            raise

    def _migrate(self) -> None:
        version = self.db.execute("PRAGMA user_version").fetchone()[0]
        if version < SCHEMA_VERSION:
            # 0 -> 1: tables as in SCHEMA (all created above with IF NOT EXISTS); nothing to convert.
            # 1 -> 2: process_actions added (also created above); nothing to convert.
            self.db.execute(f"PRAGMA user_version={SCHEMA_VERSION}")

    def _quarantine(self, exc: Exception) -> None:
        stamp = time.strftime("%Y%m%d-%H%M%S")
        for suffix in ("", "-wal", "-shm"):
            p = Path(str(self.path) + suffix)
            if p.exists():
                p.rename(Path(f"{self.path}.damaged-{stamp}{suffix}"))
        log.error("History database %s is damaged (%s); moved it aside as %s.damaged-%s and started a "
                  "new one", self.path, exc, self.path.name, stamp)

    def close(self) -> None:
        self.db.close()

    # ---- writes -------------------------------------------------------------
    def add_snapshot(self, s: Snapshot, top_n: int, min_cpu: float = 0.5, min_rss: int = 50 * 1024**2) -> None:
        with self.db:
            self.db.execute(
                "INSERT OR REPLACE INTO samples VALUES(?,?,?,?,?,?)",
                (s.ts, s.cpu, s.mem_percent, s.mem_used, s.swap_used, s.pressure),
            )
            self.db.executemany(
                "INSERT INTO disk_samples VALUES(?,?,?,?,?)",
                [(s.ts, d.mount, d.label, d.percent_used, d.free) for d in s.disks],
            )
            rows = [(s.ts, a.name, a.cpu, a.rss, "cpu") for a in s.top_cpu(top_n)]
            rows += [(s.ts, a.name, a.cpu, a.rss, "mem") for a in s.top_mem(top_n)]
            self.db.executemany("INSERT INTO app_samples VALUES(?,?,?,?,?)", rows)
            # Per-app history: every active app, plus the top lists so they are always complete.
            keep = {r[1] for r in rows}
            active = [a for a in s.apps if a.name in keep or a.cpu >= min_cpu or a.rss >= min_rss]
            self.db.executemany("INSERT INTO app_usage VALUES(?,?,?,?)",
                                [(s.ts, a.name, a.cpu, a.rss) for a in active])

    def add_self_sample(self, ts: float, cpu: float, rss: int, total_cpu: float, total_rss: int) -> None:
        """SysStat's own usage: the menu bar app alone (cpu, rss) and all SysStat processes
        together, i.e. including an open dashboard (total_cpu, total_rss)."""
        with self.db:
            self.db.execute("INSERT OR REPLACE INTO self_samples VALUES(?,?,?,?,?)",
                            (ts, cpu, rss, total_cpu, total_rss))

    def add_alert(self, ts: float, rule: str, scope: str, value: float, threshold: float, message: str) -> None:
        with self.db:
            self.db.execute(
                "INSERT INTO alerts(ts,rule,scope,value,threshold,message) VALUES(?,?,?,?,?,?)",
                (ts, rule, scope, value, threshold, message),
            )

    def open_spike(self, rule: str, scope: str, ts: float, value: float, top_apps: list[dict]) -> int:
        with self.db:
            cur = self.db.execute(
                "INSERT INTO spikes(rule,scope,start_ts,end_ts,peak,top_apps) VALUES(?,?,?,NULL,?,?)",
                (rule, scope, ts, value, json.dumps(top_apps)),
            )
        return int(cur.lastrowid)

    def update_spike(self, spike_id: int, value: float, top_apps: list[dict] | None) -> None:
        """Raise the peak; when it is a new peak, keep the apps that were on top at that moment."""
        with self.db:
            if top_apps is None:
                self.db.execute("UPDATE spikes SET peak=MAX(peak,?) WHERE id=?", (value, spike_id))
            else:
                self.db.execute(
                    "UPDATE spikes SET peak=?, top_apps=? WHERE id=? AND peak<?",
                    (value, json.dumps(top_apps), spike_id, value),
                )

    def close_spike(self, spike_id: int, ts: float) -> None:
        with self.db:
            self.db.execute("UPDATE spikes SET end_ts=? WHERE id=?", (ts, spike_id))

    def prune(self, retention_days: int, now: float | None = None) -> None:
        cutoff = (now or time.time()) - retention_days * 86400
        with self.db:
            for table, col in (("samples", "ts"), ("disk_samples", "ts"), ("app_samples", "ts"),
                               ("app_usage", "ts"), ("self_samples", "ts"),
                               ("alerts", "ts"), ("spikes", "start_ts"), ("process_actions", "ts")):
                # table and col come from the fixed list above, never from input
                self.db.execute(f"DELETE FROM {table} WHERE {col} < ?", (cutoff,))  # noqa: S608

    # ---- reads --------------------------------------------------------------
    def samples(self, since: float) -> list[sqlite3.Row]:
        return self.db.execute("SELECT * FROM samples WHERE ts>=? ORDER BY ts", (since,)).fetchall()

    def disk_series(self, since: float) -> list[sqlite3.Row]:
        return self.db.execute(
            "SELECT ts,label,pct_used,free_bytes FROM disk_samples WHERE ts>=? ORDER BY ts", (since,)
        ).fetchall()

    def apps_at(self, ts: float) -> list[sqlite3.Row]:
        """Top apps recorded at the history tick closest to `ts`."""
        row = self.db.execute(
            "SELECT ts FROM samples ORDER BY ABS(ts-?) LIMIT 1", (ts,)
        ).fetchone()
        if row is None:
            return []
        return self.db.execute(
            "SELECT app,cpu,rss,kind FROM app_samples WHERE ts=? ORDER BY kind, cpu DESC, rss DESC", (row["ts"],)
        ).fetchall()

    def app_ranking(self, since: float, kind: str) -> list[sqlite3.Row]:
        """Per app: average and peak over ticks where it was in the top list, and how often it was there."""
        order = "peak_cpu" if kind == "cpu" else "peak_rss"  # one of two fixed column names
        return self.db.execute(
            f"""SELECT app, COUNT(*) AS ticks, AVG(cpu) AS avg_cpu, MAX(cpu) AS peak_cpu,
                       AVG(rss) AS avg_rss, MAX(rss) AS peak_rss
                FROM app_samples WHERE ts>=? AND kind=? GROUP BY app ORDER BY {order} DESC LIMIT 30""",  # noqa: S608
            (since, kind),
        ).fetchall()

    def spikes(self, since: float) -> list[Spike]:
        rows = self.db.execute(
            "SELECT * FROM spikes WHERE start_ts>=? ORDER BY start_ts DESC", (since,)
        ).fetchall()
        return [
            Spike(r["id"], r["rule"], r["scope"], r["start_ts"], r["end_ts"], r["peak"],
                  json.loads(r["top_apps"] or "[]"))
            for r in rows
        ]

    def alerts(self, since: float, limit: int = 500) -> list[sqlite3.Row]:
        return self.db.execute(
            "SELECT * FROM alerts WHERE ts>=? ORDER BY ts DESC LIMIT ?", (since, limit)
        ).fetchall()

    def process_actions(self, since: float, limit: int = 500) -> list[sqlite3.Row]:
        try:
            return self.db.execute(
                "SELECT * FROM process_actions WHERE ts>=? ORDER BY ts DESC LIMIT ?", (since, limit)
            ).fetchall()
        except sqlite3.OperationalError:  # read-only view of a database from before schema 2
            return []

    def self_series(self, since: float) -> list[sqlite3.Row]:
        try:
            return self.db.execute("SELECT * FROM self_samples WHERE ts>=? ORDER BY ts", (since,)).fetchall()
        except sqlite3.OperationalError:  # database written by an older daemon: table not there yet
            return []

    def self_summary(self, since: float) -> SelfSummary:
        empty = SelfSummary(0, 0.0, 0.0, None, 0, None, 0.0)
        try:
            agg = self.db.execute(
                "SELECT COUNT(*) n, AVG(cpu) a, MAX(total_cpu) t FROM self_samples WHERE ts>=?", (since,)
            ).fetchone()
            if not agg["n"]:
                return empty
            pc = self.db.execute(
                "SELECT ts, cpu FROM self_samples WHERE ts>=? ORDER BY cpu DESC LIMIT 1", (since,)).fetchone()
            pm = self.db.execute(
                "SELECT ts, rss FROM self_samples WHERE ts>=? ORDER BY rss DESC LIMIT 1", (since,)).fetchone()
        except sqlite3.OperationalError:  # table not created yet by an older daemon
            return empty
        return SelfSummary(agg["n"], agg["a"], pc["cpu"], pc["ts"], pm["rss"], pm["ts"], agg["t"])

    def app_series(self, app: str, since: float) -> list[tuple[float, float, int]]:
        """(ts, cpu, rss) for one app at every history tick since `since`. Ticks where the app was not
        recorded (idle: below the recording limits, or not running) come back as (ts, 0.0, 0)."""
        ticks = [r["ts"] for r in self.db.execute("SELECT ts FROM samples WHERE ts>=? ORDER BY ts", (since,))]
        try:
            found = self.db.execute(
                """SELECT ts, MAX(cpu) AS cpu, MAX(rss) AS rss FROM (
                       SELECT ts, cpu, rss FROM app_usage WHERE app=? AND ts>=?
                       UNION ALL SELECT ts, cpu, rss FROM app_samples WHERE app=? AND ts>=?)
                   GROUP BY ts""", (app, since, app, since)).fetchall()
        except sqlite3.OperationalError:  # older database without app_usage
            found = self.db.execute(
                "SELECT ts, MAX(cpu) AS cpu, MAX(rss) AS rss FROM app_samples WHERE app=? AND ts>=? GROUP BY ts",
                (app, since)).fetchall()
        by_ts = {r["ts"]: (r["cpu"], r["rss"]) for r in found}
        return [(t, *by_ts.get(t, (0.0, 0))) for t in ticks]

    def app_spikes(self, app: str, since: float) -> list[Spike]:
        """Spikes about this app (per-app rules) or where it was among the top apps at the peak."""
        needle = f'"app": {json.dumps(app)}'
        rows = self.db.execute(
            """SELECT * FROM spikes WHERE start_ts>=? AND (scope=? OR instr(top_apps, ?) > 0)
               ORDER BY start_ts DESC""", (since, app, needle)).fetchall()
        return [
            Spike(r["id"], r["rule"], r["scope"], r["start_ts"], r["end_ts"], r["peak"],
                  json.loads(r["top_apps"] or "[]"))
            for r in rows
        ]

    # ---- maintenance ----------------------------------------------------------
    def get_meta(self, key: str) -> str | None:
        try:
            row = self.db.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
        except sqlite3.OperationalError:
            return None
        return row["value"] if row else None

    def set_meta(self, key: str, value: str) -> None:
        with self.db:
            self.db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", (key, value))

    def cleanup(self, retention_days: int, now: float | None = None) -> dict:
        """Daily maintenance: delete expired rows, compact the file, truncate the write-ahead log.
        Returns sizes before/after (bytes). VACUUM may fail while a dashboard holds a read lock;
        the rows are still deleted and compaction is retried next time."""
        now = now or time.time()
        before = self._size()
        self.prune(retention_days, now)
        vacuumed = True
        try:
            self.db.execute("PRAGMA busy_timeout=5000")
            self.db.execute("VACUUM")
        except sqlite3.OperationalError:
            vacuumed = False
        with contextlib.suppress(sqlite3.OperationalError):
            self.db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        self.set_meta("last_cleanup", str(now))
        return {"before": before, "after": self._size(), "vacuumed": vacuumed}

    def _size(self) -> int:
        total = 0
        for suffix in ("", "-wal", "-shm"):
            p = Path(str(self.path) + suffix)
            if p.exists():
                total += p.stat().st_size
        return total

    def latest_sample_ts(self) -> float | None:
        row = self.db.execute("SELECT MAX(ts) AS t FROM samples").fetchone()
        return row["t"] if row else None


def record_process_action(path: Path, app: str, action: str, pids: list[int], result: str,
                          ts: float | None = None) -> None:
    """Record a Quit / Force Quit from the dashboard, whose own connection is read-only. A short write
    connection; WAL lets it run alongside the daemon's writes."""
    db = sqlite3.connect(path, timeout=5)
    try:
        with db:
            db.executescript(PROCESS_ACTIONS)
            db.execute("INSERT INTO process_actions(ts, app, action, pids, result) VALUES(?,?,?,?,?)",
                       (ts or time.time(), app, action, json.dumps(pids), result))
    finally:
        db.close()
