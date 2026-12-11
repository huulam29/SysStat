"""CPU and memory used by one process (spike-log's own), averaged over a sliding window."""
from __future__ import annotations

import time
from collections import deque

import psutil

from . import procinfo

WINDOW_SECONDS = 60.0
MIN_SPAN_SECONDS = 10.0


class ProcUsage:
    def __init__(self, pid: int | None = None, window: float = WINDOW_SECONDS,
                 min_span: float = MIN_SPAN_SECONDS) -> None:
        self.proc = psutil.Process(pid)
        self.window = window
        self.min_span = min_span
        self._samples: deque[tuple[float, float]] = deque()
        self.rss = 0
        self.update()

    def update(self) -> bool:
        """Take a reading. Returns False if the process has gone."""
        try:
            with self.proc.oneshot():
                t = self.proc.cpu_times()
                rss = self.proc.memory_info().rss
        except (psutil.Error, OSError):
            return False
        self.rss = procinfo.footprint(self.proc.pid) or rss
        now = time.monotonic()
        self._samples.append((now, t.user + t.system))
        while len(self._samples) > 2 and now - self._samples[1][0] >= self.window:
            self._samples.popleft()
        return True

    @property
    def cpu_percent(self) -> float | None:
        """Average CPU % of one core over the window; None until min_span seconds are covered."""
        if len(self._samples) < 2:
            return None
        (t0, c0), (t1, c1) = self._samples[0], self._samples[-1]
        if t1 - t0 < self.min_span:
            return None
        return (c1 - c0) / (t1 - t0) * 100

    @property
    def lifetime_cpu_percent(self) -> float:
        """Average CPU % of one core since the process started."""
        try:
            t = self.proc.cpu_times()
            up = time.time() - self.proc.create_time()
        except (psutil.Error, OSError):
            return 0.0
        return (t.user + t.system) / up * 100 if up > 0 else 0.0

    def summary(self) -> str:
        cpu = self.cpu_percent
        cpu_s = "--" if cpu is None else f"{cpu:.1f}%"
        return f"{cpu_s} CPU, {self.rss / 1024**2:.0f} MB"
