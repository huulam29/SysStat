"""Background process: collector + alert engine + history writer + menu bar app."""
from __future__ import annotations

import fcntl
import logging
import logging.handlers
import os
import signal
import subprocess
import sys
import time
from dataclasses import replace

import psutil

from . import config as config_mod
from . import notify, paths
from .alerts import Engine, Result
from .collector import SELF_APP, AppUsage, Collector, Snapshot
from .store import Store

log = logging.getLogger("sysstat")
GB = 1024**3


def setup_logging(to_file: bool) -> None:
    level = logging.DEBUG if os.environ.get("SYSSTAT_DEBUG") else logging.INFO
    fmt = logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s")
    root = logging.getLogger()
    root.setLevel(level)
    handlers: list[logging.Handler] = [logging.StreamHandler(sys.stderr)]
    if to_file:
        paths.log_dir().mkdir(parents=True, exist_ok=True)
        handlers = [logging.handlers.RotatingFileHandler(
            paths.log_dir() / "sysstat.log", maxBytes=1_000_000, backupCount=3)]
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
            acc.cpu += a.cpu  # summed; divided by n in result()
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
    """Everything except the UI. `tick()` is called every live_interval seconds."""

    def __init__(self) -> None:
        config_mod.ensure_exists()
        self.watcher = config_mod.Watcher()
        self.collector = Collector()
        self.store = Store()
        self.engine = Engine()
        self.window = _Window()
        self.last_history = time.time()
        self.last_prune = 0.0
        self.spike_ids: dict[tuple[str, str], int] = {}
        self.latest: Snapshot | None = None
        self.recent_alerts: list[tuple[float, str]] = []
        self.alert_seq = 0
        self._me = psutil.Process()
        self._me_cpu0 = self._cpu_seconds()
        self._me_wall0 = time.monotonic()
        self._self_started = False  # the first interval contains start-up work; don't record it

    @property
    def cfg(self) -> config_mod.Config:
        return self.watcher.config

    def tick(self) -> Snapshot:
        self.watcher.poll()
        snap = self.collector.sample()
        self.latest = snap
        self.window.add(snap)
        self._handle(self.engine.evaluate(snap, self.cfg), snap)
        now = snap.ts
        if now - self.last_history >= self.cfg.sampling.history_interval:
            agg = self.window.result()
            if agg is not None:
                sp = self.cfg.sampling
                self.store.add_snapshot(agg, sp.top_n, sp.app_min_cpu, int(sp.app_min_mem_mb * 1024**2))
                self._record_self(now, agg)
                log.debug("history row written: cpu=%.1f mem=%.1f", agg.cpu, agg.mem_percent)
            self.window = _Window()
            self.last_history = now
        if now - self.last_prune >= 3600:
            self.store.prune(self.cfg.sampling.retention_days, now)
            self.last_prune = now
            self.maybe_cleanup(now)
        return snap

    def maybe_cleanup(self, now: float | None = None) -> None:
        """Daily database maintenance (also run at start-up when a day or more has passed)."""
        now = now or time.time()
        last = float(self.store.get_meta("last_cleanup") or 0)
        if now - last < 86400:
            return
        res = self.store.cleanup(self.cfg.sampling.retention_days, now)
        log.info("Database cleanup: %.1f MB -> %.1f MB%s", res["before"] / 2**20, res["after"] / 2**20,
                 "" if res["vacuumed"] else " (compaction skipped: database busy, retrying tomorrow)")

    def _cpu_seconds(self) -> float:
        t = self._me.cpu_times()
        return t.user + t.system

    def _record_self(self, ts: float, agg: Snapshot) -> None:
        """Store this process's exact CPU use since the previous row (cpu-time delta, so everything
        it did counts: sampling, alerts, database, menu bar), plus all SysStat processes together."""
        try:
            cpu_s, wall = self._cpu_seconds(), time.monotonic()
            rss = self._me.memory_info().rss
        except (psutil.Error, OSError):
            return
        elapsed = wall - self._me_wall0
        cpu = (cpu_s - self._me_cpu0) / elapsed * 100 if elapsed > 0 else 0.0
        self._me_cpu0, self._me_wall0 = cpu_s, wall
        if not self._self_started:
            self._self_started = True
            return
        total = next((a for a in agg.apps if a.name == SELF_APP), None)
        self.store.add_self_sample(ts, cpu, rss, max(total.cpu if total else 0.0, cpu),
                                   max(total.rss if total else 0, rss))
        if cpu > 5:  # far above its normal ~0.3%: leave a trace in the log too
            log.warning("SysStat itself used %.1f%% CPU over the last %.0fs", cpu, elapsed)

    def _handle(self, res: Result, snap: Snapshot) -> None:
        for ev in res.spikes:
            key = (ev.rule, ev.scope)
            if ev.action == "open":
                self.spike_ids[key] = self.store.open_spike(ev.rule, ev.scope, ev.ts, ev.value, ev.top_apps or [])
                log.info("Spike started: %s %s value=%.1f", ev.rule, ev.scope, ev.value)
            elif ev.action == "update" and ev.new_peak and key in self.spike_ids:
                self.store.update_spike(self.spike_ids[key], ev.value, ev.top_apps)
            elif ev.action == "close" and key in self.spike_ids:
                self.store.close_spike(self.spike_ids.pop(key), ev.ts)
                log.info("Spike ended: %s %s", ev.rule, ev.scope)
        for a in res.alerts:
            log.info("Alert: %s", a.message)
            self.store.add_alert(a.ts, a.rule, a.scope, a.value, a.threshold, a.message)
            self.alert_seq += 1
            self.recent_alerts.insert(0, (a.ts, a.message))
            del self.recent_alerts[10:]
            notify.send(a.title, a.message)

    def close(self) -> None:
        # Close open spikes so the history shows when monitoring stopped.
        now = time.time()
        for sid in self.spike_ids.values():
            self.store.close_spike(sid, now)
        self.store.close()


QOS_CLASS_UTILITY = 0x11


def lower_priority() -> None:
    """Run as low-importance work so SysStat never competes with the apps it is watching.

    QoS "utility" makes macOS prefer efficiency cores and yield to user-facing apps, while the
    menu stays responsive (pure "background" QoS can make it lag when the system is busy).
    """
    try:
        import ctypes

        libc = ctypes.CDLL("/usr/lib/libSystem.B.dylib")
        if libc.pthread_set_qos_class_self_np(QOS_CLASS_UTILITY, 0) != 0:
            log.warning("Could not lower QoS")
    except (OSError, AttributeError) as exc:
        log.warning("Could not lower QoS: %s", exc)
    try:
        os.nice(5)
    except OSError:
        pass


def _acquire_lock():
    paths.data_dir().mkdir(parents=True, exist_ok=True)
    fh = open(paths.data_dir() / "daemon.lock", "a+")  # don't truncate: another daemon may hold it
    try:
        fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        fh.close()
        return None
    fh.seek(0)
    fh.truncate()
    fh.write(str(os.getpid()))
    fh.flush()
    return fh


def open_dashboard() -> None:
    launcher = paths.project_dir() / "sysstat"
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
        log.info("Another SysStat daemon is already running; exiting")
        return 0
    lower_priority()
    mon = Monitor()
    def on_term(*_):
        raise KeyboardInterrupt

    signal.signal(signal.SIGTERM, on_term)
    log.info("SysStat daemon started (headless)")
    try:
        while True:
            t0 = time.time()
            mon.tick()
            time.sleep(max(0.5, mon.cfg.sampling.live_interval - (time.time() - t0)))
    except KeyboardInterrupt:
        pass
    finally:
        mon.close()
        log.info("SysStat daemon stopped")
    return 0


def run_menubar(to_file: bool) -> int:
    import rumps

    setup_logging(to_file=to_file)
    lock = _acquire_lock()
    if lock is None:
        log.info("Another SysStat daemon is already running; exiting")
        return 0
    lower_priority()
    mon = Monitor()

    from AppKit import NSObject  # pyobjc, installed with rumps

    from .selfusage import ProcUsage

    me = ProcUsage()

    class MenuDelegate(NSObject):
        """Fill the dropdown only when it is opened, instead of every tick."""

        def menuWillOpen_(self, _menu):
            try:
                app.refresh_menu()
            except Exception:
                log.exception("Menu refresh failed")

    class App(rumps.App):
        def __init__(self) -> None:
            super().__init__("SysStat", title="C --% M --%", quit_button=None)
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
                rumps.MenuItem("Quit SysStat", callback=self.quit),
            ]
            self._delegate = MenuDelegate.alloc().init()  # keep a reference: NSMenu holds it weakly
            self.menu._menu.setDelegate_(self._delegate)
            self._alert_count = 0
            self._title = ""
            self.timer = rumps.Timer(self.on_tick, mon.cfg.sampling.live_interval)
            self.timer.start()
            self._set_tolerance()

        def _set_tolerance(self) -> None:
            # Let macOS batch our wake-ups with other timers (saves energy; a sample may be ~1s late).
            nstimer = getattr(self.timer, "_nstimer", None)
            if nstimer is not None:
                nstimer.setTolerance_(min(1.0, self.timer.interval * 0.2))

        def on_tick(self, _timer) -> None:
            try:
                snap = mon.tick()
            except Exception:  # keep the menu bar alive; log the cause
                log.exception("Tick failed")
                return
            me.update()
            if self.timer.interval != mon.cfg.sampling.live_interval:
                self.timer.interval = mon.cfg.sampling.live_interval
                self._set_tolerance()
            paused = mon.engine.paused(time.time())
            title = f"C {snap.cpu:.0f}% M {snap.mem_percent:.0f}%" + (" ⏸" if paused else "")
            if title != self._title:  # redrawing the status item costs more than comparing strings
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
            for item, a in zip(self.app_items, snap.top_cpu(3) + [None] * 3):
                item.title = f"   {a.name}  {a.cpu:.0f}%  {_fmt_bytes(a.rss)}" if a else ""
                item.hidden = a is None
            self.self_item.title = f"SysStat itself: {me.summary()} (last minute)"
            if mon.alert_seq != self._alert_count:
                self._alert_count = mon.alert_seq
                self.alerts_menu.clear()
                for ts, msg in mon.recent_alerts:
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
            mon.close()
            log.info("SysStat daemon stopped (quit from menu)")
            rumps.quit_application()

    def on_term(*_):  # launchd stops the agent with SIGTERM
        mon.close()
        log.info("SysStat daemon stopped")
        os._exit(0)

    signal.signal(signal.SIGTERM, on_term)
    log.info("SysStat daemon started")
    app = App()
    app.run()
    return 0
