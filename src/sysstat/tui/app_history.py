"""Full-screen history of one app, opened with Enter on an app row in the Live or History tab."""
from __future__ import annotations

import time

from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal
from textual.screen import Screen
from textual.widgets import Button, DataTable, Footer, Select, Static
from textual_plotext import PlotextPlot

from ..alerts import RULE_LABELS
from ..config import load as load_config
from ..store import Store
from .common import fmt_bytes, fmt_duration, fmt_ts, refill

RANGES = [("Last hour", 3600), ("Last 6 hours", 6 * 3600), ("Last 24 hours", 86400),
          ("Last 3 days", 3 * 86400), ("Last 7 days", 7 * 86400)]
MAX_POINTS = 400


def _buckets(series: list[tuple[float, float, int]], n: int):
    """Split into at most n buckets: (ts, max cpu, max rss or None if the app was idle in the whole bucket)."""
    if not series:
        return []
    size = max(1.0, len(series) / n)
    out = []
    i = 0.0
    while int(i) < len(series):
        chunk = series[int(i): int(i + size)] or series[-1:]
        rss = max(r for _, _, r in chunk)
        out.append((chunk[-1][0], max(c for _, c, _ in chunk), rss or None))
        i += size
    return out


class AppHistoryScreen(Screen):
    BINDINGS = [Binding("escape", "app.pop_screen", "Back"), Binding("q", "app.pop_screen", "Back", show=False),
                Binding("k", "kill_app", "Kill app")]

    DEFAULT_CSS = """
    AppHistoryScreen { padding: 0 1; }
    #ah-head { height: auto; }
    #ah-title { width: 1fr; height: auto; padding: 1 1 0 1; }
    #ah-kill { margin: 1 1 0 0; min-width: 14; }
    #ah-bar { height: auto; }
    #ah-range { width: 24; }
    #ah-summary { width: 1fr; padding: 0 2; height: auto; }
    #ah-chart { height: 1fr; min-height: 12; border: round $primary; }
    #ah-spikes { height: 12; border: round $primary; }
    """

    def __init__(self, store: Store, app_name: str, range_sec: int = 86400) -> None:
        super().__init__()
        self.store = store
        self.app_name = app_name
        self.range = range_sec if range_sec in {r for _, r in RANGES} else 86400

    def compose(self) -> ComposeResult:
        with Horizontal(id="ah-head"):
            yield Static(f"[b]{self.app_name}[/]  [dim]history of this app only. Esc to go back.[/]", id="ah-title")
            kill = Button("Kill app", id="ah-kill", variant="error")
            kill.can_focus = False  # click it or press k; a stray Enter must not open the kill dialog
            yield kill
        with Horizontal(id="ah-bar"):
            yield Select(RANGES, value=self.range, allow_blank=False, id="ah-range")
            yield Static(id="ah-summary")
        yield PlotextPlot(id="ah-chart")
        yield DataTable(id="ah-spikes", cursor_type="row", zebra_stripes=True)
        yield Footer()

    def action_kill_app(self) -> None:
        self.app.open_quit_dialog(self.app_name)

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "ah-kill":
            event.stop()
            self.action_kill_app()

    def on_mount(self) -> None:
        self.query_one("#ah-spikes", DataTable).add_columns(
            "Started", "Duration", "Rule", "Scope", "Peak", f"{self.app_name} at the peak")
        self.load()
        self.set_interval(30, self.load)

    def on_select_changed(self, event: Select.Changed) -> None:
        if event.select.id == "ah-range" and isinstance(event.value, int):
            self.range = event.value
            self.load()

    def load(self) -> None:
        since = time.time() - self.range
        series = self.store.app_series(self.app_name, since)
        self._summary(series)
        self._chart(series)
        self._spikes(since)

    def _summary(self, series) -> None:
        cfg = load_config().sampling
        out = self.query_one("#ah-summary", Static)
        seen = [(t, c, r) for t, c, r in series if r]
        if not seen:
            out.update(f"[yellow]No recorded activity in this range.[/] Apps are recorded when they use at least "
                       f"{cfg.app_min_cpu:g}% CPU or {cfg.app_min_mem_mb} MB of memory, or are in the top "
                       f"{cfg.top_n}.")
            return
        pc = max(series, key=lambda x: x[1])
        pm = max(seen, key=lambda x: x[2])
        avg_cpu = sum(c for _, c, _ in series) / len(series)
        active = len(seen) / len(series) * 100
        out.update(
            f"CPU  average [b]{avg_cpu:.1f}%[/], peak [b]{pc[1]:.1f}%[/] at {fmt_ts(pc[0])}\n"
            f"Memory  peak [b]{fmt_bytes(pm[2])}[/] at {fmt_ts(pm[0])}, "
            f"average {fmt_bytes(sum(r for _, _, r in seen) / len(seen))} while active\n"
            f"[dim]Active in {active:.0f}% of {len(series)} records. Below {cfg.app_min_cpu:g}% CPU and "
            f"{cfg.app_min_mem_mb} MB it counts as idle (0) or not running. CPU is % of one core.[/]"
        )

    def _chart(self, series) -> None:
        chart = self.query_one("#ah-chart", PlotextPlot)
        plt = chart.plt
        plt.clear_data()
        plt.clear_figure()
        pts = _buckets(series, MAX_POINTS)
        if not pts:
            plt.title("No history in this range")
            chart.refresh()
            return
        xs = [p[0] for p in pts]
        plt.plot(xs, [p[1] for p in pts], label="CPU % (peak per point)", color="cyan")
        mem = [(p[0], p[2] / 1024**2) for p in pts if p[2]]
        if mem:
            plt.plot([m[0] for m in mem], [m[1] for m in mem], label="Memory MB (right)", color="magenta",
                     yside="right")
        fmt = "%H:%M" if self.range <= 86400 else "%a %H:%M"
        ticks = [xs[0] + (xs[-1] - xs[0]) * i / 5 for i in range(6)] if len(xs) > 1 else xs
        plt.xticks(ticks, [time.strftime(fmt, time.localtime(t)) for t in ticks])
        plt.ylim(0, max(1.0, max(p[1] for p in pts) * 1.15))
        plt.title(self.app_name)
        chart.refresh()

    def _spikes(self, since: float) -> None:
        table = self.query_one("#ah-spikes", DataTable)
        rows = []
        spikes = self.store.app_spikes(self.app_name, since)
        now = time.time()
        for sp in spikes:
            end = sp.end_ts if sp.end_ts is not None else now
            mine = next((a for a in sp.top_apps if a.get("app") == self.app_name), None)
            share = f"{mine['cpu']:.0f}% CPU, {fmt_bytes(mine['rss'])}" if mine else ""
            if sp.rule == "disk_free":
                peak = f"{sp.peak:.0f}% free"
            elif sp.rule == "app_memory_gb":
                peak = f"{sp.peak:.1f} GB"
            else:
                peak = f"{sp.peak:.0f}%"
            rows.append((str(sp.id), (fmt_ts(sp.start_ts), fmt_duration(end - sp.start_ts),
                                      RULE_LABELS.get(sp.rule, sp.rule), sp.scope, peak, share)))
        refill(table, rows)
        table.border_title = f"Spikes involving {self.app_name}: {len(spikes)}"
