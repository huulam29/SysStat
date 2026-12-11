"""Configuration: dataclasses with defaults, TOML load/save, and mtime-based reload."""
from __future__ import annotations

import logging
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


@dataclass
class Alerts:
    notifications: bool = True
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


def _merge(dc_obj, data: dict):
    """Overlay `data` onto dataclass instance `dc_obj`, ignoring unknown keys and bad types."""
    for f in fields(dc_obj):
        if f.name not in data:
            continue
        cur = getattr(dc_obj, f.name)
        val = data[f.name]
        if hasattr(cur, "__dataclass_fields__"):
            if isinstance(val, dict):
                _merge(cur, val)
        elif isinstance(cur, bool):
            if isinstance(val, bool):
                setattr(dc_obj, f.name, val)
        elif isinstance(cur, (int, float)) and isinstance(val, (int, float)) and not isinstance(val, bool):
            setattr(dc_obj, f.name, val)
    return dc_obj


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
