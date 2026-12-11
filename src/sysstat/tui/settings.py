"""Settings tab: edit config.toml. The collector reloads the file on its next tick."""
from __future__ import annotations

from textual.app import ComposeResult
from textual.containers import Grid, Horizontal, VerticalScroll
from textual.widgets import Button, Input, Label, Static, Switch

from .. import config as config_mod
from .. import paths
from ..alerts import RULE_LABELS
from ..config import RULE_NAMES

UNITS = {"cpu": "% total", "memory": "% used", "disk_free": "% free (below)", "app_cpu": "% of one core",
         "app_memory_gb": "GB"}


class SettingsView(VerticalScroll):
    DEFAULT_CSS = """
    SettingsView { padding: 0 2; }
    .section { margin-top: 1; text-style: bold; color: $accent; }
    .rules { grid-size: 6; grid-columns: 16 10 14 14 14 1fr; grid-rows: 3; height: auto; }
    .rules Label { padding: 1 0 0 0; }
    .rules .head { text-style: bold; color: $text-muted; }
    .opts { grid-size: 2; grid-columns: 44 20; grid-rows: 3; height: auto; }
    .opts Label { padding: 1 0 0 0; }
    #settings-actions { height: auto; margin: 1 0; }
    #settings-msg { padding: 1 2; }
    """

    def __init__(self) -> None:
        super().__init__()
        self._mtime = self._file_mtime()

    @staticmethod
    def _file_mtime() -> float:
        try:
            return paths.config_file().stat().st_mtime
        except OSError:
            return 0.0

    def on_shown(self) -> None:
        # The file may have been edited by hand (menu bar > Edit config file) since the fields were
        # filled: show what is on disk, so Save doesn't write stale values over those edits.
        m = self._file_mtime()
        if m != self._mtime:
            self._mtime = m
            self._reset_fields(config_mod.load())

    def compose(self) -> ComposeResult:
        cfg = config_mod.load()
        yield Static(f"Config file: {paths.config_file()}", classes="section")
        yield Label("Alert rules: alert when the value stays past the threshold for 'For (s)', "
                    "then stay quiet for 'Cooldown (s)'.")
        with Grid(classes="rules"):
            for h in ("Rule", "Enabled", "Threshold", "For (s)", "Cooldown (s)", "Unit"):
                yield Label(h, classes="head")
            for name in RULE_NAMES:
                r = getattr(cfg.alerts, name)
                yield Label(RULE_LABELS[name])
                yield Switch(value=r.enabled, id=f"{name}-enabled")
                yield Input(f"{r.threshold:g}", type="number", id=f"{name}-threshold")
                yield Input(str(r.duration), type="integer", id=f"{name}-duration")
                yield Input(str(r.cooldown), type="integer", id=f"{name}-cooldown")
                yield Label(UNITS[name])
        yield Static("Options", classes="section")
        with Grid(classes="opts"):
            yield Label("Show alerts (off: only record them)")
            yield Switch(value=cfg.alerts.notifications, id="notifications")
            yield Label("Keep alerts on screen until dismissed")
            yield Switch(value=cfg.alerts.keep_on_screen, id="keep_on_screen")
            yield Label("Also alert on critical memory pressure")
            yield Switch(value=cfg.alerts.memory_pressure_critical, id="pressure")
            yield Label("Also measure system processes")
            yield Switch(value=cfg.sampling.system_processes, id="system_processes")
            yield Label("Live sample interval (s)")
            yield Input(str(cfg.sampling.live_interval), type="integer", id="live_interval")
            yield Label("History interval (s)")
            yield Input(str(cfg.sampling.history_interval), type="integer", id="history_interval")
            yield Label("Keep history (days)")
            yield Input(str(cfg.sampling.retention_days), type="integer", id="retention_days")
            yield Label("Apps stored per record")
            yield Input(str(cfg.sampling.top_n), type="integer", id="top_n")
            yield Label("App history: record apps above CPU (%)")
            yield Input(f"{cfg.sampling.app_min_cpu:g}", type="number", id="app_min_cpu")
            yield Label("App history: or above memory (MB)")
            yield Input(str(cfg.sampling.app_min_mem_mb), type="integer", id="app_min_mem_mb")
        with Horizontal(id="settings-actions"):
            yield Button("Save", variant="primary", id="save")
            yield Button("Reset to defaults", id="defaults")
            yield Static(id="settings-msg")

    def _num(self, wid: str, label: str):
        raw = self.query_one(f"#{wid}", Input).value.strip()
        try:
            return float(raw)  # range and whole-number checks: config_mod.errors() below
        except ValueError:
            raise ValueError(f"{label}: '{raw}' is not a number") from None

    def on_button_pressed(self, event: Button.Pressed) -> None:
        msg = self.query_one("#settings-msg", Static)
        if event.button.id == "defaults":
            config_mod.save(config_mod.Config())
            self._mtime = self._file_mtime()
            msg.update("[green]Defaults saved.[/]")
            self._reset_fields(config_mod.Config())
            return
        if event.button.id != "save":
            return
        cfg = config_mod.load()
        try:
            for name in RULE_NAMES:
                r = getattr(cfg.alerts, name)
                r.enabled = self.query_one(f"#{name}-enabled", Switch).value
                label = RULE_LABELS[name]
                r.threshold = self._num(f"{name}-threshold", f"{label} threshold")
                r.duration = self._num(f"{name}-duration", f"{label} 'For (s)'")
                r.cooldown = self._num(f"{name}-cooldown", f"{label} cooldown")
            cfg.alerts.notifications = self.query_one("#notifications", Switch).value
            cfg.alerts.keep_on_screen = self.query_one("#keep_on_screen", Switch).value
            cfg.alerts.memory_pressure_critical = self.query_one("#pressure", Switch).value
            cfg.sampling.system_processes = self.query_one("#system_processes", Switch).value
            for key in ("live_interval", "history_interval", "retention_days", "top_n", "app_min_cpu",
                        "app_min_mem_mb"):
                setattr(cfg.sampling, key, self._num(key, config_mod.LABELS[key]))
            problems = config_mod.errors(cfg)
            if problems:
                raise ValueError("; ".join(problems))
        except ValueError as exc:
            msg.update(f"[red]Not saved. {exc}[/]")
            return
        # Store whole numbers as integers in the file.
        for name in RULE_NAMES:
            r = getattr(cfg.alerts, name)
            r.duration, r.cooldown = int(r.duration), int(r.cooldown)
        for key in ("live_interval", "history_interval", "retention_days", "top_n", "app_min_mem_mb"):
            setattr(cfg.sampling, key, int(getattr(cfg.sampling, key)))
        config_mod.save(cfg)
        self._mtime = self._file_mtime()
        msg.update("[green]Saved.[/] The collector applies it within one sample.")

    def _reset_fields(self, cfg: config_mod.Config) -> None:
        for name in RULE_NAMES:
            r = getattr(cfg.alerts, name)
            self.query_one(f"#{name}-enabled", Switch).value = r.enabled
            self.query_one(f"#{name}-threshold", Input).value = f"{r.threshold:g}"
            self.query_one(f"#{name}-duration", Input).value = str(r.duration)
            self.query_one(f"#{name}-cooldown", Input).value = str(r.cooldown)
        self.query_one("#notifications", Switch).value = cfg.alerts.notifications
        self.query_one("#pressure", Switch).value = cfg.alerts.memory_pressure_critical
        self.query_one("#keep_on_screen", Switch).value = cfg.alerts.keep_on_screen
        self.query_one("#system_processes", Switch).value = cfg.sampling.system_processes
        for k in ("live_interval", "history_interval", "retention_days", "top_n", "app_min_mem_mb"):
            self.query_one(f"#{k}", Input).value = str(getattr(cfg.sampling, k))
        self.query_one("#app_min_cpu", Input).value = f"{cfg.sampling.app_min_cpu:g}"
