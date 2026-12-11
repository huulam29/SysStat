"""SysStat dashboard (Textual)."""
from __future__ import annotations

from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.widgets import Footer, Header, TabbedContent, TabPane

from .. import __version__
from ..store import Store
from .alerts_view import AlertsView
from .history import HistoryView
from .live import LiveView
from .menubar import MenuBarView
from .settings import SettingsView


class SysStatApp(App):
    TITLE = "SysStat"
    SUB_TITLE = f"v{__version__} · CPU · Memory · Disk"
    BINDINGS = [
        Binding("q", "quit", "Quit"),
        Binding("1", "tab('live')", "Live"),
        Binding("2", "tab('history')", "History"),
        Binding("3", "tab('alerts')", "Alerts"),
        Binding("4", "tab('settings')", "Settings"),
        Binding("5", "tab('menubar')", "Menu bar"),
    ]

    def __init__(self, store: Store | None = None) -> None:
        super().__init__()
        self.store = store or Store(readonly=True)

    def compose(self) -> ComposeResult:
        yield Header()
        with TabbedContent(initial="live"):
            with TabPane("Live", id="live"):
                yield LiveView()
            with TabPane("History", id="history"):
                yield HistoryView(self.store)
            with TabPane("Alerts", id="alerts"):
                yield AlertsView(self.store)
            with TabPane("Settings", id="settings"):
                yield SettingsView()
            with TabPane("Menu bar", id="menubar"):
                yield MenuBarView(self.store)
        yield Footer()

    def on_tabbed_content_tab_activated(self, event: TabbedContent.TabActivated) -> None:
        # Views only refresh while visible; bring the one just shown up to date at once.
        for child in event.pane.children:
            shown = getattr(child, "on_shown", None)
            if shown is not None:
                shown()

    def open_app_history(self, app_name: str, range_sec: int = 86400) -> None:
        from .app_history import AppHistoryScreen

        self.push_screen(AppHistoryScreen(self.store, app_name, range_sec))

    def open_quit_dialog(self, app_name: str, usage: str | None = None) -> None:
        """Confirm, then quit (and if needed force quit) an app. See proccontrol for the rules."""
        from .quit_dialog import QuitDialog

        self.push_screen(QuitDialog(app_name, usage))

    def action_tab(self, tab: str) -> None:
        while len(self.screen_stack) > 1:  # e.g. an app's history screen is open: go back first
            self.pop_screen()
        self.screen.query_one(TabbedContent).active = tab


def run() -> int:
    SysStatApp().run()
    return 0
