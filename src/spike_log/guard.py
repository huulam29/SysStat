"""spike-log's limits on itself: slow down, then stop, before it can weigh on the Mac (D-047)."""
from __future__ import annotations

import contextlib
import faulthandler
import json
import logging
import threading
import time
from collections import deque
from collections.abc import Callable
from dataclasses import asdict, dataclass

from . import paths

log = logging.getLogger(__name__)

CPU_LIMIT_PERCENT = 5.0
CPU_WINDOW_SECONDS = 60.0
CALM_SECONDS = 600.0
MAX_SLOWDOWN = 8
MEMORY_LIMIT_MB = 200
STALL_SECONDS = 300.0
WATCH_EVERY_SECONDS = 15.0
STOPS_PER_HOUR = 3
KEEP_TRIPS = 20
MB = 1024**2


@dataclass
class Trip:
    reason: str
    detail: str
    ts: float = 0.0


class Guard:
    """Watches spike-log's own CPU, memory and threads. `check` and `stalled` say when to stop."""

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self.clock = clock
        self.slowdown = 1
        self.cpu_percent: float | None = None
        self._cpu: deque[tuple[float, float]] = deque()
        self._calm_since: float | None = None
        self._beats: dict[str, tuple[float, float]] = {}
        self._lock = threading.Lock()

    def beat(self, name: str, every: float = 0.0, now: float | None = None) -> None:
        with self._lock:
            self._beats[name] = (self.clock() if now is None else now, every)

    def stalled(self, now: float | None = None) -> Trip | None:
        now = self.clock() if now is None else now
        with self._lock:
            beats = list(self._beats.items())
        for name, (at, every) in beats:
            quiet = now - at
            if quiet > max(STALL_SECONDS, 3 * every):
                return Trip("stall", f"the {name} has not responded for {quiet:.0f} s")
        return None

    def check(self, cpu_seconds: float, footprint: int, now: float | None = None) -> Trip | None:
        """Take one reading of spike-log's own usage; returns a Trip when it must stop."""
        now = self.clock() if now is None else now
        if footprint > MEMORY_LIMIT_MB * MB:
            return Trip("memory", f"it used {footprint / MB:.0f} MB of memory (limit {MEMORY_LIMIT_MB} MB)")
        self._cpu.append((now, cpu_seconds))
        while len(self._cpu) > 2 and now - self._cpu[1][0] >= CPU_WINDOW_SECONDS:
            self._cpu.popleft()
        (t0, c0), (t1, c1) = self._cpu[0], self._cpu[-1]
        if t1 - t0 < CPU_WINDOW_SECONDS:
            return None
        pct = self.cpu_percent = (c1 - c0) / (t1 - t0) * 100
        if pct > CPU_LIMIT_PERCENT:
            self._calm_since = None
            if self.slowdown >= MAX_SLOWDOWN:
                return Trip("cpu", f"it used {pct:.1f}% CPU even when sampling {MAX_SLOWDOWN}× less often "
                                   f"(limit {CPU_LIMIT_PERCENT:g}%)")
            self.slowdown *= 2
            self._restart_window(now, cpu_seconds)
            log.warning("spike-log used %.1f%% CPU over the last minute (limit %g%%); sampling %d× less often",
                        pct, CPU_LIMIT_PERCENT, self.slowdown)
        elif pct < CPU_LIMIT_PERCENT / 2 and self.slowdown > 1:
            if self._calm_since is None:
                self._calm_since = now
            elif now - self._calm_since >= CALM_SECONDS:
                self.slowdown //= 2
                self._calm_since = None
                self._restart_window(now, cpu_seconds)
                log.info("spike-log is light again; sampling %d× less often than set", self.slowdown)
        else:
            self._calm_since = None
        return None

    def _restart_window(self, now: float, cpu_seconds: float) -> None:
        self._cpu.clear()
        self._cpu.append((now, cpu_seconds))


class Watchdog(threading.Thread):
    """Every WATCH_EVERY_SECONDS: ping the menu bar's thread (if any) and look for a stalled thread."""

    def __init__(self, guard: Guard, on_trip: Callable[[Trip], None],
                 ping: Callable[[], None] | None = None, every: float = WATCH_EVERY_SECONDS) -> None:
        super().__init__(name="spike-log-watchdog", daemon=True)
        self.guard, self.on_trip, self.ping, self.every = guard, on_trip, ping, every
        self.stop_event = threading.Event()

    def run(self) -> None:
        while not self.stop_event.wait(self.every):
            if self.ping is not None:
                with contextlib.suppress(Exception):
                    self.ping()
            trip = self.guard.stalled()
            if trip is not None:
                dump_threads()
                self.on_trip(trip)
                return


def trips_file():
    return paths.data_dir() / "guard.json"


def dump_threads() -> None:
    """Write every thread's stack to the log folder, to see where a stall was."""
    try:
        paths.log_dir().mkdir(parents=True, exist_ok=True)
        with open(paths.log_dir() / "stall-threads.txt", "w") as fh:
            fh.write(time.strftime("%Y-%m-%d %H:%M:%S\n"))
            fh.flush()
            faulthandler.dump_traceback(fh, all_threads=True)
    except OSError as exc:
        log.error("Could not write the threads' stacks: %s", exc)


def load_trips() -> list[Trip]:
    try:
        raw = json.loads(trips_file().read_text())
        return [Trip(t["reason"], t["detail"], float(t["ts"])) for t in raw.get("trips", [])]
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return []


def record_trip(trip: Trip, now: float | None = None) -> bool:
    """Save the trip; True if spike-log may start again, False after STOPS_PER_HOUR in an hour (D-047)."""
    trip.ts = time.time() if now is None else now
    trips = [*load_trips(), trip][-KEEP_TRIPS:]
    with contextlib.suppress(OSError):
        trips_file().parent.mkdir(parents=True, exist_ok=True)
        trips_file().write_text(json.dumps({"trips": [asdict(t) for t in trips]}))
    return sum(1 for t in trips if trip.ts - t.ts < 3600) < STOPS_PER_HOUR


def last_trip_line(now: float | None = None, within: float = 7 * 86400) -> str | None:
    """'Stopped itself: <when>, <why>' for a trip in the last `within` seconds, else None."""
    trips = load_trips()
    if not trips or (time.time() if now is None else now) - trips[-1].ts > within:
        return None
    t = trips[-1]
    return f"Stopped itself: {time.strftime('%a %d %b %H:%M', time.localtime(t.ts))}, {t.detail}"
