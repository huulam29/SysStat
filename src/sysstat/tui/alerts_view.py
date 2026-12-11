"""Alerts tab: every notification the collector sent in the last 7 days."""
from __future__ import annotations

import time

from textual.app import ComposeResult
from textual.containers import Vertical
from textual.widgets import DataTable

from ..alerts import RULE_LABELS
from ..store import Store
from .common import fmt_ts, refill


class AlertsView(Vertical):
    DEFAULT_CSS = """
    AlertsView { padding: 0 1; }
    #alerts-table { height: 1fr; border: round $primary; }
    """

    def __init__(self, store: Store) -> None:
        super().__init__()
        self.store = store

    def compose(self) -> ComposeResult:
        yield DataTable(id="alerts-table", cursor_type="row", zebra_stripes=True)

    def on_mount(self) -> None:
        self.query_one(DataTable).add_columns("Time", "Rule", "Scope", "Message")
        self.load()
        self.set_interval(15, self._tick)

    def _tick(self) -> None:
        if self.is_on_screen:
            self.load()

    def on_shown(self) -> None:
        self.load()

    def load(self) -> None:
        table = self.query_one(DataTable)
        rows = self.store.alerts(time.time() - 7 * 86400)
        refill(table, [(str(r["id"]), (fmt_ts(r["ts"]), RULE_LABELS.get(r["rule"], r["rule"]), r["scope"],
                                       r["message"])) for r in rows])
        table.border_title = f"{len(rows)} alerts in the last 7 days"
