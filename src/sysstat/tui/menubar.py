"""Menu bar tab: what the menu bar app does, whether it is running, and controls to start/stop it."""
from __future__ import annotations

import time

from textual import work
from textual.app import ComposeResult
from textual.containers import Horizontal, VerticalScroll
from textual.widgets import Button, Label, Static, Switch

from .. import __version__, control
from ..selfusage import ProcUsage
from ..store import Store
from .common import fmt_ts

PURPOSE = """\
[b]What it does[/]
The menu bar app is the part of SysStat that runs in the background. While it runs, it:
  • shows CPU and memory use in the menu bar, for example [b]C 23% M 61%[/]
  • checks your alert rules every few seconds and sends macOS notifications
  • records the history (and which apps caused each spike) shown in the History and Alerts tabs
This dashboard is only a viewer; it does not need to stay open."""

WHEN_STOPPED = """\
[b]If it is not running[/]
  • no menu bar item
  • [b]no alerts[/], even if CPU, memory or disk cross a threshold
  • [b]no new history[/]: those hours will be missing from the History tab
History already recorded is kept, and the Live tab still works while this dashboard is open."""


class MenuBarView(VerticalScroll):
    DEFAULT_CSS = """
    MenuBarView { padding: 1 2; }
    .mb-text { margin-bottom: 1; }
    #mb-status { border: round $primary; padding: 0 1; height: auto; margin-bottom: 1; }
    #mb-actions { height: auto; }
    #mb-actions Button { margin-right: 2; }
    #mb-login-row { height: auto; margin-top: 1; }
    #mb-login-row Label { padding: 1 1 0 0; }
    #mb-msg { margin-top: 1; }
    #mb-usage { border: round $primary; padding: 0 1; height: auto; margin-top: 1; }
    """

    def __init__(self, store: Store) -> None:
        super().__init__()
        self.store = store
        self._syncing = False  # ignore Switch.Changed while we set its value ourselves
        self._busy = False
        self._me = ProcUsage()  # this dashboard (first reading after start-up, see on_mount)
        self._daemon: ProcUsage | None = None
        self._week: str = ""
        self._week_at = 0.0

    def compose(self) -> ComposeResult:
        yield Static(PURPOSE, classes="mb-text")
        yield Static(WHEN_STOPPED, classes="mb-text")
        yield Static(id="mb-status")
        with Horizontal(id="mb-actions"):
            yield Button("Start", id="mb-start", variant="success")
            yield Button("Stop", id="mb-stop", variant="error")
        with Horizontal(id="mb-login-row"):
            yield Label("Start automatically when I log in")
            yield Switch(id="mb-login")
        yield Static(id="mb-msg")
        yield Static(id="mb-usage")

    def on_mount(self) -> None:
        self.query_one("#mb-status", Static).border_title = "Status"
        self.query_one("#mb-usage", Static).border_title = "Resources used by SysStat itself"
        # Start measuring this dashboard once start-up (imports, first screen) is over.
        self.set_timer(3, lambda: setattr(self, "_me", ProcUsage()))
        self.refresh_status()
        self.set_interval(3, self._tick)

    def _tick(self) -> None:
        if self.is_on_screen:  # launchctl/psutil calls only while the tab is visible
            self.refresh_status()

    def on_shown(self) -> None:
        self.refresh_status()

    def refresh_status(self) -> None:
        if self._busy:
            return
        st = control.status()
        latest = self.store.latest_sample_ts()
        if st.running:
            since = f", since {fmt_ts(st.started)}" if st.started else ""
            how = "started at login" if st.managed_by_launchd else "started manually"
            state = f"[green]● Running[/] (process {st.pid}{since}, {how}, version {st.version or 'before 0.2.0'})"
            if st.version != __version__:
                state += (f"\n  [yellow]This dashboard is version {__version__}: Stop, then Start, to run the "
                          "same version.[/]")
        else:
            state = "[red]○ Not running[/]: no menu bar item, no alerts, no history being recorded"
        login = "[green]on[/]" if st.login_enabled else "[yellow]off[/]"
        if latest is None:
            last = "none yet"
        else:
            age = time.time() - latest
            last = fmt_ts(latest) + (" [yellow](not recent)[/]" if age > 120 else "")
        self.query_one("#mb-status", Static).update(
            f"Menu bar app:      {state}\nStart at login:    {login}\nLast history record: {last}"
        )
        self._render_usage(st)
        self.query_one("#mb-start", Button).disabled = st.running
        self.query_one("#mb-stop", Button).disabled = not st.running
        sw = self.query_one("#mb-login", Switch)
        if sw.value != st.login_enabled:
            self._syncing = True
            sw.value = st.login_enabled

    def _render_usage(self, st: control.Status) -> None:
        self._me.update()
        if st.running and st.pid:
            if self._daemon is None or self._daemon.proc.pid != st.pid:
                try:
                    self._daemon = ProcUsage(st.pid)
                except Exception:  # no such process / no access
                    self._daemon = None
            elif not self._daemon.update():
                self._daemon = None
        else:
            self._daemon = None
        if self._daemon is not None:
            d = self._daemon
            recent = d.cpu_percent
            recent_s = "measuring…" if recent is None else f"{recent:.2f}%"
            daemon = (f"Menu bar app:  {recent_s} CPU (last minute), {d.lifetime_cpu_percent:.2f}% since it started, "
                      f"{d.rss / 1024**2:.0f} MB memory")
        else:
            daemon = "Menu bar app:  not running (uses nothing)"
        mine = self._me.cpu_percent
        mine_s = "measuring…" if mine is None else f"{mine:.1f}%"
        if time.time() - self._week_at > 60:  # a 7-day summary changes slowly
            self._week_at = time.time()
            ws = self.store.self_summary(time.time() - 7 * 86400)
            self._week = (
                f"Last 7 days:   average {ws.avg_cpu:.2f}% CPU, peak {ws.peak_cpu:.2f}% "
                f"({fmt_ts(ws.peak_cpu_ts)}), peak memory {ws.peak_rss / 1024**2:.0f} MB "
                f"— details in History › SysStat itself" if ws.rows else
                "Last 7 days:   no records yet (the menu bar app writes one every history interval)")
        self.query_one("#mb-usage", Static).update(
            f"{daemon}\n{self._week}\n"
            f"This dashboard: {mine_s} CPU, {self._me.rss / 1024**2:.0f} MB memory (only while it is open)\n"
            "[dim]CPU is % of one core. SysStat runs at low priority, and appears as \"SysStat\" in the "
            "Live table and History so you can see its share.[/]"
        )

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "mb-start":
            self._run(control.start, "Starting…")
        elif event.button.id == "mb-stop":
            self._run(control.stop, "Stopping…")

    def on_switch_changed(self, event: Switch.Changed) -> None:
        if event.switch.id != "mb-login":
            return
        if self._syncing:
            self._syncing = False
            return
        if event.value:
            self._run(control.enable_login, "Turning on start at login…")
        else:
            self._run(control.disable_login, "Turning off start at login…")

    @work(thread=True, exclusive=True)
    def _run(self, action, pending: str) -> None:
        """launchctl and waiting for the process can take seconds; keep the UI responsive."""
        self._busy = True
        self.app.call_from_thread(self._set_controls, False, pending)
        try:
            ok, msg = action()
        except Exception as exc:  # show it rather than crash the dashboard
            ok, msg = False, f"Failed: {exc}"
        self._busy = False
        self._me = ProcUsage()  # this dashboard (first reading after start-up, see on_mount)
        self._daemon: ProcUsage | None = None
        self.app.call_from_thread(self._done, ok, msg)

    def _set_controls(self, enabled: bool, msg: str) -> None:
        for wid in ("#mb-start", "#mb-stop", "#mb-login"):
            self.query_one(wid).disabled = not enabled
        self.query_one("#mb-msg", Static).update(f"[dim]{msg}[/]")

    def _done(self, ok: bool, msg: str) -> None:
        self.query_one("#mb-login").disabled = False
        self.query_one("#mb-msg", Static).update(f"[green]{msg}[/]" if ok else f"[red]{msg}[/]")
        self.refresh_status()
