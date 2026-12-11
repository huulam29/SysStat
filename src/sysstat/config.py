"""Configuration: dataclasses with defaults, TOML load/save, and mtime-based reload."""
from __future__ import annotations

import logging
import math
import tomllib
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path

import tomli_w

from . import paths

log = logging.getLogger(__name__)


@dataclass
class Rule:
    """One alert rule: value > threshold sustained for `duration` seconds."""

    enabled: bool = True
    threshold: float = 0.0
    duration: int = 30  # seconds the value must stay above the threshold
    cooldown: int = 600  # seconds before the same rule/scope may alert again


@dataclass
class Sampling:
    live_interval: int = 5  # seconds between samples (menu bar + alerts)
    history_interval: int = 30  # seconds between history rows
    retention_days: int = 7
    top_n: int = 5  # apps stored per history tick, per kind (cpu / mem)
    # Per-app history: every app at or above either limit is recorded each history tick.
    app_min_cpu: float = 0.5  # % of one core
    app_min_mem_mb: int = 50
    # Read other users' processes (WindowServer, Spotlight, Time Machine...) through the setuid /bin/ps.
    system_processes: bool = True


@dataclass
class Alerts:
    notifications: bool = True
    keep_on_screen: bool = True  # menu bar app: show alerts as cards that stay until dismissed
    cpu: Rule = field(default_factory=lambda: Rule(threshold=85, duration=30))
    memory: Rule = field(default_factory=lambda: Rule(threshold=90, duration=30))
    memory_pressure_critical: bool = True  # also alert when macOS reports critical pressure
    disk_free: Rule = field(default_factory=lambda: Rule(threshold=10, duration=0, cooldown=3600))
    app_cpu: Rule = field(default_factory=lambda: Rule(threshold=80, duration=120))
    app_memory_gb: Rule = field(default_factory=lambda: Rule(threshold=4, duration=30))


@dataclass
class Config:
    sampling: Sampling = field(default_factory=Sampling)
    alerts: Alerts = field(default_factory=Alerts)

    def to_dict(self) -> dict:
        return asdict(self)


RULE_NAMES = ("cpu", "memory", "disk_free", "app_cpu", "app_memory_gb")


# Accepted range and type of every number, by path. A value outside its range (or NaN, or a
# fraction where a whole number is needed) is ignored and the default kept, with a log line: the
# daemon reloads this file as soon as it is saved, so a typo must not stop or overload it.
LIMITS: dict[str, tuple[float, float, type]] = {
    "sampling.live_interval": (1, 3600, int),
    "sampling.history_interval": (5, 86400, int),
    "sampling.retention_days": (1, 366, int),
    "sampling.top_n": (1, 50, int),
    "sampling.app_min_cpu": (0, 10_000, float),
    "sampling.app_min_mem_mb": (0, 1_000_000, int),
    "alerts.cpu.threshold": (0, 100, float),
    "alerts.memory.threshold": (0, 100, float),
    "alerts.disk_free.threshold": (0, 100, float),
    "alerts.app_cpu.threshold": (0, 100_000, float),
    "alerts.app_memory_gb.threshold": (0, 100_000, float),
    "duration": (0, 86400, int),
    "cooldown": (0, 30 * 86400, int),
}

LABELS = {
    "live_interval": "Live sample interval", "history_interval": "History interval",
    "retention_days": "Keep history (days)", "top_n": "Apps stored per record",
    "app_min_cpu": "App history CPU limit", "app_min_mem_mb": "App history memory limit",
    "threshold": "threshold", "duration": "'For (s)'", "cooldown": "cooldown",
}


def check(path: str, val) -> tuple[object, str | None]:
    """Validate one number. Returns (value converted to the right type, None) or (None, reason)."""
    lim = LIMITS.get(path) or LIMITS.get(path.rsplit(".", 1)[-1])
    if lim is None:
        return val, None
    lo, hi, kind = lim
    if isinstance(val, bool) or not isinstance(val, (int, float)) or not math.isfinite(val):
        return None, "is not a number"
    if kind is int:
        if val != int(val):
            return None, "must be a whole number"
        val = int(val)
    else:
        val = float(val)
    if not lo <= val <= hi:
        return None, f"must be between {lo:g} and {hi:g}"
    return val, None


def _merge(dc_obj, data: dict, prefix: str = ""):
    """Overlay `data` onto dataclass instance `dc_obj`, ignoring unknown keys, bad types and
    out-of-range numbers (each logged)."""
    for f in fields(dc_obj):
        if f.name not in data:
            continue
        cur = getattr(dc_obj, f.name)
        val = data[f.name]
        path = f"{prefix}{f.name}"
        if hasattr(cur, "__dataclass_fields__"):
            if isinstance(val, dict):
                _merge(cur, val, path + ".")
        elif isinstance(cur, bool):
            if isinstance(val, bool):
                setattr(dc_obj, f.name, val)
            else:
                log.warning("Config %s = %r ignored: must be true or false", path, val)
        elif isinstance(cur, (int, float)):
            ok, why = check(path, val)
            if why is None:
                setattr(dc_obj, f.name, ok)
            else:
                log.warning("Config %s = %r ignored (%s); using %r", path, val, why, cur)
    return dc_obj


def errors(cfg: "Config") -> list[str]:
    """Problems with a config built in code (the Settings tab), as readable messages."""
    out = []

    def walk(obj, prefix):
        for f in fields(obj):
            v = getattr(obj, f.name)
            path = f"{prefix}{f.name}"
            if hasattr(v, "__dataclass_fields__"):
                walk(v, path + ".")
            elif isinstance(v, (int, float)) and not isinstance(v, bool):
                _, why = check(path, v)
                if why:
                    parts = path.split(".")
                    what = LABELS.get(parts[-1], parts[-1])
                    if parts[0] == "alerts" and len(parts) == 3:
                        what = f"{parts[1]} rule {what}"
                    out.append(f"{what} {why}")

    walk(cfg, "")
    return out


def load(path: Path | None = None) -> Config:
    path = path or paths.config_file()
    cfg = Config()
    if path.exists():
        try:
            with path.open("rb") as fh:
                _merge(cfg, tomllib.load(fh))
        except (tomllib.TOMLDecodeError, OSError) as exc:
            log.error("Could not read %s, using defaults: %s", path, exc)
    return cfg


def save(cfg: Config, path: Path | None = None) -> None:
    path = path or paths.config_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_bytes(tomli_w.dumps(cfg.to_dict()).encode())
    tmp.replace(path)


def ensure_exists(path: Path | None = None) -> Path:
    path = path or paths.config_file()
    if not path.exists():
        save(Config(), path)
    return path


class Watcher:
    """Reloads the config when the file's mtime changes."""

    def __init__(self, path: Path | None = None):
        self.path = path or paths.config_file()
        self._mtime = self._stat()
        self.config = load(self.path)

    def _stat(self) -> float:
        try:
            return self.path.stat().st_mtime
        except OSError:
            return 0.0

    def poll(self) -> bool:
        m = self._stat()
        if m != self._mtime:
            self._mtime = m
            self.config = load(self.path)
            log.info("Config reloaded from %s", self.path)
            return True
        return False
