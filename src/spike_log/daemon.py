"""Background process: collector, alert engine, history writer and menu bar app (D-015)."""
from __future__ import annotations

import contextlib
import fcntl
import logging
import logging.handlers
import os
import signal
import sqlite3
import subprocess
import sys
import threading
import time
from collections import deque
from dataclasses import replace

import psutil

from . import __version__, control, notify, paths, procinfo
from . import config as config_mod
from . import guard as guard_mod
from . import store as store_mod
from .alerts import GAP_INTERVALS, MIN_GAP_SECONDS, Alert, Engine, Result, SpikeEvent
from .collector import SELF_APP, AppUsage, Collector, Snapshot
from .store import Store

log = logging.getLogger("spike_log")
GB = 1024**3
OWN_CPU_WARNING_PERCENT = guard_mod.CPU_LIMIT_PERCENT
ALERTS_PER_MINUTE = 5
EXIT_RESTART = 75
REOPEN_SECONDS = 30.0
DAMAGED_FAILURES = 3


def _autorelease_pool():
    try:
        from objc import autorelease_pool
    except ImportError:
        return contextlib.nullcontext
    return autorelease_pool


def setup_logging(to_file: bool) -> None:
    level = logging.DEBUG if os.environ.get("SPIKE_LOG_DEBUG") else logging.INFO
    fmt = logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s")
    root = logging.getLogger()
    root.setLevel(level)
    handlers: list[logging.Handler] = [logging.StreamHandler(sys.stderr)]
    if to_file:
        paths.log_dir().mkdir(parents=True, exist_ok=True)
        handlers = [logging.handlers.RotatingFileHandler(
            paths.log_dir() / "spike-log.log", maxBytes=1_000_000, backupCount=3)]
    for h in handlers:
        h.setFormatter(fmt)
        root.addHandler(h)


class _Window:
    """Accumulates live samples between history writes so a 30s row reflects the whole 30s."""

    def __init__(self) -> None:
        self.n = 0
        self.cpu = 0.0
        self.mem_pct = 0.0
        self.mem_used = 0
        self.swap = 0
        self.pressure = 0
        self.apps: dict[str, AppUsage] = {}
        self.last: Snapshot | None = None

    def add(self, s: Snapshot) -> None:
        self.n += 1
        self.cpu += s.cpu
        self.mem_pct = max(self.mem_pct, s.mem_percent)
        self.mem_used = max(self.mem_used, s.mem_used)
        self.swap = max(self.swap, s.swap_used)
        self.pressure = max(self.pressure, s.pressure)
        for a in s.apps:
            acc = self.apps.get(a.name)
            if acc is None:
                acc = self.apps[a.name] = AppUsage(a.name)
            acc.cpu += a.cpu
            acc.rss = max(acc.rss, a.rss)
            acc.procs = max(acc.procs, a.procs)
        self.last = s

    def result(self) -> Snapshot | None:
        if not self.n or self.last is None:
            return None
        apps = [AppUsage(a.name, a.cpu / self.n, a.rss, a.procs) for a in self.apps.values()]
        return replace(self.last, cpu=self.cpu / self.n, mem_percent=self.mem_pct, mem_used=self.mem_used,
                       swap_used=self.swap, pressure=self.pressure, apps=apps)


class Monitor:
    """Everything except the UI: `run()` samples every live_interval seconds until stopped."""

    def __init__(self) -> None:
        config_mod.ensure_exists()
        self.watcher = config_mod.Watcher()
        self.collector = Collector(system_processes=self.cfg.sampling.system_processes)
        self.store: Store | None = None
        self.engine = Engine()
        self.window = _Window()
        self.last_history = time.time()
        self.last_prune = 0.0
        self.last_tick: float | None = None
        self.spike_ids: dict[tuple[str, str], int] = {}
        self._unsaved: dict[tuple[str, str], SpikeEvent] = {}
        self._open_events: dict[tuple[str, str], SpikeEvent] = {}
        self._db_errors: dict[str, int] = {}
        self._next_open = 0.0
        self._tick_error: str | None = None
        self.latest: Snapshot | None = None
        self._lock = threading.Lock()
        self._recent_alerts: list[tuple[float, str]] = []
        self.alert_seq = 0
        self.stop_event = threading.Event()
        self._me = psutil.Process()
        self._me_cpu0 = self._cpu_seconds()
        self._me_wall0 = time.monotonic()
        self._self_started = False
        self.guard = guard_mod.Guard()
        self._pool = _autorelease_pool()
        self._delivered: deque[float] = deque(maxlen=ALERTS_PER_MINUTE)
        self._held = 0
        self._open_store()

    @property
    def cfg(self) -> config_mod.Config:
        return self.watcher.config

    def recent(self) -> list[tuple[float, str]]:
        with self._lock:
            return list(self._recent_alerts)

    @property
    def interval(self) -> float:
        """Seconds between samples: the setting, stretched while spike-log is over its CPU limit (D-047)."""
        return self.cfg.sampling.live_interval * self.guard.slowdown

    def run(self) -> None:
        """Sample until stop_event is set or the guard trips. Errors are logged and the loop goes on."""
        self.guard.beat("monitor thread", self.interval)
        while not self.stop_event.is_set():
            t0 = time.monotonic()
            try:
                with self._pool():  # D-047
                    self.tick()
            except Exception as exc:
                self._tick_failed(exc)
            else:
                if self._tick_error is not None:
                    log.info("Sampling works again")
                    self._tick_error = None
            trip = self.check_self()
            if trip is not None:
                self.on_trip(trip)
                return
            self.guard.beat("monitor thread", self.interval)
            busy = time.monotonic() - t0
            self.stop_event.wait(max(self.interval / 2, self.interval - busy))  # D-047

    def _tick_failed(self, exc: Exception) -> None:
        """Log a failure in full once; the same failure again only at DEBUG (D-048)."""
        what = f"{type(exc).__name__}: {exc}"
        if what != self._tick_error:
            self._tick_error = what
            log.exception("Tick failed; the same error again is logged only with SPIKE_LOG_DEBUG=1")
        else:
            log.debug("Tick failed again: %s", what)

    def check_self(self) -> guard_mod.Trip | None:
        try:
            cpu_s = self._cpu_seconds()
            mem = procinfo.footprint() or self._me.memory_info().rss
        except (psutil.Error, OSError):
            return None
        return self.guard.check(cpu_s, mem)

    def on_trip(self, trip: guard_mod.Trip) -> None:
        """What to do when the guard trips. The daemons replace this to stop the process."""
        log.error("spike-log stopped sampling: %s", trip.detail)
        self.stop_event.set()

    def tick(self) -> Snapshot:
        if self.watcher.poll():
            self.collector.system_processes = self.cfg.sampling.system_processes
        snap = self.collector.sample()
        self._ensure_store()  # D-048
        now = snap.ts
        gap = max(MIN_GAP_SECONDS, GAP_INTERVALS * self.cfg.sampling.live_interval)  # D-011
        if self.last_tick is not None and now - self.last_tick > gap:
            log.info("Resumed after %.0f s without samples (sleep?)", now - self.last_tick)
            self.window = _Window()
            self.last_history = now
        self.last_tick = now
        self.latest = snap
        self.window.add(snap)
        self._handle(self.engine.evaluate(snap, self.cfg), snap)
        if now - self.last_history >= self.cfg.sampling.history_interval:
            agg = self.window.result()
            if agg is not None:
                sp = self.cfg.sampling
                self._db("record history", "add_snapshot", agg, sp.top_n, sp.app_min_cpu,
                         int(sp.app_min_mem_mb * 1024**2))
                self._record_self(now, agg)
                log.debug("history row written: cpu=%.1f mem=%.1f", agg.cpu, agg.mem_percent)
            self.window = _Window()
            self.last_history = now
        if now - self.last_prune >= 3600:
            self._db("delete old history", "prune", self.cfg.sampling.retention_days, now)
            self.last_prune = now
            self.maybe_cleanup(now)
        return snap

    def maybe_cleanup(self, now: float | None = None) -> None:
        """Daily database maintenance (also run at start-up when a day or more has passed)."""
        now = now or time.time()
        last = float(self._db("read the last cleanup time", "get_meta", "last_cleanup") or 0)
        if now - last < 86400:
            return
        res = self._db("clean up the database", "cleanup", self.cfg.sampling.retention_days, now)
        if res is None:
            return
        log.info("Database cleanup: %.1f MB -> %.1f MB%s", res["before"] / 2**20, res["after"] / 2**20,
                 "" if res["vacuumed"] else " (compaction skipped: database busy, retrying tomorrow)")

    def _cpu_seconds(self) -> float:
        t = self._me.cpu_times()
        return t.user + t.system

    def _record_self(self, ts: float, agg: Snapshot) -> None:
        """Store spike-log's own CPU and memory use since the previous row (D-017)."""
        try:
            cpu_s, wall = self._cpu_seconds(), time.monotonic()
            mem = procinfo.footprint() or self._me.memory_info().rss
        except (psutil.Error, OSError):
            return
        elapsed = wall - self._me_wall0
        cpu = (cpu_s - self._me_cpu0) / elapsed * 100 if elapsed > 0 else 0.0
        self._me_cpu0, self._me_wall0 = cpu_s, wall
        if not self._self_started:
            self._self_started = True
            return
        total = next((a for a in agg.apps if a.name == SELF_APP), None)
        self._db("record spike-log's own use", "add_self_sample", ts, cpu, mem,
                 max(total.cpu if total else 0.0, cpu), max(total.rss if total else 0, mem))
        if cpu > OWN_CPU_WARNING_PERCENT:
            log.warning("spike-log itself used %.1f%% CPU over the last %.0fs", cpu, elapsed)

    def _handle(self, res: Result, snap: Snapshot) -> None:
        for a in res.alerts:
            log.info("Alert: %s", a.message)
            self._deliver(a)  # D-014
            with self._lock:
                self.alert_seq += 1
                self._recent_alerts.insert(0, (a.ts, a.message))
                del self._recent_alerts[10:]
            self._db("record alert", "add_alert", a.ts, a.rule, a.scope, a.value, a.threshold, a.message)
        for ev in res.spikes:
            self._spike(ev)
        self._deliver_held(snap.ts)

    def _deliver(self, a: Alert) -> None:
        """Show the alert, unless ALERTS_PER_MINUTE were shown in the last minute: then count it (D-047)."""
        if len(self._delivered) == ALERTS_PER_MINUTE and a.ts - self._delivered[0] < 60:
            self._held += 1
            return
        self._delivered.append(a.ts)
        try:
            self.alert_sink(a)
        except Exception:
            log.exception("Could not show the alert; sending a notification instead")
            notify.send(a.title, a.message)

    def _deliver_held(self, now: float) -> None:
        if not self._held or (len(self._delivered) == ALERTS_PER_MINUTE and now - self._delivered[0] < 60):
            return
        n, self._held = self._held, 0
        log.info("%d more alerts were shown as one", n)
        self._deliver(Alert(now, "more", "", n, 0, "More alerts",
                            f"{n} more alert{'s' if n > 1 else ''} in the last minute. "
                            "All of them are in Recent alerts and in the dashboard's Alerts tab."))

    def alert_sink(self, a) -> None:
        """Deliver an alert. The menu bar app replaces this with on-screen cards."""
        notify.send(a.title, a.message)

    def _db(self, what: str, method: str, *args):
        """Call a Store method; a failure is logged once and retried quietly (D-014, D-048)."""
        if not self._ensure_store():
            return None
        try:
            res = getattr(self.store, method)(*args)
        except (sqlite3.Error, OSError) as exc:
            if self._db_failed(what, exc) >= DAMAGED_FAILURES:
                self._repair(exc)
            return None
        self._db_works(what)
        return res

    def _ensure_store(self) -> bool:
        """An open Store on the file at paths.db_file(), reopened if that file was moved or deleted."""
        if self.store is not None and self.store.replaced():
            log.warning("The history database was moved or deleted; starting a new one")
            self._drop_store()
        return self.store is not None or self._open_store()

    def _drop_store(self) -> None:
        if self.store is not None:
            with contextlib.suppress(sqlite3.Error):
                self.store.close()
            self.store = None
        self.spike_ids.clear()
        self._unsaved.update(self._open_events)
        self._next_open = 0.0

    def _open_store(self) -> bool:
        now = time.monotonic()
        if now < self._next_open:
            return False
        self._next_open = now + REOPEN_SECONDS
        try:
            store = Store(owner=True, recover=True)
        except (sqlite3.Error, OSError) as exc:
            self._db_failed("open the history database", exc)
            return False
        self.store = store
        self._db_works("open the history database")
        return True

    def _repair(self, exc: Exception) -> None:
        log.warning("The history database is damaged; moving it aside and starting a new one")
        self._drop_store()
        with contextlib.suppress(OSError):
            store_mod.quarantine(paths.db_file(), exc)
        self._db_errors = dict.fromkeys(self._db_errors, 0)
        self._open_store()

    def _db_failed(self, what: str, exc: Exception) -> int:
        """Log the first failure of `what`; returns how many times in a row it failed on a damaged file."""
        if what not in self._db_errors:
            log.error("Could not %s: %s. Retrying quietly; alerts still show.", what, exc)
            self._db_errors[what] = 0
        else:
            log.debug("Could not %s: %s", what, exc)
        if store_mod.is_damaged(exc):
            self._db_errors[what] += 1
        return self._db_errors[what]

    def _db_works(self, what: str) -> None:
        if self._db_errors.pop(what, None) is not None:
            log.info("The history database works again: could %s", what)

    def _spike(self, ev: SpikeEvent) -> None:
        key = (ev.rule, ev.scope)
        if ev.action == "open":
            self._open_events[key] = ev
        elif ev.action == "close":
            self._open_events.pop(key, None)
        if ev.action == "open":
            self._unsaved[key] = ev
            log.info("Spike started: %s %s value=%.1f", ev.rule, ev.scope, ev.value)
        pending = self._unsaved.get(key)
        if pending is not None and key not in self.spike_ids:
            sid = self._db("record spike", "open_spike", pending.rule, pending.scope, pending.ts,
                           pending.value, pending.top_apps or [])
            if sid is None:
                if ev.action == "close":
                    self._unsaved.pop(key, None)
                return
            self.spike_ids[key] = sid
            del self._unsaved[key]
        if ev.action == "update" and ev.new_peak and key in self.spike_ids:
            self._db("update spike", "update_spike", self.spike_ids[key], ev.value, ev.top_apps)
        elif ev.action == "close" and key in self.spike_ids:
            self._db("close spike", "close_spike", self.spike_ids.pop(key), ev.ts)
            log.info("Spike ended: %s %s", ev.rule, ev.scope)

    def close(self) -> None:
        end = self.last_tick or time.time()
        if self.store is not None and not self.store.replaced():
            for sid in self.spike_ids.values():
                with contextlib.suppress(sqlite3.Error, OSError):
                    self.store.close_spike(sid, end)
        self.spike_ids.clear()
        if self.store is not None:
            with contextlib.suppress(sqlite3.Error):
                self.store.close()


QOS_CLASS_UTILITY = 0x11


def lower_priority() -> None:
    """Run as low-importance work so spike-log never competes with the apps it watches (D-016)."""
    try:
        import ctypes

        libc = ctypes.CDLL("/usr/lib/libSystem.B.dylib")
        if libc.pthread_set_qos_class_self_np(QOS_CLASS_UTILITY, 0) != 0:
            log.warning("Could not lower QoS")
    except (OSError, AttributeError) as exc:
        log.warning("Could not lower QoS: %s", exc)
    with contextlib.suppress(OSError):
        os.nice(5)  # D-016


def _acquire_lock(attempts: int = 15, delay: float = 0.2):
    """Take the single-instance lock, retrying briefly (D-019)."""
    paths.data_dir().mkdir(parents=True, exist_ok=True)
    # D-019
    fh = open(paths.data_dir() / "daemon.lock", "a+")  # noqa: SIM115
    for i in range(attempts):
        try:
            fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
            break
        except BlockingIOError:
            if i == attempts - 1:
                fh.close()
                return None
            time.sleep(delay)
    fh.seek(0)
    fh.truncate()
    fh.write(str(os.getpid()))
    fh.flush()
    with contextlib.suppress(OSError):
        (paths.data_dir() / "daemon.version").write_text(__version__)
    return fh


_exit = os._exit


def _managed_by_launchd() -> bool:
    return os.environ.get("XPC_SERVICE_NAME") == paths.AGENT_LABEL


def handle_trip(trip: guard_mod.Trip, mon: Monitor, *, close: bool, relaunch: bool) -> None:
    """Stop spike-log because it went over a limit; start it again unless that happened too often (D-047)."""
    again = guard_mod.record_trip(trip) and relaunch
    what = trip.detail[:1].upper() + trip.detail[1:]
    if again:
        log_next, note_next = "Starting again.", "It starts again by itself."
    elif relaunch:
        log_next = "Not starting again: it stopped itself 3 times within an hour."
        note_next = "It stopped 3 times within an hour; start it again with `spike-log start`."
    else:
        log_next = note_next = "Exiting."
    log.error("spike-log stopped itself: %s. %s", trip.detail, log_next)
    notify.send("spike-log stopped itself", f"{what}. {note_next}")
    if close:
        closer = threading.Thread(target=mon.close, daemon=True)
        closer.start()
        closer.join(timeout=5)
    if not relaunch:
        _exit(1)
    if again:
        if _managed_by_launchd():
            _exit(EXIT_RESTART)  # D-022
        control.spawn_detached()
    _exit(0)


def open_dashboard() -> None:
    launcher = paths.launcher()
    cmd = f"{_sh_quote(str(launcher))} tui"
    script = f'tell application "Terminal"\n activate\n do script {notify.applescript_quote(cmd)}\nend tell'
    subprocess.Popen(["osascript", "-e", script], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def _sh_quote(s: str) -> str:
    return "'" + s.replace("'", "'\\''") + "'"


def _fmt_bytes(n: float) -> str:
    return f"{n / GB:.1f} GB" if n >= GB else f"{n / 1024**2:.0f} MB"


def run_headless() -> int:
    """Collector without the menu bar (for testing or SSH sessions)."""
    setup_logging(to_file=False)
    lock = _acquire_lock()
    if lock is None:
        log.info("Another spike-log daemon is already running; exiting")
        return 0
    lower_priority()
    mon = Monitor()
    mon.on_trip = lambda trip: handle_trip(trip, mon, close=True, relaunch=False)  # type: ignore[method-assign]
    watchdog = guard_mod.Watchdog(mon.guard, lambda trip: handle_trip(trip, mon, close=False, relaunch=False))
    signal.signal(signal.SIGTERM, lambda *_: mon.stop_event.set())
    signal.signal(signal.SIGINT, lambda *_: mon.stop_event.set())
    log.info("spike-log %s daemon started (headless)", __version__)
    watchdog.start()
    try:
        mon.run()
    finally:
        watchdog.stop_event.set()
        mon.close()
        log.info("spike-log daemon stopped")
    return 0


def run_menubar(to_file: bool) -> int:
    import rumps

    setup_logging(to_file=to_file)
    lock = _acquire_lock()
    if lock is None:
        log.info("Another spike-log daemon is already running; exiting")
        return 0
    lower_priority()
    mon = Monitor()
    mon.on_trip = lambda trip: handle_trip(trip, mon, close=True, relaunch=True)  # type: ignore[method-assign]
    worker = threading.Thread(target=mon.run, name="spike-log-monitor", daemon=True)

    from AppKit import NSObject

    from .selfusage import ProcUsage

    me = ProcUsage()

    from PyObjCTools import AppHelper

    from .cards import Cards

    cards: list[Cards] = []

    def show_card(a) -> None:
        try:
            if not cards:
                cards.append(Cards(open_dashboard))
            cards[0].show((a.rule, a.scope), a.title, a.message, a.ts)
        except Exception:
            log.exception("Could not show the alert card; sending a notification instead")
            notify.send(a.title, a.message)

    def alert_sink(a) -> None:
        if mon.cfg.alerts.keep_on_screen:
            AppHelper.callAfter(show_card, a)
        else:
            notify.send(a.title, a.message)

    mon.alert_sink = alert_sink  # type: ignore[method-assign]
    watchdog = guard_mod.Watchdog(
        mon.guard, lambda trip: handle_trip(trip, mon, close=False, relaunch=True),
        ping=lambda: AppHelper.callAfter(mon.guard.beat, "menu bar", guard_mod.WATCH_EVERY_SECONDS))

    def shutdown(reason: str) -> None:
        mon.stop_event.set()
        watchdog.stop_event.set()
        worker.join(timeout=10)
        if worker.is_alive():
            log.warning("The monitor thread did not stop within 10 s; leaving the database as it is")
        else:
            mon.close()
        log.info("spike-log daemon stopped (%s)", reason)

    class MenuDelegate(NSObject):
        """Fill the dropdown only when it is opened, instead of every tick."""

        def menuWillOpen_(self, _menu):  # noqa: N802
            try:
                app.refresh_menu()
            except Exception:
                log.exception("Menu refresh failed")

    class App(rumps.App):
        def __init__(self) -> None:
            super().__init__("spike-log", title="C --% M --%", quit_button=None)
            self.disk_items = [rumps.MenuItem("") for _ in range(4)]
            self.app_items = [rumps.MenuItem("") for _ in range(3)]
            self.alerts_menu = rumps.MenuItem("Recent alerts")
            self.alerts_menu.add(rumps.MenuItem("No alerts yet"))
            self.pause_menu = rumps.MenuItem("Pause alerts")
            self.pause_menu.add(rumps.MenuItem("For 1 hour", callback=self.pause_hour))
            self.pause_menu.add(rumps.MenuItem("Until resumed", callback=self.pause_forever))
            self.pause_menu.add(rumps.MenuItem("Resume", callback=self.resume))
            self.mem_item = rumps.MenuItem("")
            self.self_item = rumps.MenuItem("")
            self.menu = [
                self.mem_item,
                *self.disk_items,
                None,
                rumps.MenuItem("Top apps (CPU)"),
                *self.app_items,
                None,
                self.alerts_menu,
                self.pause_menu,
                None,
                rumps.MenuItem("Open dashboard", callback=lambda _: open_dashboard()),
                rumps.MenuItem("Edit config file", callback=lambda _: subprocess.Popen(
                    ["open", "-t", str(paths.config_file())])),
                None,
                self.self_item,
                rumps.MenuItem(f"spike-log {__version__}"),
                rumps.MenuItem("Quit spike-log", callback=self.quit),
            ]
            self._delegate = MenuDelegate.alloc().init()  # D-015
            self.menu._menu.setDelegate_(self._delegate)
            self._alert_count = 0
            self._title = ""
            self.timer = rumps.Timer(self.on_tick, mon.cfg.sampling.live_interval)
            self.timer.start()
            self._set_tolerance()

        def _set_tolerance(self) -> None:
            nstimer = getattr(self.timer, "_nstimer", None)
            if nstimer is not None:
                nstimer.setTolerance_(min(1.0, self.timer.interval * 0.2))  # D-015

        def on_tick(self, _timer) -> None:
            snap = mon.latest
            me.update()
            if self.timer.interval != mon.cfg.sampling.live_interval:
                self.timer.interval = mon.cfg.sampling.live_interval
                self._set_tolerance()
            if snap is None:
                return
            paused = mon.engine.paused(time.time())
            title = f"C {snap.cpu:.0f}% M {snap.mem_percent:.0f}%" + (" ⏸" if paused else "")
            if title != self._title:
                self._title = self.title = title

        def refresh_menu(self) -> None:
            snap = mon.latest
            if snap is None:
                return
            self.mem_item.title = (f"Memory {_fmt_bytes(snap.mem_used)} / {_fmt_bytes(snap.mem_total)}"
                                   f"  swap {_fmt_bytes(snap.swap_used)}")
            for i, item in enumerate(self.disk_items):
                if i < len(snap.disks):
                    d = snap.disks[i]
                    item.title = f"{d.label}: {_fmt_bytes(d.free)} free ({d.percent_free:.0f}%)"
                item.hidden = i >= len(snap.disks)
            for item, a in zip(self.app_items, snap.top_cpu(3) + [None] * 3, strict=False):
                item.title = f"   {a.name}  {a.cpu:.0f}%  {_fmt_bytes(a.rss)}" if a else ""
                item.hidden = a is None
            slower = f", sampling {mon.guard.slowdown}× less often" if mon.guard.slowdown > 1 else ""
            self.self_item.title = f"spike-log itself: {me.summary()} (last minute){slower}"
            if mon.alert_seq != self._alert_count:
                self._alert_count = mon.alert_seq
                self.alerts_menu.clear()
                for ts, msg in mon.recent():
                    self.alerts_menu.add(rumps.MenuItem(f"{time.strftime('%H:%M', time.localtime(ts))}  {msg}"))

        def pause_hour(self, _):
            mon.engine.paused_until = time.time() + 3600
            log.info("Alerts paused for 1 hour")

        def pause_forever(self, _):
            mon.engine.paused_until = float("inf")
            log.info("Alerts paused until resumed")

        def resume(self, _):
            mon.engine.paused_until = 0.0
            log.info("Alerts resumed")

        def quit(self, _):
            shutdown("quit from menu")
            rumps.quit_application()

    def on_term(*_):
        shutdown("SIGTERM")
        os._exit(0)

    try:
        from PyObjCTools import MachSignals

        MachSignals.signal(signal.SIGTERM, on_term)  # D-018
    except ImportError:
        signal.signal(signal.SIGTERM, on_term)
    log.info("spike-log %s daemon started", __version__)
    app = App()
    mon.guard.beat("menu bar", guard_mod.WATCH_EVERY_SECONDS)
    worker.start()
    watchdog.start()
    app.run()
    return 0
