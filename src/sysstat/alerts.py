"""Alert engine: sustained-threshold rules with cooldown, plus spike tracking.

Pure logic: `Engine.evaluate()` takes a snapshot and returns what happened. The daemon turns
the results into notifications and database rows.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from . import mempressure
from .collector import OTHER_APPS, Snapshot
from .config import Config, Rule

GB = 1024**3
# A spike ends only after the value has stayed below the threshold this long, so a single dip
# doesn't split one episode into many spikes (and alerts).
CLEAR_AFTER = 10.0
# A gap this many sample intervals long between evaluations means the Mac slept (or the process was
# stopped): open spikes end at the last sample before the gap instead of stretching across it.
GAP_INTERVALS = 3
MIN_GAP = 60.0


@dataclass
class Check:
    rule: str  # rule key, e.g. "cpu", "app_cpu"
    scope: str  # "system", a disk label or an app name
    value: float
    threshold: float
    breached: bool
    cfg: Rule
    title: str
    message: str
    top_apps: list[dict]


@dataclass
class Alert:
    ts: float
    rule: str
    scope: str
    value: float
    threshold: float
    title: str
    message: str


@dataclass
class SpikeEvent:
    action: str  # "open" | "update" | "close"
    rule: str
    scope: str
    ts: float
    value: float = 0.0
    top_apps: list[dict] | None = None
    new_peak: bool = False


@dataclass
class _State:
    first_breach: float | None = None
    last_alert: float = float("-inf")
    spike_open: bool = False
    peak: float = 0.0
    first_clear: float | None = None  # first sample below the threshold while a spike is open


@dataclass
class Result:
    alerts: list[Alert] = field(default_factory=list)
    spikes: list[SpikeEvent] = field(default_factory=list)


def _apps(apps, kind: str) -> list[dict]:
    return [{"app": a.name, "cpu": round(a.cpu, 1), "rss": a.rss, "kind": kind} for a in apps]


def build_checks(snap: Snapshot, cfg: Config) -> list[Check]:
    a = cfg.alerts
    checks: list[Check] = []
    top_cpu = _apps(snap.top_cpu(5), "cpu")
    top_mem = _apps(snap.top_mem(5), "mem")
    lead_cpu = f"Top: {top_cpu[0]['app']} {top_cpu[0]['cpu']:.0f}%" if top_cpu else ""
    lead_mem = f"Top: {top_mem[0]['app']} {top_mem[0]['rss'] / GB:.1f} GB" if top_mem else ""

    if a.cpu.enabled:
        checks.append(Check("cpu", "system", snap.cpu, a.cpu.threshold, snap.cpu > a.cpu.threshold, a.cpu,
                            "High CPU", f"CPU {snap.cpu:.0f}% (limit {a.cpu.threshold:g}%). {lead_cpu}", top_cpu))
    if a.memory.enabled:
        critical = a.memory_pressure_critical and snap.pressure == mempressure.CRITICAL
        breached = snap.mem_percent > a.memory.threshold or critical
        why = "memory pressure critical" if critical and snap.mem_percent <= a.memory.threshold else (
            f"{snap.mem_percent:.0f}% used (limit {a.memory.threshold:g}%)")
        checks.append(Check("memory", "system", snap.mem_percent, a.memory.threshold, breached, a.memory,
                            "High memory", f"Memory {why}. {lead_mem}", top_mem))
    if a.disk_free.enabled:
        for d in snap.disks:
            checks.append(Check("disk_free", d.label, d.percent_free, a.disk_free.threshold,
                                d.percent_free < a.disk_free.threshold, a.disk_free, "Low disk space",
                                f"{d.label}: {d.percent_free:.0f}% free ({d.free / GB:.1f} GB, "
                                f"limit {a.disk_free.threshold:g}%)",
                                []))
    if a.app_cpu.enabled:
        for app in snap.apps:
            if app.cpu > a.app_cpu.threshold and app.name not in OTHER_APPS:
                checks.append(Check("app_cpu", app.name, app.cpu, a.app_cpu.threshold, True, a.app_cpu,
                                    f"{app.name} is using a lot of CPU",
                                    f"{app.name}: {app.cpu:.0f}% CPU (limit {a.app_cpu.threshold:g}%)",
                                    _apps([app], "cpu")))
    if a.app_memory_gb.enabled:
        for app in snap.apps:
            if app.name in OTHER_APPS:
                continue
            gb = app.rss / GB
            if gb > a.app_memory_gb.threshold:
                checks.append(Check("app_memory_gb", app.name, gb, a.app_memory_gb.threshold, True, a.app_memory_gb,
                                    f"{app.name} is using a lot of memory",
                                    f"{app.name}: {gb:.1f} GB (limit {a.app_memory_gb.threshold:g} GB)",
                                    _apps([app], "mem")))
    return checks


RULE_LABELS = {
    "cpu": "CPU",
    "memory": "Memory",
    "disk_free": "Disk free",
    "app_cpu": "App CPU",
    "app_memory_gb": "App memory",
}


class Engine:
    def __init__(self) -> None:
        self._state: dict[tuple[str, str], _State] = {}
        self.paused_until: float = 0.0  # float("inf") = paused until resumed
        self._last: float | None = None

    def paused(self, now: float) -> bool:
        return now < self.paused_until

    def evaluate(self, snap: Snapshot, cfg: Config, now: float | None = None) -> Result:
        now = snap.ts if now is None else now
        res = Result()
        gap = max(MIN_GAP, GAP_INTERVALS * cfg.sampling.live_interval)
        if self._last is not None and now - self._last > gap:
            self._end_all(self._last, res)  # asleep: nothing was measured in between
        self._last = now
        seen: set[tuple[str, str]] = set()
        for c in build_checks(snap, cfg):
            key = (c.rule, c.scope)
            seen.add(key)
            st = self._state.setdefault(key, _State())
            if not c.breached:
                self._below(key, st, now, res)
                continue
            st.first_clear = None
            if st.first_breach is None:
                st.first_breach = now
            if now - st.first_breach < c.cfg.duration:
                continue
            # Sustained breach.
            if not st.spike_open:
                st.spike_open, st.peak = True, c.value
                res.spikes.append(SpikeEvent("open", c.rule, c.scope, st.first_breach, c.value, c.top_apps, True))
            else:
                peak = c.value > st.peak
                if peak:
                    st.peak = c.value
                res.spikes.append(SpikeEvent("update", c.rule, c.scope, now, c.value,
                                             c.top_apps if peak else None, peak))
            if now - st.last_alert >= c.cfg.cooldown and not self.paused(now) and cfg.alerts.notifications:
                st.last_alert = now
                res.alerts.append(Alert(now, c.rule, c.scope, c.value, c.threshold, c.title, c.message))
        # Scopes with no check this tick (app quit, rule disabled, below the per-app filter) are below.
        for key in [k for k in self._state if k not in seen]:
            self._below(key, self._state[key], now, res)
        return res

    def _below(self, key, st: _State, now: float, res: Result) -> None:
        if st.spike_open:
            if st.first_clear is None:
                st.first_clear = now
            if now - st.first_clear < CLEAR_AFTER:
                return  # may be a dip: keep the spike open a little longer
            self._clear(key, st, st.first_clear, res)
        else:
            self._clear(key, st, now, res)

    def _end_all(self, at: float, res: Result) -> None:
        for key, st in list(self._state.items()):
            self._clear(key, st, st.first_clear or at, res)

    def _clear(self, key, st: _State, end: float, res: Result) -> None:
        if st.spike_open:
            res.spikes.append(SpikeEvent("close", key[0], key[1], end))
        st.first_breach, st.spike_open, st.peak, st.first_clear = None, False, 0.0, None
        # Keep last_alert so cooldown survives a brief dip; drop idle per-app entries to bound memory.
        if key[0].startswith("app_") and end - st.last_alert > 86400:
            self._state.pop(key, None)
