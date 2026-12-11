"""Live tab: current CPU / memory / disks and per-app usage, sampled directly with psutil."""
from __future__ import annotations

from collections import deque

from rich.text import Text
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.coordinate import Coordinate
from textual.widgets import DataTable, Label, Sparkline, Static

from .. import mempressure
from ..collector import Collector, Snapshot
from .common import bar, fmt_bytes, set_column_label

INTERVAL = 2.0
HISTORY = 150  # 5 minutes at 2s
ROWS = 60
SORT_MARK = " ▼"  # on the column the table is sorted by (highest first)
SORT_COLUMNS = {"cpu": "CPU %", "mem": "Memory"}
ROOT = "root"


class LiveView(Vertical):
    BINDINGS = [Binding("s", "toggle_sort", "Sort CPU/Mem"), Binding("k", "kill_app", "Kill-it"),
                Binding("r", "toggle_root", "Root apps on/off")]

    DEFAULT_CSS = """
    LiveView { padding: 0 1; }
    #live-top { height: auto; }
    #live-summary { width: 1fr; height: 3; }
    #live-disks { width: 1fr; height: 3; overflow-y: auto; }
    .spark-label { margin-top: 1; color: $text-muted; }
    Sparkline { height: 3; }
    #cpu-spark > .sparkline--max-color { color: $error; }
    #live-apps { height: 1fr; margin-top: 1; border: round $primary; }
    """

    def __init__(self) -> None:
        super().__init__()
        self.collector = Collector()
        self.cpu_hist: deque[float] = deque(maxlen=HISTORY)
        self.mem_hist: deque[float] = deque(maxlen=HISTORY)
        self.sort_by = "cpu"
        self.show_root = True  # list processes that run as root
        self._shown: list[tuple[str, ...]] = []
        self._texts: dict[str, str] = {}  # cell text currently in each table row

    def compose(self) -> ComposeResult:
        with Horizontal(id="live-top"):
            yield Static(id="live-summary")
            yield Static(id="live-disks")
        yield Label("CPU, last 5 minutes", classes="spark-label")
        yield Sparkline(list(self.cpu_hist), id="cpu-spark")
        yield Label("Memory used, last 5 minutes", classes="spark-label")
        yield Sparkline(list(self.mem_hist), id="mem-spark")
        yield DataTable(id="live-apps", cursor_type="row", zebra_stripes=True)

    def on_mount(self) -> None:
        table = self.query_one("#live-apps", DataTable)
        table.add_column("App", key="app", width=40)
        table.add_column("Owner", key="owner", width=16)
        # Added with the sort mark so each column is wide enough for it; _show_sort sets the labels.
        table.add_column(SORT_COLUMNS["cpu"] + SORT_MARK, key="cpu")
        table.add_column(SORT_COLUMNS["mem"] + SORT_MARK, key="mem")
        table.add_column("Processes", key="procs")
        self._show_sort()
        self.set_timer(1.0, self.refresh_data)  # first value needs a baseline
        self.set_interval(INTERVAL, self._tick)

    def _tick(self) -> None:
        if self.is_on_screen:  # sampling ~500 processes is the dashboard's main cost
            self.refresh_data()

    def on_shown(self) -> None:
        self.refresh_data()

    def action_toggle_sort(self) -> None:
        self.sort_by = "mem" if self.sort_by == "cpu" else "cpu"
        self._show_sort()
        self.refresh_data()

    def action_toggle_root(self) -> None:
        self.show_root = not self.show_root
        self.refresh_data()

    def _show_sort(self) -> None:
        """Mark the column the table is sorted by: bold, with ▼ (highest first)."""
        table = self.query_one("#live-apps", DataTable)
        for key, label in SORT_COLUMNS.items():
            text = Text(label + SORT_MARK, style="bold") if key == self.sort_by else Text(label)
            set_column_label(table, key, text)

    def refresh_data(self) -> None:
        snap = self.collector.sample()
        self.cpu_hist.append(snap.cpu)
        self.mem_hist.append(snap.mem_percent)
        self._render_summary(snap)
        self.query_one("#cpu-spark", Sparkline).data = list(self.cpu_hist)
        self.query_one("#mem-spark", Sparkline).data = list(self.mem_hist)
        self._render_apps(snap)

    def _render_summary(self, s: Snapshot) -> None:
        pressure = mempressure.label(s.pressure)
        pcol = {"normal": "green", "warning": "yellow", "critical": "red"}.get(pressure, "white")
        self._set("#live-summary",
            f"[b]CPU   [/] {bar(s.cpu)} {s.cpu:5.1f}%\n"
            f"[b]Memory[/] {bar(s.mem_percent)} {s.mem_percent:5.1f}%  "
            f"{fmt_bytes(s.mem_used)} / {fmt_bytes(s.mem_total)}\n"
            f"[b]Swap  [/] {fmt_bytes(s.swap_used)}    [b]Pressure[/] [{pcol}]{pressure}[/]"
        )
        lines = []
        for d in s.disks:
            lines.append(f"[b]{d.label[:16]:16}[/] {bar(d.percent_used, 20)} "
                         f"{fmt_bytes(d.free)} free ({d.percent_free:.0f}%)")
        self._set("#live-disks", "\n".join(lines) or "No disks found")

    def action_kill_app(self) -> None:
        table = self.query_one("#live-apps", DataTable)
        if 0 <= table.cursor_row < len(self._shown):
            name, _owner, cpu, mem, _procs = self._shown[table.cursor_row]
            self.app.open_quit_dialog(name, f"CPU {cpu}%  ·  memory {mem}")

    def on_data_table_row_selected(self, event: DataTable.RowSelected) -> None:
        if event.data_table.id == "live-apps" and event.cursor_row < len(self._shown):
            self.app.open_app_history(self._shown[event.cursor_row][0])

    def _set(self, wid: str, text: str) -> None:
        if self._texts.get(wid) != text:  # each update costs a re-render; skip when nothing changed
            self._texts[wid] = text
            self.query_one(wid, Static).update(text)

    def _render_apps(self, s: Snapshot) -> None:
        """Rows are fixed slots (1st, 2nd, ... busiest app) updated in place, and only cells whose text
        changed are touched. Clearing and refilling the table made Textual redo its layout each time,
        which was most of the dashboard's CPU use."""
        table = self.query_one("#live-apps", DataTable)
        # The user's selected app, so the cursor can follow it when the ranking changes.
        follow = (self._shown[table.cursor_row][:2]
                  if table.has_focus and 0 <= table.cursor_row < len(self._shown) else None)
        apps = [a for a in s.by_owner if self.show_root or a.owner != ROOT]
        apps.sort(key=(lambda a: a.cpu) if self.sort_by == "cpu" else (lambda a: a.rss), reverse=True)
        rows = [(a.name, a.owner or "—", f"{a.cpu:.1f}", fmt_bytes(a.rss), str(a.procs))
                for a in apps[:ROWS]]
        while table.row_count < len(rows):
            table.add_row(*rows[table.row_count])
            self._shown.append(rows[len(self._shown)])
        while table.row_count > len(rows):
            table.remove_row(table.coordinate_to_cell_key(Coordinate(table.row_count - 1, 0)).row_key)
            self._shown.pop()
        for i, row in enumerate(rows):
            old = self._shown[i]
            if row == old:
                continue
            for col, (new_v, old_v) in enumerate(zip(row, old, strict=False)):
                if new_v != old_v:
                    table.update_cell_at(Coordinate(i, col), new_v)
            self._shown[i] = row
        cur = table.cursor_row
        if follow is not None and not (0 <= cur < len(self._shown) and self._shown[cur][:2] == follow):
            idx = next((i for i, r in enumerate(self._shown) if r[:2] == follow), None)
            if idx is not None:
                table.move_cursor(row=idx, animate=False)
        root = "" if self.show_root else ", root hidden"
        title = (f"Apps by {'CPU' if self.sort_by == 'cpu' else 'memory'}{root} "
                 "(s: sort by CPU/memory, r: root apps on/off, Enter: history of the selected app, "
                 "k: kill it)")
        if table.border_title != title:
            table.border_title = title
