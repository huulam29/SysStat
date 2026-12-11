"""History tab: CPU/memory charts for 1h/24h/7d, spike events, per-app ranking, and a time cursor
that shows which apps were on top at any recorded moment."""
from __future__ import annotations

import time

from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.widgets import DataTable, Select, Static, TabbedContent, TabPane
from textual_plotext import PlotextPlot

from ..alerts import RULE_LABELS
from ..store import Spike, Store
from .common import fmt_bytes, fmt_duration, fmt_ts, refill

RANGES = [("Last hour", 3600), ("Last 24 hours", 86400), ("Last 7 days", 7 * 86400)]
MAX_POINTS = 400


class Chart(PlotextPlot):
    """Plot with a movable time cursor (left/right, shift for bigger steps)."""

    can_focus = True
    BINDINGS = [
        Binding("left", "move(-1)", "Earlier", show=False),
        Binding("right", "move(1)", "Later", show=False),
        Binding("shift+left", "move(-10)", "Earlier x10", show=False),
        Binding("shift+right", "move(10)", "Later x10", show=False),
    ]

    def action_move(self, step: int) -> None:
        self.parent_view.move_cursor(step)

    @property
    def parent_view(self) -> HistoryView:
        return next(a for a in self.ancestors if isinstance(a, HistoryView))


def _bucket_max(rows, n: int, cols: tuple[str, ...]) -> list[tuple]:
    """(ts, *cols) with at most n points; each point is the max of its bucket so spikes stay visible.

    A point's ts is that of the row with the bucket's highest first column (CPU), so looking up
    "apps at this point" finds the apps of the peak that is drawn, not of a quiet row next to it."""
    if len(rows) <= n:
        return [(r["ts"], *(r[c] for c in cols)) for r in rows]
    size = len(rows) / n
    out = []
    for i in range(n):
        chunk = rows[int(i * size): int((i + 1) * size)] or rows[-1:]
        peak = max(chunk, key=lambda r: r[cols[0]])
        out.append((peak["ts"], *(max(r[c] for r in chunk) for c in cols)))
    return out


def _apps_text(apps: list[dict]) -> str:
    cpu = [a for a in apps if a.get("kind") == "cpu"]
    mem = [a for a in apps if a.get("kind") == "mem"]
    lines = []
    if cpu:
        lines.append("[b]Top CPU[/]")
        lines += [f"  {a['app'][:28]:28} {a['cpu']:6.1f}%" for a in cpu]
    if mem:
        lines.append("[b]Top memory[/]")
        lines += [f"  {a['app'][:28]:28} {fmt_bytes(a['rss']):>8}" for a in mem]
    return "\n".join(lines) or "No app data recorded."


class HistoryView(Vertical):
    BINDINGS = [Binding("r", "reload", "Reload")]

    DEFAULT_CSS = """
    HistoryView { padding: 0 1; }
    #hist-top { height: 6; }
    #hist-range { width: 24; }
    #hist-status { width: 1fr; padding: 0 2; color: $text-muted; }
    #hist-chart { height: 14; border: round $primary; }
    #hist-chart:focus { border: round $accent; }
    #hist-detail { width: 46; height: 6; border: round $primary; padding: 0 1; overflow-y: auto; margin-left: 1; }
    #hist-tabs { height: 1fr; }
    #self-summary { height: auto; padding: 0 1; }
    #self-chart { height: 1fr; min-height: 8; }
    """

    def __init__(self, store: Store) -> None:
        super().__init__()
        self.store = store
        self.range = RANGES[1][1]
        self.points: list[tuple[float, float, float]] = []
        self.cursor = -1
        self.cursor_ts: float | None = None  # the moment under the cursor; None = follow the latest
        self.spike_list: list[Spike] = []
        self.rank_kind = "cpu"

    def compose(self) -> ComposeResult:
        # Top row: range selector, status, Details (right). Then the chart and tables, full width.
        with Horizontal(id="hist-top"):
            yield Select([(label, sec) for label, sec in RANGES], value=self.range, allow_blank=False,
                         id="hist-range")
            yield Static(id="hist-status")
            yield Static("Select a spike, or focus the chart and use ←/→ to move through time.\n\n"
                         "Press Enter on an app in the ranking tabs (or on an app spike) to see that app's "
                         "own history.", id="hist-detail")
        yield Chart(id="hist-chart")
        with TabbedContent(id="hist-tabs"):
            with TabPane("Spikes", id="tab-spikes"):
                yield DataTable(id="spikes", cursor_type="row", zebra_stripes=True)
            with TabPane("App ranking (CPU)", id="tab-rank-cpu"):
                yield DataTable(id="rank-cpu", cursor_type="row", zebra_stripes=True)
            with TabPane("App ranking (memory)", id="tab-rank-mem"):
                yield DataTable(id="rank-mem", cursor_type="row", zebra_stripes=True)
            with TabPane("SysStat itself", id="tab-self"):
                yield Static(id="self-summary")
                yield PlotextPlot(id="self-chart")

    def on_mount(self) -> None:
        sp = self.query_one("#spikes", DataTable)
        sp.add_columns("Started", "Duration", "Rule", "Scope", "Peak", "Top apps")
        for tid in ("#rank-cpu", "#rank-mem"):
            self.query_one(tid, DataTable).add_columns(
                "App", "Peak CPU %", "Avg CPU %", "Peak memory", "Avg memory", "Times in top")
        self.query_one("#hist-detail", Static).border_title = "Details"
        self.load()
        self.set_interval(30, self._tick)

    def _tick(self) -> None:
        if self.is_on_screen:  # don't query the database for a hidden tab
            self.load()

    def on_shown(self) -> None:
        self.load()

    def on_select_changed(self, event: Select.Changed) -> None:
        if event.select.id == "hist-range" and isinstance(event.value, int):
            self.range = event.value
            self.cursor, self.cursor_ts = -1, None
            self.load()

    def action_reload(self) -> None:
        self.load()

    # ---- data -----------------------------------------------------------------
    def load(self) -> None:
        since = time.time() - self.range
        rows = self.store.samples(since)
        self.points = _bucket_max(rows, MAX_POINTS, ("cpu", "mem_pct"))
        # The cursor is a moment in time, not a position: new rows arriving must not move it.
        if self.cursor_ts is None or not self.points or self.cursor_ts < self.points[0][0]:
            self.cursor_ts = None
            self.cursor = len(self.points) - 1
        else:
            self.cursor = self._index_of(self.cursor_ts)
        self._status(rows)
        self._draw()
        self._load_spikes(since)
        self._load_ranking(since, "cpu", "#rank-cpu")
        self._load_ranking(since, "mem", "#rank-mem")
        self._load_self(since)

    def _load_self(self, since: float) -> None:
        """SysStat's own CPU and memory, recorded by the menu bar app with every history row."""
        rows = self.store.self_series(since)
        summary = self.query_one("#self-summary", Static)
        chart = self.query_one("#self-chart", PlotextPlot)
        plt = chart.plt
        plt.clear_data()
        plt.clear_figure()
        if not rows:
            summary.update("No records of SysStat's own usage in this range yet. They are written by the "
                           "menu bar app every history interval.")
            chart.refresh()
            return
        st = self.store.self_summary(since)
        summary.update(
            f"[b]Menu bar app[/]  average {st.avg_cpu:.2f}% CPU, peak [b]{st.peak_cpu:.2f}%[/] at "
            f"{fmt_ts(st.peak_cpu_ts)}, peak memory [b]{fmt_bytes(st.peak_rss)}[/] at {fmt_ts(st.peak_rss_ts)}\n"
            f"[b]All SysStat processes[/] (including an open dashboard)  peak {st.peak_total_cpu:.1f}% CPU    "
            f"[dim]{st.rows} records; CPU is % of one core[/]"
        )
        pts = _bucket_max(rows, MAX_POINTS, ("cpu", "total_cpu", "rss"))
        xs = [p[0] for p in pts]
        plt.plot(xs, [p[1] for p in pts], label="Menu bar app CPU %", color="cyan")
        plt.plot(xs, [p[2] for p in pts], label="All SysStat CPU %", color="gray")
        plt.plot(xs, [p[3] / 1024**2 for p in pts], label="Menu bar app memory MB", color="magenta", yside="right")
        fmt = "%H:%M" if self.range <= 86400 else "%a %H:%M"
        ticks = [xs[0] + (xs[-1] - xs[0]) * i / 5 for i in range(6)] if len(xs) > 1 else xs
        plt.xticks(ticks, [time.strftime(fmt, time.localtime(t)) for t in ticks])
        plt.ylim(0, max(1.0, max(max(p[1], p[2]) for p in pts) * 1.2))
        chart.refresh()

    def _status(self, rows) -> None:
        status = self.query_one("#hist-status", Static)
        latest = self.store.latest_sample_ts()
        if latest is None:
            status.update("[yellow]No history yet.[/] History is recorded by the menu bar app: "
                          "start it in the Menu bar tab (5).")
        elif time.time() - latest > 120:
            status.update(f"[yellow]Last record {fmt_ts(latest)}. The menu bar app is not recording: "
                          "start it in the Menu bar tab (5).[/]")
        else:
            status.update(f"{len(rows)} records in range. Last record {fmt_ts(latest, with_date=False)}. "
                          "Click the chart, then ←/→ (shift for ×10) to see top apps at any time.")

    def _draw(self) -> None:
        chart = self.query_one(Chart)
        plt = chart.plt
        plt.clear_data()
        plt.clear_figure()
        if not self.points:
            plt.title("No data in this range")
            chart.refresh()
            return
        # Numeric x with our own tick labels: plotext's date parsing ignores the local timezone.
        fmt = "%H:%M" if self.range <= 86400 else "%a %H:%M"
        xs = [p[0] for p in self.points]
        plt.plot(xs, [p[1] for p in self.points], label="CPU %", color="cyan")
        plt.plot(xs, [p[2] for p in self.points], label="Memory %", color="magenta")
        n_ticks = 6
        ticks = [xs[0] + (xs[-1] - xs[0]) * i / (n_ticks - 1) for i in range(n_ticks)] if len(xs) > 1 else xs
        plt.xticks(ticks, [time.strftime(fmt, time.localtime(t)) for t in ticks])
        plt.ylim(0, 100)
        if 0 <= self.cursor < len(xs):
            plt.vline(xs[self.cursor], "yellow")
        plt.title("CPU and memory (peak per point)")
        chart.refresh()

    def _index_of(self, ts: float) -> int:
        return min(range(len(self.points)), key=lambda i: abs(self.points[i][0] - ts))

    def move_cursor(self, step: int) -> None:
        if not self.points:
            return
        self.cursor = max(0, min(len(self.points) - 1, self.cursor + step))
        at_end = self.cursor == len(self.points) - 1 and step >= 0
        self.cursor_ts = None if at_end else self.points[self.cursor][0]
        self._draw()
        ts, cpu, mem = self.points[self.cursor]
        apps = [dict(r) for r in self.store.apps_at(ts)]
        self._detail(
            f"[b]{fmt_ts(ts)}[/]\nCPU {cpu:.0f}%   Memory {mem:.0f}%\n\n{_apps_text(apps)}"
        )

    def _detail(self, text: str) -> None:
        self.query_one("#hist-detail", Static).update(text)

    def _load_spikes(self, since: float) -> None:
        table = self.query_one("#spikes", DataTable)
        self.spike_list = self.store.spikes(since)
        now = time.time()
        rows = []
        for sp in self.spike_list:
            end = sp.end_ts if sp.end_ts is not None else now
            dur = fmt_duration(end - sp.start_ts) + ("" if sp.end_ts is not None else " (ongoing)")
            names = ", ".join(a["app"] for a in sp.top_apps[:3])
            rows.append((str(sp.id), (fmt_ts(sp.start_ts), dur, RULE_LABELS.get(sp.rule, sp.rule), sp.scope,
                                      self._fmt_value(sp.rule, sp.peak), names)))
        refill(table, rows)
        table.border_title = f"{len(self.spike_list)} spikes (Enter on an app spike: that app's history)"

    @staticmethod
    def _fmt_value(rule: str, v: float) -> str:
        if rule in ("cpu", "memory", "app_cpu"):
            return f"{v:.0f}%"
        if rule == "disk_free":
            return f"{v:.0f}% free"
        return f"{v:.1f} GB"

    def _load_ranking(self, since: float, kind: str, table_id: str) -> None:
        table = self.query_one(table_id, DataTable)
        refill(table, [(r["app"], (r["app"], f"{r['peak_cpu']:.0f}", f"{r['avg_cpu']:.1f}", fmt_bytes(r["peak_rss"]),
                                   fmt_bytes(r["avg_rss"]), str(r["ticks"])))
                       for r in self.store.app_ranking(since, kind)])

    def on_data_table_row_selected(self, event: DataTable.RowSelected) -> None:
        """Enter on an app (ranking tables, or a spike about one app) opens that app's history."""
        table, key = event.data_table, event.row_key
        if key is None:
            return
        if table.id in ("rank-cpu", "rank-mem"):
            self.app.open_app_history(key.value, self.range)
        elif table.id == "spikes":
            sp = next((s for s in self.spike_list if str(s.id) == key.value), None)
            if sp is not None and sp.rule.startswith("app_"):
                self.app.open_app_history(sp.scope, self.range)

    def on_data_table_row_highlighted(self, event: DataTable.RowHighlighted) -> None:
        # React only to the user: ignore highlights from a refill (the table isn't focused then, or the
        # event is stale because the selection was restored to another row since it was posted).
        table = event.data_table
        if (table.id == "spikes" and event.row_key is not None and table.has_focus
                and event.cursor_row == table.cursor_row):
            sp = next((s for s in self.spike_list if str(s.id) == event.row_key.value), None)
            if sp is None:
                return
            end = fmt_ts(sp.end_ts) if sp.end_ts else "ongoing"
            text = (f"[b]{RULE_LABELS.get(sp.rule, sp.rule)} — {sp.scope}[/]\n"
                    f"From {fmt_ts(sp.start_ts)}\nTo   {end}\nPeak {self._fmt_value(sp.rule, sp.peak)}\n\n"
                    f"[b]Apps at the peak[/]\n" + _apps_text(sp.top_apps))
            self._detail(text)
            self._cursor_to(sp.start_ts)

    def _cursor_to(self, ts: float) -> None:
        if not self.points:
            return
        self.cursor = self._index_of(ts)
        self.cursor_ts = self.points[self.cursor][0]
        self._draw()
